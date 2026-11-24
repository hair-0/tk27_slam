"""Start one part of the robot stack from a shared launch YAML."""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    GroupAction,
    IncludeLaunchDescription,
    OpaqueFunction,
    ResetLaunchConfigurations,
)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration

from navigation_bringup.profile import COMPONENTS, launch_arguments


def _start(context):
    component = LaunchConfiguration('component').perform(context)
    filename = LaunchConfiguration('config_file', default='').perform(context)
    arguments = launch_arguments(filename or None, component)
    package, launch_file = COMPONENTS[component]
    child = Path(get_package_share_directory(package)) / 'launch' / launch_file
    # Give the child its own launch scope and keep the sourced ROS environment.
    return [GroupAction([
        ResetLaunchConfigurations(),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(str(child)), launch_arguments=arguments.items()),
    ])]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument(
            'config_file', default_value='',
            description='Path to the robot YAML (default: workspace config/robot.yaml).',
        ),
        DeclareLaunchArgument('component', choices=list(COMPONENTS), description='Component to start.'),
        OpaqueFunction(function=_start),
    ])
