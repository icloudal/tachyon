"""Mehrere Zeitpläne pausieren und einschalten"""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from audit.models import AuditEvent
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Project, Role
from repos.models import Repository
from schedules.models import Schedule
from tests.schedules.conftest import PW

pytestmark = pytest.mark.django_db


def plan(project, name):
    repo = Repository.objects.create(project=project, name=name, url="https://git.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name=name, kind="static", fmt="ini", content="[w]\nx\n")
    t = Template.objects.create(project=project, name=name, repository=repo, playbook="s.yml", inventory=inv)
    return Schedule.objects.create(project=project, template=t, cron="0 3 * * *", mode="check")


def test_pause_and_resume(client, project, make_user):
    a, b = plan(project, "a"), plan(project, "b")
    foreign = plan(Project.objects.create(name="X", slug="x"), "c")
    url = reverse("schedules:bulk", args=[project.slug])
    client.login(username="owner", password=PW)
    client.post(url, {"action": "off", "ids": [a.pk, foreign.pk]})
    states = dict(Schedule.objects.values_list("pk", "enabled"))
    assert states == {a.pk: False, b.pk: True, foreign.pk: True}
    Schedule.objects.filter(pk=a.pk).update(next_run_at=timezone.now() - timedelta(days=3))
    client.post(url, {"action": "on", "ids": [a.pk, b.pk]})
    a.refresh_from_db()
    assert a.enabled and a.next_run_at > timezone.now()  # verpasste Termine nicht nachholen
    assert AuditEvent.objects.filter(action="schedule.update").count() == 2
    assert client.post(url, {"action": "delete", "ids": [a.pk]}).status_code == 400
    Membership.objects.create(project=project, user=make_user("lauf"), role=Role.RUNNER)
    client.login(username="lauf", password=PW)
    assert client.post(url, {"action": "off", "ids": [a.pk]}).status_code == 403
