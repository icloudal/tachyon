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


def _bump(key: str) -> int:
    if cache.add(key, 1, WINDOW_SECONDS):
        return 1
    try:
        return int(cache.incr(key))
    except ValueError:
        cache.set(key, 1, WINDOW_SECONDS)
        return 1


def acquire(username: str, ip: str) -> bool:
    """Versuch zuerst zählen, dann prüfen (atomar über incr): parallele Anfragen können das Limit nicht
    umgehen. False: gesperrt. Nach Erfolg succeeded() aufrufen, sonst bleibt der Versuch als Fehlversuch gezählt"""
    per_user = _bump(_key("user", username))
    per_ip = _bump(_key("ip", ip))
    return per_user <= MAX_PER_USER and per_ip <= MAX_PER_IP


def succeeded(username: str, ip: str) -> None:
    """Erfolgreiche Anmeldung: Zähler des Benutzers löschen und den eigenen Versuch beim IP-Zähler zurücknehmen"""
    cache.delete(_key("user", username))
    try:
        if cache.decr(_key("ip", ip)) < 0:
            cache.delete(_key("ip", ip))
    except ValueError:
        pass


def is_locked(username: str, ip: str) -> bool:
    return _count(_key("user", username)) >= MAX_PER_USER or _count(_key("ip", ip)) >= MAX_PER_IP


def register_failure(username: str, ip: str) -> None:
    _bump(_key("user", username))
    _bump(_key("ip", ip))


def reset(username: str, ip: str) -> None:
    # Nur der Zähler des Benutzers: ein gültiges Konto darf den IP-Zähler nicht zurücksetzen können
    cache.delete(_key("user", username))


# Maschinen-Endpunkte (Webhooks, Provisioning-Callback): Fehlversuche pro IP
MAX_KEY_FAILURES = 30


def key_blocked(endpoint: str, ip: str) -> bool:
    return _count(_key(endpoint, ip)) >= MAX_KEY_FAILURES


def key_failure(endpoint: str, ip: str) -> None:
    _bump(_key(endpoint, ip))
