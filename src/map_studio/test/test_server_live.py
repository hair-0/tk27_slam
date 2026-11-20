import pytest
from fastapi.testclient import TestClient

from fake_ros import FakeRosIO
from test_procs import fake, wait_for

from map_studio.procs import ProcessManager, profile_commands
from map_studio.server import create_app

MAPPING = {'mode': 'mapping', 'target': 'sim'}


def checked_fake(maps_dir):
    """Validate like the real profiles (400s), then run a fake launch instead."""
    run = fake('normal')
    return lambda profile: (profile_commands(profile, maps_dir), run(profile))[1]


@pytest.fixture
def rig(maps_dir):
    ros = FakeRosIO()
    pm = ProcessManager(checked_fake(maps_dir), int_timeout=2)
    yield TestClient(create_app(maps_dir, ros=ros, procs=pm)), ros, pm
    pm.shutdown(timeout_scale=0.1)


def hello(ws):
    msg = ws.receive_json()
    assert msg['type'] == 'hello'
    return msg['client_id']


def next_state(ws, pred=lambda s: True, limit=50):
    """The next state message matching pred (earlier ones may be stale)."""
    for _ in range(limit):
        msg = ws.receive_json()
        if msg['type'] == 'state' and pred(msg):
            return msg
    raise AssertionError('no matching state message')


def H(cid):
    return {'X-Client-Id': cid}


def test_system(rig):
    client, _, _ = rig
    body = client.get('/api/system').json()
    assert body['ros'] is True
    assert body['can0'] in ('up', 'down', 'missing', 'unknown')


def test_first_tab_gets_control(rig):
    client, _, _ = rig
    with client.websocket_connect('/api/ws') as ws1:
        hello(ws1)
        s1 = next_state(ws1)
        assert s1['control'] is True and s1['proc']['state'] == 'idle'
        assert s1['ros']['nav']['state'] == 'idle'
        with client.websocket_connect('/api/ws') as ws2:
            hello(ws2)
            s2 = next_state(ws2)
            assert s2['control'] is False and s2['controlled'] is True


def test_start_requires_control(rig):
    client, _, _ = rig
    assert client.post('/api/procs/start', json=MAPPING).status_code == 423
    with client.websocket_connect('/api/ws') as ws:
        hello(ws)
        r = client.post('/api/procs/start', json=MAPPING, headers=H('someone-else'))
        assert r.status_code == 423
        assert 'another tab' in r.json()['detail']


def test_start_and_stop_profile(rig):
    client, ros, pm = rig
    with client.websocket_connect('/api/ws') as ws:
        cid = hello(ws)
        r = client.post('/api/procs/start', json=MAPPING, headers=H(cid))
        assert r.status_code == 200 and r.json()['state'] == 'running'
        assert ('begin_profile', True) in ros.calls
        assert client.post('/api/procs/start', json=MAPPING, headers=H(cid)).status_code == 409
        assert client.post('/api/procs/stop', headers=H(cid)).status_code == 200
        assert ('stop',) in ros.calls
        assert wait_for(lambda: pm.status()['state'] == 'idle')


def test_start_resume_mapping(held, maps_dir):
    client, ros, _, cid = held
    for suffix in ('.posegraph', '.data'):
        (maps_dir / f'tiny{suffix}').write_bytes(b'fixture')
    pose = {'x': 1.0, 'y': 2.0, 'yaw': 0.5}
    result = client.post('/api/procs/start',
                         json={**MAPPING, 'map_name': 'tiny', 'start_pose': pose}, headers=H(cid))
    assert result.status_code == 200
    assert result.json()['profile']['start_pose'] == pose
    assert ('begin_profile', True) in ros.calls


def test_bad_profile_is_400(rig):
    client, ros, pm = rig
    with client.websocket_connect('/api/ws') as ws:
        cid = hello(ws)
        r = client.post('/api/procs/start', json={**MAPPING, 'odom': 'warp'}, headers=H(cid))
        assert r.status_code == 400 and 'odom' in r.json()['detail']
    assert pm.status()['state'] == 'idle'
    assert not any(c[0] == 'begin_profile' for c in ros.calls)


