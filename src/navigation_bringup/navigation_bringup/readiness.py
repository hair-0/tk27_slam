"""Bounded asynchronous input barrier; never sends a velocity or navigation goal."""
import time
import rclpy
from rclpy.node import Node
from rclpy.qos import QoSProfile, DurabilityPolicy, ReliabilityPolicy, qos_profile_sensor_data
from rclpy.time import Time
from nav_msgs.msg import OccupancyGrid, Odometry
from sensor_msgs.msg import LaserScan
from tf2_ros import Buffer, TransformListener

def main():
    rclpy.init()
    node = Node('wait_for_inputs')
    defaults = dict(scan_topic='scan', odom_topic='odom', base_frame='base_link',
                    odom_frame='odom', global_frame='map', require_map=True, timeout=60.0)
    for k,v in defaults.items(): node.declare_parameter(k,v)
    p = lambda k: node.get_parameter(k).value
    latest = {}
    scan_frame = ['']
    def scan(msg):
        latest['scan'] = time.monotonic()
        scan_frame[0] = msg.header.frame_id
    def odom(msg):
        if msg.header.frame_id == p('odom_frame') and msg.child_frame_id == p('base_frame'):
            latest['odom'] = time.monotonic()
    def occupancy(msg):
        if msg.header.frame_id == p('global_frame') and msg.info.width and msg.info.height:
            latest['map'] = time.monotonic()
    node.create_subscription(LaserScan, p('scan_topic'), scan, qos_profile_sensor_data)
    node.create_subscription(Odometry, p('odom_topic'), odom, qos_profile_sensor_data)
    node.create_subscription(OccupancyGrid, 'map', occupancy,
                             QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                                        reliability=ReliabilityPolicy.RELIABLE))
    buffer = Buffer()
    listener = TransformListener(buffer, node)
    deadline = time.monotonic() + p('timeout')
    missing = []
    ok = False
    try:
        while rclpy.ok() and time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.1)
            now = time.monotonic()
            missing = [k for k in ('scan','odom') if now-latest.get(k, -1e12) > 1.0]
            if p('require_map') and 'map' not in latest: missing.append('map')
            for parent,child in [(p('odom_frame'), p('base_frame')),
                                 (p('global_frame'), p('base_frame')),
                                 (p('base_frame'), scan_frame[0])]:
                if not child or not buffer.can_transform(parent, child, Time()):
                    missing.append(f'TF {parent} -> {child or "scan_frame"}')
            if not missing:
                node.get_logger().info('Inputs ready; starting Nav2.')
                ok = True
                break
        if not ok:
            node.get_logger().error('Input timeout: '+', '.join(missing)+
                                    '. In mapped mode, initialize AMCL pose; verify profile topic/frame names.')
    finally:
        node.destroy_node()
        rclpy.shutdown()
    raise SystemExit(0 if ok else 1)

def health_main():
    """Bound the lifecycle activation phase; process crashes are guarded by launch."""
    from lifecycle_msgs.srv import GetState
    rclpy.init()
    node = Node('wait_for_nav_ready')
    node.declare_parameter('nodes', ['controller_server'])
    node.declare_parameter('timeout', 60.0)
    clients = {name: node.create_client(GetState, name+'/get_state')
               for name in node.get_parameter('nodes').value}
    pending, sent, active = {}, {}, set()
    deadline = time.monotonic()+node.get_parameter('timeout').value
    try:
        while rclpy.ok() and time.monotonic() < deadline:
            rclpy.spin_once(node, timeout_sec=0.1)
            for name,client in clients.items():
                if name in active: continue
                if name in pending:
                    if not pending[name].done():
                        if time.monotonic()-sent[name] < 2.0: continue
                        clients[name].remove_pending_request(pending.pop(name))
                    else:
                        response = pending.pop(name).result()
                        if response is not None and response.current_state.id == 3:
                            active.add(name)
                            continue
                if client.service_is_ready():
                    pending[name] = client.call_async(GetState.Request())
                    sent[name] = time.monotonic()
            if len(active) == len(clients):
                node.get_logger().info('All navigation lifecycle nodes are active.')
                return
        node.get_logger().error('Activation timeout: '+', '.join(sorted(set(clients)-active)))
        raise SystemExit(1)
    finally:
        node.destroy_node()
        rclpy.shutdown()

