"""Languages: language from browser, cookie or profile, complete translations, no untranslated text left"""

import re
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse

from projects.models import Membership, Project, Role

ROOT = Path(__file__).resolve().parents[2]
PW = "Very-secure-password-42"
LANGS = [code for code, _ in settings.LANGUAGES if code != "en"]
PO_DIR = {"de": "de", "es": "es", "fr": "fr", "it": "it", "pt-br": "pt_BR", "zh-hans": "zh_Hans", "ja": "ja"}
PH = re.compile(r"%\(\w+\)s")


@pytest.fixture
def user(db):
    u = get_user_model().objects.create_user(username="ana", password=PW)
    p = Project.objects.create(name="Web", slug="web")
    Membership.objects.create(project=p, user=u, role=Role.OWNER)
    return u


def _entries(path: Path):
    """Entries of a .po file as dicts (msgid, msgid_plural, msgstr, msgstr[n], fuzzy), without an extra package"""
    entries, cur, key = [], {}, None
    for line in path.read_text(encoding="utf-8").splitlines() + [""]:
        if not line.strip():
            if cur:
                entries.append(cur)
            cur, key = {}, None
        elif line.startswith("#,"):
            cur["fuzzy"] = "fuzzy" in line
        elif line.startswith("#"):
            continue
        elif line.startswith('"'):
            cur[key] += line[1:-1].encode().decode("unicode_escape").encode("latin-1").decode("utf-8")
        else:
            key, _, value = line.partition(" ")
            cur[key] = value[1:-1].encode().decode("unicode_escape").encode("latin-1").decode("utf-8")
    return [e for e in entries if e.get("msgid")]


@pytest.mark.parametrize("code", LANGS)
def test_po_complete_and_placeholders_kept(code):
    entries = _entries(ROOT / "locale" / PO_DIR[code] / "LC_MESSAGES" / "django.po")
    assert len(entries) > 500
    for e in entries:
        assert not e.get("fuzzy"), e["msgid"]
        if "msgid_plural" in e:
            forms = [v for k, v in e.items() if k.startswith("msgstr[")]
            assert forms and all(forms), e["msgid"]
            want = set(PH.findall(e["msgid_plural"])) | set(PH.findall(e["msgid"]))
            for form in forms:
                assert set(PH.findall(form)) <= want, (e["msgid"], form)
        else:
            assert e["msgstr"], e["msgid"]
            assert set(PH.findall(e["msgstr"])) == set(PH.findall(e["msgid"])), (e["msgid"], e["msgstr"])
    assert (ROOT / "locale" / PO_DIR[code] / "LC_MESSAGES" / "django.mo").exists()


def test_default_is_english(client, db):
    html = client.get(reverse("login")).content.decode()
    assert '<html lang="en">' in html and "Sign in" in html


@pytest.mark.parametrize(
    "code,text", [("en", "Sign in"), ("es", "Iniciar sesión"), ("fr", "Se connecter"), ("ja", "サインイン")]
)
def test_browser_language(client, db, code, text):
    html = client.get(reverse("login"), HTTP_ACCEPT_LANGUAGE=code).content.decode()
    assert f'<html lang="{code}">' in html and text in html


def test_unknown_browser_language_gets_english(client, db, settings):
    settings.FALLBACK_LANGUAGE = "en"
    for header in ({}, {"HTTP_ACCEPT_LANGUAGE": "pl,xx;q=0.5"}, {"HTTP_ACCEPT_LANGUAGE": "*"}):
        assert '<html lang="en">' in client.get(reverse("login"), **header).content.decode()
        assert client.get("/api/v1/me", **header).json() == {"error": "Token missing or invalid"}
    assert '<html lang="de">' in client.get(reverse("login"), HTTP_ACCEPT_LANGUAGE="de-CH").content.decode()


def test_first_visit_keeps_browser_language_for_jobs(client, user):
    """Without a choice in the profile the language of the browser applies, also later in the job and in emails"""
    client.login(username="ana", password=PW)
    client.get(reverse("home"))
    user.refresh_from_db()
    assert user.language == ""
    client.get(reverse("home"), HTTP_ACCEPT_LANGUAGE="fr-CH,fr;q=0.9")
    user.refresh_from_db()
    assert user.language == "fr"


def test_switch_sets_cookie_and_profile(client, user):
    client.login(username="ana", password=PW)
    r = client.post(reverse("set_language"), {"language": "es", "next": "/projects/"})
    assert r.status_code == 302 and r["Location"] == "/projects/"
    assert r.cookies[settings.LANGUAGE_COOKIE_NAME].value == "es"
    assert r.cookies[settings.LANGUAGE_COOKIE_NAME]["httponly"]
    user.refresh_from_db()
    assert user.language == "es"
    # The profile also applies without a cookie and against the browser
    client.cookies.clear()
    client.login(username="ana", password=PW)
    html = client.get(reverse("home"), HTTP_ACCEPT_LANGUAGE="fr").content.decode()
    assert '<html lang="es">' in html and "Resumen" in html


def test_switch_rejects_unknown_language_and_foreign_redirect(client, user):
    client.login(username="ana", password=PW)
    r = client.post(reverse("set_language"), {"language": "xx", "next": "https://evil.example.org/"})
    assert r.status_code == 302 and r["Location"] == reverse("home")
    user.refresh_from_db()
    assert user.language == ""
    assert client.get(reverse("set_language")).status_code == 405


def test_switch_works_before_login(client, db):
    r = client.post(reverse("set_language"), {"language": "it", "next": reverse("login")})
    assert r.cookies[settings.LANGUAGE_COOKIE_NAME].value == "it"
    assert "Accedi" in client.get(reverse("login")).content.decode()


@pytest.mark.parametrize("code", LANGS)
def test_pages_without_english_leftovers(client, user, code):
    """Typical English words must no longer appear in pages in other languages"""
    user.language = code
    user.save()
    client.login(username="ana", password=PW)
    english = re.compile(r"\b(Overview|Edit|Save|Cancel|No jobs yet|Members|Settings|Audit log)\b")
    for url in [
        reverse("home"),
        reverse("projects:list"),
        reverse("projects:detail", args=["web"]),
        reverse("playbooks:list", args=["web"]),
        reverse("playbooks:create", args=["web"]),
        reverse("inventories:create", args=["web"]),
        reverse("credentials:create", args=["web"]),
        reverse("environments:create", args=["web"]),
        reverse("repos:create", args=["web"]),
        reverse("runs:list", args=["web"]),
        reverse("info"),
    ]:
        html = client.get(url).content.decode()
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>|<option[^>]*>[^<]*</option>|<[^>]+>", " ", html, flags=re.S)
        assert not english.search(text), (code, url, english.search(text).group(0))


def test_language_switch_in_layout(client, user):
    client.login(username="ana", password=PW)
    html = client.get(reverse("home")).content.decode()
    assert 'name="language"' in html and 'lang="ja"' in html and "日本語" in html
    assert 'id="i18n"' in html
