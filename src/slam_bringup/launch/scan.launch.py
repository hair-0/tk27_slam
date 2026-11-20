"""Convert a native, deskewed odometry cloud into a base-frame LaserScan."""
import math
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare

from slam_bringup.launch_support import read_yaml, required_process_exit


def _crop_bounds(crop):
    if not isinstance(crop, dict):
        raise RuntimeError('body_crop must contain min and max bounds')
    bounds = []
    for key in ('min', 'max'):
        values = crop.get(key)
        if (not isinstance(values, list) or len(values) != 3
                or any(type(value) not in (int, float) or not math.isfinite(value) for value in values)):
            raise RuntimeError(f'body_crop.{key} must contain three finite numbers')
        bounds.append([float(value) for value in values])
    if any(low >= high for low, high in zip(*bounds)):
        raise RuntimeError('Each body_crop.min component must be less than body_crop.max')
    return bounds


def _launch_scan(context):
    filename, _ = read_yaml(LaunchConfiguration('params_file').perform(context))
    _, mount = read_yaml(LaunchConfiguration('mount_file').perform(context))
    base = mount['frames']['base']
    backend = LaunchConfiguration('backend').perform(context)
    topic = LaunchConfiguration('cloud_topic').perform(context) or {
        'fast_lio': 'fast_lio/cloud_registered_body', 'kiss_icp': 'kiss_icp/cloud',
    }[backend]
    sim_time = ParameterValue(LaunchConfiguration('use_sim_time'), value_type=bool)
    common = {'namespace': LaunchConfiguration('namespace'), 'output': 'both',
              'on_exit': required_process_exit}
    nodes = []
    if 'body_crop' in mount:
        minimum, maximum = _crop_bounds(mount['body_crop'])
        nodes.append(Node(
            package='slam_bringup', executable='body_crop_node', name='body_crop',
            parameters=[{
                'base_frame': base, 'min_xyz': minimum, 'max_xyz': maximum,
                'use_sim_time': sim_time,
            }],
            remappings=[('cloud_in', topic), ('cloud_out', 'slam/cloud_cropped')],
            **common,
        ))
        topic = 'slam/cloud_cropped'

    nodes.append(Node(
        package='pointcloud_to_laserscan', executable='pointcloud_to_laserscan_node',
        name='pointcloud_to_laserscan',
        parameters=[filename, {'target_frame': base, 'use_sim_time': sim_time}],
        remappings=[('cloud_in', topic), ('scan', 'scan')],
        **common,
    ))
    return nodes


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('backend', default_value='fast_lio', choices=['fast_lio', 'kiss_icp']),
        DeclareLaunchArgument('cloud_topic', default_value='', description='Empty selects the backend deskewed cloud.'),
        DeclareLaunchArgument('params_file', default_value=PathJoinSubstitution([FindPackageShare('slam_bringup'), 'config', 'scan.yaml'])),
        DeclareLaunchArgument('mount_file', default_value=PathJoinSubstitution([FindPackageShare('slam_bringup'), 'config', 'robot_mount.yaml'])),
        DeclareLaunchArgument('namespace', default_value=''),
        DeclareLaunchArgument('use_sim_time', default_value='false', choices=['true', 'false']),
        OpaqueFunction(function=_launch_scan),
    ])
