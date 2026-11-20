"""Select one native odometry algorithm and adapt it to the robot base."""

import math
from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare


from slam_bringup.launch_support import read_yaml, required_process_exit, wildcard_parameters


def _values(data, key, size):
    values = data.get(key)
    if not isinstance(values, list) or len(values) != size:
        raise RuntimeError(f'{key} must contain {size} numbers')
    if any(type(v) not in (int, float) or not math.isfinite(v) for v in values):
        raise RuntimeError(f'{key} must contain finite numbers')
    return [float(v) for v in values]


def _launch_odometry(context):
    backend = LaunchConfiguration('backend').perform(context)
    share = Path(FindPackageShare('slam_bringup').perform(context))
    filename = LaunchConfiguration('params_file').perform(context) or str(share/'config'/f'{backend}.yaml')
    params_file, config = read_yaml(filename)
    params = wildcard_parameters(params_file, config)
    _, mount = read_yaml(LaunchConfiguration('mount_file').perform(context))
    frames = mount.get('frames', {})
    names = [frames.get(key) for key in ('odom', 'base', 'lidar', 'imu')]
    if any(not isinstance(name, str) or not name or name.startswith('/') or any(c.isspace() for c in name) for name in names) or len(set(names)) != 4:
        raise RuntimeError('Mount YAML requires four distinct relative frame IDs: odom/base/lidar/imu')
    base_lidar = mount.get('base_to_lidar', {})
    translation = _values(base_lidar, 'translation', 3)
    quaternion = _values(base_lidar, 'quaternion', 4)
    if abs(sum(v*v for v in quaternion)-1.0) > 0.01:
        raise RuntimeError('Mount quaternion must have unit length')
    adapter = {
        'odom_frame': frames['odom'], 'base_frame': frames['base'],
        'lidar_frame': frames['lidar'], 'imu_frame': frames['imu'],
        'source_is_imu': backend == 'fast_lio',
        'base_to_lidar.translation': translation,
        'base_to_lidar.quaternion': quaternion,
    }
    sim_time = {'use_sim_time': ParameterValue(LaunchConfiguration('use_sim_time'), value_type=bool)}
    common = {'namespace': LaunchConfiguration('namespace'), 'output': 'both',
              'on_exit': required_process_exit}
    if backend == 'fast_lio':
        extrinsics = params.get('mapping', {})
        adapter['lidar_to_imu.translation'] = _values(extrinsics, 'extrinsic_T', 3)
        adapter['lidar_to_imu.rotation'] = _values(extrinsics, 'extrinsic_R', 9)
        algorithm = Node(
            package='fast_lio', executable='fastlio_mapping', name='fast_lio',
            parameters=[params_file, sim_time, {
                'publish.tf_en': False,
                'mapping.extrinsic_est_en': False,
                'mapping.extrinsic_T': adapter['lidar_to_imu.translation'],
                'mapping.extrinsic_R': adapter['lidar_to_imu.rotation'],
                'frame.odom_frame': frames['odom'], 'frame.body_frame': frames['imu'],
                'frame.lidar_frame': frames['lidar'],
            }],
            remappings=[
                ('/Odometry', 'fast_lio/odometry'),
                ('/cloud_registered', 'fast_lio/cloud_registered'),
                ('/cloud_registered_body', 'fast_lio/cloud_registered_body'),
                ('/cloud_effected', 'fast_lio/cloud_effected'),
                ('/Laser_map', 'fast_lio/map_cloud'), ('/path', 'fast_lio/path'),
                ('map_save', 'fast_lio/save_map'),
            ],
            **common,
        )
    else:
        algorithm = Node(
            package='kiss_icp', executable='kiss_icp_node', name='kiss_icp',
            parameters=[params_file, sim_time, {
                'base_frame': '', 'publish_odom_tf': False, 'invert_odom_tf': False,
                'lidar_odom_frame': frames['odom'], 'lidar_frame': frames['lidar'],
            }],
            remappings=[
                ('/kiss/odometry', 'kiss_icp/odometry'), ('/kiss/frame', 'kiss_icp/cloud'),
                ('/kiss/keypoints', 'kiss_icp/keypoints'), ('/kiss/local_map', 'kiss_icp/local_map'),
            ],
            **common,
        )
    return [
        Node(
            package='odometry_adapter', executable='base_odometry_node', name='base_odometry',
            parameters=[adapter, sim_time],
            remappings=[('odometry_in', f'{backend}/odometry')],
            **common,
        ),
        algorithm,
    ]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('backend', default_value='fast_lio', choices=['fast_lio', 'kiss_icp'],
                              description='Select exactly one native odometry algorithm.'),
        DeclareLaunchArgument('params_file', default_value='',
                              description='Algorithm YAML; empty selects the backend default.'),
        DeclareLaunchArgument('mount_file', default_value=PathJoinSubstitution(
            [FindPackageShare('slam_bringup'), 'config', 'robot_mount.yaml']),
            description='Robot frames and base-to-lidar mounting transform.'),
        DeclareLaunchArgument('namespace', default_value='', description='Node and relative topic namespace.'),
        DeclareLaunchArgument('use_sim_time', default_value='false', choices=['true', 'false'],
                              description='Use /clock for simulation or bags.'),
        OpaqueFunction(function=_launch_odometry),
    ])
