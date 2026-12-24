import base64

import pytest
from django.core.exceptions import ImproperlyConfigured
from django.core.management import call_command
from django.test import override_settings

from tachyon.config import load

PROD = {
    "TACHYON_ENV": "prod",
    "DJANGO_SECRET_KEY": "prod-test-" + "k" * 60,
    "DB_NAME": "tachyon",
    "DB_USER": "tachyon",
    "DB_PASSWORD": "pw",
    "DB_HOST": "db",
    "TACHYON_ALLOWED_HOSTS": "tachyon.example.com",
    "TACHYON_CSRF_TRUSTED_ORIGINS": "https://tachyon.example.com",
    "TACHYON_ENCRYPTION_KEYS": "k1:" + base64.b64encode(b"\x02" * 32).decode(),
    "TACHYON_REDIS_URL": "redis://redis:6379/0",
}


def test_unknown_env_defaults_to_prod_and_fails_without_secrets():
    with pytest.raises(ImproperlyConfigured, match="DJANGO_SECRET_KEY"):
        load({})


def test_prod_requires_secret_key():
    env = dict(PROD)
    del env["DJANGO_SECRET_KEY"]
    with pytest.raises(ImproperlyConfigured, match="DJANGO_SECRET_KEY"):
        load(env)


def test_prod_requires_allowed_hosts():
    env = dict(PROD)
    del env["TACHYON_ALLOWED_HOSTS"]
    with pytest.raises(ImproperlyConfigured, match="TACHYON_ALLOWED_HOSTS"):
        load(env)


def test_prod_security_flags():
    s = load(PROD)
    assert s["DEBUG"] is False
    assert s["SESSION_COOKIE_SECURE"] is True
    assert s["CSRF_COOKIE_SECURE"] is True
    assert s["SESSION_COOKIE_HTTPONLY"] is True
    assert s["SECURE_HSTS_SECONDS"] >= 31536000
    assert s["SECURE_CONTENT_TYPE_NOSNIFF"] is True
    assert s["X_FRAME_OPTIONS"] == "DENY"
    assert s["SECURE_PROXY_SSL_HEADER"] == ("HTTP_X_FORWARDED_PROTO", "https")
    assert s["SECURE_SSL_REDIRECT"] is True
    assert s["PASSWORD_HASHERS"][0] == "django.contrib.auth.hashers.Argon2PasswordHasher"
    assert s["ALLOWED_HOSTS"] == ["tachyon.example.com"]
    assert s["CSRF_TRUSTED_ORIGINS"] == ["https://tachyon.example.com"]


def test_dev_is_never_insecure_by_accident():
    s = load({**PROD, "TACHYON_ENV": "dev"})
    assert s["DEBUG"] is True
    assert s["ALLOWED_HOSTS"] == ["127.0.0.1", "localhost"]


def test_secret_key_must_be_long():
    with pytest.raises(ImproperlyConfigured, match="at least 50"):
        load({**PROD, "DJANGO_SECRET_KEY": "short"})


def test_check_deploy_clean():
    s = load(PROD)
    keys = [
        "DEBUG",
        "SECRET_KEY",
        "ALLOWED_HOSTS",
        "SESSION_COOKIE_SECURE",
        "CSRF_COOKIE_SECURE",
        "SECURE_HSTS_SECONDS",
        "SECURE_HSTS_INCLUDE_SUBDOMAINS",
        "SECURE_HSTS_PRELOAD",
        "SECURE_SSL_REDIRECT",
        "SECURE_CONTENT_TYPE_NOSNIFF",
        "X_FRAME_OPTIONS",
        "SECURE_PROXY_SSL_HEADER",
        "SECURE_REFERRER_POLICY",
        "SECURE_CROSS_ORIGIN_OPENER_POLICY",
        "SILENCED_SYSTEM_CHECKS",
    ]
    with override_settings(**{k: s[k] for k in keys}):
        call_command("check", deploy=True, fail_level="WARNING")


