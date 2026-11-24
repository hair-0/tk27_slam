import os
import sys
import threading
import time
from pathlib import Path

import pytest

from map_studio.pose_store import make_pose
from map_studio.procs import Busy, ProcessManager, Profile, can_state, profile_commands


def L(*args):
    return ['ros2', 'launch', *args]


@pytest.fixture
def robot_config(tmp_path, monkeypatch):
    path = tmp_path / 'MID360 config.json'
    path.write_text('{}')
    monkeypatch.setattr('map_studio.procs.can_state', lambda: 'up')
    return path


def test_mapping_robot(maps_dir, robot_config):
    cmds = profile_commands(Profile('mapping', 'robot', odom='fast'), maps_dir, robot_config)
    assert cmds == [
        L('tracer_base', 'tracer_mini_base.launch.py'),
        L('slam_bringup', 'mid360.launch.py', f'config_path:={robot_config}'),
        L('slam_bringup', 'slam.launch.py', 'backend:=fast_lio'),
        L('map_studio', 'map_saver.launch.py', 'use_sim_time:=false'),
    ]


def test_mapping_sim(maps_dir):
    cmds = profile_commands(Profile('mapping', 'sim'), maps_dir)
    assert cmds == [
        L('slam_bringup', 'mapping.launch.py', 'use_sim_time:=true'),
        L('map_studio', 'map_saver.launch.py', 'use_sim_time:=true'),
    ]


def test_robot_start_requires_config_and_can(maps_dir, robot_config, monkeypatch):
    profile = Profile('mapping', 'robot', odom='kiss')
    with pytest.raises(ValueError, match='--mid360-config'):
        profile_commands(profile, maps_dir)
    monkeypatch.setattr('map_studio.procs.can_state', lambda: 'down')
    with pytest.raises(ValueError, match='can0 must be up'):
        profile_commands(profile, maps_dir, robot_config)


def test_resume_mapping_requires_file_pair(maps_dir):
    profile = Profile('mapping', 'sim', map_name='tiny', start_pose=make_pose(1.2, 0, 0.5))
    with pytest.raises(ValueError, match='Pose graph file is missing'):
        profile_commands(profile, maps_dir)
    for suffix in ('.posegraph', '.data'):
        (maps_dir / f'tiny{suffix}').write_bytes(b'fixture')
    commands = profile_commands(profile, maps_dir)
    assert commands[0] == L(
        'slam_bringup', 'mapping.launch.py', 'use_sim_time:=true',
        f'pose_graph:={maps_dir / "tiny"}.posegraph', 'start_pose:=[1.2, 0.0, 0.5]')


@pytest.mark.parametrize('name', ['tiny', 'tiny.posegraph'])
def test_resume_mapping_robot_uses_selected_backend(maps_dir, robot_config, name):
    for suffix in ('.posegraph', '.data'):
        (maps_dir / f'{name}{suffix}').write_bytes(b'fixture')
    profile = Profile('mapping', 'robot', odom='kiss', map_name=name, start_pose=make_pose(1, 2, 0))
    assert profile_commands(profile, maps_dir, robot_config)[2] == L(
        'slam_bringup', 'slam.launch.py', 'backend:=kiss_icp',
        f'pose_graph:={maps_dir / name}.posegraph', 'start_pose:=[1.0, 2.0, 0.0]')


def test_localize_robot(maps_dir, robot_config, monkeypatch):
    share = maps_dir / 'navigation_config'
    profile = share / 'config/robots/tinker_slam.yaml'
    profile.parent.mkdir(parents=True)
    profile.write_text('odom_topic: odometry\n')
    monkeypatch.setattr('ament_index_python.packages.get_package_share_directory', lambda _: str(share))
    yaml = (maps_dir / 'tiny.yaml').resolve()
    cmds = profile_commands(Profile('localize', 'robot', map_name='tiny'), maps_dir, robot_config)
    assert cmds == [
        L('tracer_base', 'tracer_mini_base.launch.py'),
        L('slam_bringup', 'mid360.launch.py', f'config_path:={robot_config}'),
        L('slam_bringup', 'odometry.launch.py'),
        L('slam_bringup', 'scan.launch.py'),
        L('navigation_bringup', 'navigation.launch.py', 'mode:=mapped', f'map:={yaml}',
          'odometry:=external', f'robot_file:={profile}'),
    ]


