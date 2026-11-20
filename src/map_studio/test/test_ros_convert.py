import io
import math
from array import array

from PIL import Image
import pytest

from map_studio.ros_convert import (
    HealthTracker, LiveMap, grid_to_png, scan_points, tf_health_keys, yaw_from_quat)


def pixels(png):
    img = Image.open(io.BytesIO(png))
    assert img.mode == 'L'
    return img.size, list(img.tobytes())


def test_grid_to_png_trinary_and_flipped():
    # grid row 0 is the bottom of the map; the image's first row is the top.
    data = array('b', [-1, 0, 25,      # bottom row
                       26, 64, 65,
                       100, 50, -1])   # top row
    size, px = pixels(grid_to_png(3, 3, data))
    assert size == (3, 3)
    assert px == [0, 205, 205,
                  205, 205, 0,
                  205, 254, 254]


def test_grid_to_png_accepts_lists():
    size, px = pixels(grid_to_png(2, 1, [-1, 100]))
    assert px == [205, 0]


@pytest.mark.parametrize('w, h, n', [(3, 3, 8), (0, 0, 0)])
def test_grid_to_png_rejects_bad_sizes(w, h, n):
    with pytest.raises(ValueError):
        grid_to_png(w, h, [0] * n)


def test_yaw_from_quat():
    assert yaw_from_quat(0, 0, 0, 1) == 0
    assert yaw_from_quat(0, 0, math.sin(0.5), math.cos(0.5)) == pytest.approx(1.0)


def test_live_map_meta():
    m = LiveMap(7, 30, 20, 0.05, (-1.0, -2.0, 0.0), b'png')
    assert m.meta() == {'name': 'live', 'width': 30, 'height': 20, 'resolution': 0.05,
                        'origin': [-1.0, -2.0, 0.0], 'mtime': 7}


def test_scan_points_in_map_frame():
    # Sensor at (1, 2) facing +y; beams at 0 and +90 deg relative to the sensor.
    pts = scan_points([1.0, 2.0], 0.0, math.pi / 2, 0.1, 10.0, (1.0, 2.0, math.pi / 2))
    assert pts == pytest.approx([1.0, 3.0, -1.0, 2.0], abs=1e-3)


def test_scan_points_skips_bad_ranges():
    ranges = [math.inf, math.nan, 0.01, 50.0, 1.0]
    pts = scan_points(ranges, 0.0, 0.0, 0.1, 10.0, (0.0, 0.0, 0.0))
    assert pts == [1.0, 0.0]


def test_scan_points_decimates():
    pts = scan_points([1.0] * 1000, 0.0, 0.001, 0.1, 10.0, (0, 0, 0), max_points=100)
    assert len(pts) // 2 <= 100


@pytest.mark.parametrize('parent, child, keys', [
    ('odom', 'base_link', ['odom']),
    ('/odom', '/base_link', ['odom']),
    ('map', 'odom', ['tf']),
    ('map', 'base_link', ['odom', 'tf']),
    ('base_link', 'livox360', []),
])
def test_tf_health_keys(parent, child, keys):
    assert sorted(tf_health_keys(parent, child)) == keys


def test_health_tracker():
    t = [10.0]
    h = HealthTracker(lambda: t[0])
    assert h.ages() == {'scan': None, 'odom': None, 'tf': None, 'map': None}
    h.mark('scan')
    t[0] = 11.234
    assert h.ages()['scan'] == 1.23
