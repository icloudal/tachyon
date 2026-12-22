"""Eingehende Webhooks: GitLab und Azure DevOps starten ein Job-Template oder einen Workflow"""

import base64
import json

import pytest
from django.urls import reverse

from audit.models import AuditEvent
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Role
from repos.models import Repository
from runs.models import Run
from webhooks.models import Delivery, Webhook
from workflows.models import Step, Workflow, WorkflowRun

from .conftest import PW


@pytest.fixture
def env(project, make_user, monkeypatch):
    monkeypatch.setattr("runs.service.enqueue", lambda r: None)
    for name, role in (("mgr", Role.MANAGER), ("op", Role.RUNNER)):
        Membership.objects.create(project=project, user=make_user(name), role=role)
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="w1\n")
    t = Template.objects.create(project=project, name="Patch", repository=repo, playbook="a.yml", inventory=inv)
    return project, t


def hook(project, t, **kw):
    w = Webhook(project=project, name="GitLab main", kind=kw.pop("kind", "gitlab"), template=t, **kw)
    raw = w.new_secret()
    w.save()
    return w, raw


def gitlab_push(client, w, token, ref="refs/heads/main", event="Push Hook", body=None):
    body = (
        body
        if body is not None
        else {"object_kind": "push", "ref": ref, "checkout_sha": "abc123", "user_username": "alex"}
    )
    return client.post(
        w.url_path(),
        json.dumps(body),
        content_type="application/json",
        HTTP_X_GITLAB_TOKEN=token,
        HTTP_X_GITLAB_EVENT=event,
    )


def test_gitlab_push_starts_job(client, env):
    project, t = env
    w, raw = hook(project, t, branch="main", mode="check")
    r = gitlab_push(client, w, raw)
    assert r.status_code == 202
    run = Run.objects.get()
    assert r.json()["run"] == run.pk and run.mode == "check" and run.template == t and run.created_by is None
    d = Delivery.objects.get()
    assert d.result == "started" and d.run == run and d.event == "push" and d.ref == "main"
    ev = AuditEvent.objects.get(action="webhook.trigger")
    assert ev.data["webhook"] == "GitLab main" and ev.data["sender"] == "alex"


@pytest.mark.parametrize(
    ("kwargs", "status", "result"),
    [
        ({"token": "falsch"}, 401, "denied"),
        ({"ref": "refs/heads/dev"}, 200, "ignored"),
        ({"event": "Tag Push Hook"}, 200, "ignored"),
        ({"body": "kein json"}, 400, "invalid"),
    ],
)
def test_gitlab_rejected_or_ignored(client, env, kwargs, status, result):
    project, t = env
    w, raw = hook(project, t, branch="main")
    token = kwargs.pop("token", raw)
    if kwargs.get("body") == "kein json":
        r = client.post(
            w.url_path(),
            "kein json",
            content_type="application/json",
            HTTP_X_GITLAB_TOKEN=token,
            HTTP_X_GITLAB_EVENT="Push Hook",
        )
    else:
        r = gitlab_push(client, w, token, **kwargs)
    assert r.status_code == status
    assert not Run.objects.exists()
    assert Delivery.objects.get().result == result


def test_gitlab_merge_request_merged(client, env):
    project, t = env
    w, raw = hook(project, t, branch="main", on_push=False, on_merge=True)
    opened = {
        "object_kind": "merge_request",
        "object_attributes": {"action": "open", "target_branch": "main"},
        "user": {"username": "a"},
    }
    merged = {
        "object_kind": "merge_request",
        "object_attributes": {"action": "merge", "target_branch": "main"},
        "user": {"username": "a"},
    }
    assert gitlab_push(client, w, raw, event="Merge Request Hook", body=opened).status_code == 200
    assert gitlab_push(client, w, raw, body={"ref": "refs/heads/main"}).status_code == 200  # Push ist aus
    assert gitlab_push(client, w, raw, event="Merge Request Hook", body=merged).status_code == 202
    assert Run.objects.count() == 1


def test_any_branch_when_empty(client, env):
    project, t = env
    w, raw = hook(project, t, branch="")
    assert gitlab_push(client, w, raw, ref="refs/heads/feature/x").status_code == 202


def azure(client, w, body, password=None, header=None):
    kw = {}
    if password is not None:
        kw["HTTP_AUTHORIZATION"] = "Basic " + base64.b64encode(f"azure:{password}".encode()).decode()
    if header is not None:
        kw["HTTP_X_TACHYON_TOKEN"] = header
    return client.post(w.url_path(), json.dumps(body), content_type="application/json", **kw)


