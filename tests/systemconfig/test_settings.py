"""Settings in the web interface: precedence of the server, encryption, check, effect without a restart"""

import re
import time

import pytest
from django.contrib.auth import get_user_model
from django.core import mail
from django.urls import reverse

from audit.models import AuditEvent
from systemconfig import runtime
from systemconfig.models import ConfigValue

PW = "Very-secure-password-42"
URL = "/admin/settings/"


@pytest.fixture
def admin(client, db):
    u = get_user_model().objects.create_superuser(username="admin", password=PW, email="admin@example.com")
    client.login(username="admin", password=PW)  # sets auth_at through the signal
    return u


def post(client, group, **data):
    return client.post(URL, {"group": group, **data})


def test_only_admins(client, db):
    get_user_model().objects.create_user(username="u", password=PW)
    client.login(username="u", password=PW)
    assert client.get(URL).status_code == 403


def test_smtp_from_gui_takes_effect(client, admin):
    r = post(
        client,
        "smtp",
        TACHYON_SMTP_HOST="smtp.example.com",
        TACHYON_SMTP_PORT="2525",
        TACHYON_SMTP_SECURITY="starttls",
        TACHYON_SMTP_PASSWORD="secret-123",
        TACHYON_SMTP_FROM="tachyon@example.com",
    )
    assert r.status_code == 302
    smtp = runtime.get().smtp
    assert (smtp["host"], smtp["port"], smtp["password"], smtp["use_tls"], smtp["from"]) == (
        "smtp.example.com",
        2525,
        "secret-123",
        True,
        "tachyon@example.com",
    )
    row = ConfigValue.objects.get(key="TACHYON_SMTP_PASSWORD")
    assert row.value == "" and b"secret-123" not in bytes(row.ciphertext)
    ev = AuditEvent.objects.get(action="settings.update")
    assert ev.data["changed"]["TACHYON_SMTP_PASSWORD"] == "***" and "secret-123" not in str(ev.data)
    html = client.get(URL).content.decode()
    assert "secret-123" not in html


def test_secret_kept_when_empty_and_removable(client, admin):
    post(client, "smtp", TACHYON_SMTP_HOST="smtp.example.com", TACHYON_SMTP_PASSWORD="pw-1")
    post(client, "smtp", TACHYON_SMTP_HOST="smtp2.example.com", TACHYON_SMTP_PASSWORD="")
    assert runtime.get().smtp["password"] == "pw-1" and runtime.get().smtp["host"] == "smtp2.example.com"
    post(client, "smtp", TACHYON_SMTP_HOST="smtp2.example.com", clear_TACHYON_SMTP_PASSWORD="on")
    assert runtime.get().smtp["password"] == ""


def test_server_value_wins_and_is_locked(client, admin, monkeypatch):
    monkeypatch.setenv("TACHYON_SMTP_HOST", "mail.server.ch")
    post(client, "smtp", TACHYON_SMTP_HOST="gui.example.com", TACHYON_SMTP_FROM="x@example.com")
    assert runtime.get().smtp["host"] == "mail.server.ch"
    assert not ConfigValue.objects.filter(key="TACHYON_SMTP_HOST").exists()
    html = client.get(URL).content.decode()
    assert 'name="TACHYON_SMTP_HOST"' in html and "disabled" in html and "set on the server" in html


def test_invalid_combination_is_rejected(client, admin):
    r = post(client, "oidc", TACHYON_OIDC_ISSUER="https://login.example.com", TACHYON_OIDC_CLIENT_ID="abc")
    assert r.status_code == 200 and "TACHYON_OIDC_CLIENT_SECRET" in r.content.decode()
    assert not ConfigValue.objects.exists()
    r = post(
        client,
        "oidc",
        TACHYON_OIDC_ISSUER="http://login.example.com",
        TACHYON_OIDC_CLIENT_ID="a",
        TACHYON_OIDC_CLIENT_SECRET="b",
    )
    assert r.status_code == 200 and "https" in r.content.decode()


def test_oidc_and_login_button(client, admin):
    post(
        client,
        "oidc",
        TACHYON_OIDC_NAME="Microsoft",
        TACHYON_OIDC_ISSUER="https://login.example.com/t/v2.0",
        TACHYON_OIDC_CLIENT_ID="cid",
        TACHYON_OIDC_CLIENT_SECRET="sec",
        TACHYON_OIDC_CREATE_USERS="true",
    )
    cfg = runtime.get().oidc
    assert (
        cfg["client_secret"] == "sec"
        and cfg["create_users"]
        and cfg["metadata_url"].endswith("/.well-known/openid-configuration")
    )
    client.logout()
    assert "Microsoft" in client.get(reverse("login")).content.decode()


def test_ldap_ca_pem_written_to_file(client, admin):
    pem = "-----BEGIN CERTIFICATE-----\nMIIB\n-----END CERTIFICATE-----"
    r = post(
        client,
        "ldap",
        TACHYON_LDAP_URL="ldaps://dc01.example.local",
        TACHYON_LDAP_BIND_DN="CN=svc",
        TACHYON_LDAP_BIND_PASSWORD="pw",
        TACHYON_LDAP_USER_BASE="DC=example",
        TACHYON_LDAP_CA_PEM=pem,
    )
    assert r.status_code == 302
    cfg = runtime.get().ldap
    with open(cfg["ca_file"]) as fh:
        assert fh.read().startswith("-----BEGIN CERTIFICATE-----")
    r = post(client, "ldap", TACHYON_LDAP_URL="ldaps://dc01.example.local", TACHYON_LDAP_CA_PEM="not a certificate")
    assert r.status_code == 200 and "PEM" in r.content.decode()


def test_jobs_and_allowlists(client, admin):
    post(
        client,
        "jobs",
        TACHYON_ADHOC_MODULES="ping, setup",
        TACHYON_RUN_CPU_LIMIT="500m",
        TACHYON_RUN_MEMORY_LIMIT="2Gi",
    )
    post(
        client,
        "targets",
        TACHYON_GIT_ALLOWED_HOSTS="gitlab.example.com",
        TACHYON_NOTIFY_ALLOWED_HOSTS="logic.azure.com",
    )
    rt = runtime.get()
    assert rt.adhoc_modules == ["ping", "setup"] and rt.run_cpu_limit == "500m" and rt.run_memory_limit == "2Gi"
    from django.core.exceptions import ValidationError

    from repos.validators import validate_git_url

    with pytest.raises(ValidationError):
        validate_git_url("https://github.com/x/y.git")


def test_requires_recent_login(client, admin):
    s = client.session
    s["auth_at"] = time.time() - 3600
    s.save()
    r = post(client, "smtp", TACHYON_SMTP_HOST="smtp.example.com")
    assert r.status_code == 302 and not ConfigValue.objects.exists()
    html = client.get(URL).content.decode()
    # no gray button without an explanation, and do not let people type what cannot be saved
    assert "Sign in again to change" in html and re.search(r'name="TACHYON_SMTP_HOST"[^>]* disabled', html)


def test_smtp_test_mail(client, admin):
    post(client, "smtp", TACHYON_SMTP_HOST="smtp.example.com", TACHYON_SMTP_FROM="tachyon@example.com")
    client.post(reverse("systemconfig:smtp_test"))
    assert (
        len(mail.outbox) == 1
        and mail.outbox[0].to == ["admin@example.com"]
        and mail.outbox[0].from_email == "tachyon@example.com"
    )


def test_without_db_values_django_settings_apply(db, settings):
    settings.TACHYON_ADHOC_MODULES = ["ping"]
    assert runtime.get().adhoc_modules == ["ping"]
