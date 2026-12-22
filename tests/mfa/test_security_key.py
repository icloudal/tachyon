import json

import pyotp
import pytest
from django.urls import reverse

from accounts.forms import LOCKED
from audit.models import AuditEvent
from mfa import service
from mfa.models import SecurityKey

from .conftest import PW
from .softkey import SoftKey
from .test_flow import enroll, logged_in, password_login


def post_json(client, name, payload=None, args=None):
    return client.post(reverse(name, args=args), json.dumps(payload or {}), content_type="application/json")


def save_codes(client):
    """Wie die Person: Recovery-Codes herunterladen und bestätigen, erst dann geht es weiter"""
    if client.session.get("mfa_codes"):
        client.get(reverse("mfa:recovery_download"))
        client.post(reverse("mfa:recovery_ack"))


def register(client, key: SoftKey, name="YubiKey 5C", origin=None):
    opts = post_json(client, "mfa:key_options").json()
    r = post_json(client, "mfa:key_register", {"name": name, "credential": key.register(opts, origin=origin)})
    save_codes(client)
    return r


def with_key(client, user, name="YubiKey 5C") -> SoftKey:
    client.force_login(user)
    key = SoftKey()
    assert register(client, key, name).status_code == 200
    client.logout()
    return key


# Registrieren


def test_codes_must_be_saved_before_next_key(client, ana):
    client.force_login(ana)
    opts = post_json(client, "mfa:key_options").json()
    post_json(client, "mfa:key_register", {"credential": SoftKey().register(opts)})
    r = post_json(client, "mfa:key_options")
    assert r.status_code == 302 and r["Location"] == reverse("mfa:recovery_show")


def test_first_key_is_first_factor_and_shows_recovery_codes(client, ana, mfa_required):
    client.force_login(ana)
    opts = post_json(client, "mfa:key_options").json()
    assert opts["rp"]["id"] == "testserver"
    assert opts["user"]["name"] == "ana"
    assert opts["attestation"] == "none"
    assert opts["excludeCredentials"] == []
    key = SoftKey()
    r = post_json(client, "mfa:key_register", {"name": "YubiKey 5C", "credential": key.register(opts)})
    assert r.status_code == 200 and r.json()["redirect"] == reverse("mfa:recovery_show")
    sk = SecurityKey.objects.get(user=ana)
    assert sk.name == "YubiKey 5C" and sk.transports == ["usb"]
    assert service.has_factor(ana)
    assert client.session.get("mfa_codes")
    assert AuditEvent.objects.filter(action="mfa.key_added", data__name="YubiKey 5C").exists()


def test_additional_key_keeps_recovery_codes(client, ana):
    enroll(ana)
    client.force_login(ana)
    r = register(client, SoftKey())
    assert r.status_code == 200 and r.json()["redirect"] == reverse("mfa:setup")
    assert not client.session.get("mfa_codes")


def test_register_rejects_foreign_origin(client, ana):
    client.force_login(ana)
    r = register(client, SoftKey(), origin="https://evil.example")
    assert r.status_code == 400 and not SecurityKey.objects.exists()


def test_register_challenge_is_single_use(client, ana):
    client.force_login(ana)
    key = SoftKey()
    opts = post_json(client, "mfa:key_options").json()
    cred = key.register(opts)
    assert post_json(client, "mfa:key_register", {"name": "A", "credential": cred}).status_code == 200
    save_codes(client)
    assert post_json(client, "mfa:key_register", {"name": "B", "credential": cred}).status_code == 400
    assert SecurityKey.objects.count() == 1


def test_register_without_options_or_expired(client, ana, monkeypatch):
    client.force_login(ana)
    key = SoftKey()
    fake = {"rp": {"id": "testserver"}, "challenge": "AAAA"}
    assert post_json(client, "mfa:key_register", {"credential": key.register(fake)}).status_code == 400
    opts = post_json(client, "mfa:key_options").json()
    real = __import__("time").time()
    monkeypatch.setattr("mfa.views.time.time", lambda: real + 600)
    assert post_json(client, "mfa:key_register", {"credential": key.register(opts)}).status_code == 400


