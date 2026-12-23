"""Alle Bildschirme: nichts springt beim Laden, und unter Last bleiben genug Datenbankverbindungen"""

import re

import pytest
from django.conf import settings

from tachyon import config

pytestmark = pytest.mark.django_db


def test_no_persistent_connections_under_asgi():
    """Unter ASGI hat jede Anfrage ihren eigenen Thread. Offen gehaltene Verbindungen häufen sich an, bis PostgreSQL ablehnt"""
    source = open(config.__file__, encoding="utf-8").read()
    assert re.search(r'"CONN_MAX_AGE": 0,', source)
    assert settings.DATABASES["default"].get("CONN_MAX_AGE", 0) == 0


def test_menu_groups_are_closed_by_the_server(admin_client):
    """Der Server liefert die Gruppen schon zu- oder aufgeklappt, sonst springt das Menü nach dem Laden"""
    page = admin_client.get("/", follow=True).content.decode()
    if 'class="nav"' not in page:
        pytest.skip("Anmeldung mit zweitem Faktor verlangt")
    assert re.search(r'class="nav-sec" data-sec="start"', page)
    assert re.search(r'class="nav-sec closed" data-sec="account".*?aria-expanded="false"', page, re.S)


def test_scripts_run_before_the_first_paint():
    base = (settings.BASE_DIR / "templates" / "base.html").read_text(encoding="utf-8")
    scripts = re.findall(r"<script src=[^>]+>", base)
    assert scripts and all('blocking="render"' in s for s in scripts)


def test_touch_rules_exist():
    css = (settings.BASE_DIR / "static" / "css" / "tachyon.css").read_text(encoding="utf-8")
    assert "@media (pointer: coarse)" in css and css.count("{") == css.count("}")


def test_template_form_has_repository_values_at_once(monkeypatch, rf):
    """Schon gelesenes Repository: Werte stehen in der Seite. Noch nicht gelesen: kein Warten auf Git, die Werte kommen nach"""
    from types import SimpleNamespace

    from playbooks import views
    from repos import views as repo_views

    seen = []
    monkeypatch.setattr(views, "_repo_values", lambda project, repo, inv, **kw: seen.append(inv) or {"roles": {}})
    inv = SimpleNamespace(pk=7, repository_id=2, repository=object())
    item = SimpleNamespace(repository_id=1, repository=object(), inventory=inv)
    monkeypatch.setattr(repo_views, "snapshot_cached", lambda repo: None)
    assert views._known_values(None, item) is None and views._known_values(None, None) is None and not seen
    monkeypatch.setattr(repo_views, "snapshot_cached", lambda repo: {"files": []})
    assert views._known_values(None, item) == {"roles": {}} and seen == ["7"]
    monkeypatch.setattr(repo_views, "snapshot_cached", lambda repo: None if repo is inv.repository else {"files": []})
    assert views._known_values(None, item) is None
