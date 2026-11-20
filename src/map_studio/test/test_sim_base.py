"""sim_base.launch.py (spec §3.2): exactly the bridge pieces plus one EKF, no Nav2."""
import importlib.util
from pathlib import Path

import pytest
from launch import LaunchContext

LAUNCH = Path(__file__).resolve().parents[1] / 'launch' / 'sim_base.launch.py'
NAV_CONFIG = LAUNCH.parents[2] / 'navigation_config'


def load():
    spec = importlib.util.spec_from_file_location('sim_base_launch', LAUNCH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_nodes_are_the_bridge_base_plus_one_ekf(tmp_path):
    nodes = load().sim_base_nodes(tmp_path, tmp_path / 'bridge', NAV_CONFIG, '<robot/>')
    assert [(n.node_package, n.node_executable) for n in nodes] == [
        ('tinker_sim_bridge', 'base_facade'),
        ('tinker_sim_bridge', 'command_gateway'),
        ('tinker_sim_bridge', 'safety_supervisor'),
        ('tinker_sim_bridge', 'contract_guard'),
        ('robot_state_publisher', 'robot_state_publisher'),
        ('tf2_ros', 'static_transform_publisher'),
        ('pointcloud_to_laserscan', 'pointcloud_to_laserscan_node'),
        ('robot_localization', 'ekf_node'),
    ]


def test_sim_ekf_resolves_frames_and_input_topic(tmp_path, monkeypatch):
    module = load()
    monkeypatch.setattr(module, 'Node', lambda **kwargs: kwargs)
    nodes = module.sim_base_nodes(tmp_path, tmp_path / 'bridge', NAV_CONFIG, '<robot/>')
    [params] = nodes[-1]['parameters']
    assert params['odom0'] == 'tracer/odom'
    assert params['odom_frame'] == params['world_frame'] == 'odom'
    assert params['base_link_frame'] == 'base_link'
    assert params['use_sim_time'] is True
    assert nodes[-1]['remappings'] == [('odometry/filtered', 'odometry/filtered')]


@pytest.mark.parametrize('project_root', ['', 'missing'])
def test_missing_or_invalid_project_root_says_how_to_fix(tmp_path, monkeypatch, project_root):
    monkeypatch.chdir(tmp_path)
    ctx = LaunchContext()
    ctx.launch_configurations['project_root'] = project_root
    with pytest.raises(RuntimeError, match='project_root:='):
        load()._resolve(ctx)
