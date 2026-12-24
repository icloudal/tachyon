"""Workflows in der Oberfläche: anlegen, Schritte pflegen, starten, freigeben, abbrechen"""

import pytest
from django.urls import reverse

from api.models import ApiToken
from audit.models import AuditEvent
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Project, Role
from repos.models import Repository
from workflows.models import Step, Workflow, WorkflowRun

from .conftest import PW


@pytest.fixture
def env(project, make_user, monkeypatch):
    monkeypatch.setattr("runs.service.enqueue", lambda r: None)
    for name, role in (("op", Role.RUNNER), ("mgr", Role.MANAGER), ("mgr2", Role.MANAGER), ("guest", Role.GUEST)):
        Membership.objects.create(project=project, user=make_user(name), role=role)
    make_user("fremd")
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="w1\n")
    t = Template.objects.create(project=project, name="Patch", repository=repo, playbook="a.yml", inventory=inv)
    return project, t


def login(client, name):
    assert client.login(username=name, password=PW)


def url(name, *args):
    return reverse(f"workflows:{name}", args=["web", *args])


def test_create_and_build_workflow(client, env):
    _, t = env
    login(client, "mgr")
    r = client.post(url("create"), {"name": "Patchday", "description": "Monatlich"})
    wf = Workflow.objects.get()
    assert r.status_code == 302 and r["Location"] == url("edit", wf.pk)
    client.post(
        url("step_add", wf.pk),
        {"kind": "template", "template": t.pk, "mode": "check", "on_failure": "stop", "timeout_hours": 24},
    )
    client.post(
        url("step_add", wf.pk),
        {"kind": "approval", "prompt": "Produktion?", "mode": "run", "on_failure": "stop", "timeout_hours": 8},
    )
    client.post(
        url("step_add", wf.pk),
        {"kind": "template", "template": t.pk, "mode": "run", "on_failure": "stop", "timeout_hours": 24},
    )
    assert [(s.position, s.kind) for s in wf.steps.all()] == [(1, "template"), (2, "approval"), (3, "template")]
    approval = wf.steps.get(position=2)
    assert approval.template is None and approval.timeout_hours == 8
    client.post(url("step_move", wf.pk, approval.pk), {"direction": "up"})
    assert [s.kind for s in wf.steps.all()] == ["approval", "template", "template"]
    client.post(url("step_delete", wf.pk, wf.steps.get(position=3).pk))
    assert [(s.position, s.kind) for s in wf.steps.all()] == [(1, "approval"), (2, "template")]
    assert AuditEvent.objects.filter(action__startswith="workflow.").count() >= 5
    html = client.get(url("edit", wf.pk)).content.decode()
    assert "Produktion?" in html and "Patch" in html


def test_template_step_needs_template_from_project(client, env, make_user):
    project, _ = env
    other = Project.objects.create(name="Geheim", slug="geheim")
    repo = Repository.objects.create(project=other, name="r", url="https://gitlab.example.com/b.git", branch="main")
    inv = Inventory.objects.create(project=other, name="x", kind="static", fmt="ini", content="x\n")
    foreign = Template.objects.create(project=other, name="Fremd", repository=repo, playbook="a.yml", inventory=inv)
    wf = Workflow.objects.create(project=project, name="W")
    login(client, "mgr")
    for data in ({"kind": "template"}, {"kind": "template", "template": foreign.pk}):
        r = client.post(url("step_add", wf.pk), {"mode": "run", "on_failure": "stop", "timeout_hours": 24, **data})
        assert r.status_code == 200
    assert not wf.steps.exists()


def test_permissions(client, env):
    project, t = env
    wf = Workflow.objects.create(project=project, name="W")
    Step.objects.create(workflow=wf, position=1, kind="template", template=t)
    login(client, "op")
    assert client.get(url("list")).status_code == 200
    assert client.get(url("edit", wf.pk)).status_code == 403
    assert client.post(url("start", wf.pk)).status_code == 302
    login(client, "guest")
    assert client.post(url("start", wf.pk)).status_code == 403
    login(client, "fremd")
    assert client.get(url("list")).status_code == 404


