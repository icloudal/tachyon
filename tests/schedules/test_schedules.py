"""Zeitpläne (Cron) und Drift-Erkennung über Check-Mode"""

from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from django.urls import reverse
from django.utils import timezone

from audit.models import AuditEvent
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Role
from repos.models import Repository
from runs.models import Run
from schedules.cron import Cron, CronError
from schedules.models import Schedule
from schedules.tasks import tick

from .conftest import PW

ZH = ZoneInfo("Europe/Zurich")


def at(*a):
    return datetime(*a, tzinfo=ZH)


@pytest.mark.parametrize(
    "expr,after,expected",
    [
        ("*/15 * * * *", at(2026, 12, 20, 10, 7), at(2026, 12, 20, 10, 15)),
        ("0 3 * * *", at(2026, 12, 20, 10, 0), at(2026, 12, 21, 3, 0)),
        ("0 3 * * *", at(2026, 12, 20, 2, 59, 30), at(2026, 12, 20, 3, 0)),
        ("30 6 * * 1-5", at(2026, 12, 19, 12, 0), at(2026, 12, 21, 6, 30)),  # Samstag -> Montag
        ("0 0 1 * *", at(2026, 12, 20, 0, 0), at(2027, 1, 1, 0, 0)),
        ("0 12 * * 0", at(2026, 12, 20, 13, 0), at(2026, 12, 27, 12, 0)),  # Sonntag
        ("0 12 * * 7", at(2026, 12, 20, 13, 0), at(2026, 12, 27, 12, 0)),
        ("0 0 29 2 *", at(2026, 3, 1, 0, 0), at(2028, 2, 29, 0, 0)),
        ("0 9 13 * 5", at(2026, 12, 20, 0, 0), at(2026, 12, 25, 9, 0)),  # Tag ODER Wochentag
    ],
)
def test_cron_next(expr, after, expected):
    assert Cron.parse(expr).next_after(after) == expected


@pytest.mark.parametrize(
    "expr",
    ["", "* * * *", "60 * * * *", "* 24 * * *", "*/0 * * * *", "a * * * *", "5-1 * * * *", "* * 0 * *", "1,,2 * * * *"],
)
def test_cron_invalid(expr):
    with pytest.raises(CronError):
        Cron.parse(expr)


@pytest.fixture
def setup(project, make_user, monkeypatch):
    monkeypatch.setattr("runs.service.enqueue", lambda run: None)
    u = make_user("mgr")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="w1\n")
    t = Template.objects.create(project=project, name="Firewall", repository=repo, playbook="site.yml", inventory=inv)
    return u, t


def test_create_schedule(client, setup):
    u, t = setup
    client.login(username=u.username, password=PW)
    r = client.post(
        reverse("schedules:create", args=["web"]),
        {"template": t.pk, "rhythm": "daily", "time": "03:00", "mode": "check", "enabled": "on"},
    )
    assert r.status_code == 302, r.content.decode()
    s = Schedule.objects.get()
    assert s.next_run_at > timezone.now() and timezone.localtime(s.next_run_at).hour == 3
    assert AuditEvent.objects.filter(action="schedule.create").exists()
    html = client.get(reverse("schedules:list", args=["web"])).content.decode()
    assert s.cron == "0 3 * * *" and "täglich um 03:00" in html and "0 3 * *" not in html and "Firewall" in html


def test_invalid_time_rejected(client, setup):
    u, t = setup
    client.login(username=u.username, password=PW)
    r = client.post(
        reverse("schedules:create", args=["web"]),
        {"template": t.pk, "rhythm": "daily", "time": "99:00", "mode": "check"},
    )
    assert r.status_code == 200 and not Schedule.objects.exists()


def test_rights(client, setup, project, make_user):
    viewer = make_user("viewer")
    Membership.objects.create(project=project, user=viewer, role=Role.GUEST)
    client.login(username="viewer", password=PW)
    assert client.get(reverse("schedules:list", args=["web"])).status_code == 200
    assert client.get(reverse("schedules:create", args=["web"])).status_code == 403


def test_tick_starts_due_schedules_once(setup):
    u, t = setup
    s = Schedule.objects.create(project=t.project, template=t, cron="*/5 * * * *", mode="check", created_by=u)
    Schedule.objects.filter(pk=s.pk).update(next_run_at=timezone.now() - timezone.timedelta(minutes=1))
    assert tick() == 1
    run = Run.objects.get()
    assert run.schedule == s and run.mode == "check" and run.created_by is None
    s.refresh_from_db()
    assert s.next_run_at > timezone.now() and s.last_run == run
    assert tick() == 0  # nicht fällig
    # fällig, aber der letzte Lauf ist noch nicht fertig: nicht doppelt starten
    Schedule.objects.filter(pk=s.pk).update(next_run_at=timezone.now() - timezone.timedelta(minutes=1))
    assert tick() == 0
    assert Run.objects.count() == 1


