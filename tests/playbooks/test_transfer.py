"""Job-Templates als Datei: Export ohne Geheimnisse, Vorschau, Laden in ein anderes Projekt"""

import json

import pytest
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse

from credentials.models import Credential, Kind
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Project, Role
from repos.models import Repository

pytestmark = pytest.mark.django_db


def _project(slug, user, role=Role.OWNER, key="ssh"):
    p = Project.objects.create(name=slug, slug=slug)
    Membership.objects.create(project=p, user=user, role=role)
    Repository.objects.create(project=p, name="infra", url="https://git.example.com/i.git")
    Inventory.objects.create(project=p, name="prod", kind="static", fmt="ini", content="web1\n")
    Credential.objects.create(project=p, name=key, kind=Kind.SSH_KEY)
    vault = Credential(project=p, name="vault", kind=Kind.VAULT_PASSWORD)
    vault.set_secret("SEHR-GEHEIM")
    vault.save()
    return p


@pytest.fixture
def two(client):
    user = get_user_model().objects.create_user("ana", password="x" * 14)
    client.force_login(user)
    a, b = _project("test", user), _project("prod", user, key="anderer")
    t = Template.objects.create(
        project=a, name="Updates", repository=a.repositories.get(), inventory=a.inventories.get(),
        playbook="playbooks/updates.yml", ssh_credential=a.credentials.get(name="ssh"), vault_credential=a.credentials.get(name="vault"), labels="linux", forks=7, become=True,
        extra_vars="x: 1\n", allow_concurrent=False,
    )  # fmt: skip
    return a, b, t


def _export(client, project, query=""):
    return client.get(reverse("playbooks:export", args=[project.slug]) + query).content.decode()


def _load(client, project, text, **data):
    url = reverse("playbooks:import", args=[project.slug])
    if data:
        return client.post(url, {"data": text, **data})
    return client.post(url, {"file": SimpleUploadedFile("t.json", text.encode())})


def test_export_has_names_but_no_secrets(client, two):
    a, _b, _t = two
    text = _export(client, a)
    row = json.loads(text)["templates"][0]
    assert row["repository"] == "infra" and row["ssh_credential"] == "ssh" and row["forks"] == 7
    assert "GEHEIM" not in text and "callback" not in text
    assert json.loads(_export(client, a, "?label=windows"))["templates"] == []


def test_preview_saves_nothing_then_import(client, two):
    a, b, _t = two
    text = _export(client, a)
    page = _load(client, b, text)
    assert page.status_code == 200 and "Neu" in page.content.decode() and not b.templates.exists()
    assert "SSH-Key für die Hosts: ssh" in page.content.decode()  # heisst hier anders: bleibt leer
    _load(client, b, text, save="1", pick="0")
    new = b.templates.get()
    assert (new.name, new.forks, new.become, new.allow_concurrent) == ("Updates", 7, True, False)
    assert new.vault_credential == b.credentials.get(name="vault")
    assert new.repository == b.repositories.get() and new.ssh_credential is None and new.extra_vars.strip() == "x: 1"


def test_existing_is_only_overwritten_when_picked(client, two):
    a, _b, t = two
    text = _export(client, a)
    t.forks = 20
    t.save()
    _load(client, a, text, save="1")
    t.refresh_from_db()
    assert t.forks == 20
    _load(client, a, text, save="1", pick="0")
    t.refresh_from_db()
    assert t.forks == 7 and a.templates.count() == 1


def test_missing_inventory_blocks(client, two):
    a, b, _t = two
    text = _export(client, a)
    b.inventories.all().delete()
    assert _load(client, b, text).context["items"][0].errors
    _load(client, b, text, save="1", pick="0")
    assert not b.templates.exists()


@pytest.mark.parametrize("text", ["{", "[]", '{"type": "tachyon-dashboard"}', '{"type": "tachyon-job-templates"}'])
def test_bad_files(client, two, text):
    assert _load(client, two[1], text).status_code == 302


def test_operator_may_not(client, two):
    a, _b, _t = two
    user = get_user_model().objects.create_user("op", password="x" * 14)
    Membership.objects.create(project=a, user=user, role=Role.RUNNER)
    client.force_login(user)
    assert client.get(reverse("playbooks:export", args=["test"])).status_code == 403
    assert _load(client, a, "{}").status_code == 403
