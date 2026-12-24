import pytest
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.urls import reverse

PW = "Sehr-sicheres-Passwort-42"


@pytest.fixture(autouse=True)
def _clear_cache():
    cache.clear()
    yield
    cache.clear()


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(username="ana", password=PW)


def login(client, username, password):
    return client.post(reverse("login"), {"username": username, "password": password})


def test_custom_user_model():
    assert get_user_model()._meta.label == "accounts.User"


def test_login_success_redirects_home(client, user):
    r = login(client, "ana", PW)
    assert r.status_code == 302
    assert r["Location"] == "/"


def test_wrong_password_and_unknown_user_same_message(client, user):
    r1 = login(client, "ana", "falsch-falsch-falsch")
    r2 = login(client, "gibtsnicht", "falsch-falsch-falsch")
    assert r1.status_code == r2.status_code == 200
    assert "Anmeldung fehlgeschlagen" in r1.content.decode()
    assert "Anmeldung fehlgeschlagen" in r2.content.decode()


def test_lockout_after_five_failures_even_with_correct_password(client, user):
    for _ in range(5):
        login(client, "ana", "falsch-falsch-falsch")
    r = login(client, "ana", PW)
    assert r.status_code == 200
    assert "Zu viele Versuche, bitte später erneut versuchen" in r.content.decode()
    assert "_auth_user_id" not in client.session


def test_success_resets_counter(client, user):
    for _ in range(4):
        login(client, "ana", "falsch-falsch-falsch")
    assert login(client, "ana", PW).status_code == 302
    client.post(reverse("logout"))
    for _ in range(4):
        login(client, "ana", "falsch-falsch-falsch")
    assert login(client, "ana", PW).status_code == 302


def test_logout_requires_post(client, user):
    login(client, "ana", PW)
    assert client.get(reverse("logout")).status_code == 405
    assert client.post(reverse("logout")).status_code == 302
    assert "_auth_user_id" not in client.session


def test_session_key_rotates_on_login(client, user):
    client.get(reverse("login"))
    client.session.save()
    before = client.session.session_key
    login(client, "ana", PW)
    assert client.session.session_key != before


def test_password_min_length_12(db):
    from django.contrib.auth.password_validation import validate_password
    from django.core.exceptions import ValidationError

    with pytest.raises(ValidationError):
        validate_password("Kurz-1x")


def test_login_page_shows_own_ip_and_host(client, db):
    from django.urls import reverse

    html = client.get(reverse("login"), REMOTE_ADDR="10.0.5.23", HTTP_HOST="testserver:8000").content.decode()
    assert "10.0.5.23 → testserver<" in html and ":8000" not in html
    assert "Tachyon-Konto" not in html


def test_login_follows_the_theme_chosen_in_this_browser(client, db):
    """Ohne Wahl entscheidet das System (CSS), nach einer Wahl das Cookie, auch abgemeldet"""
    url = "/anmelden"
    assert "data-theme" not in client.get(url).content.decode()
    client.cookies["tachyon_theme"] = "light"
    assert '<html lang="de" data-theme="light">' in client.get(url).content.decode()