def test_azure_devops_push_and_pr(client, env):
    project, t = env
    w, raw = hook(project, t, kind="azure_devops", branch="main", on_merge=True)
    push = {
        "eventType": "git.push",
        "resource": {
            "refUpdates": [{"name": "refs/heads/main", "newObjectId": "f00"}],
            "pushedBy": {"uniqueName": "alex@firma.ch"},
        },
    }
    assert azure(client, w, push, password="falsch").status_code == 401
    assert azure(client, w, push).status_code == 401
    assert azure(client, w, push, password=raw).status_code == 202
    assert azure(client, w, push, header=raw).status_code == 202
    other = {"eventType": "git.push", "resource": {"refUpdates": [{"name": "refs/heads/dev"}]}}
    assert azure(client, w, other, password=raw).status_code == 200
    pr = {
        "eventType": "git.pullrequest.merged",
        "resource": {"status": "completed", "targetRefName": "refs/heads/main", "createdBy": {"uniqueName": "b"}},
    }
    assert azure(client, w, pr, password=raw).status_code == 202
    conflict = {
        "eventType": "git.pullrequest.merged",
        "resource": {"mergeStatus": "conflicts", "targetRefName": "refs/heads/main"},
    }
    assert azure(client, w, conflict, password=raw).status_code == 200
    assert Run.objects.count() == 3


def test_workflow_target(client, env):
    project, t = env
    wf = Workflow.objects.create(project=project, name="Patchday")
    Step.objects.create(workflow=wf, position=1, kind="template", template=t, mode="check")
    Step.objects.create(workflow=wf, position=2, kind="approval")
    w = Webhook(project=project, name="WF", kind="gitlab", workflow=wf, branch="main")
    raw = w.new_secret()
    w.save()
    r = gitlab_push(client, w, raw)
    assert r.status_code == 202 and r.json()["workflow_run"] == WorkflowRun.objects.get().pk


def test_disabled_and_unknown(client, env):
    project, t = env
    w, raw = hook(project, t, enabled=False)
    assert gitlab_push(client, w, raw).status_code == 404
    assert (
        client.post("/hooks/00000000-0000-0000-0000-000000000000", "{}", content_type="application/json").status_code
        == 404
    )


def test_start_error_is_reported(client, env):
    project, t = env
    t.survey_spec = "- var: ticket\n  type: text\n  required: true\n"
    t.save()
    w, raw = hook(project, t)
    r = gitlab_push(client, w, raw)
    assert r.status_code == 409 and "ticket" in r.json()["error"]
    assert Delivery.objects.get().result == "failed"


def test_too_large(client, env):
    project, t = env
    w, raw = hook(project, t)
    r = gitlab_push(client, w, raw, body={"ref": "refs/heads/main", "x": "a" * 1_100_000})
    assert r.status_code == 413


def test_manage_ui_secret_shown_once(client, env):
    project, t = env
    client.login(username="mgr", password=PW)
    r = client.post(
        reverse("webhooks:create", args=["web"]),
        {"name": "GL", "kind": "gitlab", "target": f"t:{t.pk}", "branch": "main", "mode": "run", "on_push": "on"},
    )
    w = Webhook.objects.get()
    assert r.status_code == 200 and w.url_path() in r.content.decode()
    secret = r.context["secret"]
    assert len(secret) >= 40 and secret not in client.get(reverse("webhooks:list", args=["web"])).content.decode()
    assert w.check_secret(secret) and not w.check_secret("x")
    # neues Secret
    r = client.post(reverse("webhooks:rotate", args=["web", w.pk]))
    w.refresh_from_db()
    assert not w.check_secret(secret) and w.check_secret(r.context["secret"])
    client.login(username="op", password=PW)
    assert client.get(reverse("webhooks:list", args=["web"])).status_code == 403


def test_too_many_wrong_secrets_blocked(client, env, monkeypatch):
    from django.core.cache import cache

    from accounts import throttle

    cache.clear()
    monkeypatch.setattr(throttle, "MAX_KEY_FAILURES", 2)
    project, t = env
    w, raw = hook(project, t, kind="azure_devops", branch="main")
    push = {"eventType": "git.push", "resource": {"refUpdates": [{"name": "refs/heads/main", "newObjectId": "f00"}]}}
    assert azure(client, w, push, password="falsch").status_code == 401
    assert azure(client, w, push, password="falsch").status_code == 401
    assert azure(client, w, push, password=raw).status_code == 429
    cache.clear()


def test_pusher_may_not_approve_own_workflow(client, env, make_user):
    """Vier-Augen-Prinzip auch bei Webhooks: das Konto des Absenders wird als Auslöser eingetragen"""
    project, t = env
    alex = make_user("alex")
    wf = Workflow.objects.create(project=project, name="Patchday")
    Step.objects.create(workflow=wf, position=1, kind="approval")
    w = Webhook(project=project, name="WF", kind="gitlab", workflow=wf, branch="main")
    raw = w.new_secret()
    w.save()
    assert gitlab_push(client, w, raw).status_code == 202
    assert WorkflowRun.objects.get().created_by == alex
