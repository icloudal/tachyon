"""Workflows: lineare Kette aus Job-Templates und Freigaben"""

from datetime import timedelta

import pytest
from django.core.exceptions import PermissionDenied, ValidationError
from django.utils import timezone

from audit.models import AuditEvent
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Role
from repos.models import Repository
from runs.models import Run
from workflows import engine
from workflows.models import Step, StepRun, Workflow, WorkflowRun


@pytest.fixture
def env(project, make_user, monkeypatch):
    queued = []
    monkeypatch.setattr("runs.service.enqueue", lambda r: queued.append(r.pk))
    users = {}
    for name, role in (("op", Role.RUNNER), ("mgr", Role.MANAGER), ("mgr2", Role.MANAGER), ("guest", Role.GUEST)):
        users[name] = make_user(name)
        Membership.objects.create(project=project, user=users[name], role=role)
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="w1\n")
    t1 = Template.objects.create(project=project, name="Patch", repository=repo, playbook="a.yml", inventory=inv)
    t2 = Template.objects.create(project=project, name="Reboot", repository=repo, playbook="b.yml", inventory=inv)
    wf = Workflow.objects.create(project=project, name="Patchday")
    return {"wf": wf, "t1": t1, "t2": t2, "queued": queued, **users}


def add(wf, kind, **kw):
    pos = wf.steps.count() + 1
    return Step.objects.create(workflow=wf, position=pos, kind=kind, **kw)


def finish(run, status=Run.Status.SUCCESS):
    Run.objects.filter(pk=run.pk).update(status=status, finished_at=timezone.now())
    run.refresh_from_db()
    engine.run_finished(run)


def steps(wrun):
    return list(wrun.steps.values_list("status", flat=True))


def test_template_approval_template(env):
    wf = env["wf"]
    add(wf, "template", template=env["t1"], mode="check")
    add(wf, "approval", prompt="Patch auf Produktion?")
    add(wf, "template", template=env["t2"])
    wrun = engine.start(wf, env["op"])
    assert steps(wrun) == ["running", "pending", "pending"]
    first = wrun.steps.get(position=1).run
    assert first.mode == "check" and env["queued"] == [first.pk]
    finish(first)
    wrun.refresh_from_db()
    assert wrun.status == "waiting" and steps(wrun) == ["success", "waiting", "pending"]
    approval = wrun.steps.get(position=2)
    assert not engine.may_decide(env["op"], approval)  # Operator
    engine.decide(approval, env["mgr"], True, "ok, Wartungsfenster")
    wrun.refresh_from_db()
    assert wrun.status == "running" and steps(wrun) == ["success", "approved", "running"]
    last = wrun.steps.get(position=3).run
    assert last.template == env["t2"] and last.mode == "run"
    finish(last)
    wrun.refresh_from_db()
    assert wrun.status == "success" and wrun.finished_at
    assert AuditEvent.objects.get(action="workflow.approve").data["comment"] == "ok, Wartungsfenster"


def test_starter_cannot_approve_own_workflow(env):
    add(env["wf"], "approval")
    wrun = engine.start(env["wf"], env["mgr"])
    step = wrun.steps.get()
    assert not engine.may_decide(env["mgr"], step)
    with pytest.raises(PermissionDenied):
        engine.decide(step, env["mgr"], True)
    assert engine.may_decide(env["mgr2"], step)
    assert engine.waiting_for(env["mgr2"], env["wf"].project) == 1
    assert engine.waiting_for(env["mgr"], env["wf"].project) == 0
    assert engine.waiting_for(env["guest"], env["wf"].project) == 0


def test_deny_stops_and_skips_rest(env):
    add(env["wf"], "approval")
    add(env["wf"], "template", template=env["t1"])
    wrun = engine.start(env["wf"], env["op"])
    engine.decide(wrun.steps.get(position=1), env["mgr"], False, "nicht heute")
    wrun.refresh_from_db()
    assert wrun.status == "denied" and steps(wrun) == ["denied", "skipped"]
    assert env["queued"] == []
    with pytest.raises(PermissionDenied):
        engine.decide(wrun.steps.get(position=1), env["mgr2"], True)


@pytest.mark.parametrize(
    ("on_failure", "expected", "final"),
    [("stop", ["failed", "skipped"], "failed"), ("continue", ["failed", "running"], "running")],
)
def test_failure_handling(env, on_failure, expected, final):
    add(env["wf"], "template", template=env["t1"], on_failure=on_failure)
    add(env["wf"], "template", template=env["t2"])
    wrun = engine.start(env["wf"], env["op"])
    finish(wrun.steps.get(position=1).run, Run.Status.FAILED)
    wrun.refresh_from_db()
    assert steps(wrun) == expected and wrun.status == final
    if on_failure == "continue":
        finish(wrun.steps.get(position=2).run)
        wrun.refresh_from_db()
        assert wrun.status == "failed"  # ein Schritt ist fehlgeschlagen


