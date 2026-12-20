"""Sperre nach zu vielen Fehlanmeldungen, pro Benutzername und pro IP

Benutzernamen werden gehasht, damit im Cache keine Klartext-Namen landen
"""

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


def _bump(key: str) -> None:
    if cache.add(key, 1, WINDOW_SECONDS):
        return
    try:
        cache.incr(key)
    except ValueError:
        cache.set(key, 1, WINDOW_SECONDS)


def is_locked(username: str, ip: str) -> bool:
    return _count(_key("user", username)) >= MAX_PER_USER or _count(_key("ip", ip)) >= MAX_PER_IP


def register_failure(username: str, ip: str) -> None:
    _bump(_key("user", username))
    _bump(_key("ip", ip))


def reset(username: str, ip: str) -> None:
    # Nur der Zähler des Benutzers: ein gültiges Konto darf den IP-Zähler nicht zurücksetzen können
    cache.delete(_key("user", username))
