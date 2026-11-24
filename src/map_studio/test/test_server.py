import math

from fastapi.testclient import TestClient
import pytest

from map_studio.server import create_app


@pytest.fixture
def client(maps_dir):
    return TestClient(create_app(maps_dir))


def test_health(client, maps_dir):
    body = client.get('/api/health').json()
    assert body == {'ok': True, 'maps_dir': str(maps_dir.resolve())}


def test_serves_ui_when_built(maps_dir, tmp_path):
    web = tmp_path / 'web'
    web.mkdir()
    (web / 'index.html').write_text('<p>hello ui</p>')
    c = TestClient(create_app(maps_dir, web))
    assert 'hello ui' in c.get('/').text
    assert c.get('/api/health').status_code == 200


def test_hint_when_ui_missing(maps_dir, tmp_path):
    c = TestClient(create_app(maps_dir, tmp_path / 'nope'))
    assert 'no web UI build' in c.get('/').text


def test_list_and_get_map(client):
    assert [m['name'] for m in client.get('/api/maps').json()] == ['tiny']
    m = client.get('/api/maps/tiny').json()
    assert (m['width'], m['height'], m['resolution']) == (4, 3, 0.05)
    assert m['origin'] == [-1.0, -2.0, 0.0]


def test_map_list_includes_resume_availability(client, maps_dir):
    assert client.get('/api/maps').json()[0]['can_resume'] is False
    (maps_dir / 'tiny.posegraph').write_bytes(b'graph')
    (maps_dir / 'tiny.data').write_bytes(b'data')
    assert client.get('/api/maps').json()[0]['can_resume'] is True


def test_image_and_thumb_are_png(client):
    for kind in ('image', 'thumb'):
        r = client.get(f'/api/maps/tiny/{kind}.png')
        assert r.status_code == 200
        assert r.headers['content-type'] == 'image/png'
        assert r.content[:4] == b'\x89PNG'


@pytest.mark.parametrize('path', ['/api/maps/nope', '/api/maps/nope/poses',
                                  '/api/maps/nope/image.png'])
def test_unknown_map_404(client, path):
    assert client.get(path).status_code == 404


@pytest.mark.parametrize('name', ['a..b', 'x.poses', 'has%20space', '..%2Ftiny'])
def test_hostile_map_names(client, maps_dir, name):
    assert client.get(f'/api/maps/{name}').status_code in (400, 404)
    r = client.put(f'/api/maps/{name}/poses/k', json={'x': 0, 'y': 0, 'yaw': 0})
    assert r.status_code in (400, 404)
    assert sorted(p.name for p in maps_dir.iterdir()) == ['tiny.pgm', 'tiny.yaml']


def test_broken_map_is_422(client, maps_dir):
    (maps_dir / 'tiny.pgm').unlink()
    r = client.get('/api/maps/tiny')
    assert r.status_code == 422 and 'cannot read image' in r.json()['detail']


def test_truncated_image_is_422(client, maps_dir):
    (maps_dir / 'tiny.pgm').write_bytes(b'P5 4 3 255\n\x00\x00')
    for kind in ('image', 'thumb'):
        r = client.get(f'/api/maps/tiny/{kind}.png')
        assert r.status_code == 422, kind


def test_pose_crud(client):
    assert client.get('/api/maps/tiny/poses').json() == {'frame_id': 'map', 'poses': []}
    r = client.put('/api/maps/tiny/poses/kitchen', json={'x': 1, 'y': 2, 'yaw': 7.0})
    assert r.status_code == 200
    assert r.json()['name'] == 'kitchen'
    assert r.json()['yaw'] == pytest.approx(7.0 - 2 * math.pi)
    r = client.post('/api/maps/tiny/poses/kitchen/rename', json={'new_name': 'kitchen2'})
    assert r.status_code == 200 and r.json()['name'] == 'kitchen2'
    assert (r.json()['x'], r.json()['y']) == (1.0, 2.0)
    assert r.json()['yaw'] == pytest.approx(7.0 - 2 * math.pi, abs=1e-4)  # file stores 4 dp
    poses = client.get('/api/maps/tiny/poses').json()['poses']
    assert [p['name'] for p in poses] == ['kitchen2']
    assert client.delete('/api/maps/tiny/poses/kitchen2').status_code == 204
    assert client.get('/api/maps/tiny/poses').json()['poses'] == []


def test_pose_on_missing_map_writes_nothing(client, maps_dir):
    r = client.put('/api/maps/nope/poses/k', json={'x': 0, 'y': 0, 'yaw': 0})
    assert r.status_code == 404
    assert not (maps_dir / 'nope.poses.yaml').exists()


def test_bad_pose_inputs(client):
    assert client.put('/api/maps/tiny/poses/bad-name',
                      json={'x': 0, 'y': 0, 'yaw': 0}).status_code == 400
    assert client.put('/api/maps/tiny/poses/k',
                      json={'x': 'a', 'y': 0, 'yaw': 0}).status_code == 422
    assert client.put('/api/maps/tiny/poses/k', content='{"x": NaN, "y": 0, "yaw": 0}',
                      headers={'content-type': 'application/json'}).status_code in (400, 422)
    assert client.delete('/api/maps/tiny/poses/nope').status_code == 404


