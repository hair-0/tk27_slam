"""Launch profiles (spec §3.1) and the process manager that runs them."""
import collections
import concurrent.futures
import ctypes
import json
import os
import signal
import subprocess
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .names import check_map_name
from .pose_store import Pose2D

MODES = ('mapping', 'localize')
TARGETS = ('robot', 'sim')
BACKENDS = {'fast': 'fast_lio', 'kiss': 'kiss_icp'}


@dataclass(frozen=True)
class Profile:
    mode: str
    target: str
    odom: str | None = None
    map_name: str | None = None
    start_pose: Pose2D | None = None

    def to_json(self):
        profile = asdict(self)
        if self.start_pose is None:
            del profile['start_pose']
        return profile


def _launch(*args):
    return ['ros2', 'launch', *args]


def _resume_options(profile, maps_dir):
    if profile.map_name is None and profile.start_pose is None:
        return {}
    if profile.map_name is None or profile.start_pose is None:
        raise ValueError('continuing a map requires both map_name and start_pose')
    from slam_bringup.mapping import read_resume

    prefix = Path(maps_dir) / check_map_name(profile.map_name)
    pose = profile.start_pose
    start_pose = [pose.x, pose.y, pose.yaw]
    try:
        prefix, _ = read_resume(f'{prefix}.posegraph', json.dumps(start_pose))
    except RuntimeError as error:
        raise ValueError(str(error)) from error
    return {'pose_graph': f'{prefix}.posegraph', 'start_pose': start_pose}


def _robot_arguments(robot_config, component, overrides=None):
    try:
        from navigation_bringup.profile import launch_arguments

        arguments = launch_arguments(robot_config, component, overrides=overrides)
    except (ImportError, LookupError, OSError, RuntimeError) as error:
        raise ValueError(f'unable to configure {component}: {error}') from error
    if arguments.get('use_sim_time') == 'true':
        raise ValueError('robot profiles require common.use_sim_time to be false')
    return [f'{key}:={value}' for key, value in arguments.items()]


def _robot_drivers(mid360_config, robot_config):
    overrides = {}
    if mid360_config is not None:
        try:
            config = Path(mid360_config).expanduser().resolve()
            if not config.is_file():
                raise ValueError(f'MID360 configuration is not a file: {config}')
        except (OSError, RuntimeError) as error:
            raise ValueError(f'unable to resolve MID360 configuration: {error}') from error
        overrides['config_path'] = str(config)
    if robot_config is not None:
        arguments = _robot_arguments(robot_config, 'mid360', overrides)
    elif mid360_config is not None:
        arguments = [f'config_path:={overrides["config_path"]}']
    else:
        raise ValueError('robot profiles require a robot YAML or --mid360-config on the Map Studio server')
    if can_state() != 'up':
        raise ValueError('CAN interface can0 must be up before starting a robot profile')
    return [
        _launch('tracer_base', 'tracer_mini_base.launch.py'),
        _launch('slam_bringup', 'mid360.launch.py', *arguments),
    ]


def _slam_robot_profile():
    from ament_index_python.packages import get_package_share_directory

    try:
        share = Path(get_package_share_directory('navigation_config'))
    except LookupError as error:
        raise ValueError('navigation_config is missing from the sourced workspace') from error
    profile = share / 'config/robots/tinker_slam.yaml'
    if not profile.is_file():
        raise ValueError(f'Tinker SLAM robot configuration is not a file: {profile}')
    return f'robot_file:={profile}'


