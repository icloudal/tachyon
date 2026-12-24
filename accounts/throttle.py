"""Lockout after too many failed sign-ins, per username and per IP

Usernames are hashed, so that no plain names end up in the cache"""

import hashlib

from django.core.cache import cache

WINDOW_SECONDS = 15 * 60
MAX_PER_USER = 5
MAX_PER_IP = 20


def _key(kind: str, value: str) -> str:
    digest = hashlib.sha256(value.strip().lower().encode()).hexdigest()
    return f"login-fail:{kind}:{digest}"


def _count(key: str) -> int:
    return int(cache.get(key, 0))


def _bump(key: str) -> int:
    if cache.add(key, 1, WINDOW_SECONDS):
        return 1
    try:
        return int(cache.incr(key))
    except ValueError:
        cache.set(key, 1, WINDOW_SECONDS)
        return 1


def acquire(username: str, ip: str) -> bool:
    """Count the attempt first, then check (atomic with incr): parallel requests cannot get around the limit. False:
    locked out. Call succeeded() after a success, otherwise the attempt stays counted as a failure"""
    per_user = _bump(_key("user", username))
    per_ip = _bump(_key("ip", ip))
    return per_user <= MAX_PER_USER and per_ip <= MAX_PER_IP


def succeeded(username: str, ip: str) -> None:
    """Successful sign-in: clear the counter of the user and take back the own attempt from the IP counter"""
    cache.delete(_key("user", username))
    try:
        if cache.decr(_key("ip", ip)) < 0:
            cache.delete(_key("ip", ip))
    except ValueError:
        pass


def is_locked(username: str, ip: str) -> bool:
    return _count(_key("user", username)) >= MAX_PER_USER or _count(_key("ip", ip)) >= MAX_PER_IP


# Machine endpoints (webhooks, provisioning callback): failed attempts per IP
MAX_KEY_FAILURES = 30


def key_blocked(endpoint: str, ip: str) -> bool:
    return _count(_key(endpoint, ip)) >= MAX_KEY_FAILURES


def key_failure(endpoint: str, ip: str) -> None:
    _bump(_key(endpoint, ip))
