"""Start the standalone MID360 driver in the standard SLAM input format."""

import json
from pathlib import Path

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument, OpaqueFunction
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node

from slam_bringup.launch_support import required_process_exit


def _launch_mid360(context):
    path = Path(LaunchConfiguration('config_path').perform(context)).expanduser().resolve()
    if not path.is_file():
        raise RuntimeError(f'MID360 config_path is not a file: {path}')
    try:
        config = json.loads(path.read_text(encoding='utf-8'))
    except (ValueError, OSError) as error:
        raise RuntimeError(f'Unable to read MID360 JSON configuration {path}: {error}') from error
    if not isinstance(config, dict):
        raise RuntimeError(f'MID360 configuration must be a JSON object: {path}')

    return [Node(
        package='livox_ros_driver2', executable='livox_ros_driver2_node',
        name='livox_lidar_publisher',
        parameters=[{
            'xfer_format': 0,
            'multi_topic': 0,
            'data_src': 0,
            'publish_freq': 10.0,
            'output_data_type': 0,
            'frame_id': 'livox360',
            'user_config_path': str(path),
        }],
        output='both', on_exit=required_process_exit,
    )]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('config_path', description='Path to the robot-specific MID360 JSON.'),
        OpaqueFunction(function=_launch_mid360),
    ])
