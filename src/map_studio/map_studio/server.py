"""Map Studio HTTP server: REST over the map and pose stores, plus the web UI."""
import argparse
import asyncio
import atexit
import base64
import contextlib
import io
import json
import os
from pathlib import Path
import secrets
import sys
import time
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, Header, HTTPException, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import uvicorn

from .names import check_map_name
from .map_edit import apply_ops, carry_pose
from .map_store import BadMapFile, MapExists, MapNotFound, MapStore
from .pose_store import PoseExists, PoseFileError, PoseStore, make_pose
from .poses import CODE_IMPORTS, FRAME_ID, default_maps_dir, pose_code
from .procs import Busy, Profile, ProcessManager, can_state, profile_commands
from .ros_convert import RosError
from .safety import ControlLock, NotInControl

# A saved map owns all of these; saving refuses if any exists.
MAP_SIBLINGS = ('.yaml', '.pgm', '.posegraph', '.data', '.poses.yaml')

LOCAL_HOSTNAMES = ('localhost', '127.0.0.1', '::1')


def origin_allowed(origin, host):
    """Browser requests carry Origin; they must come from this server's own page,
    addressed by a local name. That refuses other websites (browsers apply no
    CORS to WebSockets, and simple POSTs need no preflight) and DNS rebinding.
    Requests without Origin (curl, scripts on the robot) are already local."""
    if origin is None:
        return True
    if not host:
        return False
    o = urlsplit(origin)
    if o.scheme not in ('http', 'https') or o.netloc.lower() != host.lower():
        return False
    return urlsplit('//' + host).hostname in LOCAL_HOSTNAMES


STATE_PERIOD = 0.2   # s between WebSocket state messages


class PoseIn(BaseModel):
    x: float
    y: float
    yaw: float


class NameIn(BaseModel):
    name: str


class ProfileIn(BaseModel):
    mode: str
    target: str
    odom: str | None = None
    map_name: str | None = None
    start_pose: PoseIn | None = None


class RenameIn(BaseModel):
    new_name: str


class EditIn(BaseModel):
    ops: list


class EditSaveIn(BaseModel):
    ops: list
    new_name: str
    carry_poses: bool = True


def _pose_json(name, p):
    return {'name': name, 'x': p.x, 'y': p.y, 'yaw': p.yaw}