def test_mfa_required_by_default_and_never_off_in_prod():
    assert load(PROD)["TACHYON_MFA_REQUIRED"] is True
    assert load({**PROD, "TACHYON_ENV": "dev"})["TACHYON_MFA_REQUIRED"] is True
    assert load({**PROD, "TACHYON_ENV": "dev", "TACHYON_MFA_REQUIRED": "false"})["TACHYON_MFA_REQUIRED"] is False
    with pytest.raises(ImproperlyConfigured):
        load({**PROD, "TACHYON_MFA_REQUIRED": "false"})
    with pytest.raises(ImproperlyConfigured):
        load({**PROD, "TACHYON_ENV": "dev", "TACHYON_MFA_REQUIRED": "maybe"})


def test_webauthn_defaults_from_trusted_origins():
    s = load(PROD)
    assert s["TACHYON_WEBAUTHN_RP_ID"] == "tachyon.example.com"
    assert s["TACHYON_WEBAUTHN_ORIGINS"] == ["https://tachyon.example.com"]


def test_webauthn_rp_id_may_be_parent_domain():
    s = load({**PROD, "TACHYON_WEBAUTHN_RP_ID": "example.com"})
    assert s["TACHYON_WEBAUTHN_RP_ID"] == "example.com"


@pytest.mark.parametrize(
    "extra,msg",
    [
        ({"TACHYON_WEBAUTHN_RP_ID": "evil.org"}, "TACHYON_WEBAUTHN_RP_ID"),
        ({"TACHYON_WEBAUTHN_RP_ID": "ample.com"}, "TACHYON_WEBAUTHN_RP_ID"),
        ({"TACHYON_WEBAUTHN_ORIGINS": "http://tachyon.example.com"}, "https"),
    ],
)
def test_webauthn_rejects_unsafe_config(extra, msg):
    with pytest.raises(ImproperlyConfigured, match=msg):
        load({**PROD, **extra})


def test_webauthn_dev_and_test_defaults():
    dev = load({"TACHYON_ENV": "dev", **{k: v for k, v in PROD.items() if k != "TACHYON_ENV"}})
    assert dev["TACHYON_WEBAUTHN_RP_ID"] == "localhost"
    assert dev["TACHYON_WEBAUTHN_ORIGINS"] == ["http://localhost:8000"]
    test = load({"TACHYON_ENV": "test", **{k: v for k, v in PROD.items() if k != "TACHYON_ENV"}})
    assert test["TACHYON_WEBAUTHN_RP_ID"] == "testserver"
    assert test["TACHYON_WEBAUTHN_ORIGINS"] == ["http://testserver"]


def test_backup_and_log_dirs_outside_code(tmp_path):
    dev = load(
        {"TACHYON_ENV": "dev", "XDG_STATE_HOME": str(tmp_path), **{k: v for k, v in PROD.items() if k != "TACHYON_ENV"}}
    )
    assert dev["TACHYON_BACKUP_DIR"] == str(tmp_path / "tachyon" / "backups")
    assert dev["TACHYON_LOG_DIR"] == str(tmp_path / "tachyon" / "logs")
    assert load(PROD)["TACHYON_BACKUP_DIR"] == "/var/lib/tachyon/backups"
    assert load(PROD)["TACHYON_BACKUP_KEEP"] == 10


@pytest.mark.parametrize("keep", ["0", "11", "ten"])
def test_backup_keep_limited(keep):
    with pytest.raises(ImproperlyConfigured, match="TACHYON_BACKUP_KEEP"):
        load({**PROD, "TACHYON_BACKUP_KEEP": keep})


def test_beat_backup_flag():
    assert load(PROD)["TACHYON_BEAT_BACKUP"] is True
    assert load({**PROD, "TACHYON_BEAT_BACKUP": "false"})["TACHYON_BEAT_BACKUP"] is False
    with pytest.raises(ImproperlyConfigured, match="TACHYON_BEAT_BACKUP"):
        load({**PROD, "TACHYON_BEAT_BACKUP": "no"})


