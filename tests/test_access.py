"""Zugriffsrechte über alle Adressen: eine neue Seite ohne Prüfung fällt hier sofort auf

Jede Adresse der App wird mit GET und POST aufgerufen: ohne Anmeldung, von einer Person ausserhalb des Projekts, vom
Besitzer eines anderen Projekts mit fremden Nummern und als Gast. Dazu die REST-API mit Tokens
"""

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

PK = 987_654  # alle fremden Objekte haben dieselbe Nummer, im eigenen Projekt gibt es sie nicht
DENIED = {400, 401, 403, 404, 405}
PUBLIC = {"/healthz", "/anmelden", "/favicon.ico", "/sprache"}


def _routes(patterns=None, prefix=""):
    for p in get_resolver().url_patterns if patterns is None else patterns:
        route = prefix + str(p.pattern)
        if hasattr(p, "url_patterns"):
            yield from _routes(p.url_patterns, route)
        else:
            yield "/" + route


def paths(slug):
    """Alle Adressen mit eingesetzten Werten. Ein unbekannter Platzhalter bricht den Test ab, statt still zu fehlen"""
    values = {"slug": slug, "path": "x/y", "str": "x", "uuid": "0b5c1b52-6a3f-4a53-9f0c-2b6d1b0f7a11"}
    out = []
    for route in _routes():
        if "(?P" in route or "^" in route:
            continue  # statische Dateien im Entwicklungsmodus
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
    people = {n: user(username=n, password="x") for n in ("besitzer", "fremd", "nachbar", "gast")}  # noqa: S106
    web = Project.objects.create(name="Web", slug="web")
    own = Project.objects.create(name="Eigen", slug="eigen")
    Membership.objects.create(project=web, user=people["besitzer"], role=Role.OWNER)
    Membership.objects.create(project=web, user=people["gast"], role=Role.GUEST)
    Membership.objects.create(project=own, user=people["nachbar"], role=Role.OWNER)
    repo = Repository.objects.create(
        pk=PK, project=web, name="GEHEIM", url="https://git.example.com/a.git", branch="main"
    )
    inv = Inventory.objects.create(pk=PK, project=web, name="GEHEIM", kind="static", fmt="ini", content="w1\n")
    tpl = Template.objects.create(pk=PK, project=web, name="GEHEIM", repository=repo, playbook="a.yml", inventory=inv)
    Run.objects.create(pk=PK, project=web, template=tpl, status="failed", mode="check")
    Schedule.objects.create(pk=PK, project=web, template=tpl, cron="0 3 * * *", mode="check")
    Environment.objects.create(pk=PK, project=web, name="GEHEIM")
    Credential.objects.create(pk=PK, project=web, name="GEHEIM", kind="ssh")
    Card.objects.create(pk=PK, project=web, title="GEHEIM")
    Channel.objects.create(pk=PK, project=web, name="GEHEIM", kind="webhook")
    flow = Workflow.objects.create(pk=PK, project=web, name="GEHEIM")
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
    """Ein Aufruf, dessen Änderungen danach zurückgenommen werden"""
    client.raise_request_exception = False  # ein Absturz soll als 500 in der Liste stehen
    if user:
        client.force_login(user)  # jedes Mal: unter den Adressen ist auch die Abmeldung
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
        login = r.status_code == 302 and "/anmelden" in r["Location"]
        if changed or "GEHEIM" in body or not (login or r.status_code in DENIED or path in PUBLIC):
            wrong.append((route, r.status_code, r.headers.get("Location")))
    assert wrong == []


@pytest.mark.parametrize("method", ["get", "post"])
@pytest.mark.parametrize(("who", "slug"), [("fremd", "web"), ("nachbar", "eigen")])
def test_other_projects_stay_closed(client, world, method, who, slug):
    wrong = []
    for route, path in paths(slug):
        foreign = "<slug:slug>" in route and (who == "fremd" or "<int:pk>" in route)
        r, body, changed = visit(client, path, method, world[who])
        if changed and foreign or "GEHEIM" in body or (foreign and r.status_code not in DENIED):
            wrong.append((route, r.status_code, r.headers.get("Location"), changed))
    assert wrong == []


def test_guest_changes_nothing(client, world):
    wrong = [route for route, path in paths("web") if visit(client, path, "post", world["gast"])[2]]
    assert wrong == []


@pytest.mark.parametrize("method", ["get", "post"])
def test_api_token_reaches_only_own_projects(client, world, method):
    for who, slug in (("fremd", "web"), ("nachbar", "eigen")):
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
            assert not changed and "GEHEIM" not in body, route
            if "<int:pk>" in route or ("<slug:slug>" in route and who == "fremd"):
                assert r.status_code in {404, 405}, (route, r.status_code)
        assert seen > 10