def test_rename_conflicts(client):
    for n in ('a', 'b'):
        client.put(f'/api/maps/tiny/poses/{n}', json={'x': 0, 'y': 0, 'yaw': 0})
    assert client.post('/api/maps/tiny/poses/a/rename', json={'new_name': 'b'}).status_code == 409
    assert client.post('/api/maps/tiny/poses/zz/rename', json={'new_name': 'c'}).status_code == 404
    assert client.post('/api/maps/tiny/poses/a/rename', json={'new_name': 'b-x'}).status_code == 400


def test_broken_pose_file_is_409_and_untouched(client, maps_dir):
    p = maps_dir / 'tiny.poses.yaml'
    p.write_text('poses: [1]\n')
    r = client.get('/api/maps/tiny/poses')
    assert r.status_code == 409 and 'poses must be a mapping' in r.json()['detail']
    assert client.put('/api/maps/tiny/poses/k', json={'x': 0, 'y': 0, 'yaw': 0}).status_code == 409
    assert p.read_text() == 'poses: [1]\n'


def test_code_endpoint(client):
    client.put('/api/maps/tiny/poses/kitchen', json={'x': 1, 'y': 2, 'yaw': 0})
    client.put('/api/maps/tiny/poses/door', json={'x': 0, 'y': 0, 'yaw': 0})
    body = client.get('/api/maps/tiny/code').json()
    assert body['imports'].startswith('from geometry_msgs.msg import')
    code = body['code']
    assert 'import' not in code
    assert code.startswith('POS_KITCHEN = PoseStamped(')
    assert 'POS_DOOR = PoseStamped(' in code
    one = client.get('/api/maps/tiny/code', params={'pose': 'door'}).json()['code']
    assert 'POS_DOOR' in one and 'POS_KITCHEN' not in one
    assert client.get('/api/maps/tiny/code', params={'pose': 'nope'}).status_code == 404


def test_put_create_conflicts_on_existing_but_plain_put_upserts(client):
    body = {'x': 1, 'y': 2, 'yaw': 0}
    url = '/api/maps/tiny/poses/door'
    assert client.put(url + '?create=true', json=body).status_code == 200
    r = client.put(url + '?create=true', json={'x': 9, 'y': 9, 'yaw': 0})
    assert r.status_code == 409
    assert "pose 'door' already exists" in r.json()['detail']
    poses = client.get('/api/maps/tiny/poses').json()['poses']
    assert (poses[0]['x'], poses[0]['y']) == (1.0, 2.0)
    assert client.put(url, json={'x': 9, 'y': 9, 'yaw': 0}).status_code == 200


def test_main_binds_localhost_only(maps_dir, monkeypatch):
    import map_studio.server as server
    calls = {}
    monkeypatch.setattr(server.uvicorn, 'run',
                        lambda app, **kw: calls.update(kw))
    server.main(['--maps-dir', str(maps_dir), '--port', '8099', '--no-ros'])
    assert calls == {'host': '127.0.0.1', 'port': 8099}


def test_main_default_port_is_9080(maps_dir, monkeypatch):
    import map_studio.server as server
    calls = {}
    monkeypatch.setattr(server.uvicorn, 'run',
                        lambda app, **kw: calls.update(kw))
    server.main(['--maps-dir', str(maps_dir), '--no-ros'])
    assert calls['port'] == 9080


def test_main_creates_project_maps_for_browser_only(tmp_path, monkeypatch):
    import map_studio.server as server

    workspace = tmp_path / 'project'
    workspace.mkdir()
    monkeypatch.setenv('TK27_SLAM_ROOT', str(workspace))
    monkeypatch.delenv('MAP_STUDIO_MAPS_DIR', raising=False)
    calls = {}
    monkeypatch.setattr(server.uvicorn, 'run', lambda app, **kw: calls.update(app=app))
    server.main(['--no-ros', '--robot-config', str(workspace / 'missing.yaml')])
    maps_dir = workspace / 'data' / 'maps'
    assert maps_dir.is_dir()
    assert TestClient(calls['app']).get('/api/health').json()['maps_dir'] == str(maps_dir)


@pytest.mark.parametrize('source', ['arg', 'env'])
def test_main_rejects_missing_explicit_maps_dir(tmp_path, monkeypatch, source):
    import map_studio.server as server

    path = tmp_path / 'missing maps'
    argv = ['--no-ros']
    if source == 'arg':
        argv.extend(['--maps-dir', str(path)])
    else:
        monkeypatch.setenv('MAP_STUDIO_MAPS_DIR', str(path))
    with pytest.raises(SystemExit) as error:
        server.main(argv)
    assert error.value.code == 2
    assert not path.exists()


def test_main_has_no_host_option(maps_dir):
    import map_studio.server as server
    with pytest.raises(SystemExit):
        server.main(['--maps-dir', str(maps_dir), '--host', '0.0.0.0', '--no-ros'])
