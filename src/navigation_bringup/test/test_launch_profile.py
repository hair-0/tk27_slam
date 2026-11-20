import importlib.util
import json
from pathlib import Path
import re

import pytest
import yaml
from launch import LaunchContext, LaunchDescription, LaunchDescriptionSource
from launch.actions import IncludeLaunchDescription


SRC = Path(__file__).resolve().parents[2]
LAUNCH = SRC / 'navigation_bringup/launch/profile.launch.py'
EXAMPLE = SRC / 'navigation_config/config/profiles/tinker.example.yaml'


@pytest.fixture
def profile_launch(monkeypatch):
    spec = importlib.util.spec_from_file_location('profile_launch', LAUNCH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, 'get_package_share_directory', lambda package: str(SRC / package))
    monkeypatch.setattr(module, 'PythonLaunchDescriptionSource',
                        lambda path: LaunchDescriptionSource(LaunchDescription(), location=path))
    return module


@pytest.mark.parametrize(('component', 'child'), [
    ('mid360', 'slam_bringup/launch/mid360.launch.py'),
    ('slam', 'slam_bringup/launch/slam.launch.py'),
    ('rviz', 'slam_bringup/launch/rviz.launch.py'),
    ('nav2', 'navigation_bringup/launch/slam.launch.py'),
])
def test_example_dispatches_one_component(profile_launch, tmp_path, monkeypatch, component, child):
    robot_dir = tmp_path / 'robot configs'
    robot_dir.mkdir()
    profile = robot_dir / 'robot.yaml'
    profile.write_bytes(EXAMPLE.read_bytes())
    mid360 = robot_dir / 'MID360_config.json'
    mid360.write_text('{}')
    monkeypatch.chdir(tmp_path)

    context = LaunchContext()
    context.launch_configurations.update(config_file='robot configs/robot.yaml', component=component,
                                         backend='kiss_icp', wait_for_inputs='false', mode='mapped')
    [group] = profile_launch._start(context)
    actions = group.execute(context)
    [include] = [action for action in actions if isinstance(action, IncludeLaunchDescription)]
    for action in actions[:actions.index(include)]:
        action.execute(context)
    assert context.launch_configurations == {}
    include.launch_description_source.get_launch_description(context)
    assert include.launch_description_source.location == str(SRC / child)

    nav_profile = SRC / 'navigation_config/config/robots/tinker_slam.yaml'
    expected = {
        'mid360': {'config_path': str(mid360)},
        'slam': {'use_sim_time': 'false', 'backend': 'fast_lio'},
        'rviz': {'use_sim_time': 'false', 'map_topic': 'map', 'scan_topic': 'scan'},
        'nav2': {'use_sim_time': 'false', 'controller': 'dwb', 'odometry': 'external',
                 'robot_file': str(nav_profile)},
    }
    assert dict(include.launch_arguments) == expected[component]


def test_paths_and_pose_resolve_from_yaml(profile_launch, tmp_path, monkeypatch):
    robot_dir = tmp_path / 'robot configs'
    robot_dir.mkdir()
    mount = robot_dir / 'lidar mount.yaml'
    mount.touch()
    nav_override = tmp_path / 'nav override.yaml'
    nav_override.touch()
    profile = robot_dir / 'robot.yaml'
    profile.write_text(yaml.safe_dump({
        'common': {'use_sim_time': True, 'namespace': '/'},
        'mid360': {'config_path': 'absent.json'},
        'slam': {'backend': 'kiss_icp', 'mount_file': mount.name,
                 'pose_graph': '../maps/site one', 'start_pose': [1, -2, 0.5]},
        'nav2': {'input_timeout': 120, 'overrides': str(nav_override)},
    }))
    monkeypatch.chdir(tmp_path)

    args = profile_launch._launch_arguments(profile, 'slam')
    assert args['mount_file'] == str(mount)
    assert args['pose_graph'] == str(tmp_path / 'maps/site one')
    assert json.loads(args['start_pose']) == [1, -2, 0.5]
    assert args['use_sim_time'] == 'true'
    assert args['backend'] == 'kiss_icp'
    nav_args = profile_launch._launch_arguments(profile, 'nav2')
    assert nav_args['overrides'] == str(nav_override)
    assert nav_args['input_timeout'] == '120'
    assert nav_args['use_sim_time'] == 'true'

    with pytest.raises(ValueError, match=r'common\.use_sim_time must be false'):
        profile_launch._launch_arguments(profile, 'mid360')


@pytest.mark.parametrize(('content', 'message'), [
    ('[]', 'expected a YAML mapping'),
    ('common: [', 'unable to read launch profile'),
    ('global: {}', 'unknown section'),
    ('slam: []', 'slam: expected a YAML mapping'),
    ('slam: {backed: fast_lio}', 'slam.backed: unknown field'),
    ('slam: {backend: fast_lio, backend: kiss_icp}', "duplicate key 'backend'"),
    ('slam: {backend: loam}', 'slam.backend: expected one of'),
    ('common: {use_sim_time: "false"}', 'common.use_sim_time: expected a YAML boolean'),
    ('common: {namespace: robot1}', 'common.namespace: expected the root namespace'),
    ('slam: {pose_graph: site}', 'slam.pose_graph and slam.start_pose must be specified together'),
    ('slam: {start_pose: [0, 0, .nan]}', 'slam.start_pose: expected three finite numbers'),
    ('nav2: {input_timeout: true}', 'nav2.input_timeout: expected a positive finite number'),
])
def test_invalid_yaml_reports_file_and_error(profile_launch, tmp_path, content, message):
    profile = tmp_path / 'robot.yaml'
    profile.write_text(content)
    with pytest.raises(ValueError, match=re.escape(message)) as error:
        profile_launch._launch_arguments(profile, 'slam')
    assert str(profile) in str(error.value)


def test_mid360_requires_its_file_only_when_selected(profile_launch, tmp_path):
    profile = tmp_path / 'robot.yaml'
    profile.write_text('{}')
    assert profile_launch._launch_arguments(profile, 'slam') == {'use_sim_time': 'false'}
    with pytest.raises(ValueError, match=r'mid360\.config_path is required'):
        profile_launch._launch_arguments(profile, 'mid360')

    profile.write_text('mid360: {config_path: missing.json}')
    assert profile_launch._launch_arguments(profile, 'rviz') == {'use_sim_time': 'false'}
    with pytest.raises(ValueError, match=r'mid360\.config_path: file not found') as error:
        profile_launch._launch_arguments(profile, 'mid360')
    assert str(tmp_path / 'missing.json') in str(error.value)