def profile_commands(profile, maps_dir, mid360_config=None, *, robot_config=None):
    """The ROS launch argv lists for one profile and its managed processes."""
    if profile.target not in TARGETS:
        raise ValueError(f'target must be one of {TARGETS}, got {profile.target!r}')
    robot = profile.target == 'robot'
    if profile.mode == 'mapping':
        if robot and profile.odom not in BACKENDS:
            raise ValueError(f'odom must be one of {tuple(BACKENDS)}, got {profile.odom!r}')
        if not robot and profile.odom is not None:
            raise ValueError('odom must be empty for the sim: the sim base provides odometry')
        resume = _resume_options(profile, maps_dir)
        resume_args = [
            f'pose_graph:={resume["pose_graph"]}',
            f'start_pose:={json.dumps(resume["start_pose"])}',
        ] if resume else []
        saver = _launch('map_studio', 'map_saver.launch.py',
                        f'use_sim_time:={str(not robot).lower()}')
        if not robot:
            return [_launch('slam_bringup', 'mapping.launch.py', 'use_sim_time:=true', *resume_args), saver]
        drivers = _robot_drivers(mid360_config, robot_config)
        backend = BACKENDS[profile.odom]
        if robot_config is None:
            slam_args = [f'backend:={backend}', *resume_args]
        else:
            overrides = {'backend': backend, 'pose_graph': None, 'start_pose': None, **resume}
            slam_args = _robot_arguments(robot_config, 'slam', overrides)
        return [*drivers, _launch('slam_bringup', 'slam.launch.py', *slam_args), saver]
    if profile.mode == 'localize':
        if profile.map_name is None:
            raise ValueError('localize needs a map')
        if profile.start_pose is not None:
            raise ValueError('start_pose is for resuming mapping; set the initial pose after starting Localize')
        yaml_path = (Path(maps_dir) / f'{check_map_name(profile.map_name)}.yaml').resolve()
        if not yaml_path.is_file():
            raise ValueError(f'no map {profile.map_name!r}')
        nav = _launch('navigation_bringup', 'navigation.launch.py', 'mode:=mapped',
                      f'map:={yaml_path}', 'odometry:=external')
        if not robot:
            return [nav + ['use_sim_time:=true']]
        drivers = _robot_drivers(mid360_config, robot_config)
        if robot_config is None:
            odometry_args, scan_args = [], []
            nav.append(_slam_robot_profile())
        else:
            odometry_args = _robot_arguments(robot_config, 'odometry')
            scan_args = _robot_arguments(robot_config, 'scan')
            nav_args = _robot_arguments(robot_config, 'nav2', {'mode': 'mapped', 'map': str(yaml_path)})
            nav = _launch('navigation_bringup', 'navigation.launch.py', *nav_args)
        return [
            *drivers,
            _launch('slam_bringup', 'odometry.launch.py', *odometry_args),
            _launch('slam_bringup', 'scan.launch.py', *scan_args),
            nav,
        ]
    raise ValueError(f'mode must be one of {MODES}, got {profile.mode!r}')


def can_state(iface='can0', sys_net=Path('/sys/class/net')):
    """'up', 'down', 'missing' or 'unknown' for a network interface."""
    try:
        flags = int((Path(sys_net) / iface / 'flags').read_text().strip(), 16)
    except FileNotFoundError:
        return 'missing'
    except (OSError, ValueError):
        return 'unknown'
    return 'up' if flags & 0x1 else 'down'   # IFF_UP


LOG_LINES = 1000
_PR_SET_PDEATHSIG = 1


class Busy(RuntimeError):
    pass


# Resolved once at import: dlopen in the forked child of a multithreaded
# process can deadlock, so the preexec hook only calls this.
_PRCTL = ctypes.CDLL(None, use_errno=True).prctl


def _die_with_parent():
    # Runs in the child between fork and exec. If the server dies, the
    # launch gets SIGTERM and shuts its nodes down.
    _PRCTL(_PR_SET_PDEATHSIG, signal.SIGTERM)


def _short_name(argv):
    """Log prefix: 'mid360' for `ros2 launch slam_bringup mid360.launch.py …`,
    otherwise the script's name."""
    if argv[:2] == ['ros2', 'launch'] and len(argv) > 3:
        name = argv[3]
    else:
        name = next((a for a in argv if a.endswith('.py')), argv[0])
    return Path(name).name.removesuffix('.py').removesuffix('.launch')


