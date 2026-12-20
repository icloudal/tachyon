import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse

from audit.models import AuditEvent

PW = "Sehr-sicheres-Passwort-42"
NEW_PW = "Neues-Langes-Passwort-77"
User = get_user_model()


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def admin(db):
    return User.objects.create_superuser(username="admin", password=PW, email="")


@pytest.fixture
def ana(db):
    return User.objects.create_user(username="ana", password=PW)


def as_admin(client, admin):
    assert client.login(username="admin", password=PW)


def create(client, **kw):
    data = {"username": "bob", "display_name": "Bob", "email": "", "password1": NEW_PW, "password2": NEW_PW}
    data.update(kw)
    return client.post(reverse("accounts:user_create"), data)


def test_anonymous_redirected_to_login(client, db):
    r = client.get(reverse("accounts:user_list"))
    assert r.status_code == 302 and reverse("login") in r["Location"]


def test_normal_user_gets_404(client, ana):
    client.login(username="ana", password=PW)
    assert client.get(reverse("accounts:user_list")).status_code == 404
    assert client.get(reverse("accounts:user_create")).status_code == 404
    assert create(client).status_code == 404
    assert not User.objects.filter(username="bob").exists()


def test_project_creator_without_admin_gets_404(client, db):
    User.objects.create_user(username="lead", password=PW, is_staff=True)
    client.login(username="lead", password=PW)
    assert client.get(reverse("accounts:user_list")).status_code == 404


def test_admin_lists_users(client, admin, ana):
    as_admin(client, admin)
    html = client.get(reverse("accounts:user_list")).content.decode()
    assert "ana" in html and "admin" in html


def test_admin_creates_user_who_can_log_in(client, admin):
    as_admin(client, admin)
    r = create(client, can_create_projects="on")
    assert r.status_code == 302
    bob = User.objects.get(username="bob")
    assert bob.check_password(NEW_PW) and bob.is_active and bob.is_staff and not bob.is_superuser
    ev = AuditEvent.objects.get(action="user.create")
    assert ev.target == "bob" and NEW_PW not in str(ev.data)
    client.logout()
    assert client.login(username="bob", password=NEW_PW)


def test_weak_or_mismatched_password_rejected(client, admin):
    as_admin(client, admin)
    assert create(client, password1="kurz", password2="kurz").status_code == 200
    assert create(client, password2="Anderes-Langes-Passwort-1").status_code == 200
    assert not User.objects.filter(username="bob").exists()


def test_username_unique_ignoring_case(client, admin, ana):
    as_admin(client, admin)
    r = create(client, username="ANA")
    assert r.status_code == 200 and "schon vergeben" in r.content.decode()


def test_admin_deactivates_user(client, admin, ana):
    as_admin(client, admin)
    r = client.post(reverse("accounts:user_edit", args=[ana.pk]), {"display_name": "Ana", "email": ""})
    assert r.status_code == 302
    ana.refresh_from_db()
    assert not ana.is_active
    assert AuditEvent.objects.filter(action="user.update", target="ana").exists()
    client.logout()
    assert not client.login(username="ana", password=PW)


def test_admin_cannot_lock_out_self(client, admin):
    as_admin(client, admin)
    r = client.post(reverse("accounts:user_edit", args=[admin.pk]), {"display_name": "", "email": ""})
    assert r.status_code == 200
    admin.refresh_from_db()
    assert admin.is_active and admin.is_superuser


def test_admin_resets_password(client, admin, ana):
    as_admin(client, admin)
    url = reverse("accounts:user_password", args=[ana.pk])
    assert client.get(url).status_code == 405
    r = client.post(url, {"password1": NEW_PW, "password2": NEW_PW})
    assert r.status_code == 302
    ana.refresh_from_db()
    assert ana.check_password(NEW_PW)
    ev = AuditEvent.objects.get(action="user.password_reset")
    assert ev.target == "ana" and NEW_PW not in str(ev.data)


def test_password_reset_validated(client, admin, ana):
    as_admin(client, admin)
    r = client.post(reverse("accounts:user_password", args=[ana.pk]), {"password1": "12345", "password2": "12345"})
    assert r.status_code == 200
    ana.refresh_from_db()
    assert ana.check_password(PW)


def test_nav_shows_admin_area_only_for_admins(client, admin, ana):
    as_admin(client, admin)
    assert reverse("accounts:user_list") in client.get("/").content.decode()
    client.logout()
    client.login(username="ana", password=PW)
    assert reverse("accounts:user_list") not in client.get("/").content.decode()


def test_home_guides_project_creators(client, admin, ana):
    as_admin(client, admin)
    html = client.get("/").content.decode()
    assert reverse("projects:create") in html and "Erste Schritte" in html
    assert "Bitte eine Person mit Admin-Rechten" not in html
    client.logout()
    client.login(username="ana", password=PW)
    html = client.get("/").content.decode()
    assert reverse("projects:create") not in html and "Bitte eine Person mit Admin-Rechten" in html


def test_list_shows_second_factor_status(client, admin, ana):
    import pyotp

    from mfa import service

    secret = service.start_totp(ana)
    service.confirm_totp(ana, pyotp.TOTP(secret).now())
    as_admin(client, admin)
    html = client.get(reverse("accounts:user_list")).content.decode()
    assert ">MFA</th>" in html
    assert html.count(">TOTP<") == 1 and html.count(">Fehlt<") == 1


def test_edit_buttons_icon_only_but_labelled(client, admin, ana):
    as_admin(client, admin)
    html = client.get(reverse("accounts:user_list")).content.decode()
    assert 'aria-label="Bearbeiten"' in html and 'data-tip="Bearbeiten"' in html
    assert "Bearbeiten</a>" not in html