@pytest.fixture
def shared_robot_yaml(robot_config):
    directory = robot_config.parent
    for name in ('mount.yaml', 'kiss.yaml', 'scan.yaml', 'slam.yaml', 'nav.yaml', 'robot_frames.yaml'):
        (directory / name).write_text('{}')
    config = directory / 'robot.yaml'
    config.write_text(
        'mid360:\n'
        '  config_path: MID360 config.json\n'
        'slam:\n'
        '  backend: kiss_icp\n'
        '  mount_file: mount.yaml\n'
        '  odometry_params_file: kiss.yaml\n'
        '  scan_params_file: scan.yaml\n'
        '  slam_params_file: slam.yaml\n'
        '  pose_graph: unused_old_graph\n'
        '  start_pose: [4, 5, 6]\n'
        'nav2:\n'
        '  mode: mapped\n'
        '  map: unused_old_map.yaml\n'
        '  controller: mppi\n'
        '  input_timeout: 42\n'
        '  robot_file: robot_frames.yaml\n'
        '  overrides: nav.yaml\n'
    )
    return config


@pytest.mark.parametrize('resume', [False, True])
def test_mapping_robot_uses_shared_calibration_and_ui_choices(maps_dir, shared_robot_yaml, resume):
    directory = shared_robot_yaml.parent
    args = {}
    if resume:
        for suffix in ('.posegraph', '.data'):
            (maps_dir / f'tiny{suffix}').write_bytes(b'fixture')
        args = {'map_name': 'tiny', 'start_pose': make_pose(1, 2, 0)}
    commands = profile_commands(Profile('mapping', 'robot', odom='fast', **args),
                                maps_dir, robot_config=shared_robot_yaml)
    assert commands[1] == L('slam_bringup', 'mid360.launch.py',
                            f'config_path:={directory / "MID360 config.json"}')
    assert commands[2][:4] == L('slam_bringup', 'slam.launch.py')
    expected = {
        'backend:=fast_lio', 'use_sim_time:=false',
        f'mount_file:={directory / "mount.yaml"}',
        f'scan_params_file:={directory / "scan.yaml"}',
        f'slam_params_file:={directory / "slam.yaml"}',
    }
    if resume:
        expected.update({f'pose_graph:={maps_dir / "tiny.posegraph"}', 'start_pose:=[1.0, 2.0, 0.0]'})
    assert set(commands[2][4:]) == expected


def test_localize_robot_uses_shared_pipeline_and_ui_map(maps_dir, shared_robot_yaml, monkeypatch):
    directory = shared_robot_yaml.parent
    explicit_mid360 = directory / 'alternate config.json'
    explicit_mid360.write_text('{}')
    monkeypatch.chdir(directory)
    commands = profile_commands(Profile('localize', 'robot', map_name='tiny'), maps_dir,
                                explicit_mid360.name, robot_config=shared_robot_yaml)
    assert commands[1] == L('slam_bringup', 'mid360.launch.py', f'config_path:={explicit_mid360}')
    for argv, component, params in zip(commands[2:4], ('odometry', 'scan'), ('kiss.yaml', 'scan.yaml')):
        assert argv[:4] == L('slam_bringup', f'{component}.launch.py')
        assert set(argv[4:]) == {
            'backend:=kiss_icp', 'use_sim_time:=false', f'mount_file:={directory / "mount.yaml"}',
            f'params_file:={directory / params}',
        }
    assert commands[4][:4] == L('navigation_bringup', 'navigation.launch.py')
    assert set(commands[4][4:]) == {
        'mode:=mapped', f'map:={maps_dir / "tiny.yaml"}', 'odometry:=external', 'controller:=mppi',
        'input_timeout:=42', 'use_sim_time:=false', f'robot_file:={directory / "robot_frames.yaml"}',
        f'overrides:={directory / "nav.yaml"}',
    }


