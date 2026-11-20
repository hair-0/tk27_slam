"""View a running SLAM session or a map server from a separate terminal."""

from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration, PathJoinSubstitution
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue
from launch_ros.substitutions import FindPackageShare


def _rviz_exit(event, context):
    if event.returncode != 0 and not context.is_shutdown:
        raise RuntimeError(f'RViz2 exited unexpectedly (code {event.returncode})')


def _launch_rviz(context):
    config = Path(LaunchConfiguration('rviz_config').perform(context)).expanduser().resolve()
    if not config.is_file():
        raise RuntimeError(f'RViz configuration is not a file: {config}')

    arguments = ['-d', str(config)]
    map_frame = LaunchConfiguration('map_frame').perform(context)
    if map_frame:
        arguments += ['-f', map_frame]

    map_topic = LaunchConfiguration('map_topic').perform(context)
    return [Node(
        package='rviz2', executable='rviz2', name='slam_rviz',
        namespace=LaunchConfiguration('namespace'), output='screen',
        on_exit=_rviz_exit,
        arguments=arguments,
        parameters=[{'use_sim_time': ParameterValue(LaunchConfiguration('use_sim_time'), value_type=bool)}],
        remappings=[
            ('map', map_topic),
            ('map_updates', f'{map_topic}_updates'),
            ('scan', LaunchConfiguration('scan_topic')),
        ],
    )]


def generate_launch_description():
    default_config = PathJoinSubstitution([FindPackageShare('slam_bringup'), 'rviz', 'slam.rviz'])
    return LaunchDescription([
        DeclareLaunchArgument('rviz_config', default_value=default_config),
        DeclareLaunchArgument('namespace', default_value='', description='Namespace for relative map and scan topics.'),
        DeclareLaunchArgument('map_frame', default_value='', description='Override the fixed frame from the RViz configuration.'),
        DeclareLaunchArgument('map_topic', default_value='map', description='Occupancy grid topic.'),
        DeclareLaunchArgument('scan_topic', default_value='scan', description='LaserScan topic.'),
        DeclareLaunchArgument('use_sim_time', default_value='false', choices=['true', 'false']),
        OpaqueFunction(function=_launch_rviz),
    ])
