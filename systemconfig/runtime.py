"""Aktuell gültige Einstellungen: Umgebungsvariable vor Wert aus der Oberfläche vor Standard.

Geprüft wird mit denselben Funktionen wie beim Start (tachyon/config.py). Ohne Werte in der Datenbank gelten
unverändert die Django-Einstellungen. Jeder Prozess merkt sich das Ergebnis und prüft höchstens alle paar
Sekunden, ob sich in der Datenbank etwas geändert hat; Änderungen gelten also nach wenigen Sekunden überall."""

import hashlib
import os
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from django.conf import settings

from .registry import ITEMS

CHECK_EVERY = 5.0
_lock = threading.Lock()
_cache: dict = {"stamp": None, "value": None, "checked": 0.0}


@dataclass(frozen=True)
class Runtime:
    smtp: dict
    oidc: dict | None
    ldap: dict | None
    adhoc_modules: list
    run_cpu_limit: str
    run_memory_limit: str
    backup_keep: int
    beat_backup: bool
    git_allowed_hosts: list
    notify_allowed_hosts: list
    requirements_cache_hours: int = 24
    metrics_token: str = ""
    backup_time: str = "02:17"
    output_keep_days: int = 0
    job_keep_days: int = 0


def server_values() -> dict:
    """Auf dem Server gesetzte Variablen (nicht leer): in der Oberfläche gesperrt"""
    return {k: os.environ[k] for k in ITEMS if os.environ.get(k, "").strip()}


def db_values() -> dict:
    from .models import ConfigValue

    return {c.key: c.plain() for c in ConfigValue.objects.filter(key__in=list(ITEMS))}


def _from_settings() -> Runtime:
    s = settings
    return Runtime(
        smtp={
            "host": s.EMAIL_HOST,
            "port": s.EMAIL_PORT,
            "user": s.EMAIL_HOST_USER,
            "password": s.EMAIL_HOST_PASSWORD,
            "use_tls": s.EMAIL_USE_TLS,
            "use_ssl": s.EMAIL_USE_SSL,
            "from": s.DEFAULT_FROM_EMAIL,
        },
        oidc=s.TACHYON_OIDC,
        ldap=s.TACHYON_LDAP,
        adhoc_modules=list(s.TACHYON_ADHOC_MODULES),
        run_cpu_limit=s.TACHYON_RUN_CPU_LIMIT,
        run_memory_limit=s.TACHYON_RUN_MEMORY_LIMIT,
        backup_keep=s.TACHYON_BACKUP_KEEP,
        beat_backup=s.TACHYON_BEAT_BACKUP,
        git_allowed_hosts=list(getattr(s, "TACHYON_GIT_ALLOWED_HOSTS", [])),
        notify_allowed_hosts=list(s.TACHYON_NOTIFY_ALLOWED_HOSTS),
        requirements_cache_hours=s.TACHYON_REQUIREMENTS_CACHE_HOURS,
        metrics_token=s.TACHYON_METRICS_TOKEN,
        backup_time=getattr(s, "TACHYON_BACKUP_TIME", "02:17"),
        output_keep_days=getattr(s, "TACHYON_OUTPUT_KEEP_DAYS", 0),
        job_keep_days=getattr(s, "TACHYON_JOB_KEEP_DAYS", 0),
    )


def _ca_file(pem: str) -> str:
    """CA aus der Oberfläche als Datei für OpenLDAP; Name nach Inhalt, nur für diesen Benutzer lesbar"""
    digest = hashlib.sha256(pem.encode()).hexdigest()[:16]
    folder = Path(tempfile.gettempdir()) / "tachyon-ca"
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / f"ldap-{digest}.pem"
    if not path.exists():
        tmp = path.with_suffix(".tmp")
        tmp.write_text(pem)
        tmp.chmod(0o600)
        tmp.replace(path)
    return str(path)


def compute(values: dict, mode: str) -> Runtime:
    """Wirft ImproperlyConfigured mit verständlicher Meldung, wenn die Kombination nicht gültig ist"""
    from tachyon import config as c

    env = {**values, **server_values()}
    smtp = c._smtp(env, mode)
    ldap = c._ldap(env, mode)
    if ldap is not None and not ldap["ca_file"] and env.get("TACHYON_LDAP_CA_PEM", "").strip():
        ldap = {**ldap, "ca_file": _ca_file(env["TACHYON_LDAP_CA_PEM"].strip() + "\n")}
    return Runtime(
        smtp={
            "host": smtp["EMAIL_HOST"],
            "port": smtp["EMAIL_PORT"],
            "user": smtp["EMAIL_HOST_USER"],
            "password": smtp["EMAIL_HOST_PASSWORD"],
            "use_tls": smtp["EMAIL_USE_TLS"],
            "use_ssl": smtp["EMAIL_USE_SSL"],
            "from": smtp["DEFAULT_FROM_EMAIL"],
        },
        oidc=c._oidc(env, mode),
        ldap=ldap,
        adhoc_modules=c._csv(env.get("TACHYON_ADHOC_MODULES", "") or c.ADHOC_MODULES_DEFAULT),
        run_cpu_limit=env.get("TACHYON_RUN_CPU_LIMIT", "").strip() or "1",
        run_memory_limit=env.get("TACHYON_RUN_MEMORY_LIMIT", "").strip() or "1Gi",
        backup_keep=c._backup_keep({k: v for k, v in env.items() if v != ""}),
        beat_backup=c._flag(env, "TACHYON_BEAT_BACKUP", True),
        git_allowed_hosts=c._csv(env.get("TACHYON_GIT_ALLOWED_HOSTS", "")),
        notify_allowed_hosts=c._csv(env.get("TACHYON_NOTIFY_ALLOWED_HOSTS", "") or c.NOTIFY_HOSTS_DEFAULT),
        requirements_cache_hours=c._cache_hours(env),
        metrics_token=c._metrics_token(env),
        backup_time=c._backup_time(env),
        output_keep_days=c._keep_days(env, "TACHYON_OUTPUT_KEEP_DAYS"),
        job_keep_days=c._keep_days(env, "TACHYON_JOB_KEEP_DAYS"),
    )


def _stamp():
    from django.db.models import Count, Max

    from .models import ConfigValue

    try:
        agg = ConfigValue.objects.aggregate(n=Count("key"), t=Max("updated_at"))
    except Exception:  # noqa: BLE001  Tabelle noch nicht da (vor migrate) oder keine Datenbank: Startwerte
        return 0, None
    return agg["n"], agg["t"]


def get() -> Runtime:
    now = time.monotonic()
    every = 0.0 if settings.TACHYON_ENV == "test" else CHECK_EVERY
    with _lock:
        if _cache["value"] is not None and now - _cache["checked"] < every:
            return _cache["value"]
    stamp = _stamp()
    with _lock:
        if _cache["value"] is not None and _cache["stamp"] == stamp:
            _cache["checked"] = now
            return _cache["value"]
    if stamp[0] == 0:
        return _from_settings()  # ohne Werte in der Datenbank: immer die aktuellen Django-Einstellungen
    else:
        try:
            value = compute(db_values(), settings.TACHYON_ENV)
        except Exception:  # noqa: BLE001  ungültig gespeichert (sollte die Oberfläche verhindern): Startwerte
            value = _from_settings()
    with _lock:
        _cache.update(stamp=stamp, value=value, checked=now)
    return value


def clear() -> None:
    with _lock:
        _cache.update(stamp=None, value=None, checked=0.0)
