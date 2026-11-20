"""Turn ROS message data into what the browser draws. No ROS imports here,
so this is unit-tested without rclpy (ros_io.py feeds it message fields)."""
import io
import math
import time
from dataclasses import dataclass

from PIL import Image

HEALTH_KEYS = ('scan', 'odom', 'tf', 'map')


class RosError(RuntimeError):
    """A ROS-side action (service call, action goal) failed; the message says why."""


def _cell_to_pixel(u):
    v = u - 256 if u > 127 else u   # the int8 occupancy value
    if v < 0:
        return 205                  # unknown
    if v <= 25:
        return 254                  # free (free_thresh 0.25)
    if v >= 65:
        return 0                    # occupied (occupied_thresh 0.65)
    return 205


_TABLE = bytes(_cell_to_pixel(u) for u in range(256))


def grid_to_png(width, height, data):
    """OccupancyGrid cells -> trinary PNG, as map_saver would write it."""
    if width <= 0 or height <= 0:
        raise ValueError(f'empty map ({width}x{height})')
    try:
        raw = bytes(memoryview(data).cast('B'))
    except TypeError:               # a plain list of ints
        raw = bytes(v & 0xFF for v in data)
    if len(raw) != width * height:
        raise ValueError(f'map data has {len(raw)} cells, expected {width}x{height}')
    img = Image.frombytes('L', (width, height), raw.translate(_TABLE))
    buf = io.BytesIO()
    transpose = getattr(Image, 'Transpose', Image)
    img.transpose(transpose.FLIP_TOP_BOTTOM).save(buf, 'PNG', compress_level=1)
    return buf.getvalue()


def yaw_from_quat(x, y, z, w):
    return math.atan2(2.0 * (w * z + x * y), 1.0 - 2.0 * (y * y + z * z))


@dataclass(frozen=True)
class LiveMap:
    version: int
    width: int
    height: int
    resolution: float
    origin: tuple
    png: bytes

    def meta(self):
        return {'name': 'live', 'width': self.width, 'height': self.height,
                'resolution': self.resolution, 'origin': list(self.origin),
                'mtime': self.version}


def scan_points(ranges, angle_min, angle_increment, range_min, range_max, pose,
                max_points=360):
    """Laser readings -> flat [x0, y0, x1, y1, ...] in the frame `pose` is in."""
    px, py, pyaw = pose
    step = max(1, math.ceil(len(ranges) / max_points))
    out = []
    for i in range(0, len(ranges), step):
        r = ranges[i]
        if not math.isfinite(r) or r < range_min or r > range_max:
            continue
        a = pyaw + angle_min + i * angle_increment
        out += [round(px + r * math.cos(a), 3), round(py + r * math.sin(a), 3)]
    return out


def tf_health_keys(parent, child):
    parent, child = parent.lstrip('/'), child.lstrip('/')
    keys = []
    if child == 'base_link':
        keys.append('odom')
    if parent == 'map' and child in ('odom', 'base_link'):
        keys.append('tf')
    return keys


class HealthTracker:
    def __init__(self, now=time.monotonic):
        self._now = now
        self._seen = {}

    def mark(self, key):
        self._seen[key] = self._now()

    def ages(self):
        t = self._now()
        return {k: (round(t - self._seen[k], 2) if k in self._seen else None)
                for k in HEALTH_KEYS}
