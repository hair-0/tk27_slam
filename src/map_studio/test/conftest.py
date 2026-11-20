import pytest

from map_fixtures import write_map


@pytest.fixture
def maps_dir(tmp_path):
    write_map(tmp_path, 'tiny')
    return tmp_path
