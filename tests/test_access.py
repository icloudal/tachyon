"""Access rights across all addresses: a new page without a check stands out here right away

Every address of the app is called with GET and POST: without signing in, by a person outside the project, by the
owner of another project with foreign numbers and as a guest. Plus the REST API with tokens"""

import re

import pytest
from django.contrib.auth import get_user_model
from django.db import transaction
from django.urls import get_resolver

from api.models import ApiToken
from board.models import Card
from credentials.models import Credential
from environments.models import Environment
from inventories.models import Inventory
from notifications.models import Channel
from playbooks.models import Template
from projects.models import Membership, Project, Role
from repos.models import Repository
from runs.models import Run
from schedules.models import Schedule
from workflows.models import Workflow, WorkflowRun

PK = 987_654  # all foreign objects have the same number, they do not exist in the own project
DENIED = {400, 401, 403, 404, 405}
PUBLIC = {"/healthz", "/login", "/favicon.ico", "/language"}


def _routes(patterns=None, prefix=""):
    for p in get_resolver().url_patterns if patterns is None else patterns:
        route = prefix + str(p.pattern)
        if hasattr(p, "url_patterns"):
            yield from _routes(p.url_patterns, route)
        else:
            yield "/" + route


def paths(slug):
    """All addresses with values filled in. An unknown placeholder stops the test instead of being silently missing"""
    values = {"slug": slug, "path": "x/y", "str": "x", "uuid": "0b5c1b52-6a3f-4a53-9f0c-2b6d1b0f7a11"}
    out = []
    for route in _routes():
        if "(?P" in route or "^" in route:
            continue  # static files in development mode
        done = re.sub(r"<int:\w+>", str(PK), route)
        done = re.sub(r"<(slug|path|str|uuid):\w+>", lambda m: values[m[1]], done)
        done = re.sub(r"<\w+>", "x", done)
        assert "<" not in done, route
        out.append((route, done))
    assert len(out) > 180
    return out


@pytest.fixture
def world(db, monkeypatch):
    monkeypatch.setattr("runs.service.enqueue", lambda run: None)
    user = get_user_model().objects.create_user
    people = {n: user(username=n, password="x") for n in ("owner", "foreign", "neighbor", "visitor")}  # noqa: S106
    web = Project.objects.create(name="Web", slug="web")
    own = Project.objects.create(name="Own", slug="custom")
    Membership.objects.create(project=web, user=people["owner"], role=Role.OWNER)
    Membership.objects.create(project=web, user=people["visitor"], role=Role.GUEST)
    Membership.objects.create(project=own, user=people["neighbor"], role=Role.OWNER)
    repo = Repository.objects.create(
        pk=PK, project=web, name="SECRET", url="https://git.example.com/a.git", branch="main"
    )
    inv = Inventory.objects.create(pk=PK, project=web, name="SECRET", kind="static", fmt="ini", content="w1\n")
    tpl = Template.objects.create(pk=PK, project=web, name="SECRET", repository=repo, playbook="a.yml", inventory=inv)
    Run.objects.create(pk=PK, project=web, template=tpl, status="failed", mode="check")
    Schedule.objects.create(pk=PK, project=web, template=tpl, cron="0 3 * * *", mode="check")
    Environment.objects.create(pk=PK, project=web, name="SECRET")
    Credential.objects.create(pk=PK, project=web, name="SECRET", kind="ssh")
    Card.objects.create(pk=PK, project=web, title="SECRET")
    Channel.objects.create(pk=PK, project=web, name="SECRET", kind="webhook")
    flow = Workflow.objects.create(pk=PK, project=web, name="SECRET")
    WorkflowRun.objects.create(pk=PK, project=web, workflow=flow)
    return people


def snapshot():
    models = (
        Repository,
        Inventory,
        Template,
        Run,
        Schedule,
        Environment,
        Credential,
        Card,
        Channel,
        Workflow,
        WorkflowRun,
    )
    return [list(m.objects.order_by("pk").values()) for m in (Project, Membership, *models)]


def visit(client, path, method, user=None, **extra):
    """A call whose changes are undone afterwards"""
    client.raise_request_exception = False  # a crash should be in the list as a 500
    if user:
        client.force_login(user)  # every time: signing out is also among the addresses
    with transaction.atomic():
        before = snapshot()
        r = getattr(client, method)(path, **extra)
        body = b"" if r.streaming else r.content
        changed = snapshot() != before
        transaction.set_rollback(True)
    return r, body.decode(errors="replace"), changed


@pytest.mark.parametrize("method", ["get", "post"])
def test_without_login_nothing_is_visible(client, world, method):
    wrong = []
    for route, path in paths("web"):
        r, body, changed = visit(client, path, method)
        login = r.status_code == 302 and "/login" in r["Location"]
        if changed or "SECRET" in body or not (login or r.status_code in DENIED or path in PUBLIC):
            wrong.append((route, r.status_code, r.headers.get("Location")))
    assert wrong == []


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize(("who", "slug"), [("foreign", "web"), ("neighbor", "custom")])
def test_other_projects_stay_closed(client, world, method, who, slug):
    wrong = []
    for route, path in paths(slug):
        foreign = "<slug:slug>" in route and (who == "foreign" or "<int:pk>" in route)
        r, body, changed = visit(client, path, method, world[who])
        if changed and foreign or "SECRET" in body or (foreign and r.status_code not in DENIED):
            wrong.append((route, r.status_code, r.headers.get("Location"), changed))
    assert wrong == []


def test_guest_changes_nothing(client, world):
    wrong = [route for route, path in paths("web") if visit(client, path, "post", world["visitor"])[2]]
    assert wrong == []


@pytest.mark.parametrize("method", ["get", "post"])
def test_api_token_reaches_only_own_projects(client, world, method):
    for who, slug in (("foreign", "web"), ("neighbor", "custom")):
        head = {"HTTP_AUTHORIZATION": f"Bearer {ApiToken.issue(world[who], name='t')[1]}"}
        seen = 0
        for route, path in paths(slug):
            if not route.startswith("/api/"):
                continue
            seen += 1
            r, body, changed = (
                visit(client, path, method, content_type="application/json", **head)
                if method == "post"
                else visit(client, path, method, **head)
            )
            assert not changed and "SECRET" not in body, route
            if "<int:pk>" in route or ("<slug:slug>" in route and who == "foreign"):
                assert r.status_code in {404, 405}, (route, r.status_code)
        assert seen > 10
