"""Heikle Aktionen nur bis 15 Minuten nach der Anmeldung"""

import re
import time

import pytest
from django.contrib.auth import get_user_model
from django.urls import get_resolver, reverse

from api.models import ApiToken
from backups.models import BackupTarget

PW = "Sehr-sicheres-Passwort-42"


@pytest.fixture
def old(client, db):
    """Admin, vor einer Stunde angemeldet"""
    get_user_model().objects.create_superuser(username="admin", password=PW)
    client.login(username="admin", password=PW)
    set_age(client, 3600)
    return client


def set_age(client, seconds):
    s = client.session
    s["auth_at"] = time.time() - seconds
    s.save()


def user():
    return get_user_model().objects.get(username="admin")


def test_old_login_changes_nothing(old):
    other = get_user_model().objects.create_user(username="ana", password=PW)
    target = BackupTarget.objects.create(name="NAS", kind="sftp", host="nas")
    for name, args, data in (
        ("api:tokens", (), {"name": "ci", "days": "30"}),
        ("accounts:user_create", (), {"username": "neu", "password1": PW, "password2": PW}),
        ("accounts:user_edit", (other.pk,), {"username": "ana", "is_active": "on", "is_admin": "on"}),
        ("accounts:user_password", (other.pk,), {"password1": PW + "x", "password2": PW + "x"}),
        ("mfa:admin_reset", (other.pk,), {}),
        ("mfa:totp_start", (), {}),
        ("mfa:totp_confirm", (), {"code": "123456"}),
        ("mfa:totp_remove", (), {}),
        ("mfa:key_remove", (1,), {}),
        ("mfa:recovery_regenerate", (), {}),
        ("backups:target_create", (), {"kind": "sftp"}),
        ("backups:target_edit", (target.pk,), {"kind": "sftp"}),
        ("backups:target_delete", (target.pk,), {}),
        ("backups:delete", ("tachyon-20260101-000000.tbk",), {}),
    ):
        r = old.post(reverse(name, args=args), data)
        assert r.status_code == 302 and "neu anmelden" in old.get(r.url).content.decode(), name
    r = old.get(reverse("backups:download", args=["tachyon-20260101-000000.tbk"]))
    assert r.status_code == 302 and r.url == reverse("backups:list")
    for name in ("mfa:key_options", "mfa:key_register"):
        r = old.post(reverse(name), "{}", content_type="application/json")
        assert r.status_code == 403 and "neu anmelden" in r.json()["error"]
    other.refresh_from_db()
    assert not other.is_superuser and other.check_password(PW) and BackupTarget.objects.exists()
    assert not ApiToken.objects.exists() and get_user_model().objects.count() == 2


@pytest.mark.parametrize("name", ["api:tokens", "mfa:setup", "accounts:user_create", "backups:target_create"])
def test_page_offers_to_sign_in_again(old, name):
    url = reverse(name)
    html = old.get(url).content.decode()
    assert 'id="relogin"' in html and f"{reverse('login')}?next={url}" in html
    # Zurück auf dieselbe Seite, danach geht es
    r = old.post(reverse("logout"), {"next": f"{reverse('login')}?next={url}"})
    r = old.post(r.url, {"username": "admin", "password": PW})
    assert r.url == url and 'id="relogin"' not in old.get(url).content.decode()


def test_token_after_a_fresh_login(old):
    set_age(old, 14 * 60)
    old.post(reverse("api:tokens"), {"name": "ci", "days": "30"})
    assert ApiToken.objects.get().user == user()


def test_everyday_actions_need_no_fresh_login(old):
    """Widerrufen und normale Arbeit gehen immer: wer etwas sperren will, soll nicht aufgehalten werden"""
    token, _raw = ApiToken.issue(user(), name="alt", days=30, read_only=True)
    old.post(reverse("api:token_revoke", args=[token.pk]))
    token.refresh_from_db()
    assert token.revoked_at


def test_new_sensitive_routes_are_not_forgotten():
    """Alles unter Konto › Sicherheit, was etwas ändert, braucht den Schutz oder steht hier mit Grund"""
    known = {"password_change": "fragt nach dem Passwort", "recovery_ack": "bestätigt nur", "setup": "nur lesen"}
    known |= {"recovery_show": "nur gerade erzeugte Codes", "recovery_download": "nur gerade erzeugte Codes"}
    for p in get_resolver("mfa.urls").url_patterns:
        if re.match("konto/", str(p.pattern)) and p.name not in known:
            names, view = set(), p.callback
            while view is not None:
                names.add(getattr(view, "__code__", None) and view.__code__.co_qualname)
                view = getattr(view, "__wrapped__", None)
            assert any("fresh_login" in n for n in names if n), p.name
