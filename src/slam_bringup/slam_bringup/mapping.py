"""Build the mapping processes for a fresh or resumed SLAM session."""

import math
from pathlib import Path

import yaml
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterValue

from slam_bringup.launch_support import required_process_exit, wildcard_parameters


def resume_arguments():
    return [
        DeclareLaunchArgument('pose_graph', default_value='',
                              description='Saved file prefix or .posegraph path. Empty starts a fresh map.'),
        DeclareLaunchArgument('start_pose', default_value='',
                              description='Initial pose [x, y, yaw] in the saved map, in metres and radians.'),
    ]


def read_resume(pose_graph, start_pose):
    if not pose_graph:
        if start_pose:
            raise RuntimeError('start_pose requires pose_graph')
        return None

    try:
        pose = yaml.safe_load(start_pose)
        if not isinstance(pose, list) or len(pose) != 3 or any(
                type(value) not in (int, float) or not math.isfinite(value) for value in pose):
            raise ValueError
    except (yaml.YAMLError, ValueError, OverflowError) as error:
        raise RuntimeError('pose_graph requires start_pose with three finite numbers [x, y, yaw]') from error

    prefix = Path(pose_graph).expanduser()
    if prefix.suffix == '.posegraph':
        prefix = prefix.with_suffix('')
    prefix = prefix.resolve()
    for suffix in ('.posegraph', '.data'):
        path = Path(f'{prefix}{suffix}')
        try:
            if not path.is_file():
                raise RuntimeError(f'Pose graph file is missing: {path}')
            with path.open('rb') as graph_file:
                if not graph_file.read(1):
                    raise RuntimeError(f'Pose graph file is empty: {path}')
        except OSError as error:
            raise RuntimeError(f'Unable to open pose graph file {path}: {error}') from error
    return str(prefix), [float(value) for value in pose]


def mapping_nodes(context, params_file, config):
    resume = read_resume(LaunchConfiguration('pose_graph').perform(context),
                         LaunchConfiguration('start_pose').perform(context))
    common = {'namespace': LaunchConfiguration('namespace'), 'output': 'both',
              'on_exit': required_process_exit}
    parameters = {
        'use_sim_time': ParameterValue(LaunchConfiguration('use_sim_time'), value_type=bool),
        'mode': 'mapping',
    }
    nodes = []
    if resume:
        profile = wildcard_parameters(params_file, config)
        prefix, pose = resume
        scan_topic = profile.get('scan_topic', '/scan')
        map_topic = profile.get('map_name', '/map')
        if isinstance(scan_topic, str) and scan_topic.startswith('~/'):
            scan_topic = 'slam_toolbox/' + scan_topic[2:]
        if isinstance(map_topic, str) and map_topic.startswith('~/'):
            map_topic = 'slam_toolbox/' + map_topic[2:]
        parameters.update(map_file_name=prefix, map_start_pose=pose, scan_topic='~/resume_scan')
        nodes.append(Node(
            package='slam_bringup', executable='resume_scan_gate', name='resume_scan_gate',
            parameters=[{'map_frame': profile.get('map_frame', 'map')}],
            remappings=[
                ('map_in', map_topic),
                ('scan_in', scan_topic),
                ('scan_out', 'slam_toolbox/resume_scan'),
            ],
            **common,
        ))
    nodes.append(Node(
        package='slam_toolbox', executable='async_slam_toolbox_node', name='slam_toolbox',
        parameters=[params_file, parameters], **common,
    ))
    return nodes
