"""The rclpy side of Map Studio: one node spun on a background thread.

Only this module imports ROS. The server uses the public methods below;
the API tests use test/fake_ros.py, which has the same methods.
"""
import threading
import time

import rclpy
from action_msgs.msg import GoalStatus
from geometry_msgs.msg import PoseStamped, PoseWithCovarianceStamped, Twist
from nav2_msgs.action import NavigateToPose
from nav2_msgs.srv import SaveMap
from nav_msgs.msg import OccupancyGrid
from rclpy.action import ActionClient
from rclpy.callback_groups import MutuallyExclusiveCallbackGroup, ReentrantCallbackGroup
from rclpy.clock import Clock, ClockType
from rclpy.context import Context
from rclpy.executors import MultiThreadedExecutor
from rclpy.node import Node
from rclpy.parameter import Parameter
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data
from rclpy.time import Time
from sensor_msgs.msg import LaserScan
from slam_toolbox.srv import SerializePoseGraph
from tf2_msgs.msg import TFMessage
from tf2_ros import Buffer, TransformException, TransformListener

from .pose_store import make_pose
from .poses import yaw_to_quaternion
from .ros_convert import (
    HealthTracker, LiveMap, RosError, grid_to_png, scan_points, tf_health_keys, yaw_from_quat)
from .safety import Teleop

SCAN_PERIOD = 0.2       # s between scan snapshots for the UI
SERVICE_WAIT = 1.0      # s to wait for a service/action server to exist
CALL_TIMEOUT = 15.0     # s for map_saver / slam_toolbox to answer
# RViz's "2D Pose Estimate" covariance: 0.5 m std in x/y, ~15 deg in yaw.
INITIAL_COV = {0: 0.25, 7: 0.25, 35: 0.06853891945200942}
NAV_DONE = {GoalStatus.STATUS_SUCCEEDED: 'succeeded',
            GoalStatus.STATUS_ABORTED: 'aborted',
            GoalStatus.STATUS_CANCELED: 'canceled'}
NAV_IDLE = {'state': 'idle', 'goal': None, 'distance_remaining': None}


def _pose_json(p):
    return {'x': p.x, 'y': p.y, 'yaw': p.yaw}


