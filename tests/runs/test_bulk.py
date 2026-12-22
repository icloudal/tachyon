"""Mehrere Jobs auf einmal: jede Zeile mit denselben Prüfungen wie einzeln"""

import pytest
from django.contrib.messages import get_messages
from django.urls import reverse

from audit.models import AuditEvent
from projects.models import Membership, Project, Role
from runs.models import Run

from .conftest import PW
from .test_views import make_run, runner_user, tpl  # noqa: F401

pytestmark = pytest.mark.django_db
URL = "/jobs/auswahl"


@pytest.fixture(autouse=True)
def queued(monkeypatch):
    out = []
    monkeypatch.setattr("runs.views.enqueue", lambda r: out.append(r.pk))
    return out


def texts(response):
    return " ".join(str(m) for m in get_messages(response.wsgi_request))


def test_rerun_and_reasons(client, tpl, runner_user, queued):  # noqa: F811
    done, running, gone = make_run(tpl, status="failed"), make_run(tpl), make_run(tpl, status="success")
    Run.objects.filter(pk=gone.pk).update(template=None)
    client.login(username="runner", password=PW)
    data = {
        "action": "rerun",
        "ids": [done.pk, done.pk, running.pk, gone.pk, "x", "-1"],
        "next": "/dashboards/jobs?x=1",
    }
    r = client.post(URL, data)
    assert r.status_code == 302 and r.url == "/dashboards/jobs?x=1"
    assert len(queued) == 1 and Run.objects.get(pk=queued[0]).rerun_of_id == done.pk
    text = texts(r)
    assert "1 Job gestartet" in text and f"#{running.pk}" in text and f"#{gone.pk}" in text
    assert AuditEvent.objects.filter(action="run.rerun").count() == 1


def test_cancel(client, tpl, runner_user):  # noqa: F811
    a, b = make_run(tpl), make_run(tpl, status="success")
    client.login(username="runner", password=PW)
    client.post(URL, {"action": "cancel", "ids": [a.pk, b.pk]})
    assert set(Run.objects.filter(cancel_requested=True).values_list("pk", flat=True)) == {a.pk}


def test_rights(client, tpl, make_user, queued):  # noqa: F811
    run = make_run(tpl, status="failed")
    guest = make_user("gast")
    client.login(username="gast", password=PW)
    r = client.post(URL, {"action": "rerun", "ids": [run.pk]})
    assert not texts(r)  # fremdes Projekt: kein Hinweis, dass es den Job gibt
    Membership.objects.create(project=tpl.project, user=guest, role=Role.GUEST)
    assert "keine Berechtigung" in texts(client.post(URL, {"action": "rerun", "ids": [run.pk]}))
    assert not queued and "row-pick" not in client.get("/dashboards/jobs").content.decode()


def test_bad_requests(client, tpl, runner_user, queued):  # noqa: F811
    run = make_run(tpl, status="failed")
    client.login(username="runner", password=PW)
    assert client.get(URL).status_code == 405
    assert client.post(URL, {"action": "delete", "ids": [run.pk]}).status_code == 400
    assert client.post(URL, {"action": "rerun", "next": "https://evil.example"}).url == reverse("dashboards:jobs")
    client.post(URL, {"action": "rerun", "ids": list(range(1, 60))})
    assert not queued


def test_all_jobs_filters(client, tpl, make_user):  # noqa: F811
    good, bad, live = make_run(tpl, status="success"), make_run(tpl, status="error"), make_run(tpl)
    hidden = Project.objects.create(name="Geheim", slug="geheim")
    Run.objects.create(project=hidden, template_name="G", mode="run", status="success")
    client.login(username="owner", password=PW)

    def pks(query):
        return {r.pk for r in client.get("/dashboards/jobs" + query).context["runs"]}

    assert pks("") == {good.pk, bad.pk, live.pk}
    assert pks("?stand=fehler") == {bad.pk} and pks("?stand=laufend&zeitraum=heute") == {live.pk}
    assert pks("?stand=quatsch&zeitraum=quatsch") == {good.pk, bad.pk, live.pk}
    assert pks("?uq=niemand") == set()
    html = client.get("/dashboards/jobs").content.decode()
    assert "Geheim" not in html and html.count('class="row-pick"') == 3
