import io
import os

from PIL import Image
import pytest

from map_fixtures import MAP_YAML, write_map
from map_studio.map_edit import VALUES, apply_ops
from map_studio.map_store import BadMapFile, MapExists, MapNotFound, MapStore


def test_info_reads_size_resolution_origin(maps_dir):
    info = MapStore(maps_dir).info('tiny')
    assert (info.width, info.height) == (4, 3)
    assert info.resolution == 0.05
    assert info.origin == (-1.0, -2.0, 0.0)
    assert info.to_json()['origin'] == [-1.0, -2.0, 0.0]


def test_can_resume_requires_both_nonempty_files(maps_dir):
    store = MapStore(maps_dir)
    assert not store.can_resume('tiny')
    (maps_dir / 'tiny.posegraph').write_bytes(b'graph')
    assert not store.can_resume('tiny')
    data = maps_dir / 'tiny.data'
    data.touch()
    assert not store.can_resume('tiny')
    data.write_bytes(b'data')
    assert store.can_resume('tiny')


def test_dotted_map_name(maps_dir):
    write_map(maps_dir, '0406.map')
    assert MapStore(maps_dir).info('0406.map').width == 4


def test_list_skips_pose_files_and_broken_maps(maps_dir):
    write_map(maps_dir, 'other')
    (maps_dir / 'tiny.poses.yaml').write_text('map: tiny\nframe_id: map\nposes: {}\n')
    (maps_dir / 'nopgm.yaml').write_text(MAP_YAML.format(image='missing.pgm'))
    (maps_dir / 'rviz.yaml').write_text('Panels: []\n')
    (maps_dir / 'has space.yaml').write_text(MAP_YAML.format(image='tiny.pgm'))
    assert sorted(i.name for i in MapStore(maps_dir).list()) == ['other', 'tiny']


def test_list_newest_first(maps_dir):
    write_map(maps_dir, 'newer')
    os.utime(maps_dir / 'tiny.yaml', (1, 1))
    assert [i.name for i in MapStore(maps_dir).list()] == ['newer', 'tiny']


def test_missing_map_raises(maps_dir):
    with pytest.raises(MapNotFound):
        MapStore(maps_dir).info('nope')


def test_bad_name_rejected_before_touching_disk(maps_dir):
    with pytest.raises(ValueError):
        MapStore(maps_dir).info('../tiny')


def test_missing_image_is_bad_map_file(maps_dir):
    (maps_dir / 'tiny.pgm').unlink()
    with pytest.raises(BadMapFile):
        MapStore(maps_dir).info('tiny')


def test_png_is_png_of_same_size(maps_dir):
    data = MapStore(maps_dir).png('tiny')
    assert data[:8] == b'\x89PNG\r\n\x1a\n'
    assert Image.open(io.BytesIO(data)).size == (4, 3)


def test_thumbnail_fits_box(maps_dir):
    write_map(maps_dir, 'big', size=(1000, 500))
    img = Image.open(io.BytesIO(MapStore(maps_dir).thumbnail('big', max_px=100)))
    assert img.size == (100, 50)


@pytest.mark.skipif(os.geteuid() == 0, reason='root ignores file modes')
def test_unreadable_yaml_is_bad_map_file_and_list_survives(maps_dir):
    write_map(maps_dir, 'other')
    (maps_dir / 'tiny.yaml').chmod(0)
    try:
        with pytest.raises(BadMapFile):
            MapStore(maps_dir).info('tiny')
        assert [i.name for i in MapStore(maps_dir).list()] == ['other']
    finally:
        (maps_dir / 'tiny.yaml').chmod(0o644)


def test_non_utf8_yaml_is_bad_map_file(maps_dir):
    (maps_dir / 'tiny.yaml').write_bytes(b'\xff\xfe\x00\x81 not utf-8')
    with pytest.raises(BadMapFile):
        MapStore(maps_dir).info('tiny')


def test_absolute_image_outside_maps_dir_rejected(maps_dir, tmp_path_factory):
    outside = tmp_path_factory.mktemp('outside')
    write_map(outside, 'secret')
    (maps_dir / 'abs.yaml').write_text(
        MAP_YAML.format(image=str(outside / 'secret.pgm')))
    with pytest.raises(BadMapFile):
        MapStore(maps_dir).info('abs')


def test_parent_relative_image_outside_maps_dir_rejected(maps_dir):
    write_map(maps_dir.parent, 'up')
    (maps_dir / 'up.yaml').write_text(MAP_YAML.format(image='../up.pgm'))
    with pytest.raises(BadMapFile):
        MapStore(maps_dir).info('up')


def test_symlink_loop_image_is_bad_map_file_and_list_survives(maps_dir):
    write_map(maps_dir, 'other')
    (maps_dir / 'loop.pgm').symlink_to(maps_dir / 'loop.pgm')
    (maps_dir / 'loop.yaml').write_text(MAP_YAML.format(image='loop.pgm'))
    with pytest.raises(BadMapFile):
        MapStore(maps_dir).info('loop')
    assert sorted(i.name for i in MapStore(maps_dir).list()) == ['other', 'tiny']


