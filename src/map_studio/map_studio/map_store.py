"""Read-only view of the nav2 maps (<name>.yaml + image) in one directory."""
from dataclasses import dataclass
import contextlib
import io
import logging
import math
import os
from pathlib import Path

from PIL import Image
import yaml

from .fileutil import default_mode, write_tmp
from .names import check_map_name
from .map_edit import Grid

POSES_SUFFIX = '.poses.yaml'
log = logging.getLogger(__name__)


class MapNotFound(LookupError):
    pass


class BadMapFile(ValueError):
    pass


class MapExists(FileExistsError):
    pass


@dataclass(frozen=True)
class MapInfo:
    name: str
    width: int
    height: int
    resolution: float
    origin: tuple
    mtime: float

    def to_json(self):
        return {'name': self.name, 'width': self.width, 'height': self.height,
                'resolution': self.resolution, 'origin': list(self.origin),
                'mtime': self.mtime}


class MapStore:
    def __init__(self, maps_dir):
        self.dir = Path(maps_dir)

    def list(self):
        """Every readable map, newest first; unreadable YAMLs are skipped."""
        infos = []
        for path in self.dir.glob('*.yaml'):
            if path.name.endswith(POSES_SUFFIX):
                continue
            try:
                infos.append(self.info(path.stem))
            except (ValueError, LookupError) as e:  # bad name, BadMapFile, or deleted mid-listing
                log.warning('skipping %s: %s', path.name, e)
        return sorted(infos, key=lambda i: i.mtime, reverse=True)

    def info(self, name):
        yaml_path, meta = self._read_yaml(name)
        image_path = self._image_path(name, yaml_path, meta)
        try:
            with Image.open(image_path) as img:
                width, height = img.size
        except (OSError, ValueError) as e:
            raise BadMapFile(f'{name}: cannot read image {image_path.name}: {e}') from e
        try:
            resolution = float(meta['resolution'])
            origin = tuple(float(v) for v in meta['origin'])
        except (KeyError, TypeError, ValueError) as e:
            raise BadMapFile(f'{name}: bad resolution/origin: {e}') from e
        if (not math.isfinite(resolution) or resolution <= 0 or len(origin) != 3
                or not all(math.isfinite(v) for v in origin)):
            raise BadMapFile(f'{name}: need resolution > 0 and origin [x, y, yaw]')
        return MapInfo(name, width, height, resolution, origin,
                       yaml_path.stat().st_mtime)

    def can_resume(self, name):
        """Whether the map has a non-empty serialized graph and its companion data."""
        check_map_name(name)
        for suffix in ('.posegraph', '.data'):
            path = self.dir / f'{name}{suffix}'
            try:
                if not path.is_file() or path.stat().st_size == 0:
                    return False
            except OSError:
                return False
        return True

    def png(self, name):
        return self._encode(name, None)

    def thumbnail(self, name, max_px=256):
        return self._encode(name, max_px)

    def load_for_edit(self, name):
        """(Grid, yaml meta) of a map the editor can change: trinary, negate: 0."""
        info = self.info(name)
        yaml_path, meta = self._read_yaml(name)
        if str(meta.get('mode', 'trinary')) != 'trinary' or str(meta.get('negate', 0)) != '0':
            raise BadMapFile(f'{name}: only trinary maps with negate: 0 can be edited '
                             '(the kind map_saver writes)')
        image_path = self._image_path(name, yaml_path, meta)
        try:
            with Image.open(image_path) as src:
                img = src.convert('L')
        except (OSError, ValueError) as e:
            raise BadMapFile(f'{name}: cannot read image {image_path.name}: {e}') from e
        return Grid(img, info.resolution, info.origin), meta

    def save_new(self, name, grid, meta):
        """Write <name>.pgm + <name>.yaml next to the other maps. Never overwrites:
        each file is linked into place, which fails if the name exists (MapExists)."""
        check_map_name(name)
        x, y, yaw = grid.origin
        yaml_text = (
            f'image: {name}.pgm\n'
            'mode: trinary\n'
            f'resolution: {grid.resolution}\n'
            f'origin: [{x:.6f}, {y:.6f}, {yaw}]\n'
            'negate: 0\n'
            f'occupied_thresh: {meta.get("occupied_thresh", 0.65)}\n'
            f'free_thresh: {meta.get("free_thresh", 0.25)}\n')
        pgm, yml = self.dir / f'{name}.pgm', self.dir / f'{name}.yaml'
        taken = [p.name for p in (pgm, yml) if p.exists()]
        if taken:
            raise MapExists(f'{", ".join(taken)} already exists')
        written = []
        try:
            for path, write in ((pgm, lambda f: grid.image.save(f, format='PPM')),
                                (yml, lambda f: f.write(yaml_text.encode()))):
                tmp = write_tmp(self.dir, path.name, write, default_mode())
                try:
                    os.link(tmp, path)          # FileExistsError if someone took the name
                    written.append(path)
                finally:
                    os.unlink(tmp)
        except FileExistsError as e:
            for p in written:
                with contextlib.suppress(OSError):
                    p.unlink(missing_ok=True)
            raise MapExists(f'{name} already exists (created meanwhile?)') from e
        except BaseException:
            for p in written:
                with contextlib.suppress(OSError):
                    p.unlink(missing_ok=True)
            raise
        return self.info(name)

    def _encode(self, name, max_px):
        yaml_path, meta = self._read_yaml(name)
        image_path = self._image_path(name, yaml_path, meta)
        buf = io.BytesIO()
        try:
            with Image.open(image_path) as src:
                img = src.convert('L')
            if max_px:
                img.thumbnail((max_px, max_px))
            img.save(buf, format='PNG')
        except (OSError, ValueError) as e:
            raise BadMapFile(f'{name}: cannot read image {image_path.name}: {e}') from e
        return buf.getvalue()

    def _read_yaml(self, name):
        check_map_name(name)
        yaml_path = self.dir / f'{name}.yaml'
        if not yaml_path.is_file():
            raise MapNotFound(name)
        try:
            meta = yaml.safe_load(yaml_path.read_text())
        except (OSError, UnicodeError, yaml.YAMLError) as e:
            raise BadMapFile(f'{name}: {e}') from e
        if not isinstance(meta, dict) or 'image' not in meta:
            raise BadMapFile(f'{name}: not a nav2 map yaml (no image:)')
        return yaml_path, meta

    def _image_path(self, name, yaml_path, meta):
        image = Path(str(meta['image']))
        try:
            path = (image if image.is_absolute() else yaml_path.parent / image).resolve()
        except (OSError, RuntimeError, ValueError) as e:  # symlink loop, NUL byte
            raise BadMapFile(f'{name}: bad image path {str(meta["image"])!r}: {e}') from e
        if not path.is_relative_to(self.dir.resolve()):
            raise BadMapFile(f'{name}: image must be inside the maps dir')
        return path