def test_log_is_streamed(rig):
    client, _, _ = rig
    with client.websocket_connect('/api/ws') as ws:
        cid = hello(ws)
        client.post('/api/procs/start', json=MAPPING, headers=H(cid))
        lines = []
        for _ in range(60):
            msg = ws.receive_json()
            if msg['type'] == 'log':
                lines += msg['lines']
            if '[fake_launch] ready' in lines:
                break
        assert '[fake_launch] ready' in lines


def test_drive_only_from_holder(rig):
    client, ros, _ = rig
    with client.websocket_connect('/api/ws') as ws1, client.websocket_connect('/api/ws') as ws2:
        hello(ws1)
        hello(ws2)
        ws2.send_json({'type': 'drive', 'vx': 0.11, 'wz': 0.0})
        ws1.send_json({'type': 'drive', 'vx': 9.0, 'wz': 0.0})
        assert wait_for(lambda: ('drive', 0.5, 0.0) in ros.calls)   # clamped
        assert ('drive', 0.11, 0.0) not in ros.calls


def test_bad_messages_are_ignored(rig):
    client, ros, _ = rig
    with client.websocket_connect('/api/ws') as ws:
        hello(ws)
        ws.send_text('not json')
        ws.send_json(['drive'])
        ws.send_json({'type': 'drive', 'vx': 'fast', 'wz': None})
        ws.send_json({'type': 'drive', 'vx': True, 'wz': 0})
        ws.send_json({'type': 'drive', 'vx': 0.1, 'wz': 0.0})
        assert wait_for(lambda: ('drive', 0.1, 0.0) in ros.calls)
        assert sum(1 for c in ros.calls if c[0] == 'drive') == 1


def test_take_control_stops_robot(rig):
    client, ros, _ = rig
    app_control = client.app.state.control
    with client.websocket_connect('/api/ws') as ws1, client.websocket_connect('/api/ws') as ws2:
        hello(ws1)
        cid2 = hello(ws2)
        ws2.send_json({'type': 'take_control'})
        assert wait_for(lambda: app_control.holder == cid2)
        assert ('stop',) in ros.calls
        next_state(ws1, lambda s: s['control'] is False)


def test_ws_disconnect_stops_robot(rig):
    client, ros, _ = rig
    with client.websocket_connect('/api/ws') as ws:
        hello(ws)
        ws.send_json({'type': 'drive', 'vx': 0.2, 'wz': 0.0})
        assert wait_for(lambda: ('drive', 0.2, 0.0) in ros.calls)
    assert wait_for(lambda: client.app.state.control.holder is None)
    assert ros.calls[-1] == ('stop',)


def test_stop_all_needs_no_control(rig):
    client, ros, pm = rig
    with client.websocket_connect('/api/ws') as ws:
        cid = hello(ws)
        client.post('/api/procs/start', json=MAPPING, headers=H(cid))
    r = client.post('/api/stop_all')
    assert r.status_code == 200
    assert ('stop',) in ros.calls and ('cancel_nav',) in ros.calls
    assert wait_for(lambda: pm.status()['state'] == 'idle')


def test_without_ros(maps_dir):
    client = TestClient(create_app(maps_dir))
    assert client.get('/api/system').json()['ros'] is False
    assert client.post('/api/stop_all').status_code == 200
    with client.websocket_connect('/api/ws') as ws:
        hello(ws)
        ws.send_json({'type': 'drive', 'vx': 0.1, 'wz': 0.0})
        assert next_state(ws)['ros'] is None


def test_lifespan_shutdown_stops_everything(maps_dir):
    ros = FakeRosIO()
    pm = ProcessManager(checked_fake(maps_dir), int_timeout=2)
    with TestClient(create_app(maps_dir, ros=ros, procs=pm)) as client:
        with client.websocket_connect('/api/ws') as ws:
            cid = hello(ws)
            client.post('/api/procs/start', json=MAPPING, headers=H(cid))
    assert pm.status()['state'] == 'idle'
    assert ros.calls[-1] == ('shutdown',)


