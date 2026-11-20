"""Stand-in for RealRosIO (map_studio/ros_io.py) in the API tests."""
from map_fixtures import write_map

from map_studio.ros_convert import HEALTH_KEYS, RosError
from map_studio.safety import MAX_ANGULAR, MAX_LINEAR, clamp


class FakeRosIO:
    def __init__(self):
        self.calls = []
        self.robot = None            # Pose2D or None
        self.live = None             # LiveMap or None
        self.save_error = None       # str -> save_map raises RosError(str)
        self.posegraph_error = None
        self.nav_error = None
        self.stop_error = None
        self.nav = {'state': 'idle', 'goal': None, 'distance_remaining': None}

    def snapshot(self):
        r = self.robot
        return {'robot': None if r is None else {'x': r.x, 'y': r.y, 'yaw': r.yaw},
                'scan': [], 'health': {k: None for k in HEALTH_KEYS},
                'live_map': self.live.meta() if self.live else None, 'nav': dict(self.nav)}

    def live_map(self):
        return self.live

    def robot_pose(self):
        return self.robot

    def drive(self, vx, wz):
        v = (clamp(vx, MAX_LINEAR), clamp(wz, MAX_ANGULAR))
        self.calls.append(('drive', *v))
        return v

    def stop_driving(self):
        self.calls.append(('stop',))
        if self.stop_error:
            raise RosError(self.stop_error)

    def begin_profile(self, sim):
        self.calls.append(('begin_profile', sim))

    def save_map(self, base):
        self.calls.append(('save_map', str(base)))
        if self.save_error:
            raise RosError(self.save_error)
        write_map(base.parent, base.name)          # what map_saver would write

    def save_posegraph(self, base):
        self.calls.append(('save_posegraph', str(base)))
        if self.posegraph_error:
            raise RosError(self.posegraph_error)
        for ext in ('.posegraph', '.data'):
            (base.parent / (base.name + ext)).write_bytes(b'graph')

    def set_initial_pose(self, pose):
        self.calls.append(('initial_pose', pose))

    def navigate_to(self, pose):
        if self.nav_error:
            raise RosError(self.nav_error)
        self.calls.append(('navigate_to', pose))
        self.nav = {'state': 'active', 'goal': {'x': pose.x, 'y': pose.y, 'yaw': pose.yaw},
                    'distance_remaining': None}

    def cancel_nav(self):
        self.calls.append(('cancel_nav',))

    def shutdown(self):
        self.calls.append(('shutdown',))
