"""Isolated Nav2 integration: simulated odometry/scan/TF, lifecycle, plan and goal.

Run in an explicitly isolated ROS_DOMAIN_ID with ROS_LOCALHOST_ONLY=1.
Launch is a child process, always terminated and reaped.
"""
import argparse
import math
import os
from pathlib import Path
import signal
import subprocess
import time
import rclpy
from rclpy.action import ActionClient
from rclpy.node import Node
from rclpy.qos import QoSProfile, DurabilityPolicy, ReliabilityPolicy
from geometry_msgs.msg import TransformStamped, Twist, PoseStamped, PoseWithCovarianceStamped
from sensor_msgs.msg import LaserScan
from nav_msgs.msg import Odometry, OccupancyGrid
from lifecycle_msgs.srv import GetState
from nav2_msgs.action import ComputePathToPose, NavigateToPose, NavigateThroughPoses
from tf2_ros import TransformBroadcaster, StaticTransformBroadcaster

class Fixture(Node):
    def __init__(self, mode, odometry):
        super().__init__('fixture', namespace='clean_test')
        self.mode, self.x, self.y, self.yaw = mode, 0., 0., 0.
        self.odometry = odometry
        self.v, self.w = 0., 0.
        self.last_cmd = 0.
        self.scan = self.create_publisher(LaserScan,'scan',10)
        self.odom = self.create_publisher(Odometry,
            'tracer/odom' if odometry == 'ekf' else 'odometry/filtered',10)
        self.initial = self.create_publisher(PoseWithCovarianceStamped,'initialpose',10)
        self.create_subscription(Twist,'cmd_vel',self.command,10)
        self.tf = TransformBroadcaster(self)
        self.static = StaticTransformBroadcaster(self)
        self.map_pub = self.create_publisher(OccupancyGrid,'map',
            QoSProfile(depth=1,durability=DurabilityPolicy.TRANSIENT_LOCAL,
                       reliability=ReliabilityPolicy.RELIABLE)) if mode == 'slam' else None
        tf = TransformStamped()
        tf.header.frame_id='base_link'; tf.child_frame_id='laser'
        tf.transform.rotation.w=1.
        transforms=[tf]
        if mode == 'slam':
            tf=TransformStamped(); tf.header.frame_id='map'; tf.child_frame_id='odom'
            tf.transform.rotation.w=1.; transforms.append(tf)
        self.static.sendTransform(transforms)
        self.create_timer(0.05,self.tick)
        self.create_timer(1.,self.initialize)
    def command(self,msg):
        self.v,self.w=msg.linear.x,msg.angular.z
        self.last_cmd=time.monotonic()
    def initialize(self):
        if self.mode == 'mapped':
            msg=PoseWithCovarianceStamped()
            msg.header.frame_id='map'; msg.header.stamp=self.get_clock().now().to_msg()
            msg.pose.pose.orientation.w=1.
            msg.pose.covariance[0]=0.01; msg.pose.covariance[7]=0.01; msg.pose.covariance[35]=0.01
            # Publish only before movement begins.
            if abs(self.x)+abs(self.y)<0.001: self.initial.publish(msg)
        if self.map_pub:
            msg=OccupancyGrid(); msg.header.frame_id='map'
            msg.header.stamp=self.get_clock().now().to_msg()
            msg.info.resolution=0.05; msg.info.width=400; msg.info.height=400
            msg.info.origin.position.x=-10.; msg.info.origin.position.y=-10.
            msg.info.origin.orientation.w=1.; msg.data=[0]*160000
            self.map_pub.publish(msg)
    def tick(self):
        if time.monotonic()-self.last_cmd > 0.5: self.v=self.w=0.
        self.yaw += self.w*0.05
        self.x += self.v*math.cos(self.yaw)*0.05
        self.y += self.v*math.sin(self.yaw)*0.05
        stamp=self.get_clock().now().to_msg()
        tf=TransformStamped(); tf.header.stamp=stamp; tf.header.frame_id='odom'
        tf.child_frame_id='base_link'; tf.transform.translation.x=self.x; tf.transform.translation.y=self.y
        tf.transform.rotation.z=math.sin(self.yaw/2); tf.transform.rotation.w=math.cos(self.yaw/2)
        if self.odometry == 'external': self.tf.sendTransform(tf)
        odom=Odometry(); odom.header=tf.header; odom.child_frame_id='base_link'
        odom.pose.pose.position.x=self.x; odom.pose.pose.position.y=self.y
        odom.pose.pose.orientation=tf.transform.rotation
        odom.twist.twist.linear.x=self.v; odom.twist.twist.angular.z=self.w
        self.odom.publish(odom)
        scan=LaserScan(); scan.header.stamp=stamp; scan.header.frame_id='laser'
        scan.angle_min=-math.pi; scan.angle_max=math.pi; scan.angle_increment=math.pi/180
        scan.range_min=0.05; scan.range_max=8.; scan.scan_time=0.05
        # Geometric walls in a 20x20m room, matching the mapped-mode fixture.
        values=[]
        for i in range(361):
            a=self.yaw+scan.angle_min+i*scan.angle_increment
            dx,dy=math.cos(a),math.sin(a)
            candidates=[]
            if abs(dx)>1e-9: candidates.append(((9.95 if dx>0 else -9.95)-self.x)/dx)
            if abs(dy)>1e-9: candidates.append(((9.95 if dy>0 else -9.95)-self.y)/dy)
            distance=min(candidates)
            values.append(distance if distance<8 else float('inf'))
        scan.ranges=values; self.scan.publish(scan)