def test_existing_key_is_excluded_and_rejected(client, ana):
    client.force_login(ana)
    key = SoftKey()
    assert register(client, key).status_code == 200
    opts = post_json(client, "mfa:key_options").json()
    assert [c["id"] for c in opts["excludeCredentials"]] == [SecurityKey.objects.get().credential_id]
    assert register(client, key).status_code == 400
    assert SecurityKey.objects.count() == 1


@pytest.mark.parametrize("name,expected", [("", "Security-Key"), ("  Büro  ", "Büro")])
def test_key_name_default_and_trim(client, ana, name, expected):
    client.force_login(ana)
    assert register(client, SoftKey(), name=name).status_code == 200
    assert SecurityKey.objects.get().name == expected


def test_key_name_too_long(client, ana):
    client.force_login(ana)
    assert register(client, SoftKey(), name="x" * 65).status_code == 400


def test_key_limit(client, ana):
    client.force_login(ana)
    for _ in range(service.MAX_KEYS):
        assert register(client, SoftKey()).status_code == 200
    assert post_json(client, "mfa:key_options").status_code == 400


def test_register_needs_login(client, ana):
    assert post_json(client, "mfa:key_options").status_code == 302
    assert client.get(reverse("mfa:key_options")).status_code in (302, 405)


# Anmelden


def test_login_with_security_key(client, ana, mfa_required):
    key = with_key(client, ana)
    r = password_login(client, nxt="/info")
    assert r["Location"] == reverse("mfa:verify")
    page = client.get(reverse("mfa:verify")).content.decode()
    assert 'data-webauthn="login"' in page
    opts = post_json(client, "mfa:verify_key_options").json()
    assert opts["rpId"] == "testserver"
    assert [c["id"] for c in opts["allowCredentials"]] == [SecurityKey.objects.get().credential_id]
    r = post_json(client, "mfa:verify_key", {"credential": key.assert_(opts)})
    assert r.status_code == 200 and r.json()["redirect"] == "/info"
    assert logged_in(client)
    sk = SecurityKey.objects.get()
    assert sk.sign_count == 1 and sk.last_used_at is not None
    ev = AuditEvent.objects.get(action="login.mfa")
    assert ev.data == {"factor": "security_key", "device": "YubiKey 5C"}


def test_login_rejects_unknown_key(client, ana):
    with_key(client, ana)
    password_login(client)
    opts = post_json(client, "mfa:verify_key_options").json()
    r = post_json(client, "mfa:verify_key", {"credential": SoftKey().assert_(opts)})
    assert r.status_code == 400 and not logged_in(client)
    assert AuditEvent.objects.filter(action="login.mfa_failed").exists()


def test_login_rejects_foreign_origin(client, ana):
    key = with_key(client, ana)
    password_login(client)
    opts = post_json(client, "mfa:verify_key_options").json()
    r = post_json(client, "mfa:verify_key", {"credential": key.assert_(opts, origin="https://evil.example")})
    assert r.status_code == 400 and not logged_in(client)


def test_login_detects_cloned_key_by_counter(client, ana):
    key = with_key(client, ana)
    password_login(client)
    opts = post_json(client, "mfa:verify_key_options").json()
    assert post_json(client, "mfa:verify_key", {"credential": key.assert_(opts, counter=5)}).status_code == 200
    client.logout()
    password_login(client)
    opts = post_json(client, "mfa:verify_key_options").json()
    r = post_json(client, "mfa:verify_key", {"credential": key.assert_(opts, counter=3)})
    assert r.status_code == 400 and not logged_in(client)


def test_login_assertion_is_single_use(client, ana):
    key = with_key(client, ana)
    password_login(client)
    opts = post_json(client, "mfa:verify_key_options").json()
    cred = key.assert_(opts)
    assert post_json(client, "mfa:verify_key", {"credential": cred}).status_code == 200
    client.logout()
    password_login(client)
    assert post_json(client, "mfa:verify_key", {"credential": cred}).status_code == 400
    assert not logged_in(client)


def test_login_key_needs_pending_password(client, ana):
    with_key(client, ana)
    assert post_json(client, "mfa:verify_key_options").status_code == 400
    assert post_json(client, "mfa:verify_key", {"credential": {}}).status_code == 400


def test_login_key_failures_lock(client, ana):
    with_key(client, ana)
    password_login(client)
    for _ in range(5):
        opts = post_json(client, "mfa:verify_key_options").json()
        post_json(client, "mfa:verify_key", {"credential": SoftKey().assert_(opts)})
    r = post_json(client, "mfa:verify_key_options")
    assert r.status_code == 429 and r.json()["error"] == LOCKED


