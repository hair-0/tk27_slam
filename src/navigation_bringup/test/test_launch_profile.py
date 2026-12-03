import importlib.util
import json
from pathlib import Path
import re
import subprocess

import pytest
import yaml
from launch import LaunchContext, LaunchDescription, LaunchDescriptionSource
from launch.actions import DeclareLaunchArgument, IncludeLaunchDescription, LogInfo, OpaqueFunction

from navigation_bringup import profile as robot_profile
from navigation_bringup import profile_launch as profile_dispatch
from navigation_bringup.profile import launch_arguments


SRC = Path(__file__).resolve().parents[2]
LAUNCH = SRC / 'navigation_bringup/launch/profile.launch.py'
EXAMPLE = SRC / 'navigation_config/config/profiles/tinker.example.yaml'


def load_launch(path):
    spec = importlib.util.spec_from_file_location(path.name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def profile_launch(monkeypatch):
    monkeypatch.setattr(profile_dispatch, 'get_package_share_directory', lambda package: str(SRC / package))
    monkeypatch.setattr(robot_profile, 'get_package_share_directory', lambda package: str(SRC / package))
    monkeypatch.setattr(profile_dispatch, 'PythonLaunchDescriptionSource',
                        lambda path: LaunchDescriptionSource(LaunchDescription(), location=path))
    return load_launch(LAUNCH)


def dispatch(launcher, context):
    description = launcher.generate_launch_description()
    for action in description.entities:
        if isinstance(action, DeclareLaunchArgument):
            action.execute(context)
    [start] = [action for action in description.entities if isinstance(action, OpaqueFunction)]
    [group] = start.execute(context)
    actions = group.execute(context)
    [include] = [action for action in actions if isinstance(action, IncludeLaunchDescription)]
    return actions, include


@pytest.mark.parametrize(('component', 'child'), [
    ('mid360', 'slam_bringup/launch/mid360.launch.py'),
    ('slam', 'slam_bringup/launch/slam.launch.py'),
    ('rviz', 'slam_bringup/launch/rviz.launch.py'),
    ('nav2', 'navigation_bringup/launch/navigation.launch.py'),
    ('odometry', 'slam_bringup/launch/odometry.launch.py'),
    ('scan', 'slam_bringup/launch/scan.launch.py'),
])
def test_example_dispatches_one_component(profile_launch, tmp_path, monkeypatch, component, child):
    robot_dir = tmp_path / 'robot configs'
    robot_dir.mkdir()
    profile = robot_dir / 'robot.yaml'
    profile.write_bytes(EXAMPLE.read_bytes())
    mid360 = robot_dir / 'MID360_config.json'
    mid360.write_text('{}')
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(robot_profile, 'default_robot_config', lambda: tmp_path / 'unused.yaml')

    context = LaunchContext()
    context.launch_configurations.update(config_file='robot configs/robot.yaml', component=component,
                                         backend='kiss_icp', wait_for_inputs='false', mode='mapped')
    actions, include = dispatch(profile_launch, context)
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
        'nav2': {'use_sim_time': 'false', 'controller': 'dwb', 'odometry': 'external', 'mode': 'slam',
                 'robot_file': str(nav_profile)},
        'odometry': {'use_sim_time': 'false', 'backend': 'fast_lio'},
        'scan': {'use_sim_time': 'false', 'backend': 'fast_lio'},
    }
    assert dict(include.launch_arguments) == expected[component]


