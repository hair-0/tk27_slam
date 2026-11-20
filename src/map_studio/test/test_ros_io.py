"""RealRosIO against a peer node in its own context, on an isolated domain."""
import glob
import io
import math
import os
import threading
import time
from array import array

import pytest

rclpy = pytest.importorskip('rclpy')

from geometry_msgs.msg import PoseWithCovarianceStamped, TransformStamped, Twist  # noqa: E402
from nav2_msgs.srv import SaveMap  # noqa: E402
from nav_msgs.msg import OccupancyGrid  # noqa: E402
from PIL import Image  # noqa: E402
from rclpy.context import Context  # noqa: E402
from rclpy.executors import SingleThreadedExecutor  # noqa: E402
from rclpy.node import Node  # noqa: E402
from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy, qos_profile_sensor_data  # noqa: E402
from sensor_msgs.msg import LaserScan  # noqa: E402
from slam_toolbox.srv import SerializePoseGraph  # noqa: E402
from tf2_msgs.msg import TFMessage  # noqa: E402
from tf2_ros import StaticTransformBroadcaster  # noqa: E402

from map_studio.pose_store import make_pose  # noqa: E402
from map_studio.ros_convert import RosError  # noqa: E402

LATCHED = QoSProfile(depth=1, reliability=ReliabilityPolicy.RELIABLE,
                     durability=DurabilityPolicy.TRANSIENT_LOCAL)


def free_domain():
    """First domain in 120..199 that no running process has in its environment."""
    used = set()
    for path in glob.glob('/proc/[0-9]*/environ'):
        try:
            with open(path, 'rb') as f:
                data = f.read()
        except (PermissionError, FileNotFoundError, ProcessLookupError, OSError):
            continue
        for item in data.split(b'\0'):
            if item.startswith(b'ROS_DOMAIN_ID='):
                try:
                    used.add(int(item[len(b'ROS_DOMAIN_ID='):]))
                except ValueError:
                    pass
    return next(n for n in range(120, 200) if n not in used)


@pytest.fixture(scope='module', autouse=True)
def isolated_domain():
    saved = {k: os.environ.get(k) for k in ('ROS_DOMAIN_ID', 'ROS_LOCALHOST_ONLY')}
    os.environ['ROS_DOMAIN_ID'] = str(free_domain())
    os.environ['ROS_LOCALHOST_ONLY'] = '1'
    yield
    for k, v in saved.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v


def wait_for(pred, timeout=5.0, every=None):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if every:
            every()
        if pred():
            return True
        time.sleep(0.1)
    return False


class Peer:
    """Plays the rest of the robot: publishers, subscribers and fake services."""

    def __init__(self):
        self.ctx = Context()
        rclpy.init(context=self.ctx)
        self.node = Node('peer', context=self.ctx)
        self.ex = SingleThreadedExecutor(context=self.ctx)
        self.ex.add_node(self.node)
        threading.Thread(target=self.ex.spin, daemon=True).start()

    def close(self):
        self.ex.shutdown()
        self.node.destroy_node()
        rclpy.try_shutdown(context=self.ctx)


@pytest.fixture
def peer():
    p = Peer()
    yield p
    p.close()


@pytest.fixture
def io_():
    from map_studio.ros_io import RealRosIO
    r = RealRosIO('map_studio_test')
    yield r
    r.shutdown()


def tf(parent, child, x, y, yaw):
    t = TransformStamped()
    t.header.frame_id, t.child_frame_id = parent, child
    t.transform.translation.x, t.transform.translation.y = x, y
    t.transform.rotation.z, t.transform.rotation.w = math.sin(yaw / 2), math.cos(yaw / 2)
    return t


def test_live_map_from_latched_map(peer, io_):
    pub = peer.node.create_publisher(OccupancyGrid, '/map', LATCHED)
    msg = OccupancyGrid()
    msg.info.width, msg.info.height, msg.info.resolution = 3, 2, 0.05
    msg.info.origin.position.x, msg.info.origin.position.y = 1.0, 2.0
    msg.info.origin.orientation.w = 1.0
    msg.data = array('b', [-1, 0, 100, 50, 0, 0])
    pub.publish(msg)
    assert wait_for(lambda: io_.live_map() is not None)
    m = io_.live_map()
    assert m.meta() == {'name': 'live', 'width': 3, 'height': 2, 'resolution': pytest.approx(0.05),
                        'origin': [1.0, 2.0, 0.0], 'mtime': 1}
    img = Image.open(io.BytesIO(m.png))
    assert list(img.tobytes()) == [205, 254, 254, 205, 254, 0]
    assert io_.snapshot()['health']['map'] is not None


def test_drive_is_clamped_and_watchdog_zeroes(peer, io_):
    got = []
    peer.node.create_subscription(Twist, '/cmd_vel', lambda m: got.append((m.linear.x, m.angular.z)), 10)
    assert wait_for(lambda: got, every=lambda: io_.drive(2.0, 0.0))
    assert got[0] == (0.5, 0.0)
    assert wait_for(lambda: got[-1] == (0.0, 0.0), timeout=2.0)


