"""One explicit launch graph shared by all navigation modes."""
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET
import yaml
from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction, RegisterEventHandler
from launch.event_handlers import OnProcessExit, OnShutdown
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from .config import compose, read_yaml

NAV_NODES = (
    ('nav2_controller', 'controller_server'),
    ('nav2_smoother', 'smoother_server'),
    ('nav2_planner', 'planner_server'),
    ('nav2_behaviors', 'behavior_server'),
    ('nav2_bt_navigator', 'bt_navigator'),
    ('nav2_waypoint_follower', 'waypoint_follower'),
    ('nav2_velocity_smoother', 'velocity_smoother'),
)

def boolean(value):
    if value.lower() not in ('true', 'false'):
        raise ValueError(f'Expected true or false, got {value!r}')
    return value.lower() == 'true'

def check_map(path):
    p = Path(path).expanduser()
    if not path or not p.is_file():
        raise ValueError('mapped mode requires map:=/absolute/path/to/map.yaml')
    data = read_yaml(p)
    image = Path(data['image']).expanduser()
    if not image.is_absolute():
        image = p.parent/image
    if not image.is_file():
        raise ValueError(f'Map image not found: {image}')
    return str(p.resolve())

def start(context):
    def arg(name):
        return LaunchConfiguration(name).perform(context)
    mode, odometry = arg('mode'), arg('odometry')
    if odometry not in ('external', 'ekf'):
        raise ValueError('odometry must be external or ekf')
    sim, autostart = boolean(arg('use_sim_time')), boolean(arg('autostart'))
    namespace = arg('namespace').strip('/')
    map_file = check_map(arg('map')) if mode == 'mapped' else ''
    slam_launch = arg('slam_launch')
    if slam_launch and mode != 'slam':
        raise ValueError('slam_launch is only valid in mode:=slam')
    if slam_launch and not Path(slam_launch).is_file():
        raise ValueError(f'SLAM launch not found: {slam_launch}')
    data, robot = compose(
        arg('config_dir'), get_package_share_directory('navigation_bringup'),
        mode=mode, controller=arg('controller'), dynamic_layer=arg('dynamic_layer'),
        tracking=boolean(arg('tracking')), robot_file=arg('robot_file') or None,
        overrides=arg('overrides') or None, use_sim_time=sim, map_file=map_file)
    packages = [p for p, _ in NAV_NODES] + ['nav2_lifecycle_manager']
    if mode == 'mapped': packages += ['nav2_map_server', 'nav2_amcl']
    if odometry == 'ekf': packages += ['robot_localization']
    if arg('dynamic_layer') == 'stvl': packages += ['spatio_temporal_voxel_layer']
    if boolean(arg('rviz')): packages += ['rviz2']
    for package in packages:
        get_package_share_directory(package)  # fail before any process starts
    runtime = tempfile.TemporaryDirectory(prefix='tk27_slam_')
    bind_default_trees(data, runtime.name)
    params_file = str(Path(runtime.name)/'params.yaml')
    with open(params_file, 'w') as f:
        yaml.safe_dump({namespace: data} if namespace else data, f, sort_keys=False)
    def cleanup(_context):
        runtime.cleanup()
        return []
    actions = [RegisterEventHandler(OnShutdown(on_shutdown=[OpaqueFunction(function=cleanup)]))]
    tf_remaps = [('/tf', 'tf'), ('/tf_static', 'tf_static')]
    def node(package, executable, *, name=None, params=None, remaps=()):
        return Node(package=package, executable=executable, name=name or executable,
                    namespace=namespace, parameters=[params_file] if params is None else params,
                    remappings=tf_remaps + list(remaps),
                    arguments=['--ros-args', '--log-level', arg('log_level')],
                    output='screen')
    def manager(name, nodes, start_automatically):
        return node('nav2_lifecycle_manager', 'lifecycle_manager', name=name,
                    params=[{'use_sim_time': sim, 'autostart': start_automatically,
                             'node_names': nodes, 'bond_timeout': 4.0}])
    def guard(event, _context):
        if not _context.is_shutdown:
            raise RuntimeError(f'Navigation process exited unexpectedly: {event.action}; code={event.returncode}')
        return []
    def supervised(action):
        return [RegisterEventHandler(OnProcessExit(target_action=action, on_exit=guard)), action]
    if odometry == 'ekf':
        actions += supervised(node('robot_localization', 'ekf_node', name='ekf_filter_node',
                                   remaps=[('odometry/filtered', robot['odom_topic'])]))
    if mode == 'mapped':
        for p, n in [('nav2_map_server', 'map_server'), ('nav2_amcl', 'amcl')]:
            actions += supervised(node(p, n))
        # Localization must activate before the map/TF readiness barrier.
        actions += supervised(manager('lifecycle_manager_localization', ['map_server', 'amcl'], True))
    if slam_launch:
        actions.append(IncludeLaunchDescription(PythonLaunchDescriptionSource(slam_launch),
                       launch_arguments={'namespace': namespace, 'use_sim_time': str(sim).lower()}.items()))
    nav = []
    for package, name in NAV_NODES:
        remaps = []
        if name in ('controller_server', 'behavior_server'):
            remaps = [('cmd_vel', 'cmd_vel_nav')]
        elif name == 'velocity_smoother':
            remaps = [('cmd_vel', 'cmd_vel_nav'), ('cmd_vel_smoothed', robot['cmd_vel_topic'])]
        nav += supervised(node(package, name, remaps=remaps))
    nav += supervised(manager('lifecycle_manager_navigation', [n for _, n in NAV_NODES], autostart))
    if autostart:
        health = node('navigation_bringup', 'wait_for_nav_ready', params=[{
            'use_sim_time': sim, 'nodes': [n for _, n in NAV_NODES],
            'timeout': float(arg('nav_ready_timeout'))}])
        def after_health(event, _context):
            if not _context.is_shutdown and event.returncode != 0:
                raise RuntimeError('Nav2 lifecycle activation failed or timed out')
            return []
        nav += [RegisterEventHandler(OnProcessExit(target_action=health, on_exit=after_health)), health]
    if boolean(arg('rviz')):
        rviz_args = ['-f', robot['odom_frame'] if mode == 'mapless' else robot['map_frame']]
        if arg('rviz_config'):
            if not Path(arg('rviz_config')).is_file(): raise ValueError('rviz_config does not exist')
            rviz_args += ['-d', arg('rviz_config')]
        actions.append(Node(package='rviz2', executable='rviz2', namespace=namespace,
                            arguments=rviz_args, parameters=[{'use_sim_time': sim}],
                            remappings=tf_remaps, output='screen'))
    if boolean(arg('wait_for_inputs')):
        gate = node('navigation_bringup', 'wait_for_inputs', params=[{
            'use_sim_time': sim, 'scan_topic': robot['scan_topic'], 'odom_topic': robot['odom_topic'],
            'base_frame': robot['base_frame'], 'odom_frame': robot['odom_frame'],
            'global_frame': robot['odom_frame'] if mode == 'mapless' else robot['map_frame'],
            'require_map': mode != 'mapless', 'timeout': float(arg('input_timeout')),
        }])
        def after_gate(event, _context):
            if _context.is_shutdown: return []
            if event.returncode != 0:
                raise RuntimeError('Navigation inputs not ready; see wait_for_inputs diagnostics')
            return nav
        actions += [RegisterEventHandler(OnProcessExit(target_action=gate, on_exit=after_gate)), gate]
    else:
        actions += nav
    return actions

