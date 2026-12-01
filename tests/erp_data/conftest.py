import pytest

from engine.erp_data.tools import read_tools


@pytest.fixture(autouse=True)
def _reset_connector():
    read_tools._connector = None
    read_tools._field_cache.clear()
    yield
    read_tools._connector = None
    read_tools._field_cache.clear()