def test_nul_byte_in_image_is_bad_map_file(maps_dir):
    (maps_dir / 'nul.yaml').write_text(
        MAP_YAML.replace('image: {image}', 'image: "tiny\\0.pgm"'))
    with pytest.raises(BadMapFile):
        MapStore(maps_dir).info('nul')


@pytest.mark.parametrize('bad', ['resolution: .nan', 'resolution: .inf',
                                 'origin: [.nan, 0, 0]', 'origin: [0, .inf, 0]'])
def test_non_finite_metadata_is_bad_map_file_and_list_survives(maps_dir, bad):
    write_map(maps_dir, 'nan')
    key = bad.split(':')[0]
    lines = [bad if l.startswith(key + ':') else l
             for l in (maps_dir / 'nan.yaml').read_text().splitlines()]
    (maps_dir / 'nan.yaml').write_text('\n'.join(lines) + '\n')
    store = MapStore(maps_dir)
    with pytest.raises(BadMapFile):
        store.info('nan')
    assert [i.name for i in store.list()] == ['tiny']


def test_list_survives_map_deleted_mid_listing(maps_dir, monkeypatch):
    write_map(maps_dir, 'gone')
    store = MapStore(maps_dir)
    real = store.info

    def info(name):
        if name == 'gone':
            raise MapNotFound(name)
        return real(name)
    monkeypatch.setattr(store, 'info', info)
    assert [i.name for i in store.list()] == ['tiny']


def test_load_for_edit_returns_grid_and_meta(maps_dir):
    grid, meta = MapStore(maps_dir).load_for_edit('tiny')
    assert grid.image.mode == 'L' and grid.image.size == (4, 3)
    assert (grid.resolution, grid.origin) == (0.05, (-1.0, -2.0, 0.0))
    assert meta['free_thresh'] == 0.25


@pytest.mark.parametrize('change', [('negate: 0', 'negate: 1'), ('mode: trinary', 'mode: scale')])
def test_only_trinary_negate0_is_editable(maps_dir, change):
    (maps_dir / 'odd.pgm').write_bytes((maps_dir / 'tiny.pgm').read_bytes())
    (maps_dir / 'odd.yaml').write_text(MAP_YAML.format(image='odd.pgm').replace(*change))
    with pytest.raises(BadMapFile, match='trinary'):
        MapStore(maps_dir).load_for_edit('odd')


def test_save_new_writes_a_readable_map(maps_dir):
    store = MapStore(maps_dir)
    grid, meta = store.load_for_edit('tiny')
    edited = apply_ops(grid, [{'op': 'rect', 'value': 'occupied', 'from': [0, 0], 'to': [0, 0]},
                              {'op': 'crop', 'from': [0, 0], 'to': [1, 1]}])
    info = store.save_new('tiny_edit', edited, meta)
    assert (info.name, info.width, info.height) == ('tiny_edit', 2, 2)
    assert info.origin == pytest.approx((-1.0, -1.95, 0.0))
    text = (maps_dir / 'tiny_edit.yaml').read_text()
    assert 'image: tiny_edit.pgm' in text and 'mode: trinary' in text and 'negate: 0' in text
    assert 'occupied_thresh: 0.65' in text and 'free_thresh: 0.25' in text
    with Image.open(maps_dir / 'tiny_edit.pgm') as img:
        assert img.getpixel((0, 0)) == VALUES['occupied'] and img.getpixel((1, 1)) == VALUES['free']


def test_save_new_never_overwrites(maps_dir):
    store = MapStore(maps_dir)
    grid, meta = store.load_for_edit('tiny')
    before = (maps_dir / 'tiny.yaml').read_text()
    with pytest.raises(MapExists):
        store.save_new('tiny', grid, meta)
    assert (maps_dir / 'tiny.yaml').read_text() == before
    (maps_dir / 'half.pgm').write_bytes(b'x')         # a stray image alone also blocks the name
    with pytest.raises(MapExists):
        store.save_new('half', grid, meta)
    assert not (maps_dir / 'half.yaml').exists()
    assert not [p for p in maps_dir.iterdir() if p.name.endswith('.tmp')]


def test_save_new_files_use_umask_mode(maps_dir, monkeypatch):
    monkeypatch.setattr('map_studio.fileutil._DEFAULT_MODE', 0o664)
    store = MapStore(maps_dir)
    grid, meta = store.load_for_edit('tiny')
    store.save_new('modes', grid, meta)
    for ext in ('.pgm', '.yaml'):
        assert (maps_dir / f'modes{ext}').stat().st_mode & 0o777 == 0o664
    assert not list(maps_dir.glob('.*.tmp'))
