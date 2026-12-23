"""Einstellungen aus Umgebungsvariablen

Ohne TACHYON_ENV gilt «prod»: ein vergessener Wert macht die App nie unsicher, sondern verhindert den Start
"""

import os
from collections.abc import Mapping
from urllib.parse import urlsplit

from django.core.exceptions import ImproperlyConfigured

ENVS = ("dev", "test", "prod")


def require_env(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise ImproperlyConfigured(f"Environment variable {name} is missing")
    return value


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def _keys(raw: str) -> str:
    from credentials.crypto import parse_keys

    parse_keys(raw)
    return raw


def _executor(name: str, prod: bool) -> str:
    if name not in ("local", "kubernetes"):
        raise ImproperlyConfigured("TACHYON_EXECUTOR must be local or kubernetes")
    if prod and name != "kubernetes":
        raise ImproperlyConfigured("In production, jobs only run isolated: TACHYON_EXECUTOR=kubernetes")
    return name


def _mfa_required(env: Mapping[str, str], mode: str) -> bool:
    raw = env.get("TACHYON_MFA_REQUIRED", "").strip().lower()
    if not raw:
        return mode != "test"
    if raw not in ("true", "false"):
        raise ImproperlyConfigured("TACHYON_MFA_REQUIRED must be true or false")
    if mode == "prod" and raw == "false":
        raise ImproperlyConfigured(
            "In production the second factor is mandatory, TACHYON_MFA_REQUIRED=false is not allowed"
        )
    return raw == "true"


def _webauthn(env: Mapping[str, str], mode: str, csrf_origins: list[str]) -> tuple[str, list[str]]:
    """Relying Party für Security-Keys: nie aus dem Host-Header, immer aus der Konfiguration"""
    defaults = {"dev": ["http://localhost:8000"], "test": ["http://testserver"]}
    origins = _csv(env.get("TACHYON_WEBAUTHN_ORIGINS", "")) or csrf_origins or defaults.get(mode, [])
    if not origins:
        raise ImproperlyConfigured("TACHYON_WEBAUTHN_ORIGINS or TACHYON_CSRF_TRUSTED_ORIGINS is missing")
    hosts = []
    for origin in origins:
        parsed = urlsplit(origin)
        host = (parsed.hostname or "").lower()
        local = host in ("localhost", "testserver") and mode != "prod"
        if parsed.scheme != "https" and not local:
            raise ImproperlyConfigured(f"Security keys need https: {origin} in TACHYON_WEBAUTHN_ORIGINS")
        if not host or parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            raise ImproperlyConfigured(f"Invalid origin for security keys: {origin}")
        hosts.append(host)
    rp_id = env.get("TACHYON_WEBAUTHN_RP_ID", "").strip().lower() or hosts[0]
    for host in hosts:
        if host != rp_id and not host.endswith("." + rp_id):
            raise ImproperlyConfigured(
                f"TACHYON_WEBAUTHN_RP_ID={rp_id} does not match {host}: it must be the host or a parent domain"
            )
    return rp_id, [o.rstrip("/") for o in origins]


BACKUP_KEEP_MAX = 10


def _flag(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = env.get(name, "").strip().lower()
    if not raw:
        return default
    if raw not in ("true", "false"):
        raise ImproperlyConfigured(f"{name} must be true or false")
    return raw == "true"


ADHOC_MODULES_DEFAULT = (
    "ping,setup,command,shell,service,systemd_service,package,apt,dnf,user,group,reboot,"
    "win_ping,win_command,win_shell,win_service,win_reboot"
)
SMTP_SECURITY = ("starttls", "ssl", "none")
NOTIFY_HOSTS_DEFAULT = "logic.azure.com,api.powerplatform.com,hooks.slack.com"


def _smtp(env: Mapping[str, str], mode: str) -> dict:
    """E-Mail-Versand für Benachrichtigungen. Ohne TACHYON_SMTP_HOST sind E-Mail-Kanäle deaktiviert"""
    security = env.get("TACHYON_SMTP_SECURITY", "starttls").strip().lower() or "starttls"
    if security not in SMTP_SECURITY:
        raise ImproperlyConfigured(f"TACHYON_SMTP_SECURITY must be one of {', '.join(SMTP_SECURITY)}")
    raw_port = env.get("TACHYON_SMTP_PORT", "").strip() or ("465" if security == "ssl" else "587")
    if not raw_port.isdigit() or not 0 < int(raw_port) < 65536:
        raise ImproperlyConfigured("TACHYON_SMTP_PORT must be a port number")
    host = env.get("TACHYON_SMTP_HOST", "").strip()
    if host and security == "none" and mode == "prod" and host not in ("localhost", "127.0.0.1"):
        raise ImproperlyConfigured("In production, SMTP without encryption is only allowed with localhost")
    return {
        "EMAIL_HOST": host,
        "EMAIL_PORT": int(raw_port),
        "EMAIL_HOST_USER": env.get("TACHYON_SMTP_USER", ""),
        "EMAIL_HOST_PASSWORD": env.get("TACHYON_SMTP_PASSWORD", ""),
        "EMAIL_USE_TLS": security == "starttls",
        "EMAIL_USE_SSL": security == "ssl",
        "EMAIL_TIMEOUT": 15,
        "DEFAULT_FROM_EMAIL": env.get("TACHYON_SMTP_FROM", "").strip() or "tachyon@localhost",
    }


def _oidc(env: Mapping[str, str], mode: str) -> dict | None:
    """Anmeldung über einen OpenID-Connect-Anbieter (Entra ID, Keycloak, GitLab). Ohne Issuer ausgeschaltet"""
    issuer = env.get("TACHYON_OIDC_ISSUER", "").strip().rstrip("/")
    if not issuer:
        return None
    parsed = urlsplit(issuer)
    if parsed.scheme != "https" and not (mode != "prod" and parsed.hostname in ("localhost", "127.0.0.1")):
        raise ImproperlyConfigured("TACHYON_OIDC_ISSUER must use https")
    client_id = require_env(env, "TACHYON_OIDC_CLIENT_ID")
    secret = require_env(env, "TACHYON_OIDC_CLIENT_SECRET")
    scopes = env.get("TACHYON_OIDC_SCOPES", "openid email profile").split()
    if "openid" not in scopes:
        raise ImproperlyConfigured("TACHYON_OIDC_SCOPES must contain openid")
    return {
        "issuer": issuer,
        "metadata_url": env.get("TACHYON_OIDC_METADATA_URL", "").strip()
        or f"{issuer}/.well-known/openid-configuration",
        "client_id": client_id,
        "client_secret": secret,
        "scopes": " ".join(scopes),
        "name": env.get("TACHYON_OIDC_NAME", "").strip() or "SSO",
        "username_claim": env.get("TACHYON_OIDC_USERNAME_CLAIM", "").strip() or "preferred_username",
        # Gruppen für den Abgleich der Teams (Entra ID: Objekt-IDs, Keycloak: Namen mit Mapper «Group Membership»)
        "groups_claim": env.get("TACHYON_OIDC_GROUPS_CLAIM", "").strip() or "groups",
        "create_users": _flag(env, "TACHYON_OIDC_CREATE_USERS", False),
        "allowed_domains": [d.lower().lstrip("@") for d in _csv(env.get("TACHYON_OIDC_ALLOWED_DOMAINS", ""))],
    }


LDAP_TYPES = {
    # Active Directory: verschachtelte Gruppen über LDAP_MATCHING_RULE_IN_CHAIN, stabile ID objectGUID
    "ad": {
        "filter": "(&(objectClass=user)(sAMAccountName={username}))",
        "username": "sAMAccountName",
        "id": "objectGUID",
        "group_rule": "memberOf:1.2.840.113556.1.4.1941:",
    },
    # OpenLDAP, 389 DS, FreeIPA (memberOf-Overlay nötig für die Gruppe)
    "generic": {
        "filter": "(&(objectClass=person)(uid={username}))",
        "username": "uid",
        "id": "entryUUID",
        "group_rule": "memberOf",
    },
}


def _ldap(env: Mapping[str, str], mode: str) -> dict | None:
    """Anmeldung gegen LDAP oder Active Directory, danach wie lokal mit Tachyon-MFA. Ohne URL ausgeschaltet"""
    url = env.get("TACHYON_LDAP_URL", "").strip()
    if not url:
        return None
    parsed = urlsplit(url)
    if parsed.scheme not in ("ldap", "ldaps") or not parsed.hostname:
        raise ImproperlyConfigured("TACHYON_LDAP_URL must start with ldaps:// or ldap://")
    starttls = _flag(env, "TACHYON_LDAP_STARTTLS", parsed.scheme == "ldap")
    if parsed.scheme == "ldap" and not starttls and mode == "prod":
        raise ImproperlyConfigured(
            "In production, LDAP without TLS is not allowed: use ldaps:// or TACHYON_LDAP_STARTTLS=true"
        )
    kind = env.get("TACHYON_LDAP_TYPE", "ad").strip().lower() or "ad"
    if kind not in LDAP_TYPES:
        raise ImproperlyConfigured("TACHYON_LDAP_TYPE must be ad or generic")
    defaults = LDAP_TYPES[kind]
    user_filter = env.get("TACHYON_LDAP_USER_FILTER", "").strip() or defaults["filter"]
    if "{username}" not in user_filter:
        raise ImproperlyConfigured("TACHYON_LDAP_USER_FILTER needs the placeholder {username}")
    return {
        "url": url,
        "starttls": starttls,
        "ca_file": env.get("TACHYON_LDAP_CA_FILE", "").strip(),
        "bind_dn": require_env(env, "TACHYON_LDAP_BIND_DN"),
        "bind_password": require_env(env, "TACHYON_LDAP_BIND_PASSWORD"),
        "user_base": require_env(env, "TACHYON_LDAP_USER_BASE"),
        "user_filter": user_filter,
        "username_attr": env.get("TACHYON_LDAP_USERNAME_ATTR", "").strip() or defaults["username"],
        "id_attr": env.get("TACHYON_LDAP_ID_ATTR", "").strip() or defaults["id"],
        "group_rule": defaults["group_rule"],
        "required_group": env.get("TACHYON_LDAP_REQUIRED_GROUP", "").strip(),
        "name": env.get("TACHYON_LDAP_NAME", "").strip() or ("Active Directory" if kind == "ad" else "LDAP"),
    }


def _backup_keep(env: Mapping[str, str]) -> int:
    raw = env.get("TACHYON_BACKUP_KEEP", "").strip() or str(BACKUP_KEEP_MAX)
    try:
        keep = int(raw)
    except ValueError as exc:
        raise ImproperlyConfigured("TACHYON_BACKUP_KEEP must be a number") from exc
    if not 1 <= keep <= BACKUP_KEEP_MAX:
        raise ImproperlyConfigured(f"TACHYON_BACKUP_KEEP must be between 1 and {BACKUP_KEEP_MAX}")
    return keep


def _metrics_token(env: Mapping[str, str]) -> str:
    token = (env.get("TACHYON_METRICS_TOKEN") or "").strip()
    if token and (len(token) < 32 or any(c.isspace() for c in token)):
        raise ImproperlyConfigured("TACHYON_METRICS_TOKEN must have at least 32 characters and no spaces")
    return token


CACHE_HOURS_MAX = 720


def _backup_time(env: Mapping[str, str]) -> str:
    """Uhrzeit des täglichen Backups, HH:MM in der Zeitzone von Tachyon"""
    import re

    raw = (env.get("TACHYON_BACKUP_TIME") or "02:17").strip()
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", raw)
    if not m:
        raise ImproperlyConfigured("TACHYON_BACKUP_TIME must have the format HH:MM, e.g. 02:17")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


KEEP_DAYS_MAX = 3650


def _keep_days(env: Mapping[str, str], name: str) -> int:
    """Aufbewahrung in Tagen; 0 = nie löschen (Standard)"""
    raw = (env.get(name) or "0").strip()
    try:
        days = int(raw)
    except ValueError as exc:
        raise ImproperlyConfigured(f"{name} must be a number") from exc
    if not 0 <= days <= KEEP_DAYS_MAX:
        raise ImproperlyConfigured(f"{name} must be between 0 and {KEEP_DAYS_MAX}")
    return days


def _cache_hours(env: Mapping[str, str]) -> int:
    """Wie lange installierte Collections und Rollen wiederverwendet werden; 0 = jedes Mal neu installieren"""
    raw = (env.get("TACHYON_REQUIREMENTS_CACHE_HOURS") or "24").strip()
    try:
        hours = int(raw)
    except ValueError as exc:
        raise ImproperlyConfigured("TACHYON_REQUIREMENTS_CACHE_HOURS must be a number") from exc
    if not 0 <= hours <= CACHE_HOURS_MAX:
        raise ImproperlyConfigured(f"TACHYON_REQUIREMENTS_CACHE_HOURS must be between 0 and {CACHE_HOURS_MAX}")
    return hours


def _state_dir(env: Mapping[str, str], name: str, kind: str, mode: str) -> str:
    """Außerhalb des Code-Ordners, damit ein Update (rsync --delete) nichts löscht"""
    if env.get(name):
        return env[name]
    if mode == "prod":
        # In Kubernetes gehen Logs nach stdout (rotiert der Cluster), Backups auf ein eigenes Volume
        return "/var/lib/tachyon/backups" if kind == "backups" else ""
    if mode == "dev":
        base = env.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
        return os.path.join(base, "tachyon", kind)
    return ""


def _db_pool(env: Mapping[str, str]) -> dict:
    """Höchstzahl Verbindungen pro Webprozess. Bei Andrang wartet eine Anfrage kurz, statt dass PostgreSQL ablehnt

    Den Wert setzt nur der Webserver (tachyon/asgi.py). Celery hat pro Prozess genau eine Verbindung
    """
    raw = env.get("TACHYON_DB_POOL", "0").strip() or "0"
    if not raw.isdigit() or int(raw) > 100:
        raise ImproperlyConfigured("TACHYON_DB_POOL must be a number from 0 (off) to 100")
    return {"pool": {"min_size": 1, "max_size": int(raw), "timeout": 20}} if int(raw) else {}


def load(env: Mapping[str, str]) -> dict:
    mode = env.get("TACHYON_ENV", "prod").strip() or "prod"
    if mode not in ENVS:
        raise ImproperlyConfigured(f"TACHYON_ENV must be one of {', '.join(ENVS)}")
    prod = mode == "prod"

    secret = require_env(env, "DJANGO_SECRET_KEY")
    if len(secret) < 50:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must have at least 50 characters")

    if prod:
        hosts = _csv(require_env(env, "TACHYON_ALLOWED_HOSTS"))
        origins = _csv(require_env(env, "TACHYON_CSRF_TRUSTED_ORIGINS"))
    else:
        hosts = ["127.0.0.1", "localhost"] if mode == "dev" else ["testserver"]
        origins = []

    s: dict = {
        "DEBUG": mode == "dev",
        "SECRET_KEY": secret,
        "ALLOWED_HOSTS": hosts,
        "CSRF_TRUSTED_ORIGINS": origins,
        "TACHYON_ENV": mode,
        "TACHYON_MFA_REQUIRED": _mfa_required(env, mode),
        **dict(zip(("TACHYON_WEBAUTHN_RP_ID", "TACHYON_WEBAUTHN_ORIGINS"), _webauthn(env, mode, origins), strict=True)),
        # Netze der Reverse-Proxys (z. B. Pod-Netz von k3s 10.42.0.0/16), nur dann zählt X-Forwarded-For
        "TACHYON_TRUSTED_PROXIES": _csv(env.get("TACHYON_TRUSTED_PROXIES", "")),
        # Wenn gesetzt: nur diese Git-Hosts sind erlaubt (z. B. gitlab.firma.ch,dev.azure.com)
        "TACHYON_GIT_ALLOWED_HOSTS": _csv(env.get("TACHYON_GIT_ALLOWED_HOSTS", "")),
        "TACHYON_REDIS_URL": require_env(env, "TACHYON_REDIS_URL") if prod else env.get("TACHYON_REDIS_URL", ""),
        "TACHYON_EXECUTOR": _executor(env.get("TACHYON_EXECUTOR", "kubernetes" if prod else "local"), prod),
        "TACHYON_RUN_NAMESPACE": env.get("TACHYON_RUN_NAMESPACE", "tachyon-runs"),
        "TACHYON_RUNNER_IMAGE": env.get("TACHYON_RUNNER_IMAGE", "tachyon-runner:latest"),
        "TACHYON_RUN_CPU_LIMIT": env.get("TACHYON_RUN_CPU_LIMIT", "").strip() or "1",
        "TACHYON_RUN_MEMORY_LIMIT": env.get("TACHYON_RUN_MEMORY_LIMIT", "").strip() or "1Gi",
        "TACHYON_ENCRYPTION_KEYS": _keys(require_env(env, "TACHYON_ENCRYPTION_KEYS")),
        "TACHYON_BACKUP_DIR": _state_dir(env, "TACHYON_BACKUP_DIR", "backups", mode),
        "TACHYON_BACKUP_KEEP": _backup_keep(env),
        # Tägliches Backup ein oder aus, auch in der Oberfläche einstellbar
        "TACHYON_BEAT_BACKUP": _flag(env, "TACHYON_BEAT_BACKUP", True),
        # In Kubernetes erstellt es der CronJob: der Worker hat das Backup-Volume nicht und hält sich dann heraus
        "TACHYON_BACKUP_CRONJOB": _flag(env, "TACHYON_BACKUP_CRONJOB", False),
        "TACHYON_BACKUP_TIME": _backup_time(env),
        # Für Links in Benachrichtigungen, z. B. https://tachyon.firma.ch (Standard: erster vertrauter Origin)
        "TACHYON_BASE_URL": (env.get("TACHYON_BASE_URL", "").strip() or (origins[0] if origins else "")).rstrip("/"),
        # Erlaubte Ziele für Webhook-Benachrichtigungen (Domain und Subdomains), schützt vor Anfragen ins interne Netz
        "TACHYON_NOTIFY_ALLOWED_HOSTS": _csv(env.get("TACHYON_NOTIFY_ALLOWED_HOSTS", "") or NOTIFY_HOSTS_DEFAULT),
        **_smtp(env, mode),
        "TACHYON_OIDC": _oidc(env, mode),
        "TACHYON_LDAP": _ldap(env, mode),
        # Erlaubte Module für Ad-hoc-Befehle
        "TACHYON_ADHOC_MODULES": _csv(env.get("TACHYON_ADHOC_MODULES", ADHOC_MODULES_DEFAULT)),
        # Eigene CA für Vault/OpenBao (PEM), leer = System-CAs
        "TACHYON_SECRET_STORE_CA_FILE": env.get("TACHYON_SECRET_STORE_CA_FILE", "").strip(),
        "TACHYON_LOG_DIR": _state_dir(env, "TACHYON_LOG_DIR", "logs", mode),
        # Cache für requirements.yml: lokal ein Ordner, in Kubernetes ein PVC im Job-Namespace (leer = aus)
        "TACHYON_REQUIREMENTS_CACHE_DIR": _state_dir(env, "TACHYON_REQUIREMENTS_CACHE_DIR", "requirements-cache", mode),
        "TACHYON_RUNNER_CACHE_CLAIM": env.get("TACHYON_RUNNER_CACHE_CLAIM", "").strip(),
        "TACHYON_REQUIREMENTS_CACHE_HOURS": _cache_hours(env),
        # Aufbewahrung in Tagen, 0 = nie löschen
        "TACHYON_OUTPUT_KEEP_DAYS": _keep_days(env, "TACHYON_OUTPUT_KEEP_DAYS"),
        "TACHYON_JOB_KEEP_DAYS": _keep_days(env, "TACHYON_JOB_KEEP_DAYS"),
        # Bearer-Token für /metrics (Prometheus); leer = Endpunkt aus
        "TACHYON_METRICS_TOKEN": _metrics_token(env),
        "DATABASES": {
            "default": {
                "ENGINE": "django.db.backends.postgresql",
                "NAME": require_env(env, "DB_NAME"),
                "USER": require_env(env, "DB_USER"),
                "PASSWORD": require_env(env, "DB_PASSWORD"),
                "HOST": require_env(env, "DB_HOST"),
                "PORT": env.get("DB_PORT", "5432"),
                # ASGI: jede Anfrage hat ihren eigenen Thread, eine offen gehaltene Verbindung würde nie wieder benutzt
                "CONN_MAX_AGE": 0,
                "OPTIONS": {"sslmode": env.get("DB_SSLMODE", "prefer"), **_db_pool(env)},
            }
        },
        "PASSWORD_HASHERS": [
            "django.contrib.auth.hashers.Argon2PasswordHasher",
            "django.contrib.auth.hashers.PBKDF2PasswordHasher",
        ],
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_AGE": 8 * 3600,
        "CSRF_COOKIE_HTTPONLY": True,
        "CSRF_FAILURE_VIEW": "ui.errors.csrf_failure",
        "SECURE_CONTENT_TYPE_NOSNIFF": True,
        "SECURE_REFERRER_POLICY": "same-origin",
        "SECURE_CROSS_ORIGIN_OPENER_POLICY": "same-origin",
        "X_FRAME_OPTIONS": "DENY",
        "SESSION_COOKIE_SECURE": prod,
        "CSRF_COOKIE_SECURE": prod,
        "SECURE_SSL_REDIRECT": prod,
        "SECURE_HSTS_SECONDS": 31536000 if prod else 0,
        "SECURE_HSTS_INCLUDE_SUBDOMAINS": prod,
        "SECURE_HSTS_PRELOAD": False,
        # Preload entscheidet der Domain-Inhaber bewusst (kaum rückgängig zu machen)
        "SILENCED_SYSTEM_CHECKS": ["security.W021"],
        "SECURE_PROXY_SSL_HEADER": ("HTTP_X_FORWARDED_PROTO", "https") if prod else None,
    }
    if s["TACHYON_REDIS_URL"]:
        # Gemeinsamer Cache für alle Prozesse (u. a. Sperre nach Fehlanmeldungen)
        s["CACHES"] = {
            "default": {"BACKEND": "django.core.cache.backends.redis.RedisCache", "LOCATION": s["TACHYON_REDIS_URL"]}
        }
    return s