class RealRosIO:
    def __init__(self, node_name='map_studio'):
        self._ctx = Context()
        rclpy.init(context=self._ctx)
        node = self._node = Node(node_name, context=self._ctx)
        group = ReentrantCallbackGroup()
        self._lock = threading.Lock()
        self._health = HealthTracker()
        self._live = None
        self._scan = []
        self._scan_t = 0.0
        self._nav = dict(NAV_IDLE)
        self._nav_run = 0           # bumps per goal, so stale callbacks are ignored
        self._cancel_run = None     # goal run the user cancelled before it was accepted
        self._goal_handle = None

        self._tf = Buffer()
        self._tf_listener = TransformListener(self._tf, node, spin_thread=False)
        latched = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                             durability=DurabilityPolicy.TRANSIENT_LOCAL)
        node.create_subscription(OccupancyGrid, '/map', self._on_map, latched, callback_group=group)
        node.create_subscription(LaserScan, '/scan', self._on_scan, qos_profile_sensor_data,
                                 callback_group=group)
        node.create_subscription(TFMessage, '/tf', self._on_tf, 100, callback_group=group)
        self._cmd = node.create_publisher(Twist, '/cmd_vel', 10)
        self._initial = node.create_publisher(PoseWithCovarianceStamped, '/initialpose', 10)
        self._save = node.create_client(SaveMap, '/map_saver/save_map', callback_group=group)
        self._serialize = node.create_client(SerializePoseGraph, '/slam_toolbox/serialize_map',
                                             callback_group=group)
        self._nav_client = ActionClient(node, NavigateToPose, 'navigate_to_pose', callback_group=group)

        self.teleop = Teleop(self._publish_twist, time.monotonic)
        # Watchdog on a steady clock (ROS time stalls under use_sim_time with no /clock) and in
        # its own group, so slow map/scan callbacks can't starve it.
        node.create_timer(0.05, self.teleop.tick, callback_group=MutuallyExclusiveCallbackGroup(),
                          clock=Clock(clock_type=ClockType.STEADY_TIME))

        self._executor = MultiThreadedExecutor(num_threads=4, context=self._ctx)
        self._executor.add_node(node)
        self._thread = threading.Thread(target=self._executor.spin, name='map_studio_ros', daemon=True)
        self._thread.start()

    # -- callbacks (executor threads) ------------------------------------
    def _publish_twist(self, vx, wz):
        msg = Twist()
        msg.linear.x, msg.angular.z = float(vx), float(wz)
        self._cmd.publish(msg)

    def _on_map(self, msg):
        info, o = msg.info, msg.info.origin
        try:
            png = grid_to_png(info.width, info.height, msg.data)
        except ValueError as e:
            self._node.get_logger().warning(f'ignoring /map: {e}')
            return
        q = o.orientation
        origin = (o.position.x, o.position.y, yaw_from_quat(q.x, q.y, q.z, q.w))
        with self._lock:
            version = self._live.version + 1 if self._live else 1
            self._live = LiveMap(version, info.width, info.height, info.resolution, origin, png)
        self._health.mark('map')

    def _on_scan(self, msg):
        self._health.mark('scan')
        now = time.monotonic()
        if now - self._scan_t < SCAN_PERIOD:
            return
        self._scan_t = now
        pose = self._lookup('map', msg.header.frame_id)
        pts = [] if pose is None else scan_points(
            msg.ranges, msg.angle_min, msg.angle_increment, msg.range_min, msg.range_max, pose)
        with self._lock:
            self._scan = pts

    def _on_tf(self, msg):
        for t in msg.transforms:
            for key in tf_health_keys(t.header.frame_id, t.child_frame_id):
                self._health.mark(key)

    def _lookup(self, target, source):
        try:
            t = self._tf.lookup_transform(target, source, Time())
        except TransformException:
            return None
        tr, q = t.transform.translation, t.transform.rotation
        return (tr.x, tr.y, yaw_from_quat(q.x, q.y, q.z, q.w))

    # -- queries ---------------------------------------------------------
    def robot_pose(self):
        p = self._lookup('map', 'base_link')
        return None if p is None else make_pose(*p)

    def live_map(self):
        with self._lock:
            return self._live

    def snapshot(self):
        robot = self.robot_pose()
        with self._lock:
            return {
                'robot': None if robot is None else _pose_json(robot),
                'scan': list(self._scan),
                'health': self._health.ages(),
                'live_map': self._live.meta() if self._live else None,
                'nav': dict(self._nav),
            }

    # -- commands --------------------------------------------------------
    def drive(self, vx, wz):
        return self.teleop.drive(vx, wz)

    def stop_driving(self):
        self.teleop.stop()

    def begin_profile(self, sim):
        self._node.set_parameters([Parameter('use_sim_time', Parameter.Type.BOOL, bool(sim))])
        self._tf.clear()            # don't keep the previous profile's poses
        with self._lock:
            self._live = None
            self._scan = []
            self._nav = dict(NAV_IDLE)
            self._nav_run += 1
            self._goal_handle = None

    def _call(self, client, request, what):
        if not client.wait_for_service(timeout_sec=SERVICE_WAIT):
            raise RosError(f'{what} is not running (no {client.srv_name} service)')
        done = threading.Event()
        future = client.call_async(request)
        future.add_done_callback(lambda _: done.set())
        if not done.wait(CALL_TIMEOUT):
            future.cancel()
            raise RosError(f'{what} did not answer within {CALL_TIMEOUT:.0f} s')
        if future.exception() is not None:
            raise RosError(f'{what} failed: {future.exception()}')
        return future.result()

    def save_map(self, base):
        req = SaveMap.Request(map_topic='map', map_url=str(base), image_format='pgm',
                              map_mode='trinary', free_thresh=0.25, occupied_thresh=0.65)
        if not self._call(self._save, req, 'map_saver').result:
            raise RosError('map_saver could not save the map (see the log)')

    def save_posegraph(self, base):
        res = self._call(self._serialize, SerializePoseGraph.Request(filename=str(base)),
                         'slam_toolbox')
        if res.result != SerializePoseGraph.Response.RESULT_SUCCESS:
            raise RosError(f'slam_toolbox could not write the posegraph (code {res.result})')

    def _stamped(self, pose, msg):
        msg.header.frame_id = 'map'
        msg.header.stamp = self._node.get_clock().now().to_msg()
        target = msg.pose if isinstance(msg, PoseStamped) else msg.pose.pose
        target.position.x, target.position.y = pose.x, pose.y
        o = target.orientation
        o.x, o.y, o.z, o.w = yaw_to_quaternion(pose.yaw)
        return msg

    def set_initial_pose(self, pose):
        msg = self._stamped(pose, PoseWithCovarianceStamped())
        cov = [0.0] * 36
        for i, v in INITIAL_COV.items():
            cov[i] = v
        msg.pose.covariance = cov
        self._initial.publish(msg)

    def navigate_to(self, pose):
        if not self._nav_client.wait_for_server(timeout_sec=SERVICE_WAIT):
            raise RosError('nav2 is not running (no navigate_to_pose action)')
        goal = NavigateToPose.Goal()
        goal.pose = self._stamped(pose, PoseStamped())
        with self._lock:
            self._nav_run += 1
            run = self._nav_run
            self._nav = {'state': 'sending', 'goal': _pose_json(pose), 'distance_remaining': None}
        future = self._nav_client.send_goal_async(
            goal, feedback_callback=lambda fb: self._on_feedback(run, fb))
        future.add_done_callback(lambda f: self._on_goal_response(run, f))

    def _on_goal_response(self, run, future):
        try:
            handle = future.result()
        except Exception as e:   # noqa: BLE001 -- any failure means no goal
            self._set_nav(run, state='aborted')
            self._node.get_logger().warning(f'goal failed: {e}')
            return
        with self._lock:
            if run != self._nav_run:
                if handle.accepted:
                    handle.cancel_goal_async()     # superseded before it started
                return
            if not handle.accepted:
                self._nav['state'] = 'rejected'
                return
            self._goal_handle = handle
            self._nav['state'] = 'active'
            cancel = self._cancel_run == run
        if cancel:
            handle.cancel_goal_async()
        handle.get_result_async().add_done_callback(lambda f: self._on_result(run, f))

    def _on_feedback(self, run, fb):
        with self._lock:
            if run == self._nav_run and self._nav['state'] in ('sending', 'active'):
                self._nav['distance_remaining'] = round(fb.feedback.distance_remaining, 2)

    def _on_result(self, run, future):
        try:
            status = future.result().status
        except Exception:        # noqa: BLE001
            status = GoalStatus.STATUS_ABORTED
        self._set_nav(run, state=NAV_DONE.get(status, 'aborted'))

    def _set_nav(self, run, **fields):
        with self._lock:
            if run == self._nav_run:
                self._nav.update(fields)
                if fields.get('state') not in ('sending', 'active'):
                    self._goal_handle = None

    def cancel_nav(self):
        with self._lock:
            handle = self._goal_handle
            if self._nav['state'] == 'sending':
                self._cancel_run = self._nav_run
        if handle is not None:
            handle.cancel_goal_async()

    def shutdown(self):
        try:
            self.teleop.stop()
        finally:
            self._executor.shutdown(timeout_sec=2.0)
            self._node.destroy_node()
            rclpy.try_shutdown(context=self._ctx)