import math

from map_studio.pose_store import make_pose
from map_studio.ros_convert import LiveMap
from map_studio.procs import profile_commands


def start(client, cid, **profile):
    r = client.post('/api/procs/start', json=profile, headers=H(cid))
    assert r.status_code == 200, r.text


@pytest.fixture
def held(rig):
    """rig plus an open WebSocket that holds control."""
    client, ros, pm = rig
    with client.websocket_connect('/api/ws') as ws:
        yield client, ros, pm, hello(ws)


def test_live_map_endpoints(held):
    client, ros, _, _ = held
    assert client.get('/api/live/map').status_code == 404
    ros.live = LiveMap(3, 2, 1, 0.05, (0.0, 0.0, 0.0), b'\x89PNG fake')
    assert client.get('/api/live/map').json()['mtime'] == 3
    r = client.get('/api/live/map.png')
    assert r.content == b'\x89PNG fake' and r.headers['cache-control'] == 'no-store'


def test_live_map_without_ros_is_503(maps_dir):
    assert TestClient(create_app(maps_dir)).get('/api/live/map').status_code == 503


def test_save_map(held, maps_dir):
    client, ros, _, cid = held
    start(client, cid, **MAPPING)
    r = client.post('/api/live/save', json={'name': 'lab_1009'}, headers=H(cid))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body['map']['name'] == 'lab_1009' and body['posegraph'] is True and body['warning'] is None
    base = str((maps_dir / 'lab_1009').resolve())
    assert ('save_map', base) in ros.calls and ('save_posegraph', base) in ros.calls
    assert (maps_dir / 'lab_1009.posegraph').exists()
    assert 'lab_1009' in [m['name'] for m in client.get('/api/maps').json()]


def test_save_needs_control_and_mapping(held):
    client, _, _, cid = held
    assert client.post('/api/live/save', json={'name': 'x1'}).status_code == 423
    r = client.post('/api/live/save', json={'name': 'x1'}, headers=H(cid))
    assert r.status_code == 409 and 'mapping' in r.json()['detail']


@pytest.mark.parametrize('ext', ['.yaml', '.pgm', '.posegraph', '.data', '.poses.yaml'])
def test_save_refuses_any_existing_sibling(held, maps_dir, ext):
    client, ros, _, cid = held
    start(client, cid, **MAPPING)
    (maps_dir / f'taken{ext}').write_text('x')
    r = client.post('/api/live/save', json={'name': 'taken'}, headers=H(cid))
    assert r.status_code == 409 and 'already exists' in r.json()['detail']
    assert not any(c[0].startswith('save') for c in ros.calls)
    assert (maps_dir / f'taken{ext}').read_text() == 'x'


@pytest.mark.parametrize('name', ['../up', 'a b', 'x.poses', ''])
def test_save_bad_name_is_400(held, name):
    client, ros, _, cid = held
    start(client, cid, **MAPPING)
    assert client.post('/api/live/save', json={'name': name}, headers=H(cid)).status_code == 400


def test_save_map_saver_failure_is_502(held):
    client, ros, _, cid = held
    start(client, cid, **MAPPING)
    ros.save_error = 'map_saver is not running (no /map_saver/save_map service)'
    r = client.post('/api/live/save', json={'name': 'm2'}, headers=H(cid))
    assert r.status_code == 502 and 'map_saver' in r.json()['detail']


def test_save_posegraph_failure_is_a_warning(held, maps_dir):
    client, ros, _, cid = held
    start(client, cid, **MAPPING)
    ros.posegraph_error = 'slam_toolbox could not write the posegraph (code 255)'
    body = client.post('/api/live/save', json={'name': 'm3'}, headers=H(cid)).json()
    assert body['posegraph'] is False and 'posegraph' in body['warning']
    assert (maps_dir / 'm3.yaml').exists()