def test_canceled_job_cancels_workflow(env):
    add(env["wf"], "template", template=env["t1"], on_failure="continue")
    add(env["wf"], "template", template=env["t2"])
    wrun = engine.start(env["wf"], env["op"])
    finish(wrun.steps.get(position=1).run, Run.Status.CANCELED)
    wrun.refresh_from_db()
    assert wrun.status == "canceled" and steps(wrun) == ["failed", "skipped"]


def test_cancel_workflow_cancels_running_job(env):
    add(env["wf"], "template", template=env["t1"])
    add(env["wf"], "template", template=env["t2"])
    wrun = engine.start(env["wf"], env["op"])
    run = wrun.steps.get(position=1).run
    engine.cancel(wrun, env["op"])
    run.refresh_from_db()
    wrun.refresh_from_db()
    assert run.cancel_requested and wrun.status == "canceled" and steps(wrun) == ["canceled", "skipped"]
    finish(run, Run.Status.CANCELED)  # Job endet später: ändert nichts mehr
    assert env["queued"] == [run.pk]


def test_expire_approval(env):
    add(env["wf"], "approval", timeout_hours=2)
    wrun = engine.start(env["wf"], env["op"])
    assert engine.expire_approvals(timezone.now() + timedelta(hours=1)) == 0
    assert engine.expire_approvals(timezone.now() + timedelta(hours=3)) == 1
    wrun.refresh_from_db()
    assert wrun.status == "denied" and steps(wrun) == ["expired"]


def test_no_timeout_never_expires(env):
    add(env["wf"], "approval", timeout_hours=0)
    engine.start(env["wf"], env["op"])
    assert engine.expire_approvals(timezone.now() + timedelta(days=365)) == 0


def test_start_checks_all_steps_first(env):
    with pytest.raises(ValidationError):
        engine.start(env["wf"], env["op"])  # keine Schritte
    add(env["wf"], "template", template=env["t1"])
    env["t2"].survey_spec = "- var: ticket\n  type: text\n  required: true\n"
    env["t2"].save()
    add(env["wf"], "template", template=env["t2"])
    with pytest.raises(ValidationError) as exc:
        engine.start(env["wf"], env["op"])
    assert "Reboot" in str(exc.value) and "ticket" in str(exc.value)
    assert WorkflowRun.objects.count() == 0 and env["queued"] == []


def test_template_deleted_after_start_fails_step(env):
    add(env["wf"], "template", template=env["t1"])
    add(env["wf"], "template", template=env["t2"])
    wrun = engine.start(env["wf"], env["op"])
    Template.objects.filter(pk=env["t2"].pk).delete()
    finish(wrun.steps.get(position=1).run)
    wrun.refresh_from_db()
    assert wrun.status == "failed" and steps(wrun) == ["success", "failed"]
    assert "gelöscht" in wrun.steps.get(position=2).error


def test_editing_workflow_does_not_change_running_one(env):
    s = add(env["wf"], "template", template=env["t1"])
    add(env["wf"], "template", template=env["t2"])
    wrun = engine.start(env["wf"], env["op"])
    s.delete()
    env["wf"].steps.update(mode="check")
    finish(wrun.steps.get(position=1).run)
    assert wrun.steps.get(position=2).run.mode == "run"
    assert StepRun.objects.filter(wrun=wrun).count() == 2


def test_failure_branch_runs_rollback_and_skips_rest(env):
    add(env["wf"], "template", template=env["t1"])  # Patch, stoppt bei Fehler
    add(env["wf"], "template", template=env["t2"])  # nur bei Erfolg (Standard)
    add(env["wf"], "template", template=env["t1"], run_when="failure")  # Rollback
    add(env["wf"], "template", template=env["t2"], run_when="always")  # Aufräumen
    wrun = engine.start(env["wf"], env["op"])
    finish(wrun.steps.get(position=1).run, Run.Status.FAILED)
    wrun.refresh_from_db()
    assert steps(wrun) == ["failed", "skipped", "running", "pending"]
    finish(wrun.steps.get(position=3).run)
    finish(wrun.steps.get(position=4).run)
    wrun.refresh_from_db()
    assert steps(wrun) == ["failed", "skipped", "success", "success"] and wrun.status == "failed"


def test_failure_branch_skipped_on_success(env):
    add(env["wf"], "template", template=env["t1"])
    add(env["wf"], "template", template=env["t2"], run_when="failure")
    add(env["wf"], "template", template=env["t2"], run_when="always")
    wrun = engine.start(env["wf"], env["op"])
    finish(wrun.steps.get(position=1).run)
    wrun.refresh_from_db()
    assert steps(wrun) == ["success", "skipped", "running"]
    finish(wrun.steps.get(position=3).run)
    wrun.refresh_from_db()
    assert wrun.status == "success"


def test_continue_on_failure_keeps_success_steps(env):
    add(env["wf"], "template", template=env["t1"], on_failure="continue")
    add(env["wf"], "template", template=env["t2"])
    add(env["wf"], "template", template=env["t2"], run_when="failure")
    wrun = engine.start(env["wf"], env["op"])
    finish(wrun.steps.get(position=1).run, Run.Status.FAILED)
    finish(wrun.steps.get(position=2).run)
    wrun.refresh_from_db()
    assert steps(wrun) == ["failed", "success", "skipped"] and wrun.status == "failed"
