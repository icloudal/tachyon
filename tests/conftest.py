"""Shared by all tests"""

import pytest
from django.utils import translation


@pytest.fixture(autouse=True)
def _reset_language():
    """Every test starts and ends with the default language, so that a language does not slip into the next test"""
    translation.deactivate()
    yield
    translation.deactivate()
