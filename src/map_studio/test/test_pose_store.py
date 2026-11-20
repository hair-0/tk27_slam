import math
import os
import re
import threading

import pytest

from map_studio.pose_store import PoseExists, PoseFileError, PoseStore, make_pose


def test_missing_file_is_empty(tmp_path):
    assert PoseStore(tmp_path).load('tiny') == {}


def test_put_then_load_round_trips_in_file_order(tmp_path):
    s = PoseStore(tmp_path)
    s.put('tiny', 'kitchen', make_pose(1.2, -3.4, 1.5708))
    s.put('tiny', 'door', make_pose(0, 0, 0))
    got = s.load('tiny')
    assert list(got) == ['kitchen', 'door']
    assert got['kitchen'].x == pytest.approx(1.2)
    assert got['kitchen'].yaw == pytest.approx(1.5708)


def test_file_format(tmp_path):
    PoseStore(tmp_path).put('0406.map', 'kitchen', make_pose(1.2, -3.4, 0.5))
    assert (tmp_path / '0406.map.poses.yaml').read_text() == (
        'map: "0406.map"\nframe_id: map\nposes:\n'
        '  "kitchen": {x: 1.2000, y: -3.4000, yaw: 0.5000}\n')


@pytest.mark.parametrize('name', ['on', 'no', 'null', '0x10', '1_000', '123'])
def test_yaml_lookalike_names_survive(tmp_path, name):
    s = PoseStore(tmp_path)
    s.put('tiny', name, make_pose(1, 2, 0))
    assert list(s.load('tiny')) == [name]


def test_yaw_normalized():
    assert make_pose(0, 0, 3 * math.pi).yaw == pytest.approx(math.pi)
    assert make_pose(0, 0, -math.pi).yaw == pytest.approx(math.pi)
    assert make_pose(0, 0, -0.5).yaw == pytest.approx(-0.5)


@pytest.mark.parametrize('bad', [float('nan'), float('inf'), '1.0', None, True])
def test_make_pose_rejects_bad_numbers(bad):
    with pytest.raises(ValueError):
        make_pose(bad, 0, 0)


def test_put_rejects_bad_pose_name(tmp_path):
    with pytest.raises(ValueError):
        PoseStore(tmp_path).put('tiny', 'bad-name', make_pose(0, 0, 0))


def test_delete_and_rename_keep_order(tmp_path):
    s = PoseStore(tmp_path)
    for n in ('a', 'b', 'c'):
        s.put('tiny', n, make_pose(0, 0, 0))
    s.rename('tiny', 'b', 'bee')
    s.delete('tiny', 'a')
    assert list(s.load('tiny')) == ['bee', 'c']


def test_rename_onto_existing_refused(tmp_path):
    s = PoseStore(tmp_path)
    s.put('tiny', 'a', make_pose(0, 0, 0))
    s.put('tiny', 'b', make_pose(1, 1, 0))
    with pytest.raises(PoseExists):
        s.rename('tiny', 'a', 'b')


def test_delete_missing_raises_keyerror(tmp_path):
    with pytest.raises(KeyError):
        PoseStore(tmp_path).delete('tiny', 'nope')


@pytest.mark.parametrize('text, needle', [
    ('poses: [1, 2]\n', 'poses must be a mapping'),
    ('- 1\n', 'top level must be a mapping'),
    ('poses:\n  k: {x: 1, y: 2}\n', "missing ['yaw']"),
    ('poses:\n  k: {x: 1, y: 2, yaw: 0, note: hi}\n', "unknown ['note']"),
    ('poses:\n  k: {x: one, y: 2, yaw: 0}\n', 'x must be a finite number'),
    ('poses:\n  bad-name: {x: 1, y: 2, yaw: 0}\n', 'invalid pose name'),
    ('poses: {k: [unclosed\n', 'not valid YAML'),
])
def test_broken_file_gives_readable_error(tmp_path, text, needle):
    (tmp_path / 'tiny.poses.yaml').write_text(text)
    with pytest.raises(PoseFileError, match=re.escape(needle)):
        PoseStore(tmp_path).load('tiny')