def wait(node, predicate, timeout=60.):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        rclpy.spin_once(node,timeout_sec=0.05)
        if predicate(): return
    raise TimeoutError('integration wait timed out')

def result(node, client, goal):
    wait(node,client.server_is_ready)
    future=client.send_goal_async(goal)
    wait(node,future.done)
    handle=future.result()
    assert handle.accepted, 'goal rejected'
    future=handle.get_result_async()
    wait(node,future.done,90.)
    response=future.result()
    assert response.status == 4, f'action failed: {response.status}: {response.result}'
    return response.result

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--mode',choices=['mapless','mapped','slam'],default='mapless')
    parser.add_argument('--controller',choices=['dwb','mppi'],default='dwb')
    parser.add_argument('--odometry',choices=['external','ekf'],default='external')
    parser.add_argument('--tracking-bts',action='store_true')
    args=parser.parse_args()
    assert os.environ.get('ROS_LOCALHOST_ONLY') == '1'
    assert int(os.environ.get('ROS_DOMAIN_ID','0')) >= 100
    root=Path(__file__).resolve().parents[1]
    out=root/'log'/'smoke'; out.mkdir(parents=True,exist_ok=True)
    # Build a synthetic room; no production site map is needed.
    (out/'room.pgm').write_bytes(b'P5\n400 400\n255\n'+bytes(
        0 if x in (0,399) or y in (0,399) else 254 for y in range(400) for x in range(400)))
    (out/'room.yaml').write_text('image: room.pgm\nresolution: 0.05\norigin: [-10.0, -10.0, 0.0]\nnegate: 0\noccupied_thresh: 0.65\nfree_thresh: 0.25\n')
    command=['ros2','launch','navigation_bringup','navigation.launch.py',
             f'mode:={args.mode}',f'controller:={args.controller}','namespace:=clean_test',
             f'odometry:={args.odometry}','input_timeout:=30','map:='+str(out/'room.yaml')]
    log=out/f'{args.mode}_{args.controller}_{args.odometry}.log'
    rclpy.init(args=['--ros-args','-r','/tf:=/clean_test/tf','-r','/tf_static:=/clean_test/tf_static'])
    node=Fixture(args.mode,args.odometry)
    process=None
    try:
        with log.open('w') as stream:
            process=subprocess.Popen(command,stdout=stream,stderr=subprocess.STDOUT,start_new_session=True)
            for name in ['controller_server','planner_server','bt_navigator','velocity_smoother',
                         'smoother_server','behavior_server','waypoint_follower']:
                client=node.create_client(GetState,name+'/get_state')
                wait(node,client.service_is_ready)
                def active():
                    future=client.call_async(GetState.Request())
                    try: wait(node,future.done,2.)
                    except TimeoutError:
                        client.remove_pending_request(future)
                        return False
                    return future.result().current_state.id == 3
                wait(node,active)
            wait(node,lambda: 'All navigation lifecycle nodes are active.' in log.read_text(), 65.)
            frame='odom' if args.mode=='mapless' else 'map'
            def pose(x,y=0.):
                p=PoseStamped(); p.header.frame_id=frame
                p.pose.position.x=x; p.pose.position.y=y; p.pose.orientation.w=1.
                return p
            planner=ActionClient(node,ComputePathToPose,'compute_path_to_pose')
            goal=ComputePathToPose.Goal(); goal.goal=pose(1.); goal.planner_id='GridBased'
            path=result(node,planner,goal).path
            assert len(path.poses)>2
            navigator=ActionClient(node,NavigateToPose,'navigate_to_pose')
            goal=NavigateToPose.Goal(); goal.pose=pose(1.)
            result(node,navigator,goal)
            assert node.x>0.7, f'no commanded movement: x={node.x}'
            multi=ActionClient(node,NavigateThroughPoses,'navigate_through_poses')
            goal=NavigateThroughPoses.Goal(); goal.poses=[pose(1.3),pose(1.6)]
            result(node,multi,goal)
            if args.tracking_bts:
                from ament_index_python.packages import get_package_share_directory
                tree_dir=Path(get_package_share_directory('navigation_bringup'))/'behavior_trees'
                for tree in sorted(tree_dir.glob('tracking*.xml')):
                    through='through' in tree.name
                    client=multi if through else navigator
                    target=pose(node.x+0.8,node.y)
                    follow_goal=NavigateThroughPoses.Goal() if through else NavigateToPose.Goal()
                    if through: follow_goal.poses=[target]
                    else: follow_goal.pose=target
                    follow_goal.behavior_tree=str(tree)
                    if 'final' in tree.name:
                        result(node,client,follow_goal)
                    else:
                        future=client.send_goal_async(follow_goal)
                        wait(node,future.done)
                        handle=future.result()
                        assert handle.accepted,tree.name
                        completed=handle.get_result_async()
                        started=time.monotonic()
                        wait(node,lambda: time.monotonic()-started>1.5)
                        assert not completed.done(),(tree.name,'continuous BT terminated')
                        cancelled=handle.cancel_goal_async()
                        wait(node,cancelled.done)
                        wait(node,completed.done)
                        assert completed.result().status == 5,(tree.name,completed.result())
                    print('PASS behavior tree',tree.name,flush=True)
            print(f'PASS {args.mode}/{args.controller}: 7 active nodes, {len(path.poses)}-pose path, single and multi goals; x={node.x:.3f}')
    finally:
        if process is not None:
            process.send_signal(signal.SIGINT)
            try: process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                os.killpg(process.pid,signal.SIGKILL); process.wait()
                raise RuntimeError('Nav2 failed clean shutdown')
        node.destroy_node(); rclpy.shutdown()
        print('launch log:',log)

if __name__=='__main__': main()

