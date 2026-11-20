"""Map edits (spec §5.3): paint, line, rect, crop, rotate and restore on a nav2 trinary map.

An edit is a list of ops applied in order. Points are [col, row] integer
pixel indices into the image *as it is at that op* (after the ops before it),
row 0 at the top. Nothing here touches files: MapStore loads the source grid
and writes the result as a new map.
"""
from dataclasses import dataclass
import math

import numpy as np
from PIL import Image

# The pixel values map_saver writes for a trinary, negate: 0 map.
VALUES = {'free': 254, 'occupied': 0, 'unknown': 205}
MAX_OPS = 2000
MAX_POINTS = 5000       # per brush stroke
MAX_STROKE_CELLS = 100_000  # cells along one brush stroke, the gaps between points included
MAX_SIDE = 10000        # px, after a rotate
MAX_CELLS = 30_000_000  # cells, after a rotate
ROWS_PER_BLOCK = 256    # rows resampled at a time, to bound rotate memory
MAX_COORD = 10 ** 6


class EditError(ValueError):
    """An op the editor cannot apply; the message names the op and why."""


@dataclass(frozen=True)
class Grid:
    """A map image plus where it sits in the map frame (as in the yaml)."""
    image: Image.Image      # mode 'L'
    resolution: float
    origin: tuple           # (x, y, yaw) of the bottom-left corner


def check_ops(ops):
    """Validate every op without applying any (EditError names the first bad one)."""
    if not isinstance(ops, list):
        raise EditError('ops must be a list')
    if len(ops) > MAX_OPS:
        raise EditError(f'too many ops ({len(ops)} > {MAX_OPS}); save and start a new edit')
    for i, op in enumerate(ops):
        _numbered(i, op, _check)


def apply_ops(grid, ops):
    """Apply ops in order. `grid` is the original map: 'restore' reads it back."""
    check_ops(ops)
    source, turned = grid, 0.0      # turned: total rotation so far, degrees CCW
    for i, op in enumerate(ops):
        if op['op'] == 'restore':
            grid = _numbered(i, op, lambda o: _restore(grid, source, turned, o))
        else:
            grid = _numbered(i, op, lambda o: _apply(grid, o))
            if op['op'] == 'rotate':
                turned += op['degrees']
    return grid


def carry_pose(x, y, yaw, ops):
    """A pose after the ops. Only rotate moves the map frame (§5.3); yaw is not normalized."""
    for op in ops:
        if op.get('op') == 'rotate':
            th = math.radians(op['degrees'])
            x, y = math.cos(th) * x - math.sin(th) * y, math.sin(th) * x + math.cos(th) * y
            yaw += th
    return x, y, yaw


def _numbered(i, op, fn):
    try:
        return fn(op)
    except EditError as e:
        kind = op.get('op') if isinstance(op, dict) else None
        raise EditError(f'op {i + 1} ({kind}): {e}') from None


def _check(op):
    if not isinstance(op, dict):
        raise EditError('each op must be an object')
    kind = op.get('op')
    if kind == 'paint':
        _value(op)
        _int(op, 'radius', 0, 200)
        _stroke_points(op.get('points'))
    elif kind == 'line':
        _value(op)
        _int(op, 'width', 1, 401)
        _stroke_points([op.get('from'), op.get('to')])
    elif kind == 'rect':
        _value(op)
        if 'width' in op:           # hollow: a frame this many cells thick
            _int(op, 'width', 1, 401)
        _point(op.get('from'))
        _point(op.get('to'))
    elif kind == 'crop':
        _point(op.get('from'))
        _point(op.get('to'))
    elif kind == 'rotate':
        d = op.get('degrees')
        if (isinstance(d, bool) or not isinstance(d, (int, float))
                or not math.isfinite(d) or abs(d) > 360):
            raise EditError('degrees must be a finite number in [-360, 360]')
    elif kind == 'restore':
        _int(op, 'radius', 0, 200)
        _stroke_points(op.get('points'))
    else:
        raise EditError(f'unknown op {kind!r}')


def _value(op):
    v = op.get('value')
    if v not in VALUES:
        raise EditError(f'value must be one of {sorted(VALUES)}')
    return VALUES[v]


def _int(op, key, lo, hi):
    v = op.get(key)
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise EditError(f'{key} must be an integer in [{lo}, {hi}]')
    return v


def _points(pts):
    if not isinstance(pts, list) or not 1 <= len(pts) <= MAX_POINTS:
        raise EditError(f'points must be a list of 1..{MAX_POINTS} [col, row]')
    return [_point(p) for p in pts]


