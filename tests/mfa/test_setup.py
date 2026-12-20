import re

import pyotp
from django.urls import reverse

from audit.models import AuditEvent
from mfa import service
from mfa.models import TotpDevice

from .conftest import PW


def login(client, user):
    assert client.login(username=user.username, password=PW)


def start(client) -> str:
    r = client.post(reverse("mfa:totp_start"))
    html = r.content.decode()
    assert r.status_code == 200 and "<svg" in html and "style=" not in html
    secret = TotpDevice.objects.get(user__username="ana").pending_secret()
    assert " ".join(secret[i : i + 4] for i in range(0, len(secret), 4)) in html
    return secret


def test_enrol_flow_shows_recovery_codes_once(client, ana, mfa_required):
    login(client, ana)
    secret = start(client)
    r = client.post(reverse("mfa:totp_confirm"), {"code": "000000"})
    assert r.status_code == 200 and not service.has_factor(ana)
    r = client.post(reverse("mfa:totp_confirm"), {"code": pyotp.TOTP(secret).now()})
    assert r.status_code == 302 and r["Location"] == reverse("mfa:recovery_show")
    assert service.has_factor(ana) and service.remaining_recovery_codes(ana) == 10
    assert AuditEvent.objects.filter(action="mfa.totp_enabled", target="ana").exists()
    r = client.get(reverse("mfa:recovery_show"))
    assert r.status_code == 200 and "no-store" in r["Cache-Control"]
    assert r.content.decode().count('class="code"') == 10


def codes_pending(client, ana) -> list[str]:
    login(client, ana)
    client.post(reverse("mfa:recovery_regenerate"))
    html = client.get(reverse("mfa:recovery_show")).content.decode()
    return re.findall(r'class="code">([A-Z0-9]{5}-[A-Z0-9]{5})<', html)


def test_must_save_codes_before_continuing(client, ana):
    codes = codes_pending(client, ana)
    assert len(codes) == 10
    assert client.get("/")["Location"] == reverse("mfa:recovery_show")
    r = client.post(reverse("mfa:recovery_ack"))
    assert r["Location"] == reverse("mfa:recovery_show")
    assert client.get("/")["Location"] == reverse("mfa:recovery_show")


def test_download_then_continue(client, ana):
    codes = codes_pending(client, ana)
    r = client.get(reverse("mfa:recovery_download"))
    assert r.status_code == 200 and r["Content-Type"].startswith("text/plain")
    assert "attachment" in r["Content-Disposition"] and "no-store" in r["Cache-Control"]
    body = r.content.decode()
    assert all(c in body for c in codes) and "ana" in body
    r = client.post(reverse("mfa:recovery_ack"))
    assert r["Location"] == "/"
    assert client.get("/").status_code == 200
    assert client.get(reverse("mfa:recovery_show"))["Location"] == reverse("mfa:setup")
    assert client.get(reverse("mfa:recovery_download"))["Location"] == reverse("mfa:setup")


def test_print_then_continue(client, ana):
    codes_pending(client, ana)
    assert client.post(reverse("mfa:recovery_ack"), {"printed": "1"})["Location"] == "/"
    assert client.get("/").status_code == 200


def test_codes_not_plain_in_session(client, ana):
    codes = codes_pending(client, ana)
    from django.contrib.sessions.models import Session

    raw = Session.objects.get(session_key=client.session.session_key).session_data
    assert not any(c in raw for c in codes)


def test_start_requires_post(client, ana):
    login(client, ana)
    assert client.get(reverse("mfa:totp_start")).status_code == 405


def test_cannot_remove_last_factor_when_required(client, ana, mfa_required):
    login(client, ana)
    secret = start(client)
    client.post(reverse("mfa:totp_confirm"), {"code": pyotp.TOTP(secret).now()})
    client.post(reverse("mfa:totp_remove"))
    assert service.has_factor(ana)


def test_regenerate_recovery_codes(client, ana):
    login(client, ana)
    old = service.new_recovery_codes(ana)
    r = client.post(reverse("mfa:recovery_regenerate"))
    assert r["Location"] == reverse("mfa:recovery_show")
    assert not service.use_recovery_code(ana, old[0])
    assert AuditEvent.objects.filter(action="mfa.recovery_regenerated").exists()


def test_admin_resets_factors(client, admin, ana):
    secret = service.start_totp(ana)
    service.confirm_totp(ana, pyotp.TOTP(secret).now())
    service.new_recovery_codes(ana)
    login(client, admin)
    url = reverse("mfa:admin_reset", args=[ana.pk])
    assert client.get(url).status_code == 405
    assert client.post(url).status_code == 302
    assert not service.has_factor(ana) and service.remaining_recovery_codes(ana) == 0
    assert AuditEvent.objects.filter(action="mfa.reset", target="ana").exists()


def test_normal_user_cannot_reset(client, ana, django_user_model):
    bob = django_user_model.objects.create_user(username="bob", password=PW)
    login(client, ana)
    assert client.post(reverse("mfa:admin_reset", args=[bob.pk])).status_code == 404


def test_user_edit_page_shows_factor_status(client, admin, ana):
    login(client, admin)
    html = client.get(reverse("accounts:user_edit", args=[ana.pk])).content.decode()
    assert "MFA" in html and reverse("mfa:admin_reset", args=[ana.pk]) in html
