import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache

PW = "Sehr-sicheres-Passwort-42"


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def ana(db):
    return get_user_model().objects.create_user(username="ana", password=PW)


@pytest.fixture
def admin(db):
    return get_user_model().objects.create_superuser(username="admin", password=PW, email="")


@pytest.fixture
def mfa_required(settings):
    settings.TACHYON_MFA_REQUIRED = True
    return settings