def bind_default_trees(data, directory):
    """Humble RemovePassedGoals ports ignore bt_navigator frame parameters."""
    params = data['bt_navigator']['ros__parameters']
    for key in ['default_nav_to_pose_bt_xml', 'default_nav_through_poses_bt_xml']:
        tree = ET.parse(params[key])
        for node in tree.iter('RemovePassedGoals'):
            node.set('global_frame', params['global_frame'])
            node.set('robot_base_frame', params['robot_base_frame'])
        path = Path(directory)/(key+'.xml')
        tree.write(path, encoding='unicode')
        params[key] = str(path)

def description(default_mode='mapped'):
    config = str(Path(get_package_share_directory('navigation_config'))/'config')
    specs = [
        ('mode', default_mode, 'mapped | mapless | slam'),
        ('controller', 'dwb', 'dwb | mppi'),
        ('tracking', 'true', 'Load shared tracking controllers and public BT interfaces'),
        ('dynamic_layer', 'obstacle', 'obstacle | stvl (optional installed plugin)'),
        ('config_dir', config, 'Directory containing data-only navigation configuration'),
        ('robot_file', '', 'Robot YAML; defaults to config_dir/robots/tinker.yaml'),
        ('overrides', '', 'Optional final ROS parameter YAML overlay'),
        ('map', '', 'Required map YAML in mapped mode'),
        ('odometry', 'ekf', 'ekf for legacy Tracer; external for existing odom TF provider'),
        ('namespace', '', 'ROS namespace; robot frame IDs come from robot_file'),
        ('use_sim_time', 'false', 'Use /clock'),
        ('autostart', 'true', 'Activate navigation lifecycle nodes after input readiness'),
        ('wait_for_inputs', 'true', 'Require fresh scan/odom, connected TF and map before Nav2'),
        ('input_timeout', '60.0', 'Wall-clock readiness timeout in seconds'),
        ('nav_ready_timeout', '60.0', 'Wall-clock lifecycle activation timeout in seconds'),
        ('slam_launch', '', 'Optional absolute Python launch path; otherwise SLAM is external'),
        ('rviz', 'false', 'Open RViz'),
        ('rviz_config', '', 'Optional RViz configuration file'),
        ('log_level', 'info', 'ROS logging level'),
    ]
    return LaunchDescription([DeclareLaunchArgument(n, default_value=v, description=d)
                              for n,v,d in specs] + [OpaqueFunction(function=start)])

