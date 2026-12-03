"""Read shared robot YAML and prepare arguments for ROS launch entry points."""

import json
import math
from collections.abc import Mapping
from pathlib import Path

import yaml
from ament_index_python.packages import get_package_share_directory
from yaml.constructor import ConstructorError

from navigation_bringup.config import CONTROLLERS, MODES
from navigation_bringup.workspace import default_robot_config


COMPONENTS = {
    'mid360': ('slam_bringup', 'mid360.launch.py'),
    'slam': ('slam_bringup', 'slam.launch.py'),
    'rviz': ('slam_bringup', 'rviz.launch.py'),
    'nav2': ('navigation_bringup', 'navigation.launch.py'),
    'odometry': ('slam_bringup', 'odometry.launch.py'),
    'scan': ('slam_bringup', 'scan.launch.py'),
}
SLAM_PARAM_FIELDS = {'odometry': 'odometry_params_file', 'scan': 'scan_params_file'}
FILE_FIELDS = {
    'mid360': ('config_path',),
    'slam': ('mount_file', 'odometry_params_file', 'scan_params_file', 'slam_params_file'),
    'rviz': ('rviz_config',),
    'nav2': ('robot_file', 'overrides', 'map'),
}
FIELDS = {
    'common': ('use_sim_time', 'namespace'),
    'mid360': FILE_FIELDS['mid360'],
    'slam': (*FILE_FIELDS['slam'], 'backend', 'pose_graph', 'start_pose'),
    'rviz': (*FILE_FIELDS['rviz'], 'map_frame', 'map_topic', 'scan_topic'),
    'nav2': (*FILE_FIELDS['nav2'], 'controller', 'input_timeout', 'mode'),
}
CHOICES = {'backend': ('fast_lio', 'kiss_icp'), 'controller': CONTROLLERS, 'mode': MODES}
CLEARABLE_FIELDS = {'slam': ('pose_graph', 'start_pose'), 'nav2': ('map',)}
DEFAULT_BACKEND = 'fast_lio'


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

    return path, profile


def _merge_overrides(arguments, overrides, path, section, fields):
    if not isinstance(overrides, Mapping):
        raise ValueError(f'{path}: {section} overrides must be a mapping')
    backend = arguments.get('backend', DEFAULT_BACKEND)
    for field, value in overrides.items():
        label = f'{path}: {section}.{field}'
        if field not in fields:
            raise ValueError(f'{label}: unknown override field')
        if value is None and field in CLEARABLE_FIELDS.get(section, ()):
            arguments.pop(field, None)
        else:
            _validate_value(field, value, label)
            arguments[field] = value
    if arguments.get('backend', DEFAULT_BACKEND) != backend and 'odometry_params_file' not in overrides:
        arguments.pop('odometry_params_file', None)


def launch_arguments(filename, component, *, overrides=None):
    """Resolve one component's launch arguments from a robot YAML.

    When filename is None, use the workspace's default robot YAML. Overrides
    use the selected section's YAML fields. None clears an optional resume
    field or Nav2 map. A backend change uses the new backend's default odometry
    parameters unless an explicit replacement is supplied. Resolve relative
    paths against the YAML's directory.
    """
    return resolve_launch(filename, component, overrides=overrides)[1]


def resolve_launch(filename, component, *, overrides=None):
    """Return the resolved profile path and arguments for one component."""
    if component not in COMPONENTS:
        raise ValueError(f'unknown profile component {component!r}')
    if filename is None:
        filename = default_robot_config()
    path, profile = _read_profile(filename)
    param_field = SLAM_PARAM_FIELDS.get(component)
    section = 'slam' if param_field else component
    fields = ('backend', 'mount_file', param_field) if param_field else FIELDS[section]
    arguments = {key: value for key, value in profile.get(section, {}).items() if key in fields}
    if overrides is not None:
        _merge_overrides(arguments, overrides, path, section, fields)

    slam = arguments if component == 'slam' else profile.get('slam', {})
    if ('pose_graph' in slam) != ('start_pose' in slam):
        raise ValueError(f'{path}: slam.pose_graph and slam.start_pose must be specified together')

    use_sim_time = profile.get('common', {}).get('use_sim_time', False)
    if component == 'mid360':
        if use_sim_time:
            raise ValueError(f'{path}: common.use_sim_time must be false for live MID360')
        if 'config_path' not in arguments:
            raise ValueError(f'{path}: mid360.config_path is required')
    else:
        arguments['use_sim_time'] = 'true' if use_sim_time else 'false'

    if component == 'nav2':
        mode = arguments.setdefault('mode', 'slam')
        if mode == 'mapped' and 'map' not in arguments:
            raise ValueError(f'{path}: nav2.map is required when nav2.mode is mapped')
        if mode != 'mapped' and 'map' in arguments:
            raise ValueError(f'{path}: nav2.map requires nav2.mode mapped')

    for field in FILE_FIELDS[section]:
        if field in arguments:
            label = f'{path}: {section}.{field}'
            resolved = _absolute_path(arguments[field], path.parent, label)
            if not resolved.is_file():
                raise ValueError(f'{label}: file not found: {resolved}')
            arguments[field] = str(resolved)

    if param_field and param_field in arguments:
        arguments['params_file'] = arguments.pop(param_field)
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
    return path, arguments
