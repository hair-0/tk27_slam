import pytest

from map_studio.names import check_map_name, check_pose_name


@pytest.mark.parametrize('name', ['1104', '0406.map', 'xlab_gpsr-2', 'a'])
def test_valid_map_names(name):
    assert check_map_name(name) == name


@pytest.mark.parametrize('name', ['', '..', '../etc', 'a/b', 'a..b', '.hidden',
                                  'x.poses', 'has space', 'ünï', 'a' * 101])
def test_invalid_map_names(name):
    with pytest.raises(ValueError):
        check_map_name(name)


@pytest.mark.parametrize('name', ['kitchen', 'table_scan_1', 'A1', '123'])
def test_valid_pose_names(name):
    assert check_pose_name(name) == name


@pytest.mark.parametrize('name', ['', 'has space', 'a-b', 'a.b', 'x' * 65, 'ü'])
def test_invalid_pose_names(name):
    with pytest.raises(ValueError):
        check_pose_name(name)