def test_localize_sim(maps_dir):
    yaml = (maps_dir / 'tiny.yaml').resolve()
    cmds = profile_commands(Profile('localize', 'sim', map_name='tiny'), maps_dir)
    assert cmds == [
        L('navigation_bringup', 'navigation.launch.py', 'mode:=mapped', f'map:={yaml}',
          'odometry:=external', 'use_sim_time:=true'),
    ]


@pytest.mark.parametrize('profile, message', [
    (Profile('mapping', 'robot'), 'odom'),
    (Profile('mapping', 'robot', odom='"fast"'), 'odom'),
    (Profile('mapping', 'moon', odom='fast'), 'target'),
    (Profile('mapping', 'sim', odom='kiss'), 'odom'),
    (Profile('mapping', 'sim', map_name='tiny'), 'start_pose'),
    (Profile('mapping', 'sim', start_pose=make_pose(0, 0, 0)), 'map_name'),
    (Profile('localize', 'sim', map_name='tiny', start_pose=make_pose(0, 0, 0)), 'start_pose'),
    (Profile('dance', 'robot'), 'mode'),
    (Profile('localize', 'robot'), 'map'),
    (Profile('localize', 'robot', map_name='../etc'), 'map'),
    (Profile('localize', 'robot', map_name='nope'), 'no map'),
])
def test_bad_profiles(maps_dir, profile, message):
    with pytest.raises(ValueError, match=message):
        profile_commands(profile, maps_dir)


def test_profile_json():
    assert Profile('mapping', 'robot', odom='kiss').to_json() == {
        'mode': 'mapping', 'target': 'robot', 'odom': 'kiss', 'map_name': None}


@pytest.mark.parametrize('flags, state', [('0x1003', 'up'), ('0x1002', 'down'), ('junk', 'unknown')])
def test_can_state(tmp_path, flags, state):
    (tmp_path / 'can0').mkdir()
    (tmp_path / 'can0' / 'flags').write_text(flags + '\n')
    assert can_state('can0', tmp_path) == state


def test_can_state_missing(tmp_path):
    assert can_state('can0', tmp_path) == 'missing'


FAKE = str(Path(__file__).with_name('fake_launch.py'))


def fake(*modes):
    """commands_for that runs one fake launch per mode."""
    return lambda profile: [[sys.executable, FAKE, m] for m in modes]


def wait_for(pred, timeout=5.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.05)
    return False


def logs(pm):
    return [text for _, text in pm.log_since(0)]


def gone(pid):
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return True
    return False


P = Profile('mapping', 'sim')


@pytest.fixture
def make_pm():
    made = []

    def make(*modes, **kw):
        pm = ProcessManager(fake(*modes), **kw)
        made.append(pm)
        return pm
    yield make
    for pm in made:
        pm.shutdown(timeout_scale=0.1)


def test_start_and_stop(make_pm):
    pm = make_pm('normal', 'normal')
    st = pm.start(P)
    assert st['state'] == 'running' and st['profile'] == P.to_json()
    assert wait_for(lambda: logs(pm).count('[fake_launch] ready') == 2)
    pm.stop()
    assert wait_for(lambda: pm.status()['state'] == 'idle')
    assert '[fake_launch] bye' in logs(pm)


def test_busy(make_pm):
    pm = make_pm('normal')
    pm.start(P)
    with pytest.raises(Busy):
        pm.start(P)


def test_bad_profile_leaves_idle(make_pm):
    def bad(profile):
        raise ValueError('odom must be one of')
    pm = ProcessManager(bad)
    with pytest.raises(ValueError):
        pm.start(P)
    assert pm.status()['state'] == 'idle'


def test_sigint_ignored_escalates_to_sigterm(make_pm):
    pm = make_pm('stubborn', int_timeout=0.5)
    pm.start(P)
    assert wait_for(lambda: '[fake_launch] ready' in logs(pm))
    pm.stop()
    assert pm.status()['state'] == 'stopping'
    assert wait_for(lambda: pm.status()['state'] == 'idle')
    assert any('SIGTERM' in line for line in logs(pm))


