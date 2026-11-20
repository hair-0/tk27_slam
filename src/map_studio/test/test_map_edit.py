import math

import numpy as np
from PIL import Image
import pytest

from map_studio import map_edit
from map_studio.map_edit import VALUES, EditError, Grid, apply_ops, carry_pose, check_ops

FREE, OCC, UNK = VALUES['free'], VALUES['occupied'], VALUES['unknown']


def grid(w=4, h=3, origin=(-1.0, -2.0, 0.0), res=0.05, fill=FREE):
    return Grid(Image.new('L', (w, h), fill), res, origin)


def px(g):
    return np.asarray(g.image)


def cell_at(g, x, y):
    """(col, row) of the cell containing world point (x, y)."""
    w, h = g.image.size
    return (math.floor((x - g.origin[0]) / g.resolution),
            math.floor(h - (y - g.origin[1]) / g.resolution))


def centre(g, col, row):
    """World point at the centre of cell (col, row)."""
    h = g.image.size[1]
    return (g.origin[0] + (col + 0.5) * g.resolution,
            g.origin[1] + (h - row - 0.5) * g.resolution)


def test_rect_is_filled_and_inclusive():
    g = apply_ops(grid(), [{'op': 'rect', 'value': 'occupied', 'from': [2, 1], 'to': [1, 0]}])
    assert px(g).tolist() == [[FREE, OCC, OCC, FREE], [FREE, OCC, OCC, FREE], [FREE] * 4]


def test_line_and_values():
    g = apply_ops(grid(), [{'op': 'line', 'value': 'unknown', 'width': 1, 'from': [0, 2], 'to': [3, 2]}])
    assert px(g)[2].tolist() == [UNK] * 4
    assert px(g)[0].tolist() == [FREE] * 4


def test_paint_stroke_is_continuous_and_round():
    g = apply_ops(grid(20, 20), [{'op': 'paint', 'value': 'occupied', 'radius': 1,
                                  'points': [[3, 10], [16, 10]]}])
    a = px(g)
    assert all(a[10, c] == OCC for c in range(3, 17))      # no gap between the two points
    assert a[9, 10] == OCC and a[11, 10] == OCC             # width 2r+1 = 3
    assert a[10, 0] == FREE and a[5, 10] == FREE


