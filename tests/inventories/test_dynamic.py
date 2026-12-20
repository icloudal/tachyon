"""Dynamische Inventories (Proxmox VE, Azure): Konfiguration, Credential, Übergabe an den Job"""

import pytest
from django.core.exceptions import ValidationError
from django.urls import reverse

from credentials.models import Credential
from inventories.dynamic import EXAMPLES, credential_env, validate_config
from inventories.models import Inventory
from playbooks.models import Template
from projects.models import Membership, Role
from repos.models import Repository
from runs.models import Run
from runs.spec import build_spec

from .conftest import PW

TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
SUB = "99999999-8888-7777-6666-555555555555"


@pytest.fixture
def mgr(project, make_user):
    u = make_user("mgr")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    return u


def cred(project, kind, secret, **params):
    c = Credential(project=project, name=kind, kind=kind, params=params)
    c.set_secret(secret)
    c.save()
    return c


@pytest.mark.parametrize("source", ["proxmox", "azure"])
def test_examples_are_valid(source):
    assert validate_config(source, EXAMPLES[source])["plugin"]


@pytest.mark.parametrize(
    ("source", "content", "msg"),
    [
        ("proxmox", "plugin: community.general.proxmox\n", "plugin:"),
        ("proxmox", "- a\n", "YAML-Objekt"),
        ("proxmox", "plugin: community.proxmox.proxmox\ntoken_secret: x\n", "token_secret"),
        ("proxmox", "plugin: community.proxmox.proxmox\npassword: x\n", "password"),
        (
            "proxmox",
            "plugin: community.proxmox.proxmox\ncompose:\n  x: lookup('env', 'PROXMOX_TOKEN_SECRET')\n",
            "Lookups",
        ),
        ("proxmox", "plugin: community.proxmox.proxmox\ncompose:\n  x: query ('file', '/etc/passwd')\n", "Lookups"),
        ("azure", "plugin: azure.azcollection.azure_rm\nsecret: x\n", "secret"),
        ("azure", "plugin: azure.azcollection.azure_rm\nauth_source: cli\n", "auth_source"),
        ("azure", "plugin: azure.azcollection.azure_rm\nauth_source: msi\n", "auth_source"),
        ("azure", "plugin: [unclosed\n", "YAML"),
        ("vmware", "plugin: x\n", "Quelle"),
    ],
)
def test_invalid_configs(source, content, msg):
    with pytest.raises(ValidationError, match=msg):
        validate_config(source, content)


def test_proxmox_credential_params(client, project, mgr):
    client.login(username="mgr", password=PW)
    url = reverse("credentials:create", args=["web"])
    base = {"name": "pve", "kind": "proxmox", "secret": "abc-secret"}
    r = client.post(url, {**base, "param_api_user": "root", "param_token_id": "tachyon"})
    assert r.status_code == 200 and "user@realm" in r.content.decode()
    r = client.post(url, {**base, "param_api_user": "ansible@pve", "param_token_id": "tachyon"})
    assert r.status_code == 302, r.content.decode()[:2000]
    c = Credential.objects.get(name="pve")
    assert c.params == {"api_user": "ansible@pve", "token_id": "tachyon"} and c.reveal() == "abc-secret"
    html = client.get(reverse("credentials:edit", args=["web", c.pk])).content.decode()
    assert 'value="ansible@pve"' in html and "abc-secret" not in html


def test_azure_credential_needs_uuids(client, project, mgr):
    client.login(username="mgr", password=PW)
    url = reverse("credentials:create", args=["web"])
    data = {
        "name": "az",
        "kind": "azure",
        "secret": "s3cr3t",
        "param_tenant_id": TENANT,
        "param_client_id": "nope",
        "param_subscription_id": SUB,
    }
    assert client.post(url, data).status_code == 200
    data["param_client_id"] = CLIENT
    assert client.post(url, data).status_code == 302
    c = Credential.objects.get(name="az")
    env, secrets = credential_env("azure", c)
    assert env == {
        "AZURE_TENANT": TENANT,
        "AZURE_CLIENT_ID": CLIENT,
        "AZURE_SUBSCRIPTION_ID": SUB,
        "AZURE_SECRET": "s3cr3t",
    }
    assert secrets == ["s3cr3t"]


def test_ssh_credential_has_no_params(client, project, mgr):
    client.login(username="mgr", password=PW)
    client.post(
        reverse("credentials:create", args=["web"]),
        {"name": "pw", "kind": "password", "secret": "x", "param_api_user": "a@b"},
    )
    assert Credential.objects.get(name="pw").params == {}


def test_create_plugin_inventory(client, project, mgr):
    pve = cred(project, "proxmox", "tok", api_user="ansible@pve", token_id="tachyon")
    pw = cred(project, "password", "x")
    client.login(username="mgr", password=PW)
    url = reverse("inventories:create", args=["web"])
    data = {"name": "pve", "kind": "plugin", "source": "proxmox", "content": EXAMPLES["proxmox"], "fmt": "ini"}
    r = client.post(url, {**data, "credential": pw.pk})
    assert r.status_code == 200 and "Proxmox" in r.content.decode()
    r = client.post(url, {**data, "source": "azure", "credential": pve.pk})
    assert r.status_code == 200
    r = client.post(url, {**data, "credential": pve.pk})
    assert r.status_code == 302, r.content.decode()[:3000]
    inv = Inventory.objects.get(name="pve")
    assert inv.kind == "plugin" and inv.credential == pve and inv.host_count == 0
    html = client.get(reverse("inventories:detail", args=["web", inv.pk])).content.decode()
    assert "community.proxmox.proxmox" in html


def test_spec_passes_credential_as_env(project):
    pve = cred(project, "proxmox", "tok-secret", api_user="ansible@pve", token_id="tachyon")
    inv = Inventory.objects.create(
        project=project, name="pve", kind="plugin", source="proxmox", content=EXAMPLES["proxmox"], credential=pve
    )
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    t = Template.objects.create(project=project, name="T", repository=repo, playbook="a.yml", inventory=inv)
    run = Run.objects.create(
        project=project, template=t, template_name="T", inventory=inv, inventory_name="pve", mode="run"
    )
    spec = build_spec(run)
    i = spec["inventory"]
    assert i["kind"] == "plugin" and i["filename"] == "tachyon.proxmox.yml" and i["content"] == EXAMPLES["proxmox"]
    assert i["env"] == {
        "PROXMOX_USER": "ansible@pve",
        "PROXMOX_TOKEN_ID": "tachyon",
        "PROXMOX_TOKEN_SECRET": "tok-secret",
    }
    assert i["secrets"] == ["tok-secret"]


def test_spec_fails_clearly_without_credential(project):
    inv = Inventory.objects.create(project=project, name="az", kind="plugin", source="azure", content=EXAMPLES["azure"])
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    t = Template.objects.create(project=project, name="T", repository=repo, playbook="a.yml", inventory=inv)
    run = Run.objects.create(
        project=project, template=t, template_name="T", inventory=inv, inventory_name="az", mode="run"
    )
    with pytest.raises(ValueError, match="Credential"):
        build_spec(run)