def create_app(maps_dir, web_dir=None, ros=None, procs=None, mid360_config=None) -> FastAPI:
    maps_dir = Path(maps_dir)
    maps = MapStore(maps_dir)
    poses = PoseStore(maps_dir)
    control = ControlLock()
    if procs is None:
        procs = ProcessManager(lambda profile: profile_commands(profile, maps_dir, mid360_config))

    @contextlib.asynccontextmanager
    async def lifespan(app):
        yield
        try:
            procs.shutdown()
        finally:
            if ros is not None:
                ros.shutdown()

    app = FastAPI(title='Map Studio', lifespan=lifespan)
    app.state.control = control       # for tests

    @app.middleware('http')
    async def same_origin_only(request, call_next):
        if not origin_allowed(request.headers.get('origin'), request.headers.get('host')):
            return PlainTextResponse('cross-origin request refused', status_code=403)
        return await call_next(request)

    def map_call(name, fn):
        try:
            return fn(name)
        except MapNotFound:
            raise HTTPException(404, f'no map {name!r}')
        except BadMapFile as e:
            raise HTTPException(422, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))

    def map_info(name):
        return map_call(name, maps.info)

    def map_poses(name):
        map_info(name)  # 400/404/422 before touching the pose file
        try:
            return poses.load(name)
        except PoseFileError as e:
            raise HTTPException(409, str(e))

    @app.get('/api/health')
    def health():
        return {'ok': True, 'maps_dir': str(maps_dir.resolve())}

    @app.get('/api/maps')
    def list_maps():
        return [{**i.to_json(), 'can_resume': maps.can_resume(i.name)} for i in maps.list()]

    @app.get('/api/maps/{name}')
    def get_map(name: str):
        return map_info(name).to_json()

    @app.get('/api/maps/{name}/image.png')
    def get_image(name: str):
        return Response(map_call(name, maps.png), media_type='image/png')

    @app.get('/api/maps/{name}/thumb.png')
    def get_thumb(name: str):
        return Response(map_call(name, maps.thumbnail), media_type='image/png')

    @app.get('/api/maps/{name}/poses')
    def get_poses(name: str):
        return {'frame_id': FRAME_ID,
                'poses': [_pose_json(n, p) for n, p in map_poses(name).items()]}

    @app.put('/api/maps/{name}/poses/{pose}')
    def put_pose(name: str, pose: str, body: PoseIn, create: bool = False):
        map_poses(name)
        try:
            p = make_pose(body.x, body.y, body.yaw)
            poses.put(name, pose, p, create=create)
        except (PoseExists, PoseFileError) as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return _pose_json(pose, p)

    @app.delete('/api/maps/{name}/poses/{pose}', status_code=204)
    def delete_pose(name: str, pose: str):
        map_poses(name)
        try:
            poses.delete(name, pose)
        except KeyError:
            raise HTTPException(404, f'no pose {pose!r}')
        except PoseFileError as e:
            raise HTTPException(409, str(e))
        return Response(status_code=204)

    @app.post('/api/maps/{name}/poses/{pose}/rename')
    def rename_pose(name: str, pose: str, body: RenameIn):
        selected = map_poses(name)
        if pose not in selected:
            raise HTTPException(404, f'no pose {pose!r}')
        try:
            poses.rename(name, pose, body.new_name)
        except KeyError:
            raise HTTPException(404, f'no pose {pose!r}')
        except (PoseExists, PoseFileError) as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        # A rename keeps the pose, so answer from the copy read above rather
        # than re-reading the file, which may have changed since.
        return _pose_json(body.new_name, selected[pose])

    @app.get('/api/maps/{name}/code')
    def get_code(name: str, pose: str | None = None):
        selected = map_poses(name)
        if pose is not None:
            if pose not in selected:
                raise HTTPException(404, f'no pose {pose!r}')
            selected = {pose: selected[pose]}
        body = '\n'.join(pose_code(n, p) for n, p in selected.items())
        return {'imports': CODE_IMPORTS, 'code': body}

    def edited(name, ops):
        """The source map with the ops applied, and its yaml meta (spec §5.3)."""
        try:
            grid, meta = maps.load_for_edit(name)
            return apply_ops(grid, ops), meta
        except MapNotFound:
            raise HTTPException(404, f'no map {name!r}')
        except BadMapFile as e:
            raise HTTPException(422, str(e))
        except ValueError as e:         # EditError, bad map name
            raise HTTPException(400, str(e))

    def carried(name, ops):
        out = {}
        for n, p in map_poses(name).items():
            x, y, yaw = carry_pose(p.x, p.y, p.yaw, ops)
            out[n] = make_pose(x, y, yaw)
        return out

    def preview_poses(name, ops):
        """(carried poses, error text or None). A broken pose file only blocks carrying."""
        try:
            source = poses.load(name)
        except PoseFileError as e:
            return {}, str(e)
        out = {}
        for n, p in source.items():
            x, y, yaw = carry_pose(p.x, p.y, p.yaw, ops)
            out[n] = make_pose(x, y, yaw)
        return out, None

    def grid_meta(name, grid):
        w, h = grid.image.size
        return {'name': name, 'width': w, 'height': h, 'resolution': grid.resolution,
                'origin': list(grid.origin), 'mtime': 0}

    @app.post('/api/maps/{name}/edit/preview')
    def edit_preview(name: str, body: EditIn):
        grid, _ = edited(name, body.ops)
        buf = io.BytesIO()
        grid.image.save(buf, format='PNG')
        moved, poses_error = preview_poses(name, body.ops)
        return {'meta': grid_meta(name, grid),
                'png': base64.b64encode(buf.getvalue()).decode('ascii'),
                'poses': [_pose_json(n, p) for n, p in moved.items()],
                'poses_error': poses_error}

    @app.post('/api/maps/{name}/edit/save', status_code=201)
    def edit_save(name: str, body: EditSaveIn):
        try:
            check_map_name(body.new_name)
        except ValueError as e:
            raise HTTPException(400, str(e))
        taken = [body.new_name + ext for ext in MAP_SIBLINGS
                 if (maps_dir / (body.new_name + ext)).exists()]
        if taken:
            raise HTTPException(409, f'{body.new_name!r} already exists ({", ".join(taken)}); '
                                     'choose another name')
        grid, meta = edited(name, body.ops)
        new_poses = carried(name, body.ops) if body.carry_poses else {}
        try:
            info = maps.save_new(body.new_name, grid, meta)
        except MapExists as e:
            raise HTTPException(409, str(e))
        except BadMapFile as e:
            raise HTTPException(500, f'{body.new_name!r} was written but cannot be read back: {e}')
        except OSError as e:
            raise HTTPException(500, f'could not write {body.new_name!r}: {e}')
        if new_poses:
            try:
                poses.write_new(body.new_name, new_poses)
            except PoseExists as e:
                raise HTTPException(409, f'map saved, but its poses were not: {e}')
            except (PoseFileError, OSError) as e:
                raise HTTPException(500, f'map {body.new_name!r} was saved, but its poses were not: {e}')
        return {'map': info.to_json(), 'poses': len(new_poses)}

    def need_ros():
        if ros is None:
            raise HTTPException(503, 'this server runs without ROS (--no-ros)')
        return ros

    def need_control(x_client_id: str | None = Header(default=None)):
        try:
            control.check(x_client_id)
        except NotInControl as e:
            raise HTTPException(423, str(e))

    @app.get('/api/system')
    def system():
        return {'ros': ros is not None, 'can0': can_state()}

    @app.get('/api/procs')
    def proc_status():
        return procs.status()

    @app.post('/api/procs/start', dependencies=[Depends(need_control)])
    def proc_start(body: ProfileIn):
        need_ros()
        start_pose = pose_or_400(body.start_pose) if body.start_pose is not None else None
        profile = Profile(body.mode, body.target, body.odom, body.map_name, start_pose)
        try:
            status = procs.start(profile)
        except Busy as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        if ros is not None:
            ros.begin_profile(sim=profile.target == 'sim')
        return status

    def stop_everything(*ros_steps):
        """Run each ROS step, then always stop the launches; report ROS failures after."""
        errors = []
        for step in ros_steps:
            try:
                step()
            except Exception as e:      # noqa: BLE001 -- the panic button must not stop early
                errors.append(f'{step.__name__}: {e}')
        status = procs.stop()
        if errors:
            raise HTTPException(500, 'stopped the launches, but ' + '; '.join(errors))
        return status

    @app.post('/api/procs/stop', dependencies=[Depends(need_control)])
    def proc_stop():
        return stop_everything(*([ros.stop_driving] if ros is not None else []))

    @app.post('/api/stop_all')
    def stop_all():
        # Deliberately no control check: anyone may stop the robot.
        return stop_everything(*([ros.stop_driving, ros.cancel_nav] if ros is not None else []))

    def state_message(cid):
        return {'type': 'state', 'time': time.time(),
                'control': control.holder == cid, 'controlled': control.holder is not None,
                'proc': procs.status(), 'ros': ros.snapshot() if ros is not None else None}

    def on_message(cid, msg):
        if not isinstance(msg, dict):
            return
        kind = msg.get('type')
        if kind == 'take_control':
            if control.take(cid) != cid and ros is not None:
                ros.stop_driving()
            return
        if control.holder != cid or ros is None:
            return
        if kind == 'drive':
            vx, wz = msg.get('vx'), msg.get('wz')
            if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (vx, wz)):
                ros.drive(float(vx), float(wz))
        elif kind == 'stop':
            ros.stop_driving()

    async def read_messages(sock, cid):
        while True:
            try:
                text = await sock.receive_text()
            except (WebSocketDisconnect, RuntimeError):
                return
            except KeyError:        # a binary frame
                continue
            try:
                on_message(cid, json.loads(text))
            except ValueError:      # not JSON
                continue

    @app.websocket('/api/ws')
    async def live(sock: WebSocket):
        if not origin_allowed(sock.headers.get('origin'), sock.headers.get('host')):
            await sock.close(code=1008)        # policy violation; never accepted
            return
        await sock.accept()
        cid = secrets.token_hex(8)
        control.claim(cid)
        reader = None
        seq = 0
        try:
            await sock.send_json({'type': 'hello', 'client_id': cid})
            reader = asyncio.create_task(read_messages(sock, cid))
            while not reader.done():
                await sock.send_json(state_message(cid))
                lines = procs.log_since(seq)
                if lines:
                    seq = lines[-1][0]
                    await sock.send_json({'type': 'log', 'lines': [t for _, t in lines]})
                await asyncio.wait({reader}, timeout=STATE_PERIOD)
        except (WebSocketDisconnect, RuntimeError):
            pass                    # RuntimeError: sending after the client left
        finally:
            if reader is not None:
                reader.cancel()
            if control.release(cid) and ros is not None:
                ros.stop_driving()

    def require_running(mode, map_name=None):
        profile = procs.profile
        running = procs.status()['state'] == 'running' and profile is not None
        if not running or profile.mode != mode:
            raise HTTPException(409, 'start mapping first' if mode == 'mapping'
                                else 'start Localize first')
        if map_name is not None and profile.map_name != map_name:
            raise HTTPException(409, f'Localize is running on map {profile.map_name!r}, '
                                     f'not {map_name!r}')

    def pose_or_400(body):
        try:
            return make_pose(body.x, body.y, body.yaw)
        except ValueError as e:
            raise HTTPException(400, str(e))

    def current_live_map():
        m = need_ros().live_map()
        if m is None:
            raise HTTPException(404, 'no /map received yet')
        return m

    @app.get('/api/live/map')
    def live_map_meta():
        return current_live_map().meta()

    @app.get('/api/live/map.png')
    def live_map_png():
        return Response(current_live_map().png, media_type='image/png',
                        headers={'Cache-Control': 'no-store'})

    @app.post('/api/live/save', dependencies=[Depends(need_control)])
    def save_live_map(body: NameIn):
        r = need_ros()
        try:
            check_map_name(body.name)
        except ValueError as e:
            raise HTTPException(400, str(e))
        require_running('mapping')
        taken = [body.name + ext for ext in MAP_SIBLINGS if (maps_dir / (body.name + ext)).exists()]
        if taken:
            raise HTTPException(409, f'{body.name!r} already exists ({", ".join(taken)}); '
                                     'choose another name')
        base = (maps_dir / body.name).resolve()
        try:
            r.save_map(base)
        except RosError as e:
            raise HTTPException(502, str(e))
        try:
            info = maps.info(body.name)
        except (MapNotFound, BadMapFile) as e:
            raise HTTPException(502, f'map_saver wrote an unreadable map: {e}')
        warning = None
        try:
            r.save_posegraph(base)
        except RosError as e:
            warning = f'Map saved, but the posegraph was not: {e}'
        return {'map': info.to_json(), 'posegraph': warning is None, 'warning': warning}

    @app.post('/api/nav/initial_pose', dependencies=[Depends(need_control)])
    def initial_pose(body: PoseIn):
        r = need_ros()
        require_running('localize')
        pose = pose_or_400(body)
        r.set_initial_pose(pose)
        return {'x': pose.x, 'y': pose.y, 'yaw': pose.yaw}

    @app.post('/api/nav/goal', dependencies=[Depends(need_control)])
    def nav_goal(body: PoseIn):
        r = need_ros()
        require_running('localize')
        pose = pose_or_400(body)
        try:
            r.navigate_to(pose)
        except RosError as e:
            raise HTTPException(503, str(e))
        return r.snapshot()['nav']

    @app.post('/api/nav/cancel')
    def nav_cancel():
        need_ros().cancel_nav()
        return {'ok': True}

    @app.post('/api/maps/{name}/poses/{pose}/from_robot')
    def pose_from_robot(name: str, pose: str, create: bool = False):
        r = need_ros()
        map_poses(name)                      # 400/404/422/409 like PUT
        require_running('localize', name)
        p = r.robot_pose()
        if p is None:
            raise HTTPException(409, 'robot pose unknown: no map → base_link transform yet '
                                     '(set the initial pose first)')
        try:
            poses.put(name, pose, p, create=create)
        except (PoseExists, PoseFileError) as e:
            raise HTTPException(409, str(e))
        except ValueError as e:
            raise HTTPException(400, str(e))
        return _pose_json(pose, p)

    _mount_ui(app, web_dir)
    return app