def _stroke_points(pts):
    pts = _points(pts)
    cells = 1 + sum(max(abs(b[0] - a[0]), abs(b[1] - a[1])) for a, b in zip(pts, pts[1:]))
    if cells > MAX_STROKE_CELLS:
        raise EditError(f'stroke too long: at most {MAX_STROKE_CELLS} cells along it')
    return pts


def _point(p):
    if (not isinstance(p, (list, tuple)) or len(p) != 2
            or any(isinstance(v, bool) or not isinstance(v, int) for v in p)):
        raise EditError('points are [col, row] integer pairs')
    if any(abs(v) > MAX_COORD for v in p):
        raise EditError('point out of range')
    return p[0], p[1]


def _apply(grid, op):
    kind = op['op']
    if kind in ('paint', 'line'):
        # A line is a brush stroke between its ends, so the editor's cell preview matches.
        pts, r = ((op['points'], op['radius']) if kind == 'paint'
                  else ([op['from'], op['to']], (op['width'] - 1) // 2))
        out = np.array(grid.image)
        out[_brush_mask(grid.image.size, pts, r)] = _value(op)
        return Grid(Image.fromarray(out), grid.resolution, grid.origin)
    if kind == 'rect':
        out = np.array(grid.image)
        out[_rect_mask(grid.image.size, op['from'], op['to'], op.get('width'))] = _value(op)
        return Grid(Image.fromarray(out), grid.resolution, grid.origin)
    if kind == 'crop':
        return _crop(grid, _point(op['from']), _point(op['to']))
    return _rotate(grid, op['degrees'])


def _rect_mask(size, a, b, width=None):
    """The cells of the box with corners a and b (both included); with a width, only
    the frame that many cells thick. The editor previews it the same way."""
    w, h = size
    (x0, y0), (x1, y1) = _point(a), _point(b)
    x0, x1 = sorted((x0, x1))
    y0, y1 = sorted((y0, y1))
    mask = np.zeros((h, w), dtype=bool)

    def fill(c0, r0, c1, r1, value):    # inclusive corners, clipped to the image
        mask[min(max(r0, 0), h):min(max(r1 + 1, 0), h), min(max(c0, 0), w):min(max(c1 + 1, 0), w)] = value

    fill(x0, y0, x1, y1, True)
    if width is not None:
        fill(x0 + width, y0 + width, x1 - width, y1 - width, False)
    return mask


def _disk(r):
    """The brush footprint: the cells with dx² + dy² <= r² + r. The web editor's
    stroke preview (brushMask.ts) uses the same rule, so it shows the real cells."""
    d = np.arange(-r, r + 1)
    return d[None, :] ** 2 + d[:, None] ** 2 <= r * r + r


def _line_cells(a, b):
    """Bresenham cells from a to b, both ends included (as brushMask.ts walks them)."""
    (x0, y0), (x1, y1) = a, b
    dx, dy = abs(x1 - x0), -abs(y1 - y0)
    sx, sy = (1 if x0 < x1 else -1), (1 if y0 < y1 else -1)
    err = dx + dy
    cells = [(x0, y0)]
    while (x0, y0) != (x1, y1):
        e2 = 2 * err
        if e2 >= dy:
            err += dy
            x0 += sx
        if e2 <= dx:
            err += dx
            y0 += sy
        cells.append((x0, y0))
    return cells


def _brush_mask(size, points, r):
    """Every cell a round brush of radius r covers along points, as a (rows, cols)
    bool array (what 'paint' and 'restore' change)."""
    pts = [_point(p) for p in points]
    cells = {pts[0]}
    for a, b in zip(pts, pts[1:]):
        cells.update(_line_cells(a, b))
    w, h = size
    mask = np.zeros((h, w), dtype=bool)
    disk = _disk(r)
    for x, y in cells:
        x0, y0 = x - r, y - r
        cx0, cy0 = max(x0, 0), max(y0, 0)
        cx1, cy1 = min(x + r + 1, w), min(y + r + 1, h)
        if cx0 < cx1 and cy0 < cy1:
            mask[cy0:cy1, cx0:cx1] |= disk[cy0 - y0:cy1 - y0, cx0 - x0:cx1 - x0]
    return mask


def _restore(grid, source, turned, op):
    """Every cell under the brush takes the original map's value at the same
    map-frame point (spec §5.3); unknown where the original has no cell."""
    w, h = grid.image.size
    mask = _brush_mask((w, h), op['points'], op['radius'])
    out = np.array(grid.image)
    hit_rows, hit_cols = np.flatnonzero(mask.any(axis=1)), np.flatnonzero(mask.any(axis=0))
    if not hit_rows.size:
        return Grid(Image.fromarray(out), grid.resolution, grid.origin)
    left, right = hit_cols[0], hit_cols[-1] + 1
    top, bottom = hit_rows[0], hit_rows[-1] + 1
    res = grid.resolution
    ox, oy, _ = grid.origin
    # Crop keeps the map frame; rotate turned it by `turned`, so turn back.
    th = math.radians(-turned)
    c, s = math.cos(th), math.sin(th)
    src = np.asarray(source.image)
    sw, sh = source.image.size
    sox, soy, _ = source.origin
    # Row blocks over the brushed box, so a huge brush stays within bounded memory.
    for r0 in range(top, bottom, ROWS_PER_BLOCK):
        r1 = min(r0 + ROWS_PER_BLOCK, bottom)
        rows, cols = np.nonzero(mask[r0:r1, left:right])
        if not rows.size:
            continue
        rows += r0
        cols += left
        x = ox + (cols + 0.5) * res
        y = oy + (h - rows - 0.5) * res
        sx, sy = c * x - s * y, s * x + c * y
        scol = np.floor((sx - sox) / source.resolution).astype(np.int64)
        srow = np.floor(sh - (sy - soy) / source.resolution).astype(np.int64)
        inside = (scol >= 0) & (scol < sw) & (srow >= 0) & (srow < sh)
        vals = np.full(rows.shape, VALUES['unknown'], dtype=np.uint8)
        vals[inside] = src[srow[inside], scol[inside]]
        out[rows, cols] = vals
    return Grid(Image.fromarray(out), grid.resolution, grid.origin)


def _crop(grid, a, b):
    w, h = grid.image.size
    x0, x1 = sorted((a[0], b[0]))
    y0, y1 = sorted((a[1], b[1]))
    x0, y0, x1, y1 = max(x0, 0), max(y0, 0), min(x1, w - 1), min(y1, h - 1)
    if x0 > x1 or y0 > y1:
        raise EditError('crop box is outside the map')
    ox, oy, oyaw = grid.origin
    s = grid.resolution
    # The origin is the bottom-left corner: it moves by the removed left and bottom margins.
    return Grid(grid.image.crop((x0, y0, x1 + 1, y1 + 1)), s,
                (ox + x0 * s, oy + (h - 1 - y1) * s, oyaw))


def _rotate(grid, degrees):
    if abs(math.remainder(degrees, 360)) < 1e-9:
        return grid
    th = math.radians(degrees)
    c, s = math.cos(th), math.sin(th)
    w, h = grid.image.size
    res = grid.resolution
    ox, oy, oyaw = grid.origin
    # nav2's map_server ignores origin yaw, so resample the image about the
    # map-frame origin and give the result the bounding box of the rotated extent.
    corners = [(ox, oy), (ox + w * res, oy), (ox, oy + h * res), (ox + w * res, oy + h * res)]
    xs = [c * x - s * y for x, y in corners]
    ys = [s * x + c * y for x, y in corners]
    minx, miny = min(xs), min(ys)
    nw = max(1, math.ceil((max(xs) - minx) / res - 1e-6))
    nh = max(1, math.ceil((max(ys) - miny) / res - 1e-6))
    if max(nw, nh) > MAX_SIDE:
        raise EditError(f'rotated map would be {nw}x{nh} px (max {MAX_SIDE})')
    if nw * nh > MAX_CELLS:
        raise EditError(f'rotated map would be {nw}x{nh} px (max {MAX_CELLS} cells)')
    # World point at the centre of every output cell, rotated back into the source,
    # resampled a block of rows at a time so the temporaries stay small.
    src = np.asarray(grid.image)
    wx = minx + (np.arange(nw) + 0.5)[None, :] * res
    out = np.full((nh, nw), VALUES['unknown'], dtype=np.uint8)
    for r0 in range(0, nh, ROWS_PER_BLOCK):
        r1 = min(r0 + ROWS_PER_BLOCK, nh)
        wy = miny + (nh - (np.arange(r0, r1) + 0.5))[:, None] * res
        sx = c * wx + s * wy
        sy = -s * wx + c * wy
        col = np.floor((sx - ox) / res).astype(np.int64)
        row = np.floor(h - (sy - oy) / res).astype(np.int64)
        inside = (col >= 0) & (col < w) & (row >= 0) & (row < h)
        block = out[r0:r1]
        block[inside] = src[row[inside], col[inside]]
    return Grid(Image.fromarray(out), res, (minx, miny, oyaw))