LOCALIZE = {'mode': 'localize', 'target': 'sim', 'map_name': 'tiny'}


def test_initial_pose_and_goal_need_localize(held):
    client, ros, _, cid = held
    pose = {'x': 1.0, 'y': 2.0, 'yaw': 0.5}
    assert client.post('/api/nav/initial_pose', json=pose, headers=H(cid)).status_code == 409
    start(client, cid, **LOCALIZE)
    assert client.post('/api/nav/initial_pose', json=pose).status_code == 423
    assert client.post('/api/nav/initial_pose', json=pose, headers=H(cid)).status_code == 200
    r = client.post('/api/nav/goal', json=pose, headers=H(cid))
    assert r.status_code == 200 and r.json()['state'] == 'active'
    assert [c[0] for c in ros.calls if c[0] in ('initial_pose', 'navigate_to')] == ['initial_pose', 'navigate_to']


def test_goal_when_nav2_down_is_503(held):
    client, ros, _, cid = held
    start(client, cid, **LOCALIZE)
    ros.nav_error = 'nav2 is not running (no navigate_to_pose action)'
    r = client.post('/api/nav/goal', json={'x': 0, 'y': 0, 'yaw': 0}, headers=H(cid))
    assert r.status_code == 503 and 'nav2' in r.json()['detail']


def test_cancel_needs_no_control(held):
    client, ros, _, _ = held
    assert client.post('/api/nav/cancel').status_code == 200
    assert ('cancel_nav',) in ros.calls


def test_nonfinite_pose_is_400(held):
    client, _, _, cid = held
    start(client, cid, **LOCALIZE)
    r = client.post('/api/nav/goal', json={'x': 'nan', 'y': 0, 'yaw': 0}, headers=H(cid))
    assert r.status_code in (400, 422)


def test_mark_robot_here(held, maps_dir):
    client, ros, _, cid = held
    start(client, cid, **LOCALIZE)
    ros.robot = make_pose(1.25, -0.5, math.pi / 2)
    r = client.post('/api/maps/tiny/poses/door/from_robot?create=true')
    assert r.status_code == 200
    assert r.json() == {'name': 'door', 'x': 1.25, 'y': -0.5, 'yaw': pytest.approx(math.pi / 2)}
    names = [p['name'] for p in client.get('/api/maps/tiny/poses').json()['poses']]
    assert names == ['door']
    again = client.post('/api/maps/tiny/poses/door/from_robot?create=true')
    assert again.status_code == 409


def test_from_robot_requires_localize_on_same_map(held, maps_dir):
    from map_fixtures import write_map
    write_map(maps_dir, 'other')
    client, ros, _, cid = held
    ros.robot = make_pose(0, 0, 0)
    r = client.post('/api/maps/tiny/poses/p1/from_robot')
    assert r.status_code == 409 and 'Localize' in r.json()['detail']
    start(client, cid, mode='localize', target='sim', map_name='other')
    r = client.post('/api/maps/tiny/poses/p1/from_robot')
    assert r.status_code == 409 and "'other'" in r.json()['detail']
    assert not (maps_dir / 'tiny.poses.yaml').exists()


def test_from_robot_without_tf_is_409(held, maps_dir):
    client, ros, _, cid = held
    start(client, cid, **LOCALIZE)
    r = client.post('/api/maps/tiny/poses/p1/from_robot')
    assert r.status_code == 409 and 'initial pose' in r.json()['detail']
    assert not (maps_dir / 'tiny.poses.yaml').exists()


def test_main_wires_ros(maps_dir, monkeypatch):
    import sys
    import types
    import map_studio.server as server
    made = []
    fake_mod = types.ModuleType('map_studio.ros_io')
    fake_mod.RealRosIO = lambda: made.append(FakeRosIO()) or made[-1]
    monkeypatch.setitem(sys.modules, 'map_studio.ros_io', fake_mod)
    calls = {}
    monkeypatch.setattr(server.uvicorn, 'run', lambda app, **kw: calls.update(kw, app=app))
    server.main(['--maps-dir', str(maps_dir), '--port', '8099'])
    assert len(made) == 1
    assert calls['host'] == '127.0.0.1'
    assert TestClient(calls['app']).get('/api/system').json()['ros'] is True