def test_save_without_map_saver(io_):
    t0 = time.monotonic()
    with pytest.raises(RosError, match='not running'):
        io_.save_map('/tmp/nowhere/x')
    assert time.monotonic() - t0 < 3


def test_save_map_calls_map_saver(peer, io_):
    seen, answer = [], [True]

    def handle(req, res):
        seen.append(req)
        res.result = answer[0]
        return res
    peer.node.create_service(SaveMap, '/map_saver/save_map', handle)
    assert wait_for(io_._save.service_is_ready)          # DDS discovery
    io_.save_map('/tmp/maps/new_map')
    req = seen[0]
    assert (req.map_url, req.image_format, req.map_mode) == ('/tmp/maps/new_map', 'pgm', 'trinary')
    assert (req.free_thresh, req.occupied_thresh) == pytest.approx((0.25, 0.65))
    answer[0] = False
    with pytest.raises(RosError, match='could not save'):
        io_.save_map('/tmp/maps/new_map')


def test_save_posegraph(peer, io_):
    seen, code = [], [0]

    def handle(req, res):
        seen.append(req.filename)
        res.result = code[0]
        return res
    peer.node.create_service(SerializePoseGraph, '/slam_toolbox/serialize_map', handle)
    assert wait_for(io_._serialize.service_is_ready)
    io_.save_posegraph('/tmp/maps/new_map')
    assert seen == ['/tmp/maps/new_map']
    code[0] = 255
    with pytest.raises(RosError, match='posegraph'):
        io_.save_posegraph('/tmp/maps/new_map')


def test_initial_pose(peer, io_):
    got = []
    peer.node.create_subscription(PoseWithCovarianceStamped, '/initialpose', got.append, 10)
    pose = make_pose(1.0, 2.0, math.pi / 2)
    assert wait_for(lambda: got, every=lambda: io_.set_initial_pose(pose))
    m = got[0]
    assert m.header.frame_id == 'map'
    assert (m.pose.pose.position.x, m.pose.pose.position.y) == (1.0, 2.0)
    assert m.pose.pose.orientation.z == pytest.approx(math.sqrt(0.5))
    assert m.pose.covariance[0] > 0 and m.pose.covariance[35] > 0


def test_robot_pose_and_scan_from_tf(peer, io_):
    StaticTransformBroadcaster(peer.node).sendTransform([
        tf('map', 'base_link', 1.0, 2.0, 0.5),
        tf('map', 'laser', 0.0, 0.0, 0.0),
    ])
    assert wait_for(lambda: io_.robot_pose() is not None)
    p = io_.robot_pose()
    assert (p.x, p.y, p.yaw) == pytest.approx((1.0, 2.0, 0.5))
    pub = peer.node.create_publisher(LaserScan, '/scan', qos_profile_sensor_data)
    scan = LaserScan()
    scan.header.frame_id = 'laser'
    scan.angle_min, scan.angle_increment = 0.0, math.pi / 2
    scan.range_min, scan.range_max = 0.1, 10.0
    scan.ranges = [1.0, 1.0]
    assert wait_for(lambda: io_.snapshot()['scan'], every=lambda: pub.publish(scan))
    assert io_.snapshot()['scan'] == pytest.approx([1.0, 0.0, 0.0, 1.0], abs=1e-3)


def test_begin_profile_resets_live_state(peer, io_):
    pub = peer.node.create_publisher(OccupancyGrid, '/map', LATCHED)
    msg = OccupancyGrid()
    msg.info.width = msg.info.height = 1
    msg.info.resolution = 0.05
    msg.info.origin.orientation.w = 1.0
    msg.data = array('b', [0])
    pub.publish(msg)
    assert wait_for(lambda: io_.live_map() is not None)
    io_.begin_profile(sim=True)
    assert io_.live_map() is None
    assert io_.snapshot()['nav']['state'] == 'idle'
    assert io_._node.get_parameter('use_sim_time').value is True


def test_watchdog_runs_under_sim_time_without_clock(peer, io_):
    got = []
    peer.node.create_subscription(Twist, '/cmd_vel', lambda m: got.append((m.linear.x, m.angular.z)), 10)
    io_.begin_profile(sim=True)             # use_sim_time, and nobody publishes /clock
    assert wait_for(lambda: got, every=lambda: io_.drive(0.3, 0.0))
    assert wait_for(lambda: got[-1] == (0.0, 0.0), timeout=2.0)


def test_begin_profile_clears_tf_buffer(peer, io_):
    # A dynamic transform sent exactly once (tf2 keeps static ones across clear()); nothing can
    # re-deliver it, so robot_pose() must be None right after begin_profile.
    t = tf('map', 'base_link', 1.0, 2.0, 0.5)
    pub = peer.node.create_publisher(TFMessage, '/tf', 10)
    assert wait_for(lambda: pub.get_subscription_count() > 0)
    t.header.stamp = peer.node.get_clock().now().to_msg()
    pub.publish(TFMessage(transforms=[t]))
    assert wait_for(lambda: io_.robot_pose() is not None)
    io_.begin_profile(sim=False)
    assert io_.robot_pose() is None
    assert io_.snapshot()['robot'] is None