class ProcessManager:
    """Runs one launch profile at a time, each command in its own process group.

    Stopping sends SIGINT to every group, then SIGTERM after int_timeout,
    then SIGKILL after term_timeout. A final SIGKILL to each group removes
    any node that outlived its launch.
    """

    def __init__(self, commands_for, int_timeout=10.0, term_timeout=5.0):
        self._commands_for = commands_for
        self._int_timeout = int_timeout
        self._term_timeout = term_timeout
        self._lock = threading.RLock()
        self._procs = []            # [(name, Popen)] of the current run
        self._run = 0               # bumps per start, so stale watchers bow out
        self.profile = None
        self._state = 'idle'
        self._started = None
        self._error = None
        self._log = collections.deque(maxlen=LOG_LINES)
        self._seq = 0
        # PR_SET_PDEATHSIG fires when the forking *thread* exits, so every
        # Popen goes through this one long-lived thread.
        self._spawner = concurrent.futures.ThreadPoolExecutor(1, 'map_studio_spawn')

    # -- queries ---------------------------------------------------------
    def status(self):
        with self._lock:
            return {
                'state': self._state,
                'profile': self.profile.to_json() if self.profile else None,
                'started': self._started,
                'error': self._error,
            }

    def log_since(self, seq):
        with self._lock:
            return [(s, t) for s, t in self._log if s > seq]

    def _append(self, text):
        with self._lock:
            self._seq += 1
            self._log.append((self._seq, text))

    # -- start -----------------------------------------------------------
    def start(self, profile):
        cmds = self._commands_for(profile)        # ValueError propagates
        with self._lock:
            if self._state in ('running', 'stopping'):
                raise Busy(f'{self.profile.mode} is {self._state}; stop it first')
            self._run += 1
            run = self._run
            self.profile, self._state, self._error = profile, 'running', None
            self._started = time.time()
            self._procs = []
            self._append(f'[map_studio] starting {profile.mode} ({profile.target})')
            for argv in cmds:
                self._append('[map_studio] $ ' + ' '.join(argv))
                try:
                    p = self._spawner.submit(self._popen, argv).result()
                except Exception as e:     # OSError, SubprocessError, ValueError, RuntimeError
                    self._fail(f'cannot run {argv[0]}: {e}')
                    break
                name = _short_name(argv)
                self._procs.append((name, p))
                threading.Thread(target=self._pump, args=(name, p), daemon=True).start()
            threading.Thread(target=self._watch, args=(run,), daemon=True).start()
            return self.status()

    @staticmethod
    def _popen(argv):
        return subprocess.Popen(
            argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, errors='replace', bufsize=1,
            start_new_session=True, preexec_fn=_die_with_parent)

    def _pump(self, name, p):
        for line in p.stdout:
            self._append(f'[{name}] {line.rstrip()}')

    def _watch(self, run):
        while True:
            time.sleep(0.2)
            with self._lock:
                if run != self._run or self._state != 'running':
                    return
                for name, p in self._procs:
                    rc = p.poll()
                    if rc is not None:
                        self._fail(f'{name} exited with code {rc}')
                        return

    def _fail(self, error):
        """Record an error and stop the rest of the run. Caller holds the lock."""
        self._error = error
        self._append(f'[map_studio] ERROR: {error}')
        self._begin_stop()

    # -- stop ------------------------------------------------------------
    def stop(self):
        with self._lock:
            if self._state == 'running':
                self._begin_stop()
            return self.status()

    def _begin_stop(self):
        self._state = 'stopping'
        procs, run = list(self._procs), self._run
        threading.Thread(target=self._escalate, args=(procs, run), daemon=True).start()

    def _escalate(self, procs, run, scale=1.0):
        # Wait for the launch processes themselves: `ros2 launch` shuts its own
        # nodes down before exiting. Whatever is left in a group after that is
        # a straggler, and the final SIGKILL removes it at once.
        groups = [p.pid for _, p in procs]
        steps = [(signal.SIGINT, self._int_timeout * scale),
                 (signal.SIGTERM, self._term_timeout * scale)]
        for sig, timeout in steps:
            if self._wait(lambda: self._leaders_gone(procs), 0):
                break
            if sig != signal.SIGINT:
                self._append(f'[map_studio] still running, sending {sig.name}')
            self._signal_groups(groups, sig)
            self._wait(lambda: self._leaders_gone(procs), timeout)
        if not self._leaders_gone(procs):
            self._append('[map_studio] still running, sending SIGKILL')
        self._signal_groups(groups, signal.SIGKILL)   # also removes stray nodes
        self._wait(lambda: self._leaders_gone(procs) and self._groups_gone(groups), 2.0)
        with self._lock:
            if run == self._run:
                self._state = 'failed' if self._error else 'idle'
                self._append('[map_studio] stopped')

    @staticmethod
    def _signal_groups(groups, sig):
        for g in groups:
            try:
                os.killpg(g, sig)
            except (ProcessLookupError, PermissionError):
                pass

    @staticmethod
    def _leaders_gone(procs):
        return all(p.poll() is not None for _, p in procs)   # poll() also reaps

    @staticmethod
    def _groups_gone(groups):
        for g in groups:
            try:
                os.killpg(g, 0)
                return False
            except ProcessLookupError:
                pass
            except PermissionError:
                return False
        return True

    @staticmethod
    def _wait(pred, timeout):
        end = time.monotonic() + timeout
        while not pred():
            if time.monotonic() >= end:
                return False
            time.sleep(0.05)
        return True

    def shutdown(self, timeout_scale=1.0):
        """Stop everything and wait. For server exit (and test teardown)."""
        with self._lock:
            procs, run = list(self._procs), self._run
            active = self._state in ('running', 'stopping')
            if active:
                self._state = 'stopping'
        if active:
            self._escalate(procs, run, timeout_scale)
        self._spawner.shutdown(wait=False)
