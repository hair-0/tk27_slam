"""Load Map Studio poses as ROS messages, and render them as Python code.

Import-light on purpose: decision code imports this under its own Python, so
it must not pull in FastAPI or Pillow (geometry_msgs is imported lazily).

    from map_studio.poses import load_poses
    POSES = load_poses('1104')          # {name: PoseStamped}
    nav.go(POSES['kitchen'])
"""
import math
import os
from pathlib import Path
import warnings

from .pose_store import POSES_SUFFIX, PoseStore

FRAME_ID = 'map'

CODE_IMPORTS = ('from geometry_msgs.msg import PoseStamped, Pose, Point, Quaternion\n'
                'from std_msgs.msg import Header\n'
                'import rclpy\n')


def yaw_to_quaternion(yaw):
    """(x, y, z, w) for a rotation of yaw radians about +z."""
    return (0.0, 0.0, math.sin(yaw / 2.0), math.cos(yaw / 2.0))


def default_maps_dir():
    env = os.environ.get('MAP_STUDIO_MAPS_DIR')
    if env:
        return Path(env).expanduser()
    from navigation_bringup.workspace import workspace_root

    return workspace_root() / 'data' / 'maps'


_SOURCE_HINT = 'set MAP_STUDIO_MAPS_DIR or pass maps_dir to use the current map directory'


def check_source_poses(map_name, installed_dir, source_dir):
    """Warn if the source-tree pose file differs from the installed copy.

    Raises FileNotFoundError (with a rebuild hint) if only the source has one.
    """
    name = f'{map_name}{POSES_SUFFIX}'
    installed, source = Path(installed_dir) / name, Path(source_dir) / name
    if not source.is_file():
        return
    if not installed.is_file():
        raise FileNotFoundError(
            f'no pose file {installed}, but {source} exists: {_SOURCE_HINT}')
    if installed.read_bytes() != source.read_bytes():
        warnings.warn(f'installed poses {installed} differ from source {source}: '
                      f'{_SOURCE_HINT}', stacklevel=3)


def load_poses(map_name, maps_dir=None, source_dir=None):
    """{name: PoseStamped} from <maps_dir>/<map_name>.poses.yaml.

    With no explicit maps_dir, use the same default directory as the server.
    """
    from geometry_msgs.msg import Point, Pose, PoseStamped, Quaternion
    maps_dir = maps_dir if maps_dir is not None else default_maps_dir()
    store = PoseStore(maps_dir)
    path = store.path(map_name)
    if source_dir is not None:
        check_source_poses(map_name, maps_dir, source_dir)
    if not path.exists():
        raise FileNotFoundError(f'no pose file {path}')
    out = {}
    for name, p in store.load(map_name).items():
        qx, qy, qz, qw = yaw_to_quaternion(p.yaw)
        msg = PoseStamped()
        msg.header.frame_id = FRAME_ID
        msg.pose = Pose(position=Point(x=p.x, y=p.y, z=0.0),
                        orientation=Quaternion(x=qx, y=qy, z=qz, w=qw))
        out[name] = msg
    return out


def pose_code(name, pose):
    """A PoseStamped constant in the style of tk25_decision's task files."""
    _, _, qz, qw = yaw_to_quaternion(pose.yaw)
    var = f'POS_{name.upper()}'
    pad = ' ' * len(f'{var} = PoseStamped(')
    return (
        f"{var} = PoseStamped(header=Header(stamp=rclpy.time.Time().to_msg(), "
        f"frame_id='{FRAME_ID}'),\n"
        f"{pad}pose=Pose(position=Point(x={pose.x!r}, y={pose.y!r}, z=0.0),\n"
        f"{pad}          orientation=Quaternion(x=0.0, y=0.0, z={qz!r}, w={qw!r})))\n")