# The web editor draws the stroke preview from these same rules (brushMask.ts); the
# expected values below are repeated in brushMask.test.ts so both sides stay equal.
def test_brush_disk_shape():
    assert map_edit._disk(0).astype(int).tolist() == [[1]]
    assert map_edit._disk(1).astype(int).tolist() == [[1, 1, 1], [1, 1, 1], [1, 1, 1]]
    assert map_edit._disk(2).astype(int).tolist() == [
        [0, 1, 1, 1, 0], [1, 1, 1, 1, 1], [1, 1, 1, 1, 1], [1, 1, 1, 1, 1], [0, 1, 1, 1, 0]]
    assert [int(row.sum()) // 2 for row in map_edit._disk(7)] == [2, 4, 5, 6, 6, 7, 7, 7, 7, 7, 6, 6, 5, 4, 2]


def test_line_cells_bresenham():
    assert map_edit._line_cells((0, 0), (5, 2)) == [(0, 0), (1, 0), (2, 1), (3, 1), (4, 2), (5, 2)]
    assert map_edit._line_cells((3, 3), (3, 3)) == [(3, 3)]
    assert map_edit._line_cells((2, 5), (0, 0)) == [(2, 5), (2, 4), (1, 3), (1, 2), (0, 1), (0, 0)]


def test_paint_is_exactly_the_disk_along_the_path():
    g = apply_ops(grid(12, 9), [{'op': 'paint', 'value': 'occupied', 'radius': 2,
                                 'points': [[2, 4], [9, 4]]}])
    want = np.zeros((9, 12), dtype=bool)
    disk = map_edit._disk(2)
    for x in range(2, 10):
        want[2:7, x - 2:x + 3] |= disk
    assert (px(g) == OCC).tolist() == want.tolist()


def test_paint_near_the_edge_is_clipped():
    g = apply_ops(grid(4, 3), [{'op': 'paint', 'value': 'occupied', 'radius': 2, 'points': [[-1, 0]]}])
    assert (px(g) == OCC).astype(int).tolist() == [[1, 1, 0, 0], [1, 1, 0, 0], [1, 0, 0, 0]]


def test_stroke_length_is_capped():
    far = map_edit.MAX_STROKE_CELLS
    with pytest.raises(EditError, match='stroke too long'):
        check_ops([{'op': 'paint', 'value': 'free', 'radius': 0, 'points': [[0, 0], [far, 0]]}])
    with pytest.raises(EditError, match='stroke too long'):
        check_ops([{'op': 'restore', 'radius': 0, 'points': [[0, 0], [0, far]]}])
    with pytest.raises(EditError, match='stroke too long'):
        check_ops([{'op': 'line', 'value': 'free', 'width': 1, 'from': [0, 0], 'to': [far, far]}])
    check_ops([{'op': 'paint', 'value': 'free', 'radius': 0, 'points': [[0, 0], [far - 1, 0]]}])


def test_line_is_the_brush_footprint_between_its_ends():
    # width 5 = radius 2: the same cells as a 2-point paint stroke (what the editor previews)
    g = apply_ops(grid(14, 10), [{'op': 'line', 'value': 'occupied', 'width': 5, 'from': [2, 3], 'to': [11, 6]}])
    want = map_edit._brush_mask((14, 10), [[2, 3], [11, 6]], 2)
    assert (px(g) == OCC).tolist() == want.tolist()


def test_rect_is_inclusive_of_both_corners():
    g = apply_ops(grid(6, 5), [{'op': 'rect', 'value': 'occupied', 'from': [4, 3], 'to': [1, 1]}])
    want = np.zeros((5, 6), dtype=bool)
    want[1:4, 1:5] = True
    assert (px(g) == OCC).tolist() == want.tolist()


def test_hollow_rect_is_a_frame_of_its_width():
    g = apply_ops(grid(10, 8), [{'op': 'rect', 'value': 'occupied', 'width': 2, 'from': [1, 1], 'to': [8, 6]}])
    want = np.zeros((8, 10), dtype=bool)
    want[1:7, 1:9] = True
    want[3:5, 3:7] = False          # the inside, 2 cells in from every edge
    assert (px(g) == OCC).tolist() == want.tolist()


def test_hollow_rect_thicker_than_the_box_is_filled():
    g = apply_ops(grid(10, 8), [{'op': 'rect', 'value': 'occupied', 'width': 3, 'from': [1, 1], 'to': [5, 6]}])
    want = np.zeros((8, 10), dtype=bool)
    want[1:7, 1:6] = True
    assert (px(g) == OCC).tolist() == want.tolist()


def test_hollow_rect_is_clipped_at_the_edge():
    g = apply_ops(grid(6, 5), [{'op': 'rect', 'value': 'occupied', 'width': 1, 'from': [-2, -2], 'to': [3, 2]}])
    want = np.zeros((5, 6), dtype=bool)
    want[0:3, 0:4] = True
    want[0:2, 0:3] = False          # inside starts at -1 (off the map) and ends at col 2 / row 1
    assert (px(g) == OCC).tolist() == want.tolist()


def test_single_point_radius_zero_is_one_cell():
    g = apply_ops(grid(), [{'op': 'paint', 'value': 'occupied', 'radius': 0, 'points': [[1, 1]]}])
    assert int((px(g) == OCC).sum()) == 1 and px(g)[1, 1] == OCC


def test_paint_does_not_move_the_map():
    g = apply_ops(grid(), [{'op': 'rect', 'value': 'free', 'from': [0, 0], 'to': [0, 0]}])
    assert (g.resolution, g.origin, g.image.size) == (0.05, (-1.0, -2.0, 0.0), (4, 3))


def test_crop_size_and_origin():
    # 4x3 map, origin (-1, -2). Keep cols 1..2, rows 0..1 -> removed: 1 col left, 1 row bottom.
    g = apply_ops(grid(), [{'op': 'crop', 'from': [2, 1], 'to': [1, 0]}])
    assert g.image.size == (2, 2)
    assert g.origin == pytest.approx((-0.95, -1.95, 0.0))


def test_crop_keeps_world_coordinates():
    src = apply_ops(grid(10, 8), [{'op': 'rect', 'value': 'occupied', 'from': [6, 2], 'to': [6, 2]}])
    world = centre(src, 6, 2)
    g = apply_ops(src, [{'op': 'crop', 'from': [3, 1], 'to': [8, 5]}])
    c, r = cell_at(g, *world)
    assert px(g)[r, c] == OCC


def test_crop_is_clamped_and_outside_is_rejected():
    g = apply_ops(grid(), [{'op': 'crop', 'from': [-5, -5], 'to': [1, 1]}])
    assert g.image.size == (2, 2)
    with pytest.raises(EditError, match='op 1 \\(crop\\): crop box is outside the map'):
        apply_ops(grid(), [{'op': 'crop', 'from': [10, 10], 'to': [20, 20]}])


def test_rotate_90_size_and_origin():
    # Extent [-1, -0.8] x [-2, -1.85]; (x, y) -> (-y, x) gives [1.85, 2] x [-1, -0.8].
    g = apply_ops(grid(), [{'op': 'rotate', 'degrees': 90}])
    assert g.image.size == (3, 4)
    assert g.origin[0] == pytest.approx(1.85) and g.origin[1] == pytest.approx(-1.0)


@pytest.mark.parametrize('degrees', [90, -90, 180, 30, -45])
def test_rotate_moves_a_feature_with_the_frame(degrees):
    src = apply_ops(grid(21, 21, origin=(-0.5, 0.2, 0.0)),
                    [{'op': 'rect', 'value': 'occupied', 'from': [9, 9], 'to': [11, 11]}])
    x, y = centre(src, 10, 10)
    g = apply_ops(src, [{'op': 'rotate', 'degrees': degrees}])
    th = math.radians(degrees)
    c, r = cell_at(g, math.cos(th) * x - math.sin(th) * y, math.sin(th) * x + math.cos(th) * y)
    assert px(g)[r, c] == OCC


def test_rotate_fills_new_corners_with_unknown():
    g = apply_ops(grid(10, 10), [{'op': 'rotate', 'degrees': 45}])
    assert px(g)[0, 0] == UNK
    assert (px(g) == FREE).any()


@pytest.mark.parametrize('degrees', [0, 360, -360])
def test_rotate_full_turn_is_identity(degrees):
    src = apply_ops(grid(), [{'op': 'rect', 'value': 'occupied', 'from': [0, 0], 'to': [1, 0]}])
    g = apply_ops(src, [{'op': 'rotate', 'degrees': degrees}])
    assert g.image.size == src.image.size and g.origin == src.origin
    assert px(g).tolist() == px(src).tolist()


def test_carry_pose_rotates_xy_and_yaw():
    ops = [{'op': 'crop', 'from': [0, 0], 'to': [1, 1]}, {'op': 'rotate', 'degrees': 90},
           {'op': 'rect', 'value': 'free', 'from': [0, 0], 'to': [0, 0]}]
    x, y, yaw = carry_pose(1.0, 0.0, 0.25, ops)
    assert (x, y) == pytest.approx((0.0, 1.0)) and yaw == pytest.approx(0.25 + math.pi / 2)
    assert carry_pose(1.0, 2.0, 0.5, ops[:1]) == (1.0, 2.0, 0.5)


def test_pose_lands_on_same_cell_after_rotate():
    src = apply_ops(grid(30, 30, origin=(-0.7, -0.3, 0.0)),
                    [{'op': 'rect', 'value': 'occupied', 'from': [11, 17], 'to': [13, 19]}])
    x, y = centre(src, 12, 18)
    ops = [{'op': 'rotate', 'degrees': 33}, {'op': 'crop', 'from': [2, 2], 'to': [38, 38]}]
    g = apply_ops(src, ops)
    nx, ny, _ = carry_pose(x, y, 0.0, ops)
    c, r = cell_at(g, nx, ny)
    assert px(g)[r, c] == OCC


@pytest.mark.parametrize('op, message', [
    ({'op': 'warp'}, "unknown op 'warp'"),
    ({'op': 'rect', 'value': 'lava', 'from': [0, 0], 'to': [1, 1]}, 'value must be one of'),
    ({'op': 'rect', 'value': 'free', 'from': [0.5, 0], 'to': [1, 1]}, 'integer'),
    ({'op': 'rect', 'value': 'free', 'from': [True, 0], 'to': [1, 1]}, 'integer'),
    ({'op': 'line', 'value': 'free', 'width': 0, 'from': [0, 0], 'to': [1, 1]}, 'width'),
    ({'op': 'rect', 'value': 'free', 'width': 0, 'from': [0, 0], 'to': [1, 1]}, 'width'),
    ({'op': 'rect', 'value': 'free', 'width': True, 'from': [0, 0], 'to': [1, 1]}, 'width'),
    ({'op': 'paint', 'value': 'free', 'radius': 1, 'points': []}, 'points'),
    ({'op': 'rotate', 'degrees': float('nan')}, 'degrees'),
    ({'op': 'rotate', 'degrees': 400}, 'degrees'),
    ('rect', 'must be an object'),
])
def test_bad_ops_are_rejected_with_their_number(op, message):
    with pytest.raises(EditError, match='op 2 ') as e:
        check_ops([{'op': 'rotate', 'degrees': 10}, op])
    assert message in str(e.value)


def test_too_many_ops():
    with pytest.raises(EditError, match='too many'):
        check_ops([{'op': 'rotate', 'degrees': 1}] * 2001)


def test_source_grid_is_not_mutated():
    src = grid()
    apply_ops(src, [{'op': 'rect', 'value': 'occupied', 'from': [0, 0], 'to': [3, 2]}])
    assert (px(src) == FREE).all()


def test_rotate_too_many_cells_is_rejected(monkeypatch):
    monkeypatch.setattr(map_edit, 'MAX_CELLS', 10)
    with pytest.raises(EditError, match='cells'):
        apply_ops(grid(), [{'op': 'rotate', 'degrees': 45}])


def test_rotate_in_blocks_matches(monkeypatch):
    src = apply_ops(grid(21, 21, origin=(-0.5, 0.2, 0.0)),
                    [{'op': 'rect', 'value': 'occupied', 'from': [3, 12], 'to': [7, 15]}])
    ref = apply_ops(src, [{'op': 'rotate', 'degrees': 30}])
    monkeypatch.setattr(map_edit, 'ROWS_PER_BLOCK', 3)
    g = apply_ops(src, [{'op': 'rotate', 'degrees': 30}])
    assert g.image.size == ref.image.size and g.origin == ref.origin
    assert px(g).tolist() == px(ref).tolist()


def pattern_grid(w=12, h=9, origin=(-0.3, 0.4, 0.0)):
    rng = np.random.default_rng(7)
    a = rng.choice(np.array([FREE, OCC, UNK], dtype=np.uint8), size=(h, w))
    return Grid(Image.fromarray(a), 0.05, origin)


def everything(g, radius=200):
    """A restore/paint stroke that covers the whole image."""
    w, h = g.image.size
    return [[w // 2, h // 2]], radius


def test_restore_undoes_paint_in_place():
    src = pattern_grid()
    painted = apply_ops(src, [{'op': 'rect', 'value': 'occupied', 'from': [0, 0], 'to': [11, 8]}])
    assert (px(painted) == OCC).all()
    pts, r = everything(painted)
    g = apply_ops(src, [{'op': 'rect', 'value': 'occupied', 'from': [0, 0], 'to': [11, 8]},
                        {'op': 'restore', 'radius': r, 'points': pts}])
    assert px(g).tolist() == px(src).tolist()


def test_restore_only_touches_the_brush():
    src = pattern_grid()
    ops = [{'op': 'rect', 'value': 'occupied', 'from': [0, 0], 'to': [11, 8]},
           {'op': 'restore', 'radius': 0, 'points': [[3, 4]]}]
    a = px(apply_ops(src, ops))
    assert a[4, 3] == px(src)[4, 3]
    assert int((a != OCC).sum()) <= 1


@pytest.mark.parametrize('degrees', [90, -90, 180])
def test_restore_through_rotate_and_crop_matches_unedited(degrees):
    src = pattern_grid()
    turned = [{'op': 'rotate', 'degrees': degrees}, {'op': 'crop', 'from': [1, 1], 'to': [7, 9]}]
    expected = apply_ops(src, turned)
    w, h = expected.image.size
    pts, r = everything(expected)
    g = apply_ops(src, turned + [{'op': 'rect', 'value': 'unknown', 'from': [0, 0], 'to': [w - 1, h - 1]},
                                 {'op': 'restore', 'radius': r, 'points': pts}])
    assert (g.image.size, g.origin) == (expected.image.size, expected.origin)
    assert px(g).tolist() == px(expected).tolist()


def test_restore_spans_row_blocks(monkeypatch):
    monkeypatch.setattr(map_edit, 'ROWS_PER_BLOCK', 3)   # many blocks on a small map
    src = pattern_grid()
    turned = [{'op': 'rotate', 'degrees': 90}]
    expected = apply_ops(src, turned)
    w, h = expected.image.size
    pts, r = everything(expected)
    g = apply_ops(src, turned + [{'op': 'rect', 'value': 'occupied', 'from': [0, 0], 'to': [w - 1, h - 1]},
                                 {'op': 'restore', 'radius': r, 'points': pts}])
    assert px(g).tolist() == px(expected).tolist()


def test_restore_outside_the_original_is_unknown():
    src = grid(10, 10, fill=FREE)
    turned = apply_ops(src, [{'op': 'rotate', 'degrees': 45}])
    pts, r = everything(turned)
    g = apply_ops(src, [{'op': 'rotate', 'degrees': 45},
                        {'op': 'rect', 'value': 'occupied', 'from': [0, 0], 'to': [30, 30]},
                        {'op': 'restore', 'radius': r, 'points': pts}])
    assert px(g)[0, 0] == UNK                      # a corner the original never covered
    assert px(g).tolist() == px(turned).tolist()   # same as the plain rotate


def test_restore_keeps_poses():
    ops = [{'op': 'restore', 'radius': 1, 'points': [[1, 1]]}]
    assert carry_pose(1.0, 2.0, 0.5, ops) == (1.0, 2.0, 0.5)


@pytest.mark.parametrize('op, message', [
    ({'op': 'restore', 'radius': -1, 'points': [[0, 0]]}, 'radius'),
    ({'op': 'restore', 'radius': 1, 'points': []}, 'points'),
    ({'op': 'restore', 'radius': 1, 'points': [[0.5, 0]]}, 'integer'),
])
def test_bad_restore_ops(op, message):
    with pytest.raises(EditError, match='op 1 \\(restore\\)') as e:
        check_ops([op])
    assert message in str(e.value)