def test_main_no_ros(maps_dir, monkeypatch):
    import map_studio.server as server
    calls = {}
    monkeypatch.setattr(server.uvicorn, 'run', lambda app, **kw: calls.update(kw, app=app))
    server.main(['--maps-dir', str(maps_dir), '--no-ros'])
    assert TestClient(calls['app']).get('/api/system').json()['ros'] is False


from starlette.websockets import WebSocketDisconnect

from map_studio.server import origin_allowed


@pytest.mark.parametrize('origin, host, ok', [
    (None, 'localhost:8080', True),                         # curl / scripts
    ('http://localhost:8080', 'localhost:8080', True),
    ('http://127.0.0.1:8080', '127.0.0.1:8080', True),
    ('http://[::1]:8080', '[::1]:8080', True),
    ('http://localhost:5173', 'localhost:5173', True),      # vite dev proxy keeps Host
    ('http://evil.example', 'localhost:8080', False),       # another website
    ('http://localhost:9999', 'localhost:8080', False),     # another local app
    ('http://evil.example:8080', 'evil.example:8080', False),  # DNS rebinding
    ('null', 'localhost:8080', False),
    ('http://localhost:8080', None, False),
])
def test_origin_allowed(origin, host, ok):
    assert origin_allowed(origin, host) is ok


def test_ws_refuses_foreign_origin(rig):
    client, ros, _ = rig
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect('/api/ws', headers={'origin': 'http://evil.example'}) as ws:
            ws.receive_json()
    assert client.app.state.control.holder is None


def test_ws_accepts_own_origin(maps_dir):
    client = TestClient(create_app(maps_dir, ros=FakeRosIO()))
    # websocket_connect hardcodes ws://testserver and ignores base_url, so set Host ourselves.
    with client.websocket_connect(
            '/api/ws', headers={'origin': 'http://localhost:8080', 'host': 'localhost:8080'}) as ws:
        hello(ws)


def test_http_refuses_foreign_origin(rig):
    client, ros, _ = rig
    r = client.post('/api/stop_all', headers={'origin': 'http://evil.example'})
    assert r.status_code == 403
    assert ros.calls == []


def test_http_refuses_dns_rebinding(maps_dir):
    client = TestClient(create_app(maps_dir), base_url='http://evil.example:8080')
    r = client.get('/api/maps', headers={'origin': 'http://evil.example:8080'})
    assert r.status_code == 403


def test_stop_all_stops_launches_even_if_ros_fails(rig):
    client, ros, pm = rig
    with client.websocket_connect('/api/ws') as ws:
        cid = hello(ws)
        client.post('/api/procs/start', json=MAPPING, headers=H(cid))
        ros.stop_error = 'publisher gone'
        r = client.post('/api/stop_all')
        assert r.status_code == 500 and 'publisher gone' in r.json()['detail']
        assert ('cancel_nav',) in ros.calls            # still attempted
        assert wait_for(lambda: pm.status()['state'] == 'idle')
        client.post('/api/procs/start', json=MAPPING, headers=H(cid))
        r = client.post('/api/procs/stop', headers=H(cid))
        assert r.status_code == 500
        assert wait_for(lambda: pm.status()['state'] == 'idle')
        ros.stop_error = None        # let the WebSocket's own stop on close succeed


def test_lifespan_shuts_ros_down_even_if_procs_fail(maps_dir):
    class BadProcs:
        def shutdown(self):
            raise RuntimeError('stuck')
    ros = FakeRosIO()
    with pytest.raises(Exception):      # starlette re-raises the shutdown error
        with TestClient(create_app(maps_dir, ros=ros, procs=BadProcs())):
            pass
    assert ('shutdown',) in ros.calls
