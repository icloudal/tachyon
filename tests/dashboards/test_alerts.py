"""Alarme: Wechsel melden, nicht jeden Lauf"""

from datetime import timedelta

import pytest
from django.core import mail
from django.urls import reverse
from django.utils import timezone

from dashboards import alerts
from dashboards.models import Alert
from notifications.models import Channel
from projects.models import Membership, Role
from runs.models import Run
from tests.runs.conftest import PW, make_user, project  # noqa: F401
from tests.runs.test_views import tpl  # noqa: F401

from .test_query import job

pytestmark = pytest.mark.django_db


@pytest.fixture
def channel(tpl):  # noqa: F811
    return Channel.objects.create(project=tpl.project, name="mail", kind="email", recipients="ops@example.org")


def make(tpl, **kw):  # noqa: F811
    kw = {"name": "Quote", "metric": "rate", "direction": "below", "threshold": 80, **kw}
    return Alert.objects.create(project=tpl.project, **kw)


def test_fires_once_and_recovers(tpl, channel):  # noqa: F811
    alert = make(tpl, min_jobs=2)
    job(tpl, status="failed")
    assert alerts.check_all() == 0  # ein einzelner Job reicht nicht
    job(tpl)
    assert alerts.check_all() == 1 and alerts.check_all() == 0
    alert.refresh_from_db()
    assert alert.state == "firing" and alert.value == 50 and len(mail.outbox) == 1
    assert "Alarm: Quote" in mail.outbox[0].subject and "50 %" in mail.outbox[0].body and "80 %" in mail.outbox[0].body
    # Keine Jobs mehr im Zeitraum: unbekannt, also keine falsche Entwarnung
    assert alerts.check_all(timezone.now() + timedelta(days=3)) == 0
    for _i in range(6):
        job(tpl)
    assert alerts.check_all() == 1 and "Wieder in Ordnung" in mail.outbox[1].subject


def test_counts_recover_without_jobs_and_minutes(tpl, channel):  # noqa: F811
    make(tpl, name="Fehler", metric="failed", direction="above", threshold=1)
    slow = make(tpl, name="Dauer", metric="avg", direction="above", threshold=2)
    job(tpl, status="failed", seconds=60)
    assert alerts.check_all() == 0
    job(tpl, status="failed", seconds=600)
    assert alerts.check_all() == 2
    slow.refresh_from_db()
    assert alerts.shown(slow, slow.value) == "5:30" and alerts.limit(slow) == "2:00"
    assert alerts.check_all(timezone.now() + timedelta(days=3)) == 1  # nur die Anzahl fällt auf 0


def test_disabled_filtered_and_channel_off(tpl, channel):  # noqa: F811
    make(tpl, enabled=False)
    make(tpl, name="Nur B", template="B")
    job(tpl, "A", "failed")
    assert alerts.check_all() == 0
    Channel.objects.update(on_alert=False)
    job(tpl, "B", "failed")
    assert alerts.check_all() == 1 and mail.outbox == []


def test_pages_and_rights(client, tpl, make_user):  # noqa: F811
    url = reverse("dashboards:alert_create", args=["web"])
    data = {
        "name": "Q",
        "metric": "rate",
        "direction": "below",
        "threshold": "80",
        "hours": "24",
        "min_jobs": "3",
        "enabled": "on",
    }
    Membership.objects.create(project=tpl.project, user=make_user("op"), role=Role.RUNNER)
    client.login(username="op", password=PW)
    assert client.post(url, data).status_code == 403
    client.login(username="owner", password=PW)
    for bad in ({"metric": "evil"}, {"threshold": "-1"}, {"hours": "5"}, {"name": ""}):
        assert client.post(url, {**data, **bad}).status_code == 200
    assert not Alert.objects.exists()
    assert client.post(url, data).status_code == 302
    assert client.post(url, data).status_code == 200  # Name vergeben
    alert = Alert.objects.get()
    Alert.objects.update(state="firing", checked_at=timezone.now(), changed_at=timezone.now(), value=50)
    html = client.get(reverse("notifications:list", args=["web"])).content.decode()
    assert "Ausgelöst" in html and "80 %" in html and "50 %" in html
    edit = reverse("dashboards:alert_edit", args=["web", alert.pk])
    assert client.get(edit).status_code == 200
    client.post(edit, {**data, "threshold": "40"})
    alert.refresh_from_db()
    assert alert.state == "ok" and alert.checked_at is None
    client.post(reverse("dashboards:alert_delete", args=["web", alert.pk]))
    assert not Alert.objects.exists() and not Run.objects.exists()
