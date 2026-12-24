"""All screens: nothing jumps when loading, and enough database connections stay available under load"""

import re

import pytest
from django.conf import settings

from tachyon import config

pytestmark = pytest.mark.django_db


def test_no_persistent_connections_under_asgi():
    """Under ASGI every request has its own thread. Connections kept open pile up until PostgreSQL rejects them"""
    source = open(config.__file__, encoding="utf-8").read()
    assert re.search(r'"CONN_MAX_AGE": 0,', source)
    assert settings.DATABASES["default"].get("CONN_MAX_AGE", 0) == 0


def test_scripts_run_before_the_first_paint():
    base = (settings.BASE_DIR / "templates" / "base.html").read_text(encoding="utf-8")
    scripts = re.findall(r"<script src=[^>]+>", base)
    assert scripts and all('blocking="render"' in s for s in scripts)


def test_touch_rules_exist():
    css = (settings.BASE_DIR / "static" / "css" / "tachyon.css").read_text(encoding="utf-8")
    assert "@media (pointer: coarse)" in css and css.count("{") == css.count("}")


def test_template_form_has_repository_values_at_once(monkeypatch, rf):
    """Repository already read: values are in the page. Not read yet: no waiting for Git, the values come later"""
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
