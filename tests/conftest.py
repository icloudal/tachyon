"""Gemeinsam für alle Tests"""

import pytest
from django.utils import translation


@pytest.fixture(autouse=True)
def _reset_language():
    """Jeder Test beginnt und endet mit der Standardsprache, damit eine Sprache nicht in den nächsten Test rutscht"""
    translation.deactivate()
    yield
    translation.deactivate()
