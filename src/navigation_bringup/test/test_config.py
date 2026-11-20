from pathlib import Path
import copy
import pytest
import yaml
from navigation_bringup.config import compose, merge, parameters
from navigation_bringup.bringup import boolean, check_map

ROOT = Path(__file__).resolve().parents[3]
CFG = ROOT/'src/navigation_config/config'
SHARE = ROOT/'src/navigation_bringup'

@pytest.mark.parametrize('mode', ['mapped','mapless','slam'])
@pytest.mark.parametrize('controller', ['dwb','mppi'])
@pytest.mark.parametrize('tracking', [True,False])
@pytest.mark.parametrize('layer', ['obstacle','stvl'])
def test_mode_contracts(mode, controller, tracking, layer):
    data, robot = compose(CFG, SHARE, mode=mode, controller=controller,
                          tracking=tracking, dynamic_layer=layer, use_sim_time=True)
    assert all(p['use_sim_time'] is True for p in parameters(data))
    assert '${' not in yaml.safe_dump(data)
    gp = data['global_costmap']['global_costmap']['ros__parameters']
    assert ('static_layer' in gp['plugins']) == (mode != 'mapless')
    assert ('amcl' in data) == (mode == 'mapped')
    assert ('map_server' in data) == (mode == 'mapped')
    assert gp['global_frame'] == robot['odom_frame' if mode == 'mapless' else 'map_frame']
    cs = data['controller_server']['ros__parameters']
    assert ('Tracking' in cs['controller_plugins']) == tracking
    assert data['local_costmap']['local_costmap']['ros__parameters']['footprint'] == robot['footprint']

def test_merge_replaces_lists_without_mutating_inputs():
    base = {'a':{'plugins':['old'], 'keep':1}}
    old = copy.deepcopy(base)
    merged = merge(base, {'a':{'plugins':['new']}})
    assert base == old
    assert merged == {'a':{'plugins':['new'], 'keep':1}}

def test_override_rejects_bad_mppi_timing(tmp_path):
    path = tmp_path/'bad.yaml'
    path.write_text('controller_server:\n  ros__parameters:\n    controller_frequency: 1.0\n')
    with pytest.raises(ValueError, match='model_dt'):
        compose(CFG, SHARE, overrides=path)

def test_override_rejects_static_mapless(tmp_path):
    path = tmp_path/'bad.yaml'
    path.write_text('global_costmap:\n  global_costmap:\n    ros__parameters:\n      plugins: [static_layer]\n')
    with pytest.raises(ValueError, match='static map'):
        compose(CFG, SHARE, mode='mapless', overrides=path)

def test_robot_rebinding(tmp_path):
    robot = yaml.safe_load((CFG/'robots/tinker.yaml').read_text())
    robot.update(odom_frame='robot/odom', base_frame='robot/base', odom_topic='custom/odom',
                 scan_topic='custom/scan')
    path = tmp_path/'robot.yaml'
    path.write_text(yaml.safe_dump(robot))
    data,_ = compose(CFG,SHARE,mode='mapless',robot_file=path)
    assert data['bt_navigator']['ros__parameters']['global_frame'] == 'robot/odom'
    assert data['local_costmap']['local_costmap']['ros__parameters']['voxel_layer']['scan']['topic'] == 'custom/scan'
    assert data['velocity_smoother']['ros__parameters']['odom_topic'] == 'custom/odom'

def test_tinker_slam_uses_base_odometry():
    profile = CFG/'robots/tinker_slam.yaml'
    data, robot = compose(CFG, SHARE, mode='slam', robot_file=profile)
    assert robot['odom_topic'] == 'odometry'
    assert data['bt_navigator']['ros__parameters']['odom_topic'] == robot['odom_topic']
    assert data['velocity_smoother']['ros__parameters']['odom_topic'] == robot['odom_topic']

def test_map_validation(tmp_path):
    path = tmp_path/'map.yaml'
    path.write_text('image: missing.pgm\n')
    with pytest.raises(ValueError, match='Map image'):
        check_map(str(path))
    (tmp_path/'missing.pgm').write_text('P2\n1 1\n255\n255\n')
    assert check_map(str(path)) == str(path)
    with pytest.raises(ValueError, match='requires map'):
        check_map('')

def test_boolean_is_not_python_eval():
    assert boolean('TRUE')
    assert not boolean('false')
    with pytest.raises(ValueError):
        boolean('1')

@pytest.mark.parametrize('mode', ['mapped','mapless','slam'])
def test_multi_pose_bt_uses_selected_frames(tmp_path, mode):
    import xml.etree.ElementTree as ET
    from navigation_bringup.bringup import bind_default_trees
    data, robot = compose(CFG, SHARE, mode=mode)
    bind_default_trees(data, tmp_path)
    p = data['bt_navigator']['ros__parameters']
    node = ET.parse(p['default_nav_through_poses_bt_xml']).find('.//RemovePassedGoals')
    assert node.get('global_frame') == robot['odom_frame' if mode == 'mapless' else 'map_frame']
    assert node.get('robot_base_frame') == robot['base_frame']

def test_ekf_covariance_has_ros_numeric_array_type():
    data,_ = compose(CFG,SHARE)
    covariance = data['ekf_filter_node']['ros__parameters']['process_noise_covariance']
    assert len(covariance) == 225
    assert all(isinstance(v,float) for v in covariance)

def test_continuous_follow_does_not_spin_or_back_up():
    import xml.etree.ElementTree as ET
    for path in (SHARE/'behavior_trees').glob('tracking*.xml'):
        tree=ET.parse(path)
        if 'final' in path.name:
            assert tree.find('.//KeepRunningUntilFailure') is None
        else:
            assert tree.find('.//KeepRunningUntilFailure') is not None
            assert tree.find('.//Spin') is None
            assert tree.find('.//BackUp') is None

