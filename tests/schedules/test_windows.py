"""Sperrzeiten und Wartungsfenster"""

from datetime import datetime, time

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from audit.models import AuditEvent
from inventories.models import Inventory
from projects.models import Membership, Role
from runs import service, tasks
from runs.adhoc import start_adhoc
from runs.models import Run
from schedules import windows
from schedules.models import Window
from tests.runs.conftest import PW, make_user, project  # noqa: F401
from tests.runs.test_views import tpl  # noqa: F401

pytestmark = pytest.mark.django_db


def at(text):
    return timezone.make_aware(datetime.fromisoformat(text))


def window(project, **kw):  # noqa: F811
    inv = kw.pop("inventories", [])
    kw = {"name": "W", "weekdays": [4], "start_time": time(18), "end_time": time(6), **kw}
    w = Window.objects.create(project=project, **kw)
    w.inventories.set(inv)
    return w


# 2026-12-25 ist ein Freitag
@pytest.mark.parametrize(
    ("when", "is_blocked"),
    [
        ("2026-12-25T17:59", False),
        ("2026-12-25T18:00", True),
        ("2026-12-26T05:59", True),
        ("2026-12-26T06:00", False),
        ("2026-12-26T19:00", False),
    ],
)
def test_weekly_over_midnight(tpl, when, is_blocked):  # noqa: F811
    window(tpl.project)
    assert bool(windows.blocked(tpl.project_id, tpl.inventory, "run", at(when))) is is_blocked
    assert windows.blocked(tpl.project_id, tpl.inventory, "check", at(when)) == ""


def test_message_names_first_free_moment(tpl):  # noqa: F811
    window(tpl.project, name="Abend", start_time=time(18), end_time=time(0))
    window(tpl.project, name="Wochenende", weekdays=[5, 6], start_time=time(0), end_time=time(0))
    text = windows.blocked(tpl.project_id, tpl.inventory, "run", at("2026-12-25T20:00"))
    assert "Abend" in text and "28.12.2026 00:00" in text


def test_once_inventory_and_disabled(tpl):  # noqa: F811
    other = Inventory.objects.create(project=tpl.project, name="test", kind="static", fmt="ini", content="x\n")
    both = Inventory.objects.create(project=tpl.project, name="all", kind="combined")
    both.sources.set([tpl.inventory, other])
    w = window(
        tpl.project, repeat="once", starts_at=at("2026-12-24T12:00"), ends_at=at("2027-01-02T08:00"),
        inventories=[tpl.inventory],
    )  # fmt: skip
    now = at("2026-12-30T10:00")
    assert windows.blocked(tpl.project_id, tpl.inventory, "run", now)
    assert windows.blocked(tpl.project_id, both, "run", now)  # Quelle eines kombinierten Inventories
    assert not windows.blocked(tpl.project_id, other, "run", now)
    assert not windows.blocked(tpl.project_id, tpl.inventory, "run", at("2027-01-02T08:00"))
    w.enabled = False
    w.save()
    assert not windows.blocked(tpl.project_id, tpl.inventory, "run", now)


def test_maintenance_allows_only_inside_and_block_wins(tpl):  # noqa: F811
    window(tpl.project, name="Nacht", kind="maintenance", weekdays=[1], start_time=time(22), end_time=time(23))
    text = windows.blocked(tpl.project_id, tpl.inventory, "run", at("2026-12-25T10:00"))
    assert "Nacht" in text and "29.12.2026 22:00" in text
    assert not windows.blocked(tpl.project_id, tpl.inventory, "run", at("2026-12-29T22:30"))
    window(tpl.project, name="Stopp", weekdays=[1], start_time=time(22), end_time=time(22, 45))
    text = windows.blocked(tpl.project_id, tpl.inventory, "run", at("2026-12-29T22:30"))
    assert "Stopp" in text and "22:45" in text


@pytest.fixture
def always(tpl):  # noqa: F811
    return window(tpl.project, name="Immer", weekdays=list(range(7)), start_time=time(0), end_time=time(0))


