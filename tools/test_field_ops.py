"""Field map publication regressions without a live ROS graph."""

from pathlib import Path

import pytest
import yaml

import field_ops


def staged_archive(tmp_path, *, absolute_image=False):
    directory = tmp_path / 'staged files'
    directory.mkdir()
    base = directory / 'site'
    pgm = base.with_suffix('.pgm')
    image = str(pgm) if absolute_image else pgm.name
    for suffix in ('.pgm', '.data', '.posegraph'):
        base.with_suffix(suffix).write_bytes(b'fixture')
    base.with_suffix('.yaml').write_text(yaml.safe_dump({'image': image, 'resolution': 0.05}))
    return base


def test_map_archive_references_final_image(tmp_path):
    staged = staged_archive(tmp_path, absolute_image=True)
    final = tmp_path / 'site'

    field_ops.check_archive(staged)
    field_ops.publish_archive(staged, final)

    assert {file.suffix for file in tmp_path.iterdir() if file.is_file()} == set(field_ops.SUFFIXES)
    content = yaml.safe_load(final.with_suffix('.yaml').read_text())
    assert content == {'image': 'site.pgm', 'resolution': 0.05}


def test_incomplete_archive_is_rejected(tmp_path):
    staged = staged_archive(tmp_path)
    staged.with_suffix('.posegraph').unlink()

    with pytest.raises(RuntimeError, match='nonempty site.posegraph'):
        field_ops.check_archive(staged)


def test_publish_collision_reverses_partial_commit(tmp_path, monkeypatch):
    staged = staged_archive(tmp_path)
    final = tmp_path / 'site'
    real_link = field_ops.os.link

    def link(source, destination):
        if source.suffix == '.data':
            # Another writer claimed one of the paths after our collision check.
            Path(destination).write_bytes(b'already saved')
        real_link(source, destination)

    monkeypatch.setattr(field_ops.os, 'link', link)
    with pytest.raises(FileExistsError):
        field_ops.publish_archive(staged, final)
    assert final.with_suffix('.data').read_bytes() == b'already saved'
    assert all(not final.with_suffix(suffix).exists()
               for suffix in ('.pgm', '.posegraph', '.yaml'))
