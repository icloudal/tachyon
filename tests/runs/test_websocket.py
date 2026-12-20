"""Live-Ausgabe per WebSocket: Rechte, Origin-Prüfung, Zeilen und Ende"""

import pytest
from asgiref.sync import async_to_sync
from channels.testing.websocket import WebsocketCommunicator
from django.conf import settings

from inventories.models import Inventory
from mfa.models import TotpDevice
from playbooks.models import Template
from projects.models import Membership, Project, Role
from repos.models import Repository
from runs.models import Run, RunLine
from tachyon.asgi import application

PW = "Sehr-sicheres-Passwort-42"
pytestmark = pytest.mark.django_db(transaction=True)


def database_sync(fn):
    from channels.db import database_sync_to_async

    return database_sync_to_async(fn)


@pytest.fixture
def setup(django_user_model):
    owner = django_user_model.objects.create_user("owner", password=PW)
    TotpDevice.objects.create(user=owner, confirmed_at="2026-01-01T00:00Z")
    p = Project.objects.create(name="Web", slug="web", created_by=owner)
    Membership.objects.create(project=p, user=owner, role=Role.OWNER)
    repo = Repository.objects.create(project=p, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=p, name="i", kind="static", fmt="ini", content="h\n")
    t = Template.objects.create(project=p, name="T", repository=repo, playbook="s.yml", inventory=inv)
    run = Run.objects.create(project=p, template=t, template_name="T", mode="check", status="running")
    RunLine.objects.bulk_create([RunLine(run=run, n=1, text="PLAY [all]"), RunLine(run=run, n=2, text="changed: [h]")])
    Run.objects.filter(pk=run.pk).update(line_count=2)
    return owner, p, run


def cookie_for(client, username):
    client.login(username=username, password=PW)
    return client.cookies[settings.SESSION_COOKIE_NAME].value


def connect(path, session=None, origin=b"http://testserver"):
    headers = [(b"origin", origin), (b"host", b"testserver")]
    if session:
        headers.append((b"cookie", f"{settings.SESSION_COOKIE_NAME}={session}".encode()))
    return WebsocketCommunicator(application, path, headers=headers)


@async_to_sync
async def talk(comm, finish=None):
    ok, code = await comm.connect()
    if not ok:
        return ok, code, []
    msgs = [await comm.receive_json_from(timeout=3)]
    if finish:
        await finish()
        msgs.append(await comm.receive_json_from(timeout=3))
    await comm.disconnect()
    return ok, code, msgs


def test_streams_lines_and_done(client, setup):
    owner, p, run = setup
    comm = connect(f"/ws/projekte/web/laeufe/{run.pk}/?nach=0", cookie_for(client, "owner"))

    @database_sync
    def finish():
        RunLine.objects.create(run=run, n=3, text="PLAY RECAP")
        Run.objects.filter(pk=run.pk).update(line_count=3, status="success")

    ok, _, msgs = talk(comm, finish)
    assert ok
    assert msgs[0]["lines"] == [[1, "PLAY [all]", "l-play"], [2, "changed: [h]", "l-changed"]]
    assert msgs[1]["lines"] == [[3, "PLAY RECAP", "l-play"]]


def test_after_parameter_and_finished_run(client, setup):
    owner, p, run = setup
    Run.objects.filter(pk=run.pk).update(status="failed")
    comm = connect(f"/ws/projekte/web/laeufe/{run.pk}/?nach=1", cookie_for(client, "owner"))
    ok, _, msgs = talk(comm)
    assert msgs[0]["lines"] == [[2, "changed: [h]", "l-changed"]]


def test_anonymous_rejected(setup):
    _, _, run = setup
    ok, code, _ = talk(connect(f"/ws/projekte/web/laeufe/{run.pk}/"))
    assert not ok


def test_foreign_origin_rejected(client, setup):
    _, _, run = setup
    ok, _, _ = talk(
        connect(f"/ws/projekte/web/laeufe/{run.pk}/", cookie_for(client, "owner"), b"https://evil.example.com")
    )
    assert not ok


def test_non_member_and_wrong_project_rejected(client, setup, django_user_model):
    _, p, run = setup
    other = django_user_model.objects.create_user("other", password=PW)
    TotpDevice.objects.create(user=other, confirmed_at="2026-01-01T00:00Z")
    ok, _, _ = talk(connect(f"/ws/projekte/web/laeufe/{run.pk}/", cookie_for(client, "other")))
    assert not ok
    Project.objects.create(name="B", slug="b", created_by=other)
    ok, _, _ = talk(connect(f"/ws/projekte/b/laeufe/{run.pk}/", cookie_for(client, "other")))
    assert not ok


def test_without_second_factor_rejected(client, setup, settings):
    owner, _, run = setup
    settings.TACHYON_MFA_REQUIRED = True
    TotpDevice.objects.filter(user=owner).delete()
    ok, _, _ = talk(connect(f"/ws/projekte/web/laeufe/{run.pk}/", cookie_for(client, "owner")))
    assert not ok
