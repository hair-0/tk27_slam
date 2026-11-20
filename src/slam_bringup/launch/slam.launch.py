"""Compose odometry, deskewed scan conversion and mapping without navigation."""
from pathlib import Path
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, OpaqueFunction
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.substitutions import FindPackageShare

from slam_bringup.launch_support import read_yaml, wildcard_parameters
from slam_bringup.mapping import mapping_nodes, resume_arguments


def _launch_slam(context):
    share = Path(FindPackageShare('slam_bringup').perform(context))
    backend = LaunchConfiguration('backend').perform(context)
    algorithm_file = LaunchConfiguration('odometry_params_file').perform(context) or str(share/'config'/f'{backend}.yaml')
    algorithm_file, algorithm_yaml = read_yaml(algorithm_file)
    mount_file, mount = read_yaml(LaunchConfiguration('mount_file').perform(context))
    scan_file, _ = read_yaml(LaunchConfiguration('scan_params_file').perform(context))
    slam_file, slam_yaml = read_yaml(LaunchConfiguration('slam_params_file').perform(context))
    frames = mount['frames']
    slam = wildcard_parameters(slam_file, slam_yaml)
    if slam.get('base_frame') != frames['base'] or slam.get('odom_frame') != frames['odom'] or slam.get('scan_topic') != 'scan':
        raise RuntimeError('SLAM base/odom frames must match the mount profile and scan_topic must be relative scan')
    map_frame = slam.get('map_frame', 'map')
    if not isinstance(map_frame, str) or not map_frame or map_frame in frames.values():
        raise RuntimeError('SLAM map_frame must be distinct from the mount frames')
    algorithm = wildcard_parameters(algorithm_file, algorithm_yaml)
    if backend == 'fast_lio':
        publish = algorithm.get('publish', {})
        if any(publish.get(name, True) is not True or algorithm.get(f'publish.{name}', True) is not True
               for name in ('scan_publish_en', 'scan_bodyframe_pub_en')):
            raise RuntimeError('Combined SLAM requires FAST-LIO body-cloud publication')
    elif algorithm.get('publish_frame_cloud', True) is not True:
        raise RuntimeError('Combined SLAM requires KISS publish_frame_cloud')
    common = {'namespace': LaunchConfiguration('namespace'), 'use_sim_time': LaunchConfiguration('use_sim_time')}
    def include(filename, arguments):
        return IncludeLaunchDescription(PythonLaunchDescriptionSource(str(share/'launch'/filename)),
                                        launch_arguments={**common, **arguments}.items())
    return [
        *mapping_nodes(context, slam_file, slam_yaml),
        include('odometry.launch.py', {'backend': backend, 'params_file': algorithm_file, 'mount_file': mount_file}),
        include('scan.launch.py', {'backend': backend, 'params_file': scan_file, 'mount_file': mount_file}),
    ]


def generate_launch_description():
    def config(name):
        return PathJoinSubstitution([FindPackageShare('slam_bringup'), 'config', name])
    return LaunchDescription([
        DeclareLaunchArgument('backend', default_value='fast_lio', choices=['fast_lio', 'kiss_icp']),
        DeclareLaunchArgument('odometry_params_file', default_value=''),
        DeclareLaunchArgument('mount_file', default_value=config('robot_mount.yaml')),
        DeclareLaunchArgument('scan_params_file', default_value=config('scan.yaml')),
        DeclareLaunchArgument('slam_params_file', default_value=config('slam_toolbox.yaml')),
        DeclareLaunchArgument('namespace', default_value=''),
        DeclareLaunchArgument('use_sim_time', default_value='false', choices=['true', 'false']),
        *resume_arguments(),
        OpaqueFunction(function=_launch_slam),
    ])
