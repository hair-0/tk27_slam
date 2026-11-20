"""Sim base for Map Studio (spec §3.2).

The parts of tinker_sim_bridge's navigation.launch.py that turn the bare
tinker-sim simulator into a robot Map Studio can drive, map and localize
with, minus that launch's Nav2, AMCL and map_server, which would clash with
Map Studio's own profiles. The EKF here is the only odom -> base_link.

Start it next to the simulator, with tinker-sim's environment sourced
(see the Map Studio README):
    ros2 launch map_studio sim_base.launch.py project_root:=/path/to/tinker-sim
"""
import os
import sys
from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.substitutions import FindPackageShare

from navigation_bringup.config import read_yaml, resolve


def sim_base_nodes(root, bridge_share, nav_share, urdf):
    """The sim base's nodes; same parameters as the bridge's navigation.launch.py.

    root: the tinker-sim checkout. urdf: the sim robot artifact's URDF text.
    """
    root, bridge_share, nav_share = Path(root), Path(bridge_share), Path(nav_share)
    env = {'PYTHONPATH': str(root / 'simulation') + os.pathsep + os.environ.get('PYTHONPATH', '')}
    calibration = root / 'simulation/calibration/tinker2-missing.json'
    robot = read_yaml(nav_share / 'config/robots/tinker.yaml')
    ekf = resolve(read_yaml(nav_share / 'config/ekf.yaml'), robot)['ekf_filter_node']['ros__parameters']
    return [
        # /cmd_vel -> wheel commands; publishes /tracer/odom.
        Node(package='tinker_sim_bridge', executable='base_facade', output='screen',
             parameters=[str(bridge_share / 'config/base_facade.yaml'),
                         {'calibration': str(calibration)}],
             additional_env=env),
        # Forwards the wheel commands to the sim: without it /cmd_vel never moves the robot.
        Node(package='tinker_sim_bridge', executable='command_gateway', output='screen',
             parameters=[str(bridge_share / 'config/command_gateway.yaml')],
             additional_env=env),
        # Safety heartbeat: without it the sim latches a hold.
        Node(package='tinker_sim_bridge', executable='safety_supervisor', output='screen',
             parameters=[{'manage_controllers': False, 'required_sources': ['collision']}],
             additional_env=env),
        Node(package='tinker_sim_bridge', executable='contract_guard', output='screen'),
        Node(package='robot_state_publisher', executable='robot_state_publisher', output='screen',
             parameters=[{'use_sim_time': True, 'robot_description': urdf}]),
        # The sim lidar's mount (the URDF's livox_joint), as in the bridge.
        Node(package='tf2_ros', executable='static_transform_publisher',
             name='livox360_static_tf', output='screen',
             arguments=['--x', '0.09', '--y', '0.0', '--z', '0.195',
                        '--qx', '0', '--qy', '0', '--qz', '0', '--qw', '1',
                        '--frame-id', 'base_link', '--child-frame-id', 'livox360']),
        Node(package='pointcloud_to_laserscan', executable='pointcloud_to_laserscan_node',
             name='pointcloud_to_laserscan', output='screen',
             parameters=[str(bridge_share / 'config/pointcloud_to_laserscan.yaml'),
                         {'use_sim_time': True}],
             remappings=[('cloud_in', '/livox/lidar'), ('scan', '/scan')]),
        # The only odom -> base_link: fuses /tracer/odom.
        Node(package='robot_localization', executable='ekf_node', name='ekf_filter_node',
             output='screen',
             parameters=[{**ekf, 'use_sim_time': True}],
             remappings=[('odometry/filtered', robot['odom_topic'])]),
    ]


def _resolve(context):
    project_root = LaunchConfiguration('project_root').perform(context)
    if not project_root:
        raise RuntimeError('Set TINKER_SIM_ROOT or pass project_root:=<tinker-sim checkout>')
    root = Path(project_root).expanduser().resolve()
    tools = root / 'tools'
    if not tools.is_dir():
        raise RuntimeError(f'{root} is not a tinker-sim checkout (no tools/); '
                           'pass project_root:=<tinker-sim dir>')
    if str(tools) not in sys.path:
        sys.path.insert(0, str(tools))
    from tinker_sim_deploy.runtime import resolve_current_artifact
    urdf = (resolve_current_artifact(root).artifact_dir / 'robot.urdf').read_text(encoding='utf-8')
    return sim_base_nodes(root, FindPackageShare('tinker_sim_bridge').perform(context),
                          FindPackageShare('navigation_config').perform(context), urdf)


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument(
            'project_root',
            default_value=os.environ.get('TINKER_SIM_ROOT', ''),
            description='The tinker-sim checkout'),
        OpaqueFunction(function=_resolve),
    ])
