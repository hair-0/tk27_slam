"""Shared launch description for generic and named robot-profile entries."""

from pathlib import Path

from ament_index_python.packages import get_package_share_directory
from launch import LaunchDescription
from launch.actions import (
    DeclareLaunchArgument,
    GroupAction,
    IncludeLaunchDescription,
    LogInfo,
    OpaqueFunction,
    ResetLaunchConfigurations,
)
from launch.launch_description_sources import PythonLaunchDescriptionSource
from launch.substitutions import LaunchConfiguration

from navigation_bringup.profile import COMPONENTS, DEFAULT_BACKEND, resolve_launch


def _start(context, component=None):
    if component is None:
        component = LaunchConfiguration('component').perform(context)
    filename = LaunchConfiguration('config_file').perform(context)
    path, arguments = resolve_launch(filename or None, component)
    package, launch_file = COMPONENTS[component]
    child = Path(get_package_share_directory(package)) / 'launch' / launch_file

    summary = f'Robot profile: {path} (component={component}'
    if component in ('slam', 'odometry', 'scan'):
        summary += f", backend={arguments.get('backend', DEFAULT_BACKEND)}"
    elif component == 'nav2':
        summary += f", mode={arguments['mode']}"

    # Give the child its own launch scope and keep the sourced ROS environment.
    return [GroupAction([
        ResetLaunchConfigurations(),
        LogInfo(msg=summary + ')'),
        IncludeLaunchDescription(
            PythonLaunchDescriptionSource(str(child)), launch_arguments=arguments.items()),
    ])]


def profile_description(component=None):
    """Use a fixed component, or expose the existing generic component selector."""
    actions = [DeclareLaunchArgument(
        'config_file', default_value='',
        description='Path to the robot YAML (default: workspace config/robot.yaml).',
    )]
    if component is None:
        actions.append(DeclareLaunchArgument(
            'component', choices=list(COMPONENTS), description='Component to start.',
        ))
    actions.append(OpaqueFunction(function=_start, kwargs={'component': component}))
    return LaunchDescription(actions)
