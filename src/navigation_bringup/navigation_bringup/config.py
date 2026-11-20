"""Pure configuration composition; no ROS imports, processes or hardware access."""
import argparse
import copy
import json
from pathlib import Path
import re
import xml.etree.ElementTree as ET
import yaml

MODES = ('mapped', 'mapless', 'slam')
CONTROLLERS = ('dwb', 'mppi')
LAYERS = ('obstacle', 'stvl')

def merge(base, patch):
    """Recursive mapping merge; lists replace, inputs remain unchanged."""
    result = copy.deepcopy(base)
    for key, value in patch.items():
        result[key] = (merge(result[key], value)
                       if isinstance(value, dict) and isinstance(result.get(key), dict)
                       else copy.deepcopy(value))
    return result

def read_yaml(path):
    with Path(path).open() as stream:
        data = yaml.safe_load(stream)
    if not isinstance(data, dict):
        raise ValueError(f'{path}: expected a YAML mapping')
    return data

def resolve(value, bindings):
    if isinstance(value, dict):
        return {k: resolve(v, bindings) for k, v in value.items()}
    if isinstance(value, list):
        return [resolve(v, bindings) for v in value]
    if not isinstance(value, str):
        return value
    exact = re.fullmatch(r'\$\{(\w+)\}', value)
    if exact:
        return copy.deepcopy(bindings[exact[1]])
    return re.sub(r'\$\{(\w+)\}', lambda m: str(bindings[m[1]]), value)

def parameters(data):
    """Yield every node parameter dictionary, including nested costmap nodes."""
    if isinstance(data, dict):
        for key, value in data.items():
            if key == 'ros__parameters':
                yield value
            else:
                yield from parameters(value)

def validate(data, mode, bindings, tracking):
    cs = data['controller_server']['ros__parameters']
    if cs['controller_frequency'] <= 0:
        raise ValueError('controller_frequency must be positive')
    for name in cs['controller_plugins']:
        controller = cs[name]
        if 'MPPIController' in controller['plugin']:
            if controller['model_dt'] + 1e-9 < 1 / cs['controller_frequency']:
                raise ValueError(f'{name}: MPPI model_dt is below controller period')
    footprint = json.loads(bindings['footprint'])
    if len(footprint) < 3 or any(len(p) != 2 for p in footprint):
        raise ValueError('footprint must be a JSON polygon with at least 3 vertices')
    gp = data['global_costmap']['global_costmap']['ros__parameters']
    if mode == 'mapless':
        if not gp['rolling_window'] or gp['global_frame'] != bindings['odom_frame']:
            raise ValueError('mapless mode requires a rolling costmap in odom')
        if any('StaticLayer' in gp[p]['plugin'] for p in gp['plugins']):
            raise ValueError('mapless mode must not subscribe to a static map')
        if data['bt_navigator']['ros__parameters']['global_frame'] != bindings['odom_frame']:
            raise ValueError('mapless navigator must use odom frame')
    trees = [Path(data['bt_navigator']['ros__parameters'][key])
             for key in ['default_nav_to_pose_bt_xml', 'default_nav_through_poses_bt_xml']]
    if tracking:
        trees += list((Path(bindings['bringup_share'])/'behavior_trees').glob('tracking*.xml'))
    for tree in trees:
        for node in ET.parse(tree).iter('FollowPath'):
            if node.get('controller_id') not in cs['controller_plugins']:
                raise ValueError(f'{tree}: unknown controller {node.get("controller_id")}')
            if node.get('goal_checker_id') not in cs['goal_checker_plugins']:
                raise ValueError(f'{tree}: unknown goal checker {node.get("goal_checker_id")}')

def compose(config_dir, bringup_share, *, mode='mapped', controller='dwb',
            tracking=True, dynamic_layer='obstacle', robot_file=None,
            overrides=None, use_sim_time=False, map_file=''):
    root = Path(config_dir)
    if mode not in MODES or controller not in CONTROLLERS or dynamic_layer not in LAYERS:
        raise ValueError('invalid mode, controller or dynamic_layer')
    bindings = read_yaml(robot_file or root/'robots/tinker.yaml')
    required = ('map_frame', 'odom_frame', 'base_frame', 'scan_topic', 'raw_odom_topic',
                'odom_topic', 'cmd_vel_topic', 'footprint')
    for key in required:
        if not isinstance(bindings.get(key), str) or not bindings[key]:
            raise ValueError(f'robot profile requires nonempty string: {key}')
    bindings['bringup_share'] = str(Path(bringup_share).resolve())
    data = read_yaml(root/'nav2.yaml')
    data = merge(data, read_yaml(root/'controllers'/f'{controller}.yaml'))
    if tracking:
        data = merge(data, read_yaml(root/'features/tracking.yaml'))
    data = merge(data, read_yaml(root/'modes'/f'{mode}.yaml'))
    if mode == 'mapped':
        data = merge(data, read_yaml(root/'localization.yaml'))
    data = merge(data, read_yaml(root/'ekf.yaml'))
    if dynamic_layer == 'stvl':
        data = merge(data, read_yaml(root/'layers/stvl.yaml'))
        for name in ['local_costmap', 'global_costmap']:
            cm = data[name][name]['ros__parameters']
            cm['plugins'] = ['stvl_layer' if p in ('obstacle_layer', 'voxel_layer') else p
                             for p in cm['plugins']]
    if overrides:
        data = merge(data, read_yaml(overrides))
    data = resolve(data, bindings)
    for p in parameters(data):
        p['use_sim_time'] = bool(use_sim_time)
    if mode == 'mapped':
        data['map_server']['ros__parameters']['yaml_filename'] = map_file
    validate(data, mode, bindings, tracking)
    return data, bindings

def main():
    from ament_index_python.packages import get_package_share_directory
    parser = argparse.ArgumentParser(description='Render effective Nav2 YAML without starting nodes')
    parser.add_argument('--config-dir', default=str(Path(get_package_share_directory('navigation_config'))/'config'))
    parser.add_argument('--mode', choices=MODES, default='mapped')
    parser.add_argument('--controller', choices=CONTROLLERS, default='dwb')
    parser.add_argument('--dynamic-layer', choices=LAYERS, default='obstacle')
    parser.add_argument('--robot-file')
    parser.add_argument('--overrides')
    parser.add_argument('--map', default='')
    parser.add_argument('--no-tracking', action='store_true')
    parser.add_argument('--use-sim-time', action='store_true')
    args = parser.parse_args()
    data, _ = compose(args.config_dir, get_package_share_directory('navigation_bringup'),
                      mode=args.mode, controller=args.controller,
                      dynamic_layer=args.dynamic_layer, robot_file=args.robot_file,
                      overrides=args.overrides, map_file=args.map,
                      tracking=not args.no_tracking, use_sim_time=args.use_sim_time)
    print(yaml.safe_dump(data, sort_keys=False))

