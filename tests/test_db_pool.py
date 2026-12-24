"""Connections to the database: the web server limits them, workers and commands do not"""

import pytest
from django.core.exceptions import ImproperlyConfigured

from tachyon.config import _db_pool


def test_pool_only_when_asked():
    assert _db_pool({}) == {} == _db_pool({"TACHYON_DB_POOL": "0"})
    assert _db_pool({"TACHYON_DB_POOL": "10"})["pool"]["max_size"] == 10


@pytest.mark.parametrize("raw", ["-1", "many", "101"])
def test_bad_values(raw):
    with pytest.raises(ImproperlyConfigured):
        _db_pool({"TACHYON_DB_POOL": raw})