def test_sigterm_ignored_escalates_to_sigkill(make_pm):
    pm = make_pm('immortal', int_timeout=0.3, term_timeout=0.3)
    pm.start(P)
    assert wait_for(lambda: '[fake_launch] ready' in logs(pm))
    pm.stop()
    assert wait_for(lambda: pm.status()['state'] == 'idle')
    assert any('SIGKILL' in line for line in logs(pm))


def test_no_orphaned_grandchildren(make_pm):
    pm = make_pm('grandchild')
    pm.start(P)
    assert wait_for(lambda: any(l.startswith('[fake_launch] grandchild ') for l in logs(pm)))
    pid = int(next(l for l in logs(pm) if 'grandchild ' in l).split()[-1])
    pm.stop()
    assert wait_for(lambda: pm.status()['state'] == 'idle')
    assert wait_for(lambda: gone(pid))


def test_crash_marks_failed_and_stops_rest(make_pm):
    pm = make_pm('normal', 'crash')
    pm.start(P)
    assert wait_for(lambda: pm.status()['state'] == 'failed')
    st = pm.status()
    assert 'exited with code 3' in st['error']
    assert '[fake_launch] boom' in logs(pm)
    assert '[fake_launch] bye' in logs(pm)        # the healthy one was stopped
    pm.start(P)                                     # failed allows a restart
    assert pm.status()['state'] == 'running' and pm.status()['error'] is None


def test_survives_spawning_thread_exit(make_pm):
    # PR_SET_PDEATHSIG fires when the forking *thread* exits; FastAPI runs
    # sync endpoints on short-lived worker threads.
    pm = make_pm('normal')
    t = threading.Thread(target=pm.start, args=(P,))
    t.start()
    t.join()
    time.sleep(0.8)
    assert pm.status()['state'] == 'running'
    assert '[fake_launch] bye' not in logs(pm)


def test_log_since_is_incremental(make_pm):
    pm = make_pm('normal')
    pm.start(P)
    assert wait_for(lambda: '[fake_launch] ready' in logs(pm))
    last = pm.log_since(0)[-1][0]
    assert pm.log_since(last) == []
    pm.stop()
    assert wait_for(lambda: pm.log_since(last))


def test_missing_executable_fails_cleanly():
    pm = ProcessManager(lambda p: [['/nonexistent/ros2', 'launch']])
    pm.start(P)
    assert wait_for(lambda: pm.status()['state'] == 'failed')
    assert 'cannot run' in pm.status()['error']


def test_shutdown_waits(make_pm):
    pm = make_pm('stubborn', int_timeout=0.3)
    pm.start(P)
    assert wait_for(lambda: '[fake_launch] ready' in logs(pm))
    pm.shutdown()
    assert pm.status()['state'] == 'idle'


def test_spawn_error_stops_earlier_commands(make_pm):
    # Popen raises ValueError on an embedded NUL; the first command must not
    # be left running unmonitored.
    pm = ProcessManager(lambda p: [[sys.executable, FAKE, 'normal'], ['ok', '\x00bad']])
    try:
        pm.start(P)
        assert wait_for(lambda: pm.status()['state'] == 'failed')
        assert 'cannot run ok' in pm.status()['error']
        # SIGINT may land before the child installs its handler, so check the
        # process itself rather than its 'bye' line.
        assert pm._procs[0][1].poll() is not None
    finally:
        pm.shutdown(timeout_scale=0.1)


def test_prctl_is_resolved_at_import(monkeypatch):
    # dlopen between fork and exec can deadlock a multithreaded server, so the
    # preexec hook must only call an already-resolved function.
    import ctypes
    import signal
    import map_studio.procs as procs
    seen = []
    monkeypatch.setattr(procs, '_PRCTL', lambda *a: seen.append(a) or 0)
    monkeypatch.setattr(ctypes, 'CDLL', lambda *a, **k: (_ for _ in ()).throw(AssertionError('dlopen in child')))
    procs._die_with_parent()
    assert seen == [(1, signal.SIGTERM)]
