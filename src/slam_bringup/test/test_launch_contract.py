from pathlib import Path
import runpy
from types import SimpleNamespace

import pytest

from slam_bringup.launch_support import read_yaml, required_process_exit, wildcard_parameters
from slam_bringup.mapping import read_resume


def test_default_profiles_load():
    config = Path(__file__).resolve().parents[1] / 'config'
    profiles = {
        name: wildcard_parameters(*read_yaml(config / f'{name}.yaml'))
        for name in ('fast_lio', 'kiss_icp', 'slam_toolbox')
    }
    assert profiles['fast_lio']['mapping']['extrinsic_est_en'] is False
    assert profiles['fast_lio']['publish']['scan_bodyframe_pub_en'] is True
    assert profiles['kiss_icp']['publish_frame_cloud'] is True
    assert profiles['slam_toolbox']['scan_topic'] == 'scan'


def test_rviz_profile_matches_slam_topics_and_qos():
    share = Path(__file__).resolve().parents[1]
    path, config = read_yaml(share / 'config' / 'slam_toolbox.yaml')
    slam = wildcard_parameters(path, config)
    _, view = read_yaml(share / 'rviz' / 'slam.rviz')
    manager = view['Visualization Manager']
    displays = {display['Class']: display for display in manager['Displays']}
    grid = displays['rviz_default_plugins/Map']['Topic']
    scan = displays['rviz_default_plugins/LaserScan']['Topic']
    assert manager['Global Options']['Fixed Frame'] == slam['map_frame']
    assert grid['Value'] == slam['map_name']
    assert (grid['Reliability Policy'], grid['Durability Policy']) == ('Reliable', 'Transient Local')
    assert scan['Value'] == slam['scan_topic']
    assert (scan['Reliability Policy'], scan['Durability Policy']) == ('Best Effort', 'Volatile')


def test_rviz_reports_crashes_and_accepts_normal_close():
    launch = Path(__file__).resolve().parents[1] / 'launch' / 'rviz.launch.py'
    on_exit = runpy.run_path(str(launch))['_rviz_exit']
    running = SimpleNamespace(is_shutdown=False)
    on_exit(SimpleNamespace(returncode=0), running)
    crash = SimpleNamespace(returncode=-6)
    with pytest.raises(RuntimeError, match=r'RViz2 exited unexpectedly \(code -6\)'):
        on_exit(crash, running)
    on_exit(crash, SimpleNamespace(is_shutdown=True))


def test_parameter_checks_reject_node_specific_override(tmp_path):
    path = tmp_path / 'override.yaml'
    path.write_text('"/**": {ros__parameters: {scan_topic: scan}}\n'
                    'slam_toolbox: {ros__parameters: {scan_topic: /wrong}}\n')
    filename, data = read_yaml(path)
    with pytest.raises(RuntimeError, match='single /\\*\\* node selector'):
        wildcard_parameters(filename, data)


def test_resume_resolves_file_pair_and_initial_pose(tmp_path):
    prefix = tmp_path / 'lab map'
    for suffix in ('.posegraph', '.data'):
        prefix.with_suffix(suffix).write_bytes(b'fixture')
    expected = (str(prefix), [1.0, -2.0, 0.5])
    assert read_resume(str(prefix), '[1, -2, 0.5]') == expected
    assert read_resume(str(prefix.with_suffix('.posegraph')), '[1, -2, 0.5]') == expected


def test_resume_rejects_missing_or_empty_companion_file(tmp_path):
    prefix = tmp_path / 'lab'
    prefix.with_suffix('.posegraph').write_bytes(b'fixture')
    with pytest.raises(RuntimeError, match=r'file is missing: .*lab\.data'):
        read_resume(str(prefix), '[0, 0, 0]')
    prefix.with_suffix('.data').touch()
    with pytest.raises(RuntimeError, match=r'file is empty: .*lab\.data'):
        read_resume(str(prefix), '[0, 0, 0]')


@pytest.mark.parametrize('pose', ['', '[0, 0]', '[0, true, 0]', '[0, 0, .nan]'])
def test_resume_requires_finite_pose(pose):
    with pytest.raises(RuntimeError, match='three finite numbers'):
        read_resume('/unused/map', pose)


def test_fresh_mapping_has_no_resume_parameters():
    assert read_resume('', '') is None
    with pytest.raises(RuntimeError, match='start_pose requires pose_graph'):
        read_resume('', '[0, 0, 0]')


@pytest.mark.parametrize('returncode', [0, 7])
def test_unexpected_process_exit_fails_launch(returncode):
    event = SimpleNamespace(process_name='backend', returncode=returncode)
    with pytest.raises(RuntimeError, match=rf'backend exited unexpectedly \(code {returncode}\)'):
        required_process_exit(event, SimpleNamespace(is_shutdown=False))
    required_process_exit(event, SimpleNamespace(is_shutdown=True))
