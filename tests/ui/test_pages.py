import re
from pathlib import Path

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from tachyon import branding

ROOT = Path(__file__).resolve().parents[2]
PW = "Sehr-sicheres-Passwort-42"


@pytest.fixture
def user(db):
    return get_user_model().objects.create_user(username="ana", password=PW)


def test_home_requires_login(client, db):
    r = client.get("/")
    assert r.status_code == 302
    assert reverse("login") in r["Location"]


def test_home_and_info(client, user):
    client.login(username="ana", password=PW)
    home = client.get("/").content.decode()
    assert branding.APP_NAME in home
    info = client.get(reverse("info")).content.decode()
    assert "icloudal" in info
    assert branding.APP_VERSION in info


def test_login_page_branded(client, db):
    html = client.get(reverse("login")).content.decode()
    assert "brand/favicon.ico" in html
    assert "htmx-2.0.11.min.js" in html


def test_logo_files_exist():
    for f in ("logo.svg", "logo-512.png", "logo-192.png", "logo-32.png", "favicon.ico"):
        assert (ROOT / "static" / "brand" / f).stat().st_size > 0


def _templates():
    return list((ROOT / "templates").rglob("*.html"))


def test_no_external_urls_in_templates():
    for t in _templates():
        text = t.read_text(encoding="utf-8")
        assert not re.search(r"(src|href)=\"(https?:)?//", text), t


def test_no_inline_scripts_or_styles():
    for t in _templates():
        text = t.read_text(encoding="utf-8")
        assert not re.search(r"<script(?![^>]*\ssrc=)[^>]*>", text), t
        assert "style=" not in text, t
        assert not re.search(r"\son[a-z]+=", text), t


def test_ui_texts_without_trailing_period():
    pattern = re.compile(r"<(h1|h2|h3|p|button|label|li|a|th|td)[^>]*>([^<{]+)</\1>")
    for t in _templates():
        for _tag, text in pattern.findall(t.read_text(encoding="utf-8")):
            assert not text.strip().endswith("."), (t, text)


def test_login_animation_respects_reduced_motion(client, db):
    html = client.get(reverse("login")).content.decode()
    assert '<label for="id_username">' in html and '<label for="id_password">' in html
    css = (ROOT / "static" / "css" / "tachyon.css").read_text(encoding="utf-8")
    block = css[css.index("@media (prefers-reduced-motion: reduce) {\n  .d1") :]
    assert "opacity: 1; clip-path: none;" in block
    assert "* { transition: none !important; animation: none !important; }" in css


def test_login_error_shown_as_alert(client, db):
    html = client.post(reverse("login"), {"username": "x", "password": "y"}).content.decode()
    assert 'class="auth-alert" role="alert"' in html and "Anmeldung fehlgeschlagen" in html


def test_info_lists_all_runtime_components(client, django_user_model):
    django_user_model.objects.create_user(username="leser", password="Sehr-sicheres-Passwort-42")
    client.login(username="leser", password="Sehr-sicheres-Passwort-42")
    html = client.get("/info").content.decode()
    for name in (
        "Django",
        "htmx",
        "cryptography",
        "psycopg",
        "Celery",
        "Redis",
        "ansible-core",
        "Gunicorn",
        "WhiteNoise",
        "pyotp",
        "segno",
        "PyYAML",
        "argon2-cffi",
        "django-csp",
    ):
        assert name in html, name


def test_icon_buttons_labelled_with_tooltip_and_delete_confirmed(client, django_user_model):
    import re

    from inventories.models import Inventory
    from playbooks.models import Template
    from projects.models import Membership, Project, Role
    from repos.models import Repository

    u = django_user_model.objects.create_user(username="chef", password="Sehr-sicheres-Passwort-42")
    p = Project.objects.create(name="P", slug="p", created_by=u)
    Membership.objects.create(project=p, user=u, role=Role.OWNER)
    repo = Repository.objects.create(project=p, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=p, name="i", kind="static", fmt="ini", content="[w]\nx\n")
    Template.objects.create(project=p, name="T", repository=repo, playbook="site.yml", inventory=inv)
    client.login(username="chef", password="Sehr-sicheres-Passwort-42")
    for url in ("/projekte/p/vorlagen/", "/projekte/p/repositories/", f"/projekte/p/inventare/{inv.pk}/"):
        html = client.get(url).content.decode()
        for btn in re.findall(r'<(?:a|button)[^>]*class="[^"]*btn-icon[^"]*"[^>]*>', html):
            assert "aria-label=" in btn and "data-tip=" in btn, btn
            assert "title=" not in btn, btn
        for form in re.findall(r"<form[^>]*/(?:loeschen|entfernen)[^>]*>", html):
            assert "data-confirm=" in form, form
    html = client.get("/projekte/p/vorlagen/").content.decode()
    assert ">Check-Mode<" not in html and ">Apply<" not in html
    assert 'aria-label="Check-Mode"' in html and 'aria-label="Apply"' in html


@pytest.mark.django_db
def test_help_links_the_user_guide(client, django_user_model):
    client.force_login(django_user_model.objects.create_user(username="hilfe", password="x"))
    assert "docs/guide/README.md" in client.get("/hilfe").content.decode()
