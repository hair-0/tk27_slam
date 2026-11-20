import pytest

from map_studio.fileutil import umask_from_status, write_tmp


def test_umask_from_status():
    assert umask_from_status('Name:\tx\nUmask:\t0002\nPid:\t1\n') == 0o002
    assert umask_from_status('Name:\tx\n') is None


def test_write_tmp_sets_mode_and_cleans_up_on_failure(tmp_path):
    tmp = write_tmp(tmp_path, 'f', lambda f: f.write(b'x'), 0o640)
    assert oct(__import__('os').stat(tmp).st_mode & 0o777) == '0o640'

    def boom(f):
        raise RuntimeError
    before = set(tmp_path.iterdir())
    with pytest.raises(RuntimeError):
        write_tmp(tmp_path, 'g', boom, 0o640)
    assert set(tmp_path.iterdir()) == before