def test_key_only_user_sees_recovery_field_not_totp(client, ana):
    with_key(client, ana)
    password_login(client)
    page = client.get(reverse("mfa:verify")).content.decode()
    assert "Recovery-Code" in page and "TOTP-Code" not in page


# Verwalten


def test_setup_lists_keys(client, ana):
    with_key(client, ana, "YubiKey Büro")
    client.force_login(ana)
    page = client.get(reverse("mfa:setup")).content.decode()
    assert "YubiKey Büro" in page and "Noch nie verwendet" in page


def test_remove_key_when_other_factor_exists(client, ana, mfa_required):
    enroll(ana)
    with_key(client, ana)
    client.force_login(ana)
    sk = SecurityKey.objects.get()
    r = client.post(reverse("mfa:key_remove", args=[sk.pk]))
    assert r.status_code == 302 and not SecurityKey.objects.exists()
    assert AuditEvent.objects.filter(action="mfa.key_removed").exists()


def test_cannot_remove_last_factor(client, ana, mfa_required):
    with_key(client, ana)
    client.force_login(ana)
    sk = SecurityKey.objects.get()
    client.post(reverse("mfa:key_remove", args=[sk.pk]))
    assert SecurityKey.objects.exists()


def test_totp_removable_when_key_exists(client, ana, mfa_required):
    enroll(ana)
    with_key(client, ana)
    client.force_login(ana)
    client.post(reverse("mfa:totp_remove"))
    assert not service.status(ana)["totp"] and service.has_factor(ana)


def test_cannot_remove_foreign_key(client, ana, admin):
    with_key(client, admin)
    client.force_login(ana)
    sk = SecurityKey.objects.get()
    assert client.post(reverse("mfa:key_remove", args=[sk.pk])).status_code == 404
    assert SecurityKey.objects.exists()


def test_admin_reset_removes_keys(client, ana, admin):
    with_key(client, ana)
    client.force_login(admin)
    client.post(reverse("mfa:admin_reset", args=[ana.pk]))
    assert not SecurityKey.objects.exists() and not service.has_factor(ana)


def test_user_list_shows_key_only_user_as_active(client, ana, admin):
    with_key(client, ana)
    secret = enroll(admin)
    client.post(reverse("login"), {"username": "admin", "password": PW})
    client.post(reverse("mfa:verify"), {"code": pyotp.TOTP(secret).now()})
    html = client.get(reverse("accounts:user_list")).content.decode()
    row = html.split(">ana<", 1)[1].split("</tr>", 1)[0]
    assert "Security-Key" in row and "Fehlt" not in row


def test_failed_attempt_burns_the_challenge(client, ana):
    key = with_key(client, ana)
    password_login(client)
    opts = post_json(client, "mfa:verify_key_options").json()
    assert post_json(client, "mfa:verify_key", {"credential": SoftKey().assert_(opts)}).status_code == 400
    assert post_json(client, "mfa:verify_key", {"credential": key.assert_(opts)}).status_code == 400
    assert not logged_in(client)


def test_registration_challenge_burns_on_failure(client, ana):
    client.force_login(ana)
    opts = post_json(client, "mfa:key_options").json()
    key = SoftKey()
    bad = key.register(opts, origin="https://evil.example")
    assert post_json(client, "mfa:key_register", {"credential": bad}).status_code == 400
    assert post_json(client, "mfa:key_register", {"credential": key.register(opts)}).status_code == 400
    assert not SecurityKey.objects.exists()


def test_only_external_keys_not_windows_hello(client, ana):
    """Registrierung verlangt einen externen Key (cross-platform); Windows Hello und Co. werden abgelehnt"""
    client.force_login(ana)
    opts = post_json(client, "mfa:key_options").json()
    assert opts["authenticatorSelection"]["authenticatorAttachment"] == "cross-platform"
    assert opts["hints"] == ["security-key"]
    cred = SoftKey().register(opts)
    cred["authenticatorAttachment"] = "platform"
    r = post_json(client, "mfa:key_register", {"name": "Hello", "credential": cred})
    assert r.status_code == 400 and "Windows Hello" in r.json()["error"] and not SecurityKey.objects.exists()