def _mount_ui(app, web_dir):
    # Mounted last so every /api route above wins.
    if web_dir is not None and (Path(web_dir) / 'index.html').is_file():
        app.mount('/', StaticFiles(directory=web_dir, html=True), name='web')
        return

    @app.get('/')
    def no_ui():
        return PlainTextResponse(
            'Map Studio API is running, but there is no web UI build '
            '(map_studio/web/dist). Build it with `npm run build`.')


def _default_web_dir():
    try:
        from ament_index_python.packages import get_package_share_directory
        return Path(get_package_share_directory('map_studio')) / 'web'
    except (ImportError, LookupError):
        return Path(__file__).resolve().parents[1] / 'web' / 'dist'


# Local only, deliberately not configurable: the API has no auth and writes
# files. From another machine use an SSH tunnel (see README).
HOST = '127.0.0.1'


def main(argv=None):
    parser = argparse.ArgumentParser(prog='map_studio')
    parser.add_argument('--maps-dir', type=Path, help='map directory (defaults to project data/maps)')
    parser.add_argument('--robot-config', type=Path, help='shared robot YAML for robot launch profiles')
    parser.add_argument('--mid360-config', type=Path, help='override the MID360 JSON for robot launch profiles')
    parser.add_argument('--web-dir', type=Path, default=None)
    parser.add_argument('--port', type=int, default=9080)
    parser.add_argument('--no-ros', action='store_true',
                        help='maps and poses only: no launching, driving or live map')
    args = parser.parse_args(argv)
    try:
        maps_dir = (args.maps_dir or default_maps_dir()).expanduser()
        if args.maps_dir is None and not os.environ.get('MAP_STUDIO_MAPS_DIR'):
            maps_dir.mkdir(parents=True, exist_ok=True)
    except (ImportError, OSError, RuntimeError) as error:
        parser.error(f'cannot prepare maps dir: {error}')
    if not maps_dir.is_dir():
        parser.error(f'maps dir {maps_dir} does not exist or is not a directory')
    ros = None
    if not args.no_ros:
        try:
            from .ros_io import RealRosIO
        except ImportError as e:
            print(f'map_studio: ROS unavailable ({e}); serving maps and poses only',
                  file=sys.stderr)
        else:
            ros = RealRosIO()
    def commands_for(profile):
        robot_config = args.robot_config
        if profile.target == 'robot' and robot_config is None:
            try:
                from navigation_bringup.workspace import default_robot_config

                robot_config = default_robot_config()
                if args.mid360_config is not None and not robot_config.exists():
                    robot_config = None
            except (ImportError, OSError, RuntimeError) as error:
                if args.mid360_config is None:
                    raise ValueError(f'unable to find the shared robot YAML: {error}') from error
        return profile_commands(profile, maps_dir, args.mid360_config, robot_config=robot_config)

    procs = ProcessManager(commands_for)
    atexit.register(procs.shutdown)       # backup if the lifespan shutdown never runs
    app = create_app(maps_dir, args.web_dir or _default_web_dir(), ros=ros, procs=procs)
    uvicorn.run(app, host=HOST, port=args.port)


if __name__ == '__main__':
    main()
