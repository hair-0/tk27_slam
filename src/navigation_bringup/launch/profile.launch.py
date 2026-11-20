"""Start one part of the robot stack from a shared launch YAML."""

import json
import math
from pathlib import Path

import yaml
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
from yaml.constructor import ConstructorError

from navigation_bringup.config import CONTROLLERS


COMPONENTS = {
    'mid360': ('slam_bringup', 'mid360.launch.py'),
    'slam': ('slam_bringup', 'slam.launch.py'),
    'rviz': ('slam_bringup', 'rviz.launch.py'),
    'nav2': ('navigation_bringup', 'slam.launch.py'),
}
FILE_FIELDS = {
    'mid360': ('config_path',),
    'slam': ('mount_file', 'odometry_params_file', 'scan_params_file', 'slam_params_file'),
    'rviz': ('rviz_config',),
    'nav2': ('robot_file', 'overrides'),
}
FIELDS = {
    'common': ('use_sim_time', 'namespace'),
    'mid360': FILE_FIELDS['mid360'],
    'slam': (*FILE_FIELDS['slam'], 'backend', 'pose_graph', 'start_pose'),
    'rviz': (*FILE_FIELDS['rviz'], 'map_frame', 'map_topic', 'scan_topic'),
    'nav2': (*FILE_FIELDS['nav2'], 'controller', 'input_timeout'),
}
CHOICES = {'backend': ('fast_lio', 'kiss_icp'), 'controller': CONTROLLERS}


class _ProfileLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        mapping = super().construct_mapping(node, deep=deep)
        keys = set()
        for key_node, _ in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise ConstructorError(None, None, 'expected a string key', key_node.start_mark)
            if key in keys:
                raise ConstructorError(None, None, f'duplicate key {key!r}', key_node.start_mark)
            keys.add(key)
        return mapping


def _finite_number(value):
    if type(value) not in (int, float):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _validate_value(field, value, label):
    if field == 'use_sim_time':
        if not isinstance(value, bool):
            raise ValueError(f'{label}: expected a YAML boolean')
    elif field == 'namespace':
        if value not in ('', '/'):
            raise ValueError(f'{label}: expected the root namespace (empty string or /)')
    elif field == 'start_pose':
        if not isinstance(value, list) or len(value) != 3 or not all(map(_finite_number, value)):
            raise ValueError(f'{label}: expected three finite numbers [x, y, yaw]')
    elif field == 'input_timeout':
        if not _finite_number(value) or value <= 0:
            raise ValueError(f'{label}: expected a positive finite number of seconds')
    elif not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label}: expected a nonempty string')

    if field in CHOICES and value not in CHOICES[field]:
        raise ValueError(f'{label}: expected one of {", ".join(CHOICES[field])}')


def _absolute_path(value, base, label):
    try:
        return (base / Path(value).expanduser()).resolve()
    except (OSError, RuntimeError, ValueError) as error:
        raise ValueError(f'{label}: invalid path {value!r}: {error}') from error


def _read_profile(filename):
    path = _absolute_path(filename, Path.cwd(), 'config_file')
    try:
        if not path.is_file():
            raise ValueError(f'{path}: launch profile must be a file')
        with path.open(encoding='utf-8') as stream:
            profile = yaml.load(stream, Loader=_ProfileLoader)
    except (OSError, UnicodeError, yaml.YAMLError) as error:
        raise ValueError(f'{path}: unable to read launch profile: {error}') from error

    if not isinstance(profile, dict):
        raise ValueError(f'{path}: expected a YAML mapping')
    for section, values in profile.items():
        if section not in FIELDS:
            raise ValueError(f'{path}: unknown section {section!r}')
        if not isinstance(values, dict):
            raise ValueError(f'{path}: {section}: expected a YAML mapping')
        for field, value in values.items():
            label = f'{path}: {section}.{field}'
            if field not in FIELDS[section]:
                raise ValueError(f'{label}: unknown field')
            _validate_value(field, value, label)

    slam = profile.get('slam', {})
    if ('pose_graph' in slam) != ('start_pose' in slam):
        raise ValueError(f'{path}: slam.pose_graph and slam.start_pose must be specified together')
    return path, profile


def _launch_arguments(filename, component):
    path, profile = _read_profile(filename)
    use_sim_time = profile.get('common', {}).get('use_sim_time', False)
    arguments = dict(profile.get(component, {}))
    if component == 'mid360':
        if use_sim_time:
            raise ValueError(f'{path}: common.use_sim_time must be false for live MID360')
        if 'config_path' not in arguments:
            raise ValueError(f'{path}: mid360.config_path is required')
    else:
        arguments['use_sim_time'] = 'true' if use_sim_time else 'false'

    for field in FILE_FIELDS[component]:
        if field in arguments:
            label = f'{path}: {component}.{field}'
            resolved = _absolute_path(arguments[field], path.parent, label)
            if not resolved.is_file():
                raise ValueError(f'{label}: file not found: {resolved}')
            arguments[field] = str(resolved)

    if component == 'slam' and 'pose_graph' in arguments:
        prefix = _absolute_path(arguments['pose_graph'], path.parent, f'{path}: slam.pose_graph')
        arguments['pose_graph'] = str(prefix)
        arguments['start_pose'] = json.dumps(arguments['start_pose'])
    if component == 'nav2':
        if 'robot_file' not in arguments:
            share = Path(get_package_share_directory('navigation_config'))
            arguments['robot_file'] = str(share / 'config' / 'robots' / 'tinker_slam.yaml')
        if 'input_timeout' in arguments:
            arguments['input_timeout'] = str(arguments['input_timeout'])
        arguments['odometry'] = 'external'
    return arguments


def _start(context):
    component = LaunchConfiguration('component').perform(context)
    filename = LaunchConfiguration('config_file').perform(context)
    arguments = _launch_arguments(filename, component)
    package, launch_file = COMPONENTS[component]
    child = Path(get_package_share_directory(package)) / 'launch' / launch_file
    # Give the child its own launch scope and keep the sourced ROS environment.
    return [GroupAction([
        ResetLaunchConfigurations(),
        IncludeLaunchDescription(PythonLaunchDescriptionSource(str(child)), launch_arguments=arguments.items()),
    ])]


def generate_launch_description():
    return LaunchDescription([
        DeclareLaunchArgument('config_file', description='Path to the shared robot launch YAML.'),
        DeclareLaunchArgument('component', choices=list(COMPONENTS), description='Component to start.'),
        OpaqueFunction(function=_start),
    ])
