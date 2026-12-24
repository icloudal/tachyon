"""Target system: matching fields in the form, recognition of Linux and Windows roles"""

import pytest
from django.urls import reverse

from credentials.models import Credential, CredentialType, Kind
from inventories.models import Inventory
from playbooks.models import Template
from repos.models import Repository
from repos.options import template_options

SNAP = {
    "commit": "a" * 40, "truncated": False, "submodules": [],
    "texts": {
        "roles/updates/tasks/main.yml": "- name: x\n  block:\n    - ansible.builtin.apt: {name: a}\n",
        "roles/win/tasks/main.yml": "- ansible.windows.win_updates: {}\n",
        "roles/both/tasks/main.yml": "- apt: {}\n- win_ping:\n",
        "roles/plain/tasks/main.yml": "- debug: {msg: hi}\n",
        "win.yml": "- hosts: all\n  roles: [win]\n",
        "lin.yml": "- hosts: all\n  tasks:\n    - systemd: {name: a}\n",
    },
}  # fmt: skip
SNAP["files"] = [(p, 1) for p in SNAP["texts"]]


def test_systems_of_roles_and_playbooks():
    assert template_options(SNAP)["systems"] == {
        "roles/updates": ("unix", "apt"),
        "roles/win": ("windows", "ansible.windows.win_updates"),
        "win.yml": ("windows", "ansible.windows.win_updates"),
        "lin.yml": ("unix", "systemd"),
    }


@pytest.fixture
def world(client, project, monkeypatch):
    monkeypatch.setattr("repos.views._snapshot", lambda r, refresh: SNAP)
    repo = Repository.objects.create(project=project, name="r", url="https://git.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="p", kind="static", fmt="ini", content="x\n")
    win = CredentialType.objects.get(name="Windows (WinRM)")
    login = Credential.objects.create(project=project, name="win", kind=Kind.CUSTOM, credential_type=win)
    sudo = Credential.objects.create(project=project, name="sudo", kind=Kind.PASSWORD)
    client.force_login(project.created_by)
    data = {
        "name": "T", "repository": repo.pk, "kind": "playbook", "playbook": "win.yml", "inventory": inv.pk,
        "forks": 5, "verbosity": 0, "timeout_seconds": 3600, "login_credential": login.pk, "become": "on",
        "become_credential": sudo.pk, "become_user": "root",
    }  # fmt: skip
    return client, repo, login, data


def test_windows_keeps_login_and_drops_become(world):
    client, _repo, login, data = world
    url = reverse("playbooks:create", args=["web"])
    assert client.get(url).context["form"]["platform"].value() == "linux"
    r = client.post(url, {**data, "platform": "windows"})
    assert r.status_code == 302, r.context["form"].errors
    t = Template.objects.get()
    assert (t.platform, t.become, t.become_user, t.become_credential) == ("windows", False, "", None)
    assert list(t.extra_credentials.all()) == [login]
    form = client.get(reverse("playbooks:edit", args=["web", t.pk])).context["form"]
    assert form["login_credential"].value() == login.pk


def test_linux_drops_login_and_mixed_keeps_all(world):
    client, _repo, login, data = world
    client.post(reverse("playbooks:create", args=["web"]), {**data, "platform": "linux"})
    t = Template.objects.get()
    assert t.become and not t.extra_credentials.exists()
    client.post(reverse("playbooks:edit", args=["web", t.pk]), {**data, "platform": ""})
    t.refresh_from_db()
    assert t.platform == "" and t.become and list(t.extra_credentials.all()) == [login]


def test_role_list_shows_system(world):
    client, repo, _login, _data = world
    html = client.get(reverse("playbooks:roles", args=["web"]), {"repository": repo.pk}).content.decode()
    assert 'data-path="roles/updates" data-system="unix" data-module="apt"' in html
    assert ">Linux</span>" in html and ">Windows</span>" in html