def test_tick_skips_disabled_and_secret_templates(setup):
    u, t = setup
    s1 = Schedule.objects.create(project=t.project, template=t, cron="* * * * *", mode="check", enabled=False)
    Template.objects.filter(pk=t.pk).update(extra_vars="db_password: geheim")
    s2 = Schedule.objects.create(project=t.project, template=t, cron="* * * * *", mode="check")
    past = timezone.now() - timezone.timedelta(minutes=1)
    Schedule.objects.filter(pk__in=[s1.pk, s2.pk]).update(next_run_at=past)
    assert tick() == 0
    assert not Run.objects.exists()
    s2.refresh_from_db()
    assert s2.next_run_at > timezone.now()
    assert AuditEvent.objects.filter(action="schedule.skipped").exists()


def _run(t, mode, status, stats, schedule=None):
    return Run.objects.create(
        project=t.project, template=t, template_name=t.name, mode=mode, status=status, stats=stats, schedule=schedule
    )


def test_drift_hosts():
    r = Run(
        mode="check",
        status="success",
        stats={"a": {"changed": 2}, "b": {"changed": 0}, "c": {"changed": 1, "failed": 1}},
    )
    assert r.drift_hosts() == ["a", "c"]
    assert Run(mode="run", status="success", stats={"a": {"changed": 2}}).drift_hosts() == []
    assert Run(mode="check", status="running", stats={"a": {"changed": 2}}).drift_hosts() == []


def test_drift_page(client, setup):
    u, t = setup
    _run(t, "check", "success", {"w1": {"changed": 0}})
    latest = _run(t, "check", "success", {"w1": {"changed": 3}, "w2": {"changed": 0}})
    _run(t, "run", "success", {"w1": {"changed": 5, "failed": 1}})  # Apply mit Fehler auf dem Host behebt nichts
    client.login(username=u.username, password=PW)
    html = client.get(reverse("schedules:drift", args=["web"])).content.decode()
    assert "Firewall" in html and "w1" in html and f"#{latest.pk}" in html
    assert "Drift auf 1 Host" in html


def test_drift_page_no_drift_and_never_checked(client, setup, project):
    u, t = setup
    repo, inv = t.repository, t.inventory
    t2 = Template.objects.create(project=project, name="Neu", repository=repo, playbook="b.yml", inventory=inv)
    _run(t, "check", "success", {"w1": {"changed": 0}})
    client.login(username=u.username, password=PW)
    html = client.get(reverse("schedules:drift", args=["web"])).content.decode()
    assert "Kein Drift" in html and "Noch nie im Check-Mode geprüft" in html and t2.name in html


def test_apply_after_check_clears_drift_per_host(client, setup, project):
    from schedules.views import drift_count, drift_rows

    u, t = setup
    _run(t, "run", "success", {"w1": {"ok": 1}, "w2": {"ok": 1}})  # vor der Prüfung: zählt nicht
    _run(t, "check", "success", {"w1": {"changed": 1}, "w2": {"changed": 1}})
    assert drift_rows(project)[0]["hosts"] == ["w1", "w2"]
    other = _run(t, "run", "success", {"w1": {"ok": 1}, "w2": {"ok": 1}})
    Run.objects.filter(pk=other.pk).update(tags="nur-ein-teil")
    assert drift_rows(project)[0]["hosts"] == ["w1", "w2"]
    _run(t, "run", "failed", {"w1": {"changed": 1}, "w2": {"unreachable": 1}})
    assert drift_rows(project)[0]["hosts"] == ["w2"] and drift_count(project) == 1
    last = _run(t, "run", "success", {"w2": {"changed": 1}})
    row = drift_rows(project)[0]
    assert row["state"] == "applied" and row["applied_by"] == last.pk and drift_count(project) == 0
    client.login(username=u.username, password=PW)
    html = client.get(reverse("schedules:drift", args=["web"])).content.decode()
    assert f"Job #{last.pk}" in html and "Begriff «Drift»" in html
    _run(t, "check", "success", {"w1": {"changed": 1}})
    assert drift_count(project) == 1
