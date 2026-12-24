import pytest
from django.core.cache import cache

from accounts import throttle


@pytest.fixture(autouse=True)
def _clear():
    cache.clear()


def test_user_limit_five():
    for _ in range(4):
        throttle.acquire("ana", "10.0.0.1")
    assert not throttle.is_locked("ana", "10.0.0.1")
    throttle.acquire("ana", "10.0.0.1")
    assert throttle.is_locked("ana", "10.0.0.2")


def test_ip_limit_twenty_across_users():
    for i in range(20):
        throttle.acquire(f"user{i}", "10.0.0.9")
    assert throttle.is_locked("reload", "10.0.0.9")
    assert not throttle.is_locked("reload", "10.0.0.8")


def test_username_case_insensitive():
    for _ in range(5):
        throttle.acquire("Ana", "1.1.1.1")
    assert throttle.is_locked("ANA", "2.2.2.2")


def test_success_clears_the_user_counter():
    for _ in range(5):
        throttle.acquire("ana", "1.1.1.1")
    throttle.succeeded("ana", "1.1.1.1")
    assert not throttle.is_locked("ana", "1.1.1.1")