def test_default_profile_dispatches_from_outside_workspace(profile_launch, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv('TK27_SLAM_ROOT', str(SRC.parent))
    context = LaunchContext()
    context.launch_configurations['component'] = 'slam'
    _, include = dispatch(profile_launch, context)
    assert dict(include.launch_arguments) == {'use_sim_time': 'false', 'backend': 'fast_lio'}


def test_show_arguments_does_not_load_a_profile(profile_launch, tmp_path, monkeypatch):
    monkeypatch.setattr(robot_profile, 'default_robot_config', lambda: tmp_path / 'missing.yaml')
    description = profile_launch.generate_launch_description()
    arguments = {argument.name: argument for argument in description.get_launch_arguments()}
    assert arguments['config_file'].default_value is not None
    assert set(arguments['component'].choices) == set(robot_profile.COMPONENTS)


ROBOT_ENTRIES = [
    ('lidar', 'mid360'),
    ('slam', 'slam'),
    ('rviz', 'rviz'),
    ('nav', 'nav2'),
    ('odom', 'odometry'),
    ('scan', 'scan'),
]


@pytest.mark.parametrize(('shortcut', 'component'), ROBOT_ENTRIES)
@pytest.mark.parametrize('custom', [False, True])
def test_named_launch_matches_generic(profile_launch, tmp_path, monkeypatch, shortcut, component, custom):
    checkout = tmp_path / 'robot workspace'
    outside = tmp_path / 'other terminal'
    outside.mkdir()
    monkeypatch.chdir(outside)
    monkeypatch.setenv('TK27_SLAM_ROOT', str(checkout))
    profile = (outside / 'replay config' if custom else checkout / 'config') / 'robot.yaml'
    profile.parent.mkdir(parents=True)
    radar = profile.parent / 'vehicle lidar.json'
    radar.write_text('{}')
    data = {'mid360': {'config_path': radar.name}}
    settings = ''
    if custom:
        map_file = profile.parent / 'site map.yaml'
        map_file.touch()
        data.update(common={'use_sim_time': component != 'mid360'},
                    slam={'backend': 'kiss_icp'},
                    nav2={'mode': 'mapped', 'map': map_file.name})
    if component in ('slam', 'odometry', 'scan'):
        settings = ', backend=kiss_icp' if custom else ', backend=fast_lio'
    elif component == 'nav2':
        settings = ', mode=mapped' if custom else ', mode=slam'
    profile.write_text(yaml.safe_dump(data))

    named = load_launch(LAUNCH.parent / f'robot_{shortcut}.launch.py')
    assert {arg.name for arg in named.generate_launch_description().get_launch_arguments()} == {'config_file'}
    args = {'config_file': str(profile.relative_to(outside))} if custom else {}
    generic_context = LaunchContext()
    generic_context.launch_configurations.update(component=component, **args)
    named_context = LaunchContext()
    # A named launch selects its own component without exposing this selector.
    named_context.launch_configurations.update(component='rviz' if component != 'rviz' else 'nav2', **args)

    _, generic_child = dispatch(profile_launch, generic_context)
    actions, named_child = dispatch(named, named_context)
    generic_child.launch_description_source.get_launch_description(generic_context)
    named_child.launch_description_source.get_launch_description(named_context)
    assert generic_child.launch_description_source.location == named_child.launch_description_source.location
    arguments = dict(named_child.launch_arguments)
    assert arguments == dict(generic_child.launch_arguments)
    if component == 'mid360':
        assert arguments['config_path'] == str(radar)
    else:
        assert arguments['use_sim_time'] == ('true' if custom else 'false')
    if component == 'nav2' and custom:
        assert arguments['map'] == str(map_file)
        assert arguments['mode'] == 'mapped'
    [log] = [action for action in actions if isinstance(action, LogInfo)]
    summary = ''.join(named_context.perform_substitution(part) for part in log.msg)
    assert summary == f'Robot profile: {profile} (component={component}{settings})'


def test_named_launch_reports_missing_profile(profile_launch, tmp_path, monkeypatch):
    monkeypatch.setenv('TK27_SLAM_ROOT', str(tmp_path))
    named = load_launch(LAUNCH.parent / 'robot_slam.launch.py')
    with pytest.raises(ValueError, match='robot.yaml: launch profile must be a file'):
        dispatch(named, LaunchContext())


@pytest.mark.parametrize(('shortcut', 'component'), ROBOT_ENTRIES)
def test_field_shortcut_still_selects_expected_component(tmp_path, shortcut, component):
    script = tmp_path / 'tk'
    script.write_bytes((SRC.parent / 'tk').read_bytes())
    install = tmp_path / 'install'
    install.mkdir()
    (install / 'setup.bash').write_text('export PATH="$PWD/install:$PATH"\n')
    stub = install / 'ros2'
    stub.write_text('#!/bin/bash\nprintf "%s\\n" "$@"\n')
    stub.chmod(0o755)

    result = subprocess.run(['bash', str(script), shortcut], cwd=tmp_path, text=True,
                            check=True, capture_output=True)
    assert result.stdout.splitlines() == [
        'launch', 'navigation_bringup', 'profile.launch.py', f'component:={component}',
    ]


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

    args = launch_arguments(profile, 'slam')
    assert args['mount_file'] == str(mount)
    assert args['pose_graph'] == str(tmp_path / 'maps/site one')
    assert json.loads(args['start_pose']) == [1, -2, 0.5]
    assert args['use_sim_time'] == 'true'
    assert args['backend'] == 'kiss_icp'
    nav_args = launch_arguments(profile, 'nav2')
    assert nav_args['overrides'] == str(nav_override)
    assert nav_args['input_timeout'] == '120'
    assert nav_args['use_sim_time'] == 'true'

    with pytest.raises(ValueError, match=r'common\.use_sim_time must be false'):
        launch_arguments(profile, 'mid360')


@pytest.mark.parametrize(('component', 'params_key'), [
    ('odometry', 'odometry_params_file'),
    ('scan', 'scan_params_file'),
])
def test_separate_components_reuse_only_their_slam_geometry(tmp_path, component, params_key):
    mount = tmp_path / 'lidar mount.yaml'
    mount.touch()
    params = tmp_path / 'selected params.yaml'
    params.touch()
    profile = tmp_path / 'robot.yaml'
    profile.write_text(yaml.safe_dump({
        'common': {'use_sim_time': True},
        'slam': {
            'backend': 'kiss_icp', 'mount_file': mount.name,
            'pose_graph': 'unused', 'start_pose': [1, 2, 3],
            'odometry_params_file': 'missing_odom.yaml',
            'scan_params_file': 'missing_scan.yaml',
            'slam_params_file': 'missing_slam.yaml',
        },
    }))
    assert launch_arguments(profile, component, overrides={params_key: params.name}) == {
        'backend': 'kiss_icp',
        'mount_file': str(mount),
        'params_file': str(params),
        'use_sim_time': 'true',
    }


@pytest.mark.parametrize('mode', ['slam', 'mapped', 'mapless'])
def test_nav2_modes_resolve_map_from_profile(profile_launch, tmp_path, monkeypatch, mode):
    config_dir = tmp_path / 'config'
    config_dir.mkdir()
    map_file = tmp_path / 'site.yaml'
    map_file.touch()
    profile = config_dir / 'robot.yaml'
    nav2 = {'mode': mode}
    if mode == 'mapped':
        nav2['map'] = '../site.yaml'
    profile.write_text(yaml.safe_dump({'nav2': nav2}))
    monkeypatch.chdir(tmp_path)
    args = launch_arguments(profile, 'nav2')
    assert args['mode'] == mode
    assert args['odometry'] == 'external'
    if mode == 'mapped':
        assert args['map'] == str(map_file)
    else:
        assert 'map' not in args


@pytest.mark.parametrize(('content', 'message'), [
    ('nav2: {mode: mapped}', 'nav2.map is required when nav2.mode is mapped'),
    ('nav2: {mode: mapless, map: map.yaml}', 'nav2.map requires nav2.mode mapped'),
    ('nav2: {mode: mapped, map: missing.yaml}', 'nav2.map: file not found'),
])
def test_nav2_rejects_inconsistent_map_configuration(tmp_path, content, message):
    profile = tmp_path / 'robot.yaml'
    profile.write_text(content)
    assert launch_arguments(profile, 'scan') == {'use_sim_time': 'false'}
    with pytest.raises(ValueError, match=re.escape(message)):
        launch_arguments(profile, 'nav2')


def test_runtime_overrides_replace_stale_paths_and_clear_resume(profile_launch, tmp_path):
    profile = tmp_path / 'robot.yaml'
    mount = tmp_path / 'mount.yaml'
    mount.touch()
    map_file = tmp_path / 'selected.yaml'
    map_file.touch()
    mid360 = tmp_path / 'selected.json'
    mid360.touch()
    profile.write_text(yaml.safe_dump({
        'mid360': {'config_path': 'old.json'},
        'slam': {'backend': 'fast_lio', 'mount_file': mount.name,
                 'pose_graph': 'old', 'start_pose': [0, 0, 0]},
        'nav2': {'mode': 'mapped', 'map': 'old.yaml'},
    }))
    assert launch_arguments(profile, 'mid360', overrides={'config_path': mid360.name}) == {
        'config_path': str(mid360),
    }
    assert launch_arguments(
        profile, 'slam', overrides={'backend': 'kiss_icp', 'pose_graph': None, 'start_pose': None},
    ) == {'backend': 'kiss_icp', 'mount_file': str(mount), 'use_sim_time': 'false'}
    assert launch_arguments(profile, 'nav2', overrides={'map': map_file.name})['map'] == str(map_file)
    assert 'map' not in launch_arguments(profile, 'nav2', overrides={'mode': 'mapless', 'map': None})
    with pytest.raises(ValueError, match=r'slam\.pose_graph and slam\.start_pose must be specified together'):
        launch_arguments(profile, 'slam', overrides={'pose_graph': None})
    with pytest.raises(ValueError, match=r'slam\.backend: expected one of'):
        launch_arguments(profile, 'slam', overrides={'backend': 'missing'})
    with pytest.raises(ValueError, match=r'slam\.scan_params_file: unknown override field'):
        launch_arguments(profile, 'odometry', overrides={'scan_params_file': 'unused.yaml'})


@pytest.mark.parametrize(('component', 'odom_field'), [
    ('slam', 'odometry_params_file'),
    ('odometry', 'params_file'),
])
def test_backend_override_keeps_only_matching_odometry_params(tmp_path, component, odom_field):
    profile = tmp_path / 'robot.yaml'
    mount = tmp_path / 'mount.yaml'
    scan = tmp_path / 'scan.yaml'
    slam = tmp_path / 'slam.yaml'
    fast_params = tmp_path / 'custom_fast.yaml'
    kiss_params = tmp_path / 'custom_kiss.yaml'
    for file in (mount, scan, slam, fast_params, kiss_params):
        file.touch()
    profile.write_text(yaml.safe_dump({
        'slam': {'mount_file': mount.name, 'odometry_params_file': fast_params.name,
                 'scan_params_file': scan.name, 'slam_params_file': slam.name},
    }))

    original = launch_arguments(profile, component, overrides={'backend': 'fast_lio'})
    assert original[odom_field] == str(fast_params)
    alternate = launch_arguments(profile, component, overrides={'backend': 'kiss_icp'})
    assert odom_field not in alternate
    assert alternate['mount_file'] == str(mount)
    if component == 'slam':
        assert alternate['scan_params_file'] == str(scan)
        assert alternate['slam_params_file'] == str(slam)
    replacement = launch_arguments(
        profile, component, overrides={'backend': 'kiss_icp', 'odometry_params_file': kiss_params.name},
    )
    assert replacement[odom_field] == str(kiss_params)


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
    ('nav2: {mode: unsupported}', 'nav2.mode: expected one of'),
])
def test_invalid_yaml_reports_file_and_error(tmp_path, content, message):
    profile = tmp_path / 'robot.yaml'
    profile.write_text(content)
    with pytest.raises(ValueError, match=re.escape(message)) as error:
        launch_arguments(profile, 'slam')
    assert str(profile) in str(error.value)


def test_mid360_requires_its_file_only_when_selected(tmp_path):
    profile = tmp_path / 'robot.yaml'
    profile.write_text('{}')
    assert launch_arguments(profile, 'slam') == {'use_sim_time': 'false'}
    with pytest.raises(ValueError, match=r'mid360\.config_path is required'):
        launch_arguments(profile, 'mid360')

    profile.write_text('mid360: {config_path: missing.json}')
    assert launch_arguments(profile, 'rviz') == {'use_sim_time': 'false'}
    with pytest.raises(ValueError, match=r'mid360\.config_path: file not found') as error:
        launch_arguments(profile, 'mid360')
    assert str(tmp_path / 'missing.json') in str(error.value)