def test_put_refuses_to_overwrite_broken_file(tmp_path):
    p = tmp_path / 'tiny.poses.yaml'
    p.write_text('poses: [1]\n')
    with pytest.raises(PoseFileError):
        PoseStore(tmp_path).put('tiny', 'k', make_pose(0, 0, 0))
    assert p.read_text() == 'poses: [1]\n'


def test_concurrent_puts_keep_every_pose(tmp_path):
    s = PoseStore(tmp_path)
    threads = [threading.Thread(target=s.put, args=('tiny', f'p{i}', make_pose(i, 0, 0)))
               for i in range(20)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(s.load('tiny')) == 20


def test_no_temp_files_left_behind(tmp_path):
    PoseStore(tmp_path).put('tiny', 'k', make_pose(0, 0, 0))
    assert [p.name for p in tmp_path.iterdir()] == ['tiny.poses.yaml']


def test_yaw_at_pi_stays_inside_range(tmp_path):
    s = PoseStore(tmp_path)
    s.put('tiny', 'k', make_pose(0, 0, math.pi))
    assert 'yaw: 3.1415}' in (tmp_path / 'tiny.poses.yaml').read_text()
    assert s.load('tiny')['k'].yaw == pytest.approx(3.1415, abs=1e-9)


def test_yaw_just_above_minus_pi_written_as_minus_3_1415(tmp_path):
    s = PoseStore(tmp_path)
    s.put('tiny', 'k', make_pose(0, 0, -math.pi + 1e-6))
    assert 'yaw: -3.1415}' in (tmp_path / 'tiny.poses.yaml').read_text()


@pytest.mark.skipif(hasattr(os, 'geteuid') and os.geteuid() == 0,
                    reason='root can read mode-000 files')
def test_unreadable_file_gives_pose_file_error(tmp_path):
    p = tmp_path / 'tiny.poses.yaml'
    p.write_text('poses: {}\n')
    p.chmod(0)
    try:
        with pytest.raises(PoseFileError, match='cannot read'):
            PoseStore(tmp_path).load('tiny')
    finally:
        p.chmod(0o600)


def test_non_utf8_file_gives_pose_file_error(tmp_path):
    (tmp_path / 'tiny.poses.yaml').write_bytes(b'poses: {k: \xff\xfe}\n')
    with pytest.raises(PoseFileError, match='cannot read'):
        PoseStore(tmp_path).load('tiny')


def test_directory_named_like_pose_file_gives_pose_file_error(tmp_path):
    (tmp_path / 'tiny.poses.yaml').mkdir()
    with pytest.raises(PoseFileError, match='cannot read'):
        PoseStore(tmp_path).load('tiny')


def test_put_create_refuses_existing_name_and_leaves_file(tmp_path):
    store = PoseStore(tmp_path)
    store.put('tiny', 'door', make_pose(1, 2, 0))
    before = store.path('tiny').read_text()
    with pytest.raises(PoseExists):
        store.put('tiny', 'door', make_pose(5, 6, 1), create=True)
    assert store.path('tiny').read_text() == before
    store.put('tiny', 'other', make_pose(0, 0, 0), create=True)
    assert set(store.load('tiny')) == {'door', 'other'}


def test_write_new_writes_once(tmp_path):
    store = PoseStore(tmp_path)
    store.write_new('m2', {'a': make_pose(1, 2, 0.5)})
    assert store.load('m2') == {'a': make_pose(1, 2, 0.5)}
    with pytest.raises(PoseExists):
        store.write_new('m2', {})


def test_pose_write_keeps_existing_mode(tmp_path):
    s = PoseStore(tmp_path)
    s.put('tiny', 'a', make_pose(0, 0, 0))
    s.path('tiny').chmod(0o644)
    s.put('tiny', 'b', make_pose(1, 1, 0))
    assert s.path('tiny').stat().st_mode & 0o777 == 0o644


def test_new_pose_file_uses_default_mode(tmp_path, monkeypatch):
    monkeypatch.setattr('map_studio.fileutil._DEFAULT_MODE', 0o664)
    s = PoseStore(tmp_path)
    s.put('tiny', 'a', make_pose(0, 0, 0))
    assert s.path('tiny').stat().st_mode & 0o777 == 0o664
