"""Prüfprotokoll ansehen, filtern und exportieren (CSV, JSON Lines)"""

import csv
import io
import json

import pytest
from django.contrib.auth import get_user_model
from django.urls import reverse

from audit.record import record
from projects.models import Membership, Project, Role

PW = "Sehr-sicheres-Passwort-42"


@pytest.fixture
def setup(db):
    U = get_user_model()
    admin = U.objects.create_superuser(username="admin", password=PW)
    owner = U.objects.create_user(username="owner", password=PW)
    mgr = U.objects.create_user(username="mgr", password=PW)
    p = Project.objects.create(name="Web", slug="web")
    other = Project.objects.create(name="Geheim", slug="geheim")
    Membership.objects.create(project=p, user=owner, role=Role.OWNER)
    Membership.objects.create(project=p, user=mgr, role=Role.MANAGER)
    record("template.create", actor=owner, project=p, target="Patch", data={"kind": "playbook"})
    record("run.start", actor=mgr, project=p, target="7", data={"template": "Patch", "secret_value": "x"})
    record("template.create", actor=admin, project=other, target="Geheim-Template")
    record("user.login", actor=admin)
    return admin, owner, mgr, p


def test_admin_sees_all_and_filters(client, setup):
    client.login(username="admin", password=PW)
    url = reverse("audit:list")
    r = client.get(url)
    assert r.status_code == 200 and len(r.context["events"]) == 4
    assert len(client.get(url + "?aktion=template.").context["events"]) == 2
    assert len(client.get(url + "?projekt=web").context["events"]) == 2
    assert len(client.get(url + "?benutzer=mgr").context["events"]) == 1


def test_non_admin_cannot_see_global_log(client, setup):
    client.login(username="owner", password=PW)
    assert client.get(reverse("audit:list")).status_code == 403


def test_owner_sees_project_log_only(client, setup):
    client.login(username="owner", password=PW)
    r = client.get(reverse("audit:project", args=["web"]))
    assert r.status_code == 200
    html = r.content.decode()
    assert "Patch" in html and "Geheim-Template" not in html
    client.login(username="mgr", password=PW)
    assert client.get(reverse("audit:project", args=["web"])).status_code == 403


def test_export_csv_and_jsonl(client, setup):
    client.login(username="admin", password=PW)
    r = client.get(reverse("audit:list") + "?format=csv&projekt=web")
    assert r["Content-Type"].startswith("text/csv") and "attachment" in r["Content-Disposition"]
    rows = list(csv.DictReader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert len(rows) == 2 and {x["action"] for x in rows} == {"template.create", "run.start"}
    assert "***" in next(x for x in rows if x["action"] == "run.start")["data"]
    r = client.get(reverse("audit:list") + "?format=jsonl")
    lines = [json.loads(x) for x in b"".join(r.streaming_content).decode().splitlines()]
    assert len(lines) == 6 and {"created_at", "actor", "action", "project", "target", "ip", "data"} <= set(lines[0])
    from audit.models import AuditEvent

    assert AuditEvent.objects.filter(action="audit.export").count() == 2


def test_csv_injection_is_neutralised(client, setup):
    admin, owner, mgr, p = setup
    record("template.create", actor=owner, project=p, target='=HYPERLINK("http://evil")')
    client.login(username="admin", password=PW)
    r = client.get(reverse("audit:list") + "?format=csv")
    assert "'=HYPERLINK" in r.content.decode("utf-8-sig")


def test_period_filter(client, setup, monkeypatch):
    from datetime import timedelta

    from django.utils import timezone

    later = timezone.now() + timedelta(days=10)
    monkeypatch.setattr("audit.views.timezone.now", lambda: later)
    client.login(username="admin", password=PW)
    url = reverse("audit:list")
    assert len(client.get(url + "?zeitraum=7d").context["events"]) == 0
    assert len(client.get(url + "?zeitraum=30d").context["events"]) == 4
    assert len(client.get(url + "?zeitraum=kaputt").context["events"]) == 4
