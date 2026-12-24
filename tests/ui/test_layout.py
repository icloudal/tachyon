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


def test_menu_without_project(client, member):
    html = client.get(reverse("home")).content.decode()
    assert 'data-sec="start"' in html and 'data-sec="project"' not in html and 'data-sec="admin"' not in html
    assert reverse("dashboards:jobs") in html and 'class="area' not in html
    assert 'aria-current="page"' in html


def _tabs(html):
    strip = re.search(r'<nav class="area-tabs".*?</nav>', html, re.S)
    return re.findall(r'<a href="([^"]+)"( aria-current="page")?', strip.group(0)) if strip else []


def test_pages_of_an_area_are_tabs(client, member):
    """Das Menü bleibt kurz, jede Seite ist über die Reiter ihres Bereichs erreichbar"""
    html = client.get(reverse("workflows:list", args=["web"])).content.decode()
    menu = re.search(r'<nav class="nav".*?</nav>', html, re.S).group(0)
    assert menu.count('class="nav-item"') == 8 and 'data-label="Ausführen" aria-current="page"' in menu
    tabs = _tabs(html)
    assert [u for u, _on in tabs] == [
        reverse(n, args=["web"]) for n in ("playbooks:list", "workflows:list", "runs:adhoc")
    ]
    assert [bool(on) for _u, on in tabs] == [False, True, False]
    # Unterseite: gleicher Reiter, dafür der Pfad zurück zur Liste
    assert 'class="content is-tab"' in html
    html = client.get(reverse("workflows:create", args=["web"])).content.decode()
    assert dict(_tabs(html))[reverse("workflows:list", args=["web"])] and "is-tab" not in html
    # Der Kalender hat zwei Ansichten, beide gehören zum selben Reiter
    for view in ("week", "month"):
        html = client.get(reverse(f"schedules:{view}", args=["web"])).content.decode()
        assert dict(_tabs(html))[reverse("schedules:month", args=["web"])] and "is-tab" in html


def test_tabs_follow_the_role(client, member):
    Membership.objects.filter(user=member).update(role=Role.GUEST)
    html = client.get(reverse("workflows:list", args=["web"])).content.decode()
    assert reverse("runs:adhoc", args=["web"]) not in html
    html = client.get(reverse("projects:members", args=["web"])).content.decode()
    assert reverse("webhooks:list", args=["web"]) not in dict(_tabs(html))


def test_every_page_belongs_to_one_area(client, member):
    """Jede Seite steht genau einmal in der Navigation, und ihr eigener Reiter ist aktiv"""
    from types import SimpleNamespace

    from django.urls import resolve

    from ui import nav

    project = Project.objects.get(slug="web")
    member.is_superuser = True
    ctx = {"current_project": project, "nav_may_edit": True}

    def areas(path):
        menu, other = nav._areas(SimpleNamespace(user=member, resolver_match=resolve(path)), ctx)
        return [a for _key, _title, group in menu for a in group] + other

    pages = [p for a in areas("/") for p in a.pages]
    assert len({p.key for p in pages}) == len(pages) > 25
    for page in pages:
        assert [p.key for a in areas(page.url) for p in a.pages if p.active] == [page.key]


def test_search_finds_pages(client, member):
    def hits(q):
        html = client.get(reverse("search"), {"q": q, "kurz": "1"}).content.decode()
        return re.findall(r'class="quick-item" role="option" href="([^"]+)"', html)

    assert reverse("api:tokens") in hits("tokens")
    assert not any("vorlagen" in u for u in hits("templates"))
    client.get(reverse("projects:detail", args=["web"]))
    assert hits("Drift")[0] == reverse("schedules:drift", args=["web"])
    # Wer den Bereich eintippt, sieht seine Seiten; fremde Bereiche erscheinen nie
    assert {reverse("hosts:list", args=["web"]), reverse("inventories:list", args=["web"])} <= set(hits("Server"))
    assert not hits("Prüfprotokoll")


def test_project_context_in_nav_header_and_crumb(client, member):
    html = client.get(reverse("projects:detail", args=["web"])).content.decode()
    assert 'data-sec="project"' in html
    assert reverse("repos:list", args=["web"]) in html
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
    assert 'data-label="Jobs"' in html and 'data-label="Quellen"' in html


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
    url, jobs = reverse("nav_pin"), reverse("runs:list", args=["web"])
    item = 'class="nav-item" data-key="runs:list"'
    html = client.get(jobs).content.decode()
    # Nur die Vorlage für das Skript, noch nichts im Menü
    assert 'data-sec="pins" hidden' in html and html.count(item) == 1
    assert 'class="area-pin nav-pin" aria-pressed="false"' in html
    assert client.post(url, {"key": "runs:list", "on": "1"}).status_code == 204
    html = client.get(jobs).content.decode()
    assert 'data-sec="pins" hidden' not in html and html.count(item) == 2
    assert 'class="area-pin nav-pin" aria-pressed="true"' in html
    assert client.get(reverse("help")).content.decode().count(item) == 1
    assert client.post(url, {"key": "x" * 80, "on": "1"}).status_code == 400
    assert client.post(url, {"key": "evil", "on": "1"}).status_code == 400
    # Seiten ohne Recht und Seiten, die selbst im Menü stehen, erscheinen nie
    for key in ("accounts:user_list", "projects:list"):
        client.post(url, {"key": key, "on": "1"})
        assert f'data-key="{key}"' not in client.get(reverse("help")).content.decode()
    codes = [client.post(url, {"key": f"a:{i}", "on": "1"}).status_code for i in range(8)]
    assert codes[-1] == 409
    client.post(url, {"key": "runs:list", "on": "0"})
    assert item not in client.get(reverse("help")).content.decode()
    client.logout()
    assert client.post(url, {"key": "help", "on": "1"}).status_code in (302, 403)


def test_language_menu_works_without_script(client, db):
    html = client.get(reverse("login")).content.decode()
    assert '<details class="lang-menu">' in html and "German" not in html
    assert re.search(r'<button type="submit" name="language" value="de" lang="de" aria-current="true">Deutsch', html)
    assert html.count('name="language"') == 8
    client.post(reverse("set_language"), {"language": "es", "next": reverse("login")})
    assert "Contraseña" in client.get(reverse("login")).content.decode()
