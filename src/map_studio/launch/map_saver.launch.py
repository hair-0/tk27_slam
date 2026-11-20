"""Map Studio's raster-map service, managed alongside the mapping profile."""

from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue

from slam_bringup.launch_support import required_process_exit


def generate_launch_description():
    sim_time = ParameterValue(LaunchConfiguration('use_sim_time'), value_type=bool)
    return LaunchDescription([
        DeclareLaunchArgument('use_sim_time', default_value='false', choices=['true', 'false']),
        Node(package='nav2_map_server', executable='map_saver_server', name='map_saver',
             parameters=[{'use_sim_time': sim_time}], output='screen',
             on_exit=required_process_exit),
        Node(package='nav2_lifecycle_manager', executable='lifecycle_manager',
             name='lifecycle_manager_map_saver', output='screen',
             parameters=[{'use_sim_time': sim_time, 'autostart': True, 'node_names': ['map_saver']}],
             on_exit=required_process_exit),
    ])
