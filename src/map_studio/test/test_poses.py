import math
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

import pytest

from map_studio.pose_store import PoseStore, make_pose
from map_studio.poses import (CODE_IMPORTS, check_source_poses, default_maps_dir,
                              load_poses, pose_code,
                              yaw_to_quaternion)

PKG_ROOT = Path(__file__).resolve().parents[1]


def test_quaternion_for_90_degrees():
    x, y, z, w = yaw_to_quaternion(math.pi / 2)
    assert (x, y) == (0.0, 0.0)
    assert z == pytest.approx(math.sqrt(0.5))
    assert w == pytest.approx(math.sqrt(0.5))


def test_pose_code_runs_and_matches_decision_style():
    code = pose_code('kitchen', make_pose(1.5, -2.0, 0.0))
    assert code.startswith("POS_KITCHEN = PoseStamped(header=Header(stamp=rclpy.time.Time().to_msg(), frame_id='map'),\n")

    def ctor(**kw):
        return kw
    rclpy = SimpleNamespace(time=SimpleNamespace(
        Time=lambda: SimpleNamespace(to_msg=lambda: 'stamp')))
    ns = dict(PoseStamped=ctor, Header=ctor, Pose=ctor, Point=ctor,
              Quaternion=ctor, rclpy=rclpy)
    exec(compile(code, 'snippet', 'exec'), ns)
    msg = ns['POS_KITCHEN']
    assert msg['header'] == {'stamp': 'stamp', 'frame_id': 'map'}
    assert msg['pose']['position'] == {'x': 1.5, 'y': -2.0, 'z': 0.0}
    assert msg['pose']['orientation'] == {'x': 0.0, 'y': 0.0, 'z': 0.0, 'w': 1.0}


def test_code_imports_compile():
    compile(CODE_IMPORTS, 'imports', 'exec')


def test_import_light():
    # Decision code imports this under its own Python, without the web deps.
    code = ("import sys\n"
            "for m in ('fastapi', 'uvicorn', 'starlette', 'PIL'):\n"
            "    sys.modules[m] = None\n"
            "import map_studio.poses\n")
    subprocess.run([sys.executable, '-c', code], check=True, cwd=PKG_ROOT)


def test_env_var_sets_default_dir(tmp_path, monkeypatch):
    monkeypatch.setenv('MAP_STUDIO_MAPS_DIR', str(tmp_path))
    assert default_maps_dir() == tmp_path


def test_load_poses_builds_pose_stamped(tmp_path):
    pytest.importorskip('geometry_msgs.msg')
    PoseStore(tmp_path).put('tiny', 'kitchen', make_pose(1.0, 2.0, math.pi / 2))
    msg = load_poses('tiny', maps_dir=tmp_path)['kitchen']
    assert msg.header.frame_id == 'map'
    assert (msg.pose.position.x, msg.pose.position.y) == (1.0, 2.0)
    # The file stores yaw to 4 decimals (1.5708), so allow for that rounding.
    assert msg.pose.orientation.z == pytest.approx(math.sqrt(0.5), abs=1e-5)
    assert msg.pose.orientation.w == pytest.approx(math.sqrt(0.5), abs=1e-5)


def test_load_poses_missing_file(tmp_path):
    pytest.importorskip('geometry_msgs.msg')
    with pytest.raises(FileNotFoundError):
        load_poses('tiny', maps_dir=tmp_path)


def _installed_and_source(tmp_path, installed=None, source=None):
    inst, src = tmp_path / 'install', tmp_path / 'src'
    inst.mkdir()
    src.mkdir()
    if installed is not None:
        (inst / 'tiny.poses.yaml').write_text(installed)
    if source is not None:
        (src / 'tiny.poses.yaml').write_text(source)
    return inst, src


def test_stale_installed_poses_warn(tmp_path):
    inst, src = _installed_and_source(tmp_path, 'a', 'b')
    with pytest.warns(UserWarning, match='MAP_STUDIO_MAPS_DIR') as w:
        check_source_poses('tiny', inst, src)
    msg = str(w[0].message)
    assert str(inst / 'tiny.poses.yaml') in msg and str(src / 'tiny.poses.yaml') in msg
    assert 'MAP_STUDIO_MAPS_DIR' in msg


def test_identical_or_absent_source_poses_do_not_warn(tmp_path, recwarn):
    inst, src = _installed_and_source(tmp_path, 'a', 'a')
    check_source_poses('tiny', inst, src)
    (src / 'tiny.poses.yaml').unlink()
    check_source_poses('tiny', inst, src)
    assert len(recwarn) == 0


def test_missing_installed_but_source_present_raises_with_hint(tmp_path):
    inst, src = _installed_and_source(tmp_path, None, 'b')
    with pytest.raises(FileNotFoundError, match='MAP_STUDIO_MAPS_DIR'):
        check_source_poses('tiny', inst, src)


def test_default_dir_uses_sourced_workspace(tmp_path, monkeypatch):
    monkeypatch.delenv('MAP_STUDIO_MAPS_DIR', raising=False)
    workspace = tmp_path / 'robot workspace'
    monkeypatch.setenv('TK27_SLAM_ROOT', str(workspace))
    monkeypatch.chdir(tmp_path)
    assert default_maps_dir() == workspace / 'data' / 'maps'
