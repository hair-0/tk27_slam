"""Named 2D poses per map, stored in <maps_dir>/<map>.poses.yaml.

Import-light (stdlib + yaml): decision code reaches this via poses.py.
"""
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import stat
import threading

import yaml

from .fileutil import default_mode, write_tmp
from .names import check_map_name, check_pose_name

POSES_SUFFIX = '.poses.yaml'
_FIELDS = ('x', 'y', 'yaw')


class PoseFileError(ValueError):
    """The pose file exists but cannot be used; fix it by hand."""


class PoseExists(ValueError):
    pass


@dataclass(frozen=True)
class Pose2D:
    x: float
    y: float
    yaw: float  # radians, in (-pi, pi]


def normalize_yaw(yaw):
    yaw = math.atan2(math.sin(yaw), math.cos(yaw))
    return math.pi if yaw == -math.pi else yaw


def make_pose(x, y, yaw):
    vals = []
    for field, v in zip(_FIELDS, (x, y, yaw)):
        if (isinstance(v, bool) or not isinstance(v, (int, float))
                or not math.isfinite(v)):
            raise ValueError(f'{field} must be a finite number, got {v!r}')
        vals.append(float(v))
    return Pose2D(vals[0], vals[1], normalize_yaw(vals[2]))


def _yaw_text(yaw):
    # Rounding can push yaw just past +/-pi (pi -> 3.1416); clamp so the file
    # stays inside (-pi, pi] and reloads with the same sign.
    return f'{min(max(round(yaw, 4), -3.1415), 3.1415):.4f}'


class PoseStore:
    def __init__(self, maps_dir):
        self.dir = Path(maps_dir)
        # One lock per store: the server keeps a single store, so concurrent
        # requests can't interleave their read-modify-write cycles.
        self._lock = threading.Lock()

    def path(self, map_name):
        return self.dir / f'{check_map_name(map_name)}{POSES_SUFFIX}'

    def load(self, map_name):
        path = self.path(map_name)
        if not path.exists():
            return {}
        try:
            text = path.read_text()
        except (OSError, UnicodeError) as e:
            raise PoseFileError(f'{path.name}: cannot read: {e}') from e
        try:
            doc = yaml.safe_load(text)
        except yaml.YAMLError as e:
            raise PoseFileError(f'{path.name}: not valid YAML: {e}') from e
        if doc is None:
            return {}
        if not isinstance(doc, dict):
            raise PoseFileError(f'{path.name}: top level must be a mapping')
        raw = doc.get('poses') or {}
        if not isinstance(raw, dict):
            raise PoseFileError(f'{path.name}: poses must be a mapping')
        poses = {}
        for name, value in raw.items():
            name = str(name)
            where = f'{path.name}: pose {name!r}'
            if not isinstance(value, dict):
                raise PoseFileError(f'{where}: must be {{x, y, yaw}}')
            missing = [f for f in _FIELDS if f not in value]
            extra = sorted(set(map(str, value)) - set(_FIELDS))
            if missing or extra:
                raise PoseFileError(
                    f'{where}: missing {missing} / unknown {extra} '
                    '(only x, y, yaw allowed)')
            try:
                check_pose_name(name)
                poses[name] = make_pose(value['x'], value['y'], value['yaw'])
            except ValueError as e:
                raise PoseFileError(f'{where}: {e}') from e
        return poses

    def put(self, map_name, name, pose, create=False):
        """Upsert; with create=True refuse (PoseExists) to replace a pose."""
        check_pose_name(name)
        with self._lock:
            poses = self.load(map_name)
            if create and name in poses:
                raise PoseExists(f'pose {name!r} already exists (added elsewhere?) '
                                 '— reload to see it')
            poses[name] = pose
            self._write(map_name, poses)

    def delete(self, map_name, name):
        with self._lock:
            poses = self.load(map_name)
            if name not in poses:
                raise KeyError(name)
            del poses[name]
            self._write(map_name, poses)

    def rename(self, map_name, old, new):
        check_pose_name(new)
        with self._lock:
            poses = self.load(map_name)
            if old not in poses:
                raise KeyError(old)
            if new != old and new in poses:
                raise PoseExists(f'pose {new!r} already exists')
            self._write(map_name, {(new if k == old else k): v
                                   for k, v in poses.items()})

    def write_new(self, map_name, poses):
        """Create <map>.poses.yaml for a new map; refuses (PoseExists) if one exists."""
        for name in poses:
            check_pose_name(name)
        with self._lock:
            if self.path(map_name).exists():
                raise PoseExists(f'{self.path(map_name).name} already exists')
            self._write(map_name, dict(poses))

    def _write(self, map_name, poses):
        path = self.path(map_name)
        # Keys are quoted so names like `on` or `0x10` stay strings.
        lines = [f'map: {json.dumps(map_name)}', 'frame_id: map']
        if poses:
            lines.append('poses:')
            lines += [f'  {json.dumps(n)}: {{x: {p.x:.4f}, y: {p.y:.4f}, '
                      f'yaw: {_yaw_text(p.yaw)}}}' for n, p in poses.items()]
        else:
            lines.append('poses: {}')
        mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else default_mode()
        data = ('\n'.join(lines) + '\n').encode()
        tmp = write_tmp(self.dir, path.name, lambda f: f.write(data), mode)
        try:
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
