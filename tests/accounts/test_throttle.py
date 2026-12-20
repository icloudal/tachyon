import pytest
from django.core.cache import cache

from accounts import throttle


@pytest.fixture(autouse=True)
def _clear():
    cache.clear()


def test_user_limit_five():
    for _ in range(4):
        throttle.register_failure("ana", "10.0.0.1")
    assert not throttle.is_locked("ana", "10.0.0.1")
    throttle.register_failure("ana", "10.0.0.1")
    assert throttle.is_locked("ana", "10.0.0.2")


def test_ip_limit_twenty_across_users():
    for i in range(20):
        throttle.register_failure(f"user{i}", "10.0.0.9")
    assert throttle.is_locked("neu", "10.0.0.9")
    assert not throttle.is_locked("neu", "10.0.0.8")


def test_username_case_insensitive():
    for _ in range(5):
        throttle.register_failure("Ana", "1.1.1.1")
    assert throttle.is_locked("ANA", "2.2.2.2")


def test_reset():
    for _ in range(5):
        throttle.register_failure("ana", "1.1.1.1")
    throttle.reset("ana", "1.1.1.1")
    assert not throttle.is_locked("ana", "1.1.1.1")