def test_start_approve_flow(client, env):
    project, t = env
    wf = Workflow.objects.create(project=project, name="W")
    Step.objects.create(workflow=wf, position=1, kind="approval", prompt="Wirklich?")
    Step.objects.create(workflow=wf, position=2, kind="template", template=t)
    login(client, "mgr")
    r = client.post(url("start", wf.pk))
    wrun = WorkflowRun.objects.get()
    assert r["Location"] == url("run", wrun.pk)
    html = client.get(url("run", wrun.pk)).content.decode()
    assert "Wirklich?" in html and 'name="decision"' not in html  # eigener Start: keine Freigabe
    step = wrun.steps.get(position=1)
    assert client.post(url("decide", wrun.pk, step.pk), {"decision": "approve"}).status_code == 403
    login(client, "mgr2")
    html = client.get(url("run", wrun.pk)).content.decode()
    assert 'name="decision"' in html
    client.get(url("list"))
    r = client.get(reverse("runs:list", args=["web"]))
    assert r.context["nav_approvals"] == 1
    client.post(url("decide", wrun.pk, step.pk), {"decision": "approve", "comment": "passt"})
    wrun.refresh_from_db()
    assert wrun.status == "running"
    run = wrun.steps.get(position=2).run
    assert reverse("runs:detail", args=["web", run.pk]) in client.get(url("run", wrun.pk)).content.decode()
    # der Job zeigt, zu welchem Workflow er gehört
    assert url("run", wrun.pk) in client.get(reverse("runs:detail", args=["web", run.pk])).content.decode()


def test_start_error_is_shown(client, env):
    project, _ = env
    wf = Workflow.objects.create(project=project, name="Leer")
    login(client, "op")
    r = client.post(url("start", wf.pk), follow=True)
    assert "keine Schritte" in r.content.decode()
    assert not WorkflowRun.objects.exists()


def test_cancel(client, env):
    project, t = env
    wf = Workflow.objects.create(project=project, name="W")
    Step.objects.create(workflow=wf, position=1, kind="approval")
    login(client, "op")
    client.post(url("start", wf.pk))
    wrun = WorkflowRun.objects.get()
    login(client, "guest")
    assert client.post(url("cancel", wrun.pk)).status_code == 403
    login(client, "op")
    client.post(url("cancel", wrun.pk))
    wrun.refresh_from_db()
    assert wrun.status == "canceled"


def test_delete_workflow_keeps_history(client, env):
    project, _ = env
    wf = Workflow.objects.create(project=project, name="W")
    Step.objects.create(workflow=wf, position=1, kind="approval")
    login(client, "mgr")
    client.post(url("start", wf.pk))
    client.post(url("delete", wf.pk))
    assert not Workflow.objects.exists()
    assert WorkflowRun.objects.get().workflow_name == "W"


def test_api_start_and_status(client, env):
    project, t = env
    wf = Workflow.objects.create(project=project, name="W")
    Step.objects.create(workflow=wf, position=1, kind="template", template=t)
    op = Membership.objects.get(role=Role.RUNNER).user
    _, raw = ApiToken.issue(op, name="ci")
    h = {"HTTP_AUTHORIZATION": f"Bearer {raw}"}
    r = client.get(reverse("api:workflows", args=["web"]), **h)
    assert r.json()["workflows"][0]["name"] == "W"
    r = client.post(reverse("api:workflow_start", args=["web", wf.pk]), **h)
    assert r.status_code == 201
    data = r.json()
    assert data["status"] == "running" and data["steps"][0]["run"]
    r = client.get(reverse("api:workflow_run", args=["web", data["id"]]), **h)
    assert r.json()["steps"][0]["status"] == "running"


