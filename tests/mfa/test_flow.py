import time

import pyotp
from django.urls import reverse

from audit.models import AuditEvent
from mfa import service
from mfa.models import TotpDevice

from .conftest import PW


def enroll(user) -> str:
    secret = service.start_totp(user)
    assert service.confirm_totp(user, pyotp.TOTP(secret).now())
    # wie eine ältere Anmeldung: der nächste Code darf wieder gelten
    TotpDevice.objects.filter(user=user).update(last_timecode=0)
    return secret


def password_login(client, username="ana", nxt=""):
    url = reverse("login") + (f"?next={nxt}" if nxt else "")
    return client.post(url, {"username": username, "password": PW})


def logged_in(client) -> bool:
    return "_auth_user_id" in client.session


def test_password_alone_does_not_log_in(client, ana):
    enroll(ana)
    r = password_login(client)
    assert r.status_code == 302 and r["Location"] == reverse("mfa:verify")
    assert not logged_in(client)
    assert client.get("/").status_code == 302


def test_correct_code_logs_in_and_keeps_next(client, ana):
    secret = enroll(ana)
    password_login(client, nxt="/info")
    r = client.post(reverse("mfa:verify"), {"code": pyotp.TOTP(secret).now()})
    assert r.status_code == 302 and r["Location"] == "/info"
    assert logged_in(client)
    ev = AuditEvent.objects.get(action="login.mfa")
    assert ev.target == "ana" and ev.data["factor"] == "totp"


def test_external_next_ignored(client, ana):
    secret = enroll(ana)
    password_login(client, nxt="https://evil.example/")
    r = client.post(reverse("mfa:verify"), {"code": pyotp.TOTP(secret).now()})
    assert r["Location"] == "/"


def test_wrong_codes_lock(client, ana):
    secret = enroll(ana)
    password_login(client)
    for _ in range(5):
        r = client.post(reverse("mfa:verify"), {"code": "000000"})
        assert r.status_code == 200 and not logged_in(client)
    r = client.post(reverse("mfa:verify"), {"code": pyotp.TOTP(secret).now()})
    assert not logged_in(client)
    assert AuditEvent.objects.filter(action="login.mfa_failed").count() >= 5


def test_pending_expires(client, ana, monkeypatch):
    secret = enroll(ana)
    password_login(client)
    real = time.time
    monkeypatch.setattr("mfa.views.time.time", lambda: real() + 301)
    r = client.post(reverse("mfa:verify"), {"code": pyotp.TOTP(secret).now()})
    assert r.status_code == 302 and r["Location"] == reverse("login")
    assert not logged_in(client)


def test_verify_without_pending_redirects(client, ana):
    assert client.get(reverse("mfa:verify"))["Location"] == reverse("login")


def test_recovery_code_at_verify_once(client, ana):
    enroll(ana)
    codes = service.new_recovery_codes(ana)
    password_login(client)
    client.post(reverse("mfa:verify"), {"code": codes[0]})
    assert logged_in(client)
    assert AuditEvent.objects.get(action="login.mfa").data["factor"] == "recovery_code"
    client.post(reverse("logout"))
    password_login(client)
    client.post(reverse("mfa:verify"), {"code": codes[0]})
    assert not logged_in(client)


def test_deactivated_during_pending_not_logged_in(client, ana):
    secret = enroll(ana)
    password_login(client)
    ana.is_active = False
    ana.save()
    client.post(reverse("mfa:verify"), {"code": pyotp.TOTP(secret).now()})
    assert not logged_in(client)


def test_without_factor_only_setup_reachable(client, ana, mfa_required):
    r = password_login(client)
    assert logged_in(client)
    for url in ("/", reverse("projects:list"), reverse("info")):
        r = client.get(url)
        assert r.status_code == 302 and r["Location"] == reverse("mfa:setup")
    assert client.get(reverse("mfa:setup")).status_code == 200
    assert client.post(reverse("logout")).status_code == 302


def test_not_required_lets_through(client, ana, settings):
    settings.TACHYON_MFA_REQUIRED = False
    password_login(client)
    assert client.get("/").status_code == 200


def test_code_in_the_background(client, ana):
    """login.js schickt den Code ohne Neuladen: Fehler und Ziel kommen als JSON, die Regeln bleiben dieselben"""
    secret = enroll(ana)
    json = {"headers": {"accept": "application/json"}}
    assert client.post(reverse("mfa:verify"), {"code": "1"}, **json).json() == {"redirect": reverse("login")}
    password_login(client, nxt="/info")
    r = client.post(reverse("mfa:verify"), {"code": "000000"}, **json)
    assert r.status_code == 400 and r.json()["error"] and not logged_in(client)
    r = client.post(reverse("mfa:verify"), {"code": pyotp.TOTP(secret).now()}, **json)
    assert r.json() == {"redirect": "/info"} and logged_in(client)


def test_verify_page_offers_what_the_user_has(client, ana):
    enroll(ana)
    password_login(client)
    page = client.get(reverse("mfa:verify")).content.decode()
    assert 'data-way="app"' in page and 'data-way="recovery"' in page and 'data-way="key"' not in page
