import base64
import io
import math

from fastapi.testclient import TestClient
from PIL import Image
import pytest

from map_fixtures import MAP_YAML

from map_studio.server import create_app

ROT90 = {'op': 'rotate', 'degrees': 90}


@pytest.fixture
def client(maps_dir):
    return TestClient(create_app(maps_dir))


def put_pose(client, name, x, y, yaw):
    assert client.put(f'/api/maps/tiny/poses/{name}', json={'x': x, 'y': y, 'yaw': yaw}).status_code == 200


def test_preview_returns_image_meta_and_carried_poses(client):
    put_pose(client, 'door', 1.0, 0.0, 0.0)
    r = client.post('/api/maps/tiny/edit/preview', json={'ops': [ROT90]})
    assert r.status_code == 200
    body = r.json()
    assert (body['meta']['width'], body['meta']['height']) == (3, 4)
    assert body['meta']['origin'][0] == pytest.approx(1.85)
    with Image.open(io.BytesIO(base64.b64decode(body['png']))) as img:
        assert img.size == (3, 4)
    (door,) = body['poses']
    assert (door['name'], door['x'], door['y']) == ('door', pytest.approx(0.0, abs=1e-9), pytest.approx(1.0))
    assert door['yaw'] == pytest.approx(math.pi / 2)


def test_preview_of_no_ops_is_the_source(client):
    body = client.post('/api/maps/tiny/edit/preview', json={'ops': []}).json()
    assert (body['meta']['width'], body['meta']['height'], body['poses']) == (4, 3, [])


def test_bad_op_is_400_naming_it(client):
    r = client.post('/api/maps/tiny/edit/preview',
                    json={'ops': [ROT90, {'op': 'crop', 'from': [50, 50], 'to': [60, 60]}]})
    assert r.status_code == 400 and r.json()['detail'].startswith('op 2 (crop)')


def test_unknown_and_uneditable_maps(client, maps_dir):
    assert client.post('/api/maps/nope/edit/preview', json={'ops': []}).status_code == 404
    (maps_dir / 'neg.pgm').write_bytes((maps_dir / 'tiny.pgm').read_bytes())
    (maps_dir / 'neg.yaml').write_text(MAP_YAML.format(image='neg.pgm').replace('negate: 0', 'negate: 1'))
    r = client.post('/api/maps/neg/edit/preview', json={'ops': []})
    assert r.status_code == 422 and 'trinary' in r.json()['detail']


def test_save_writes_new_map_and_carries_poses(client, maps_dir):
    put_pose(client, 'door', 1.0, 0.0, 0.0)
    before = {p.name: p.read_bytes() for p in maps_dir.glob('tiny*')}
    r = client.post('/api/maps/tiny/edit/save',
                    json={'ops': [ROT90], 'new_name': 'tiny_rot'})
    assert r.status_code == 201
    assert r.json()['map']['name'] == 'tiny_rot' and r.json()['poses'] == 1
    assert 'tiny_rot' in [m['name'] for m in client.get('/api/maps').json()]
    (door,) = client.get('/api/maps/tiny_rot/poses').json()['poses']
    assert (door['x'], door['y']) == (pytest.approx(0.0, abs=1e-4), pytest.approx(1.0))
    assert {p.name: p.read_bytes() for p in maps_dir.glob('tiny*') if p.name in before} == before


def test_save_without_carry_writes_no_pose_file(client, maps_dir):
    put_pose(client, 'door', 1.0, 0.0, 0.0)
    r = client.post('/api/maps/tiny/edit/save',
                    json={'ops': [], 'new_name': 'tiny_copy', 'carry_poses': False})
    assert r.status_code == 201 and r.json()['poses'] == 0
    assert not (maps_dir / 'tiny_copy.poses.yaml').exists()


@pytest.mark.parametrize('stray', ['taken.yaml', 'taken.posegraph', 'taken.poses.yaml'])
def test_save_existing_name_is_409_and_writes_nothing(client, maps_dir, stray):
    (maps_dir / stray).write_text('keep me')
    r = client.post('/api/maps/tiny/edit/save', json={'ops': [ROT90], 'new_name': 'taken'})
    assert r.status_code == 409 and stray in r.json()['detail']
    assert (maps_dir / stray).read_text() == 'keep me'
    assert sorted(p.name for p in maps_dir.glob('taken*')) == [stray]


@pytest.mark.parametrize('name', ['', '../x', 'a b'])
def test_save_bad_name_is_400(client, name):
    r = client.post('/api/maps/tiny/edit/save', json={'ops': [], 'new_name': name})
    assert r.status_code == 400


def test_save_bad_op_is_400_and_writes_nothing(client, maps_dir):
    r = client.post('/api/maps/tiny/edit/save',
                    json={'ops': [{'op': 'warp'}], 'new_name': 'never'})
    assert r.status_code == 400
    assert not list(maps_dir.glob('never*'))


def test_edit_needs_no_control(maps_dir):
    # File-only, like the pose routes: works without an X-Client-Id.
    c = TestClient(create_app(maps_dir))
    assert c.post('/api/maps/tiny/edit/save', json={'ops': [], 'new_name': 'free_copy'}).status_code == 201


def test_save_disk_error_is_500_with_message(client, monkeypatch):
    def boom(self, name, grid, meta):
        raise OSError('disk full')
    monkeypatch.setattr('map_studio.map_store.MapStore.save_new', boom)
    r = client.post('/api/maps/tiny/edit/save', json={'ops': [], 'new_name': 'nospace'})
    assert r.status_code == 500 and 'disk full' in r.json()['detail']


def test_save_pose_write_failure_says_map_was_saved(client, maps_dir, monkeypatch):
    put_pose(client, 'door', 1.0, 0.0, 0.0)

    def boom(self, map_name, poses):
        raise OSError('read-only')
    monkeypatch.setattr('map_studio.pose_store.PoseStore.write_new', boom)
    r = client.post('/api/maps/tiny/edit/save', json={'ops': [], 'new_name': 'half_saved'})
    assert r.status_code == 500 and 'was saved' in r.json()['detail']
    assert (maps_dir / 'half_saved.yaml').exists()


def test_broken_pose_file_does_not_block_preview_or_uncarried_save(client, maps_dir):
    (maps_dir / 'tiny.poses.yaml').write_text('poses: [1, 2]\n')
    r = client.post('/api/maps/tiny/edit/preview', json={'ops': [ROT90]})
    assert r.status_code == 200
    assert r.json()['poses'] == [] and r.json()['poses_error']
    r = client.post('/api/maps/tiny/edit/save',
                    json={'ops': [ROT90], 'new_name': 'a', 'carry_poses': True})
    assert r.status_code == 409
    r = client.post('/api/maps/tiny/edit/save',
                    json={'ops': [ROT90], 'new_name': 'a', 'carry_poses': False})
    assert r.status_code == 201


def test_preview_without_pose_problem_has_no_error(client):
    assert client.post('/api/maps/tiny/edit/preview', json={'ops': []}).json()['poses_error'] is None


def test_preview_restore_brings_the_source_back(client):
    ops = [{'op': 'rect', 'value': 'occupied', 'from': [0, 0], 'to': [3, 2]},
           {'op': 'restore', 'radius': 5, 'points': [[1, 1]]}]
    body = client.post('/api/maps/tiny/edit/preview', json={'ops': ops}).json()
    with Image.open(io.BytesIO(base64.b64decode(body['png']))) as img:
        assert set(img.getdata()) == {254}       # tiny is all free