def test_edit_and_drag_steps(client, env):
    _, t = env
    wf = Workflow.objects.create(project=_, name="Patchday")
    a, b, c = (Step.objects.create(workflow=wf, position=i, kind="template", template=t, mode="run") for i in (1, 2, 3))
    login(client, "mgr")
    order = lambda: [s.pk for s in wf.steps.all()]  # noqa: E731
    head = {"HTTP_X_REQUESTED_WITH": "fetch"}
    assert client.post(url("step_move", wf.pk, a.pk), {"to": 3}, **head).status_code == 204
    assert order() == [b.pk, c.pk, a.pk] and [s.position for s in wf.steps.all()] == [1, 2, 3]
    client.post(url("step_move", wf.pk, a.pk), {"to": 99999}, **head)
    assert order() == [b.pk, c.pk, a.pk]
    client.post(url("step_move", wf.pk, a.pk), {"to": 0}, **head)
    assert order() == [a.pk, b.pk, c.pk]
    client.post(url("step_move", wf.pk, c.pk), {"to": "³"}, **head)
    assert order() == [a.pk, b.pk, c.pk]  # Unsinn verhält sich wie «nach unten» ganz unten

    assert 'class="wf-step is-open"' in client.get(url("step_edit", wf.pk, b.pk)).content.decode()
    data = {"kind": "approval", "prompt": "Weiter?", "mode": "run", "on_failure": "stop", "timeout_hours": 5}
    r = client.post(url("step_edit", wf.pk, b.pk), data)
    b.refresh_from_db()
    assert r.status_code == 302 and (b.kind, b.prompt, b.timeout_hours, b.template, b.position) == (
        "approval",
        "Weiter?",
        5,
        None,
        2,
    )
    assert client.post(url("step_edit", wf.pk, b.pk), {**data, "timeout_hours": 99999}).status_code == 200
    login(client, "op")
    assert client.get(url("step_edit", wf.pk, b.pk)).status_code == 403
    assert client.post(url("step_move", wf.pk, a.pk), {"to": 2}).status_code == 403


@pytest.mark.parametrize(
    "plan,modes", [("approve", ["check", "approval", "run"]), ("check", ["check", "run"]), ("own", [])]
)
def test_new_workflow_brings_its_steps(client, env, plan, modes):
    _, t = env
    login(client, "mgr")
    client.post(url("create"), {"name": "Patchday", "plan": plan, "template": t.pk})
    wf = Workflow.objects.get()
    assert [s.kind if s.kind == "approval" else s.mode for s in wf.steps.all()] == modes
    assert [s.position for s in wf.steps.all()] == list(range(1, len(modes) + 1))
    page = client.get(url("edit", wf.pk)).content.decode()
    assert "wf-guide" in page and (url("start", wf.pk) in page) == bool(modes)
    if modes:
        client.post(url("start", wf.pk))
        assert "wf-guide" not in client.get(url("edit", wf.pk)).content.decode()


def test_new_workflow_needs_a_template_for_a_ready_made_flow(client, env):
    login(client, "mgr")
    r = client.post(url("create"), {"name": "Patchday", "plan": "approve"})
    assert "Bitte ein Job-Template wählen" in r.content.decode() and not Workflow.objects.exists()


def test_guide_starts_with_the_job_template(client, env):
    _, t = env
    t.delete()
    login(client, "mgr")
    page = client.get(url("create")).content.decode()
    assert reverse("playbooks:create", args=["web"]) in page and 'name="description"' not in page


def test_steps_show_their_settings(client, env):
    _, t = env
    wf = Workflow.objects.create(project=t.project, name="W")
    Step.objects.create(workflow=wf, position=1, kind="template", template=t, mode="check")
    Step.objects.create(workflow=wf, position=2, kind="approval", prompt="Weiter?", timeout_hours=1)
    Step.objects.create(workflow=wf, position=3, kind="template", template=t, on_failure="continue", run_when="failure")
    login(client, "mgr")
    page = client.get(url("edit", wf.pk)).content.decode()
    for text in ("Bei Fehler: stoppen", "Zweite Person · Frist 1 Stunde<", "Bei Fehler: weiter", "Nur nach Fehler"):
        assert text in page
    assert page.count('class="wf-no"') == 3 and page.count(" disabled") == 2
