import re
from pathlib import Path

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.urls import reverse

from projects.models import Membership, Project, Role

ROOT = Path(__file__).resolve().parents[2]
PW = "Sehr-sicheres-Passwort-42"
ICONS = [
    "home",
    "folder",
    "key",
    "users",
    "info",
    "play",
    "search",
    "logout",
    "menu",
    "chevron-down",
    "plus",
    "trash",
    "edit",
    "check",
    "x",
    "flask",
    "clock",
    "server",
    "git",
    "doc",
    "list",
]


@pytest.fixture
def member(client, db):
    u = get_user_model().objects.create_user(username="ana", password=PW)
    p = Project.objects.create(name="Webserver", slug="web")
    Membership.objects.create(project=p, user=u, role=Role.OWNER)
    client.login(username="ana", password=PW)
    return u


def test_icon_sprite_has_all_symbols():
    svg = (ROOT / "static" / "icons.svg").read_text(encoding="utf-8")
    ids = set(re.findall(r'<symbol id="([^"]+)"', svg))
    assert set(ICONS) <= ids


def test_nav_groups_outside_project(client, member):
    html = client.get(reverse("home")).content.decode()
    assert 'data-sec="start"' in html
    assert 'data-sec="system"' in html
    assert 'data-sec="project"' not in html
    assert 'aria-current="page"' in html


def test_project_context_in_nav_header_and_crumb(client, member):
    html = client.get(reverse("projects:detail", args=["web"])).content.decode()
    assert 'data-sec="project"' in html
    assert reverse("credentials:list", args=["web"]) in html
    assert 'class="project-button"' in html and "Webserver" in html
    assert re.search(r'class="crumb"[^>]*>Projekte</', html)


def test_header_shows_user(client, member):
    html = client.get(reverse("home")).content.decode()
    assert re.search(r"<span class=\"userbar-name\">ana</span>", html) and ">AN</span>" in html


def test_nav_toggle_script_is_external():
    js = ROOT / "static" / "js" / "tachyon.js"
    assert js.exists()
    base = (ROOT / "templates" / "base.html").read_text(encoding="utf-8")
    assert "js/tachyon.js" in base


def test_nav_mini_mode_rendered_from_cookie(client, member):
    assert "nav-collapsed" not in client.get(reverse("home")).content.decode()
    client.cookies["tachyon_nav"] = "mini"
    html = client.get(reverse("home")).content.decode()
    assert re.search(r'<body class="app nav-collapsed"', html)
    assert 'aria-expanded="false"' in html
    client.cookies["tachyon_nav"] = "<script>"
    assert "nav-collapsed" not in client.get(reverse("home")).content.decode()


def test_nav_links_carry_labels_for_mini_mode(client, member):
    html = client.get(reverse("projects:detail", args=["web"])).content.decode()
    assert 'data-label="Jobs"' in html and 'data-label="Credentials"' in html


def test_nav_marks_recent_failed_jobs(client, member):
    from datetime import timedelta

    from django.utils import timezone

    from runs.models import Run

    p = Project.objects.get(slug="web")
    html = client.get(reverse("projects:detail", args=["web"])).content.decode()
    assert "nav-badge" not in html
    old = Run.objects.create(project=p, template_name="T", mode="run", status=Run.Status.FAILED)
    Run.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=2))
    assert "nav-badge" not in client.get(reverse("projects:detail", args=["web"])).content.decode()
    Run.objects.create(project=p, template_name="T", mode="run", status=Run.Status.ERROR)
    html = client.get(reverse("projects:detail", args=["web"])).content.decode()
    assert re.search(r'class="nav-badge"[^>]*>1<', html)
    assert "1 fehlgeschlagener Job in 24 h" in html


def test_project_nav_stays_on_overview(client, member):
    get_user_model().objects.update(onboarding_hidden=True)  # Erste Schritte verlinken ebenfalls ins Projekt
    tpl_url = reverse("playbooks:list", args=["web"])
    assert tpl_url not in client.get(reverse("home")).content.decode()
    client.get(reverse("projects:detail", args=["web"]))
    html = client.get(reverse("home")).content.decode()
    assert tpl_url in html
    assert re.search(r'href="/" data-label="Dashboards" aria-current="page"', html)


def test_remembered_project_dropped_without_access(client, member):
    get_user_model().objects.update(onboarding_hidden=True)
    client.get(reverse("projects:detail", args=["web"]))
    Membership.objects.filter(project__slug="web").delete()
    html = client.get(reverse("home")).content.decode()
    assert reverse("playbooks:list", args=["web"]) not in html