def test_smtp_settings():
    s = load(PROD)
    assert s["EMAIL_HOST"] == "" and s["TACHYON_BASE_URL"] == "https://tachyon.example.com"
    s = load({**PROD, "TACHYON_SMTP_HOST": "smtp.example.com", "TACHYON_SMTP_SECURITY": "ssl"})
    assert s["EMAIL_PORT"] == 465 and s["EMAIL_USE_SSL"] and not s["EMAIL_USE_TLS"]
    assert load({**PROD, "TACHYON_SMTP_HOST": "smtp.example.com"})["EMAIL_USE_TLS"]
    with pytest.raises(ImproperlyConfigured, match="without encryption"):
        load({**PROD, "TACHYON_SMTP_HOST": "smtp.example.com", "TACHYON_SMTP_SECURITY": "none"})
    with pytest.raises(ImproperlyConfigured, match="TACHYON_SMTP_SECURITY"):
        load({**PROD, "TACHYON_SMTP_SECURITY": "tls"})
    with pytest.raises(ImproperlyConfigured, match="TACHYON_SMTP_PORT"):
        load({**PROD, "TACHYON_SMTP_PORT": "x"})


def test_oidc_settings():
    assert load(PROD)["TACHYON_OIDC"] is None
    env = {**PROD, "TACHYON_OIDC_ISSUER": "https://login.microsoftonline.com/t1/v2.0/", "TACHYON_OIDC_CLIENT_ID": "c"}
    with pytest.raises(ImproperlyConfigured, match="TACHYON_OIDC_CLIENT_SECRET"):
        load(env)
    o = load({**env, "TACHYON_OIDC_CLIENT_SECRET": "s", "TACHYON_OIDC_ALLOWED_DOMAINS": "@Example.com"})["TACHYON_OIDC"]
    assert o["metadata_url"] == "https://login.microsoftonline.com/t1/v2.0/.well-known/openid-configuration"
    assert o["allowed_domains"] == ["example.com"] and o["create_users"] is False
    with pytest.raises(ImproperlyConfigured, match="https"):
        load({**env, "TACHYON_OIDC_CLIENT_SECRET": "s", "TACHYON_OIDC_ISSUER": "http://kc.example.com/realms/x"})
    with pytest.raises(ImproperlyConfigured, match="openid"):
        load({**env, "TACHYON_OIDC_CLIENT_SECRET": "s", "TACHYON_OIDC_SCOPES": "email"})


def test_ldap_settings():
    assert load(PROD)["TACHYON_LDAP"] is None
    env = {
        **PROD,
        "TACHYON_LDAP_URL": "ldaps://dc1.example.com",
        "TACHYON_LDAP_BIND_DN": "cn=svc,dc=example,dc=com",
        "TACHYON_LDAP_BIND_PASSWORD": "pw",
        "TACHYON_LDAP_USER_BASE": "dc=example,dc=com",
    }
    cfg = load(env)["TACHYON_LDAP"]
    assert cfg["username_attr"] == "sAMAccountName" and not cfg["starttls"] and cfg["name"] == "Active Directory"
    assert load({**env, "TACHYON_LDAP_URL": "ldap://dc1.example.com"})["TACHYON_LDAP"]["starttls"]
    with pytest.raises(ImproperlyConfigured, match="without TLS"):
        load({**env, "TACHYON_LDAP_URL": "ldap://dc1.example.com", "TACHYON_LDAP_STARTTLS": "false"})
    with pytest.raises(ImproperlyConfigured, match="username"):
        load({**env, "TACHYON_LDAP_USER_FILTER": "(uid=x)"})
    with pytest.raises(ImproperlyConfigured, match="TACHYON_LDAP_TYPE"):
        load({**env, "TACHYON_LDAP_TYPE": "novell"})
    with pytest.raises(ImproperlyConfigured, match="TACHYON_LDAP_BIND_PASSWORD"):
        load({k: v for k, v in env.items() if k != "TACHYON_LDAP_BIND_PASSWORD"})
    assert load({**env, "TACHYON_LDAP_TYPE": "generic"})["TACHYON_LDAP"]["id_attr"] == "entryUUID"