def test_every_start_is_blocked(tpl, always):  # noqa: F811
    with pytest.raises(ValidationError, match="Immer"):
        service.start_run(tpl, "run", None, enqueue_fn=lambda r: None)
    with pytest.raises(ValidationError, match="Immer"):
        start_adhoc(tpl.project, tpl.inventory, {"module": "ping", "args": "", "pattern": "all"}, "run", None)
    assert not Run.objects.exists()
    service.start_run(tpl, "check", None, enqueue_fn=lambda r: None)


def test_waiting_job_is_canceled_when_window_begins(tpl, monkeypatch):  # noqa: F811
    run = service.start_run(tpl, "run", None, enqueue_fn=lambda r: None)
    window(tpl.project, name="Immer", weekdays=list(range(7)), start_time=time(0), end_time=time(0))
    monkeypatch.setattr(tasks, "get_executor", lambda: pytest.fail("darf nicht starten"))
    assert tasks.execute_run(run.pk) == "canceled"
    run.refresh_from_db()
    assert run.status == "canceled" and "Immer" in run.error


def test_only_owner_edits(client, tpl, make_user):  # noqa: F811
    u = make_user("maint")
    Membership.objects.create(project=tpl.project, user=u, role=Role.MANAGER)
    url = reverse("schedules:window_create", args=["web"])
    data = {
        "name": "Freitag", "kind": "block", "repeat": "weekly", "weekdays": ["4"], "start_time": "16:00",
        "end_time": "00:00", "inventories": [tpl.inventory_id], "enabled": "on",
    }  # fmt: skip
    client.login(username="maint", password=PW)
    assert client.post(url, data).status_code == 403
    assert "fenster/neu" not in client.get(reverse("schedules:list", args=["web"])).content.decode()
    client.login(username="owner", password=PW)
    assert client.post(url, data).status_code == 302
    w = Window.objects.get()
    assert w.weekdays == [4] and list(w.inventories.all()) == [tpl.inventory] and w.created_by.username == "owner"
    html = client.get(reverse("schedules:list", args=["web"])).content.decode()
    assert "Freitag" in html and "16:00–00:00" in html
    assert "Freitag" in client.get(reverse("schedules:window_edit", args=["web", w.pk])).content.decode()
    client.post(reverse("schedules:window_delete", args=["web", w.pk]))
    assert not Window.objects.exists()
    assert {"window.create", "window.delete"} <= set(AuditEvent.objects.values_list("action", flat=True))


@pytest.mark.parametrize(
    "change",
    [
        {"weekdays": []},
        {"start_time": ""},
        {"repeat": "once"},
        {"repeat": "once", "starts_at": "2026-12-24T10:00", "ends_at": "2026-12-24T09:00"},
        {"weekdays": ["9"]},
    ],
)
def test_form_validation(client, tpl, change):  # noqa: F811
    client.login(username="owner", password=PW)
    data = {
        "name": "A",
        "kind": "block",
        "repeat": "weekly",
        "weekdays": ["1"],
        "start_time": "1:00",
        "end_time": "2:00",
    }
    r = client.post(reverse("schedules:window_create", args=["web"]), {**data, **change})
    assert r.status_code == 200 and not Window.objects.exists()


def test_foreign_inventory_rejected(client, tpl):  # noqa: F811
    from projects.models import Project

    p = Project.objects.create(name="B", slug="b")
    inv = Inventory.objects.create(project=p, name="fremd", kind="static", fmt="ini", content="x\n")
    client.login(username="owner", password=PW)
    data = {
        "name": "A",
        "kind": "block",
        "repeat": "weekly",
        "weekdays": ["1"],
        "start_time": "1:00",
        "end_time": "2:00",
    }
    r = client.post(reverse("schedules:window_create", args=["web"]), {**data, "inventories": [inv.pk]})
    assert r.status_code == 200 and not Window.objects.exists()