def test_login_fields_never_hidden_by_animation():
    """Eingabefelder dürfen nie unsichtbar sein, sonst tippt man blind (Autofokus, Passwortmanager, schnelles Tippen)"""
    css = (settings.BASE_DIR / "static" / "css" / "login.css").read_text()
    rules = [
        ln for ln in css.splitlines() if ln.startswith((".auth-form", ".auth-field", ".auth-submit", ".auth-window"))
    ]
    assert rules and not any("animation" in r or "opacity: 0" in r for r in rules)


def test_log_line_classes():
    from ui.templatetags.ui import line_class

    assert line_class("[Tachyon] Abhängigkeiten aus dem Cache") == "l-info"
    assert line_class("[Tachyon] Fehler: git nicht erreichbar") == "l-failed"
    assert line_class("[ERROR]: The role 'x' was not found") == "l-failed"
    assert line_class("[WARNING]: Platform linux") == "l-warn"
    assert line_class("failed: [web01] (item=a) => ") == line_class("fatal: [web01]: FAILED! => ") == "l-failed"
    assert line_class("changed: [web01]") == "l-changed" and line_class("ok: [web01] => (item=a)") == "l-ok"
    # Werte in der Ausgabe eines erfolgreichen Tasks sind kein Ergebnis
    for value in ("        failed: false", "    changed: false", "    ok: true", "failed: 0"):
        assert line_class(value) == "l-text", value


def test_pinned_pages(client, member):
    url = reverse("nav_pin")
    client.get(reverse("projects:detail", args=["web"]))
    assert 'data-sec="pins" hidden' in client.get(reverse("help")).content.decode()
    assert client.post(url, {"key": "runs:list", "on": "1"}).status_code == 204
    html = client.get(reverse("help")).content.decode()
    assert 'data-sec="pins" hidden' not in html and html.count('data-key="runs:list"') == 2
    assert client.post(url, {"key": "x" * 80, "on": "1"}).status_code == 400
    assert client.post(url, {"key": "evil", "on": "1"}).status_code == 400
    # Unbekannte Namen und Seiten ohne Recht erscheinen nie
    client.post(url, {"key": "accounts:user_list", "on": "1"})
    assert "accounts:user_list" not in client.get(reverse("help")).content.decode()
    codes = [client.post(url, {"key": f"a:{i}", "on": "1"}).status_code for i in range(8)]
    assert codes[-1] == 409
    client.post(url, {"key": "runs:list", "on": "0"})
    assert client.get(reverse("help")).content.decode().count('data-key="runs:list"') == 1
    client.logout()
    assert client.post(url, {"key": "help", "on": "1"}).status_code in (302, 403)


def test_nav_groups_stay_as_the_user_left_them(client, member):
    url = reverse("nav_group")

    def is_open(page="projects:list"):
        html = client.get(reverse(page)).content.decode()
        return {k for closed, k in re.findall(r'class="nav-sec( closed)?" data-sec="([\w-]+)"', html) if not closed}

    client.get(reverse("projects:detail", args=["web"]))
    assert is_open() == {"pins", "start", "project", "resources"}
    assert is_open("api:tokens") == {"pins", "start", "project", "resources", "account"}
    # Öffnen schliesst nichts anderes, und beides gilt auf jeder Seite
    assert client.post(url, {"key": "project-settings", "open": "1"}).status_code == 204
    client.post(url, {"key": "start", "open": "0"})
    assert is_open() == is_open("help") - {"system"} == {"pins", "project", "resources", "project-settings"}
    # Eine angeheftete Seite schliesst ihre Gruppe nicht
    client.post(reverse("nav_pin"), {"key": "projects:list", "on": "1"})
    client.post(url, {"key": "start", "open": "1"})
    assert "start" in is_open()
    # Selbst geschlossen bleibt zu, auch wenn die aktuelle Seite darin steht
    client.post(url, {"key": "account", "open": "0"})
    assert "account" not in is_open("api:tokens")
    assert client.post(url, {"key": "evil", "open": "1"}).status_code == 400
    client.logout()
    assert client.post(url, {"key": "start", "open": "1"}).status_code in (302, 403)


def test_language_menu_works_without_script(client, db):
    html = client.get(reverse("login")).content.decode()
    assert '<details class="lang-menu">' in html and "German" not in html
    assert re.search(r'<button type="submit" name="language" value="de" lang="de" aria-current="true">Deutsch', html)
    assert html.count('name="language"') == 8
    client.post(reverse("set_language"), {"language": "es", "next": reverse("login")})
    assert "Contraseña" in client.get(reverse("login")).content.decode()
