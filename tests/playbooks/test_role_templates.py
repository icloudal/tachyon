"""Job-Templates mit «Rolle ausführen» und Schutz vor Task-Dateien als Playbook"""

import subprocess

import pytest
from django.urls import reverse

from playbooks.models import Template
from projects.models import Membership, Role
from repos.models import Repository

from .conftest import PW
from .test_templates import data, post


@pytest.fixture
def setup(project, make_user):
    from inventories.models import Inventory

    u = make_user("mgr")
    Membership.objects.create(project=project, user=u, role=Role.MANAGER)
    repo = Repository.objects.create(project=project, name="r", url="https://gitlab.example.com/a.git", branch="main")
    inv = Inventory.objects.create(project=project, name="prod", kind="static", fmt="ini", content="[web]\nw1\n")
    return u, repo, inv


@pytest.mark.parametrize(
    "path", ["roles/firewall/tasks/audit.yml", "ansible/roles/firewall/tasks/main.yaml", "roles/x/handlers/main.yml"]
)
def test_role_task_file_as_playbook_rejected_with_hint(client, setup, path):
    u, repo, inv = setup
    client.login(username=u.username, password=PW)
    r = post(client, data(repo, inv, playbook=path))
    assert r.status_code == 200
    html = r.content.decode()
    assert "kein Playbook" in html and "Rolle ausführen" in html
    assert not Template.objects.exists()


def test_create_role_template(client, setup):
    from runs.models import Run
    from runs.spec import build_spec

    u, repo, inv = setup
    client.login(username=u.username, password=PW)
    r = post(client, data(repo, inv, kind="role", playbook="", role_path="roles/firewall", role_tasks="audit"))
    assert r.status_code == 302, r.content.decode()
    t = Template.objects.get()
    assert (t.kind, t.role_path, t.role_tasks, t.playbook) == ("role", "roles/firewall", "audit", "")
    assert t.target_label == "Rolle firewall: audit"
    spec = build_spec(Run.objects.create(project=t.project, template=t, template_name=t.name, mode="check"))
    assert spec["role"] == {"path": "roles/firewall", "tasks": "audit"}
    assert "playbook" not in spec
    assert "Rolle firewall: audit" in client.get(reverse("playbooks:list", args=["web"])).content.decode()


def test_role_tasks_default_main(client, setup):
    u, repo, inv = setup
    client.login(username=u.username, password=PW)
    r = post(client, data(repo, inv, kind="role", playbook="", role_path="roles/firewall", role_tasks=""))
    assert r.status_code == 302
    assert Template.objects.get().role_tasks == "main"


@pytest.mark.parametrize(
    "fields",
    [
        {"kind": "role", "playbook": "", "role_path": ""},
        {"kind": "role", "playbook": "", "role_path": "../roles/x"},
        {"kind": "role", "playbook": "", "role_path": "playbooks/x"},
        {"kind": "role", "playbook": "", "role_path": "roles/x", "role_tasks": "../y"},
        {"kind": "playbook", "playbook": ""},
    ],
)
def test_role_fields_validated(client, setup, fields):
    u, repo, inv = setup
    client.login(username=u.username, password=PW)
    assert post(client, data(repo, inv, **fields)).status_code == 200
    assert not Template.objects.exists()


def test_playbook_template_ignores_role_fields(client, setup):
    u, repo, inv = setup
    client.login(username=u.username, password=PW)
    r = post(client, data(repo, inv, kind="playbook", role_path="roles/x", role_tasks="y"))
    assert r.status_code == 302
    t = Template.objects.get()
    assert (t.role_path, t.role_tasks) == ("", "")


def _git_repo(tmp_path, files):
    bare = tmp_path / "bare.git"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    for name, content in files.items():
        p = work / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content)
    subprocess.run(["git", "-C", str(work), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(work), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"], check=True
    )
    subprocess.run(["git", "-C", str(work), "push", "-q", str(bare), "main"], check=True)
    return bare


FILES = {
    "site.yml": "- hosts: all\n",
    "roles/firewall/tasks/main.yml": "[]\n",
    "roles/firewall/tasks/audit.yml": "[]\n",
    "roles/firewall/tasks/sub/extra.yaml": "[]\n",
    "roles/firewall/defaults/main.yml": "a: 1\n",
    "roles/ntp/tasks/main.yml": "[]\n",
    "ansible/roles/web/tasks/deploy.yml": "[]\n",
    "docs/roles.md": "x\n",
}


def test_list_role_tasks(project, tmp_path, settings):
    from repos.git import list_role_tasks

    settings.TACHYON_GIT_TEST_ALLOW_FILE = True
    repo = Repository.objects.create(project=project, name="l", url=_git_repo(tmp_path, FILES).as_uri(), branch="main")
    assert list_role_tasks(repo) == {
        "ansible/roles/web": ["deploy"],
        "roles/firewall": ["audit", "main", "sub/extra"],
        "roles/ntp": ["main"],
    }


def test_roles_endpoint(client, setup, project, tmp_path, settings, make_user):
    u, _, _ = setup
    settings.TACHYON_GIT_TEST_ALLOW_FILE = True
    repo = Repository.objects.create(project=project, name="l", url=_git_repo(tmp_path, FILES).as_uri(), branch="main")
    url = reverse("playbooks:roles", args=["web"])
    client.login(username=u.username, password=PW)
    html = client.get(url, {"repository": repo.pk}).content.decode()
    assert '<option value="roles/firewall">' in html
    assert '<option value="audit">' in html and '<option value="sub/extra">' in html
    assert "3 Rollen" in html
    assert '<option value="site.yml">' in html  # Playbooks als Auswahl
    # Fremdes Repository: nichts verraten; ohne Repository: leere Antwort
    assert client.get(url, {"repository": 99999}).status_code == 404
    assert client.get(url).status_code == 200
    viewer = make_user("viewer")
    Membership.objects.create(project=project, user=viewer, role=Role.GUEST)
    client.logout()
    client.login(username="viewer", password=PW)
    assert client.get(url, {"repository": repo.pk}).status_code == 403


def test_roles_endpoint_git_error_shown(client, setup, project, monkeypatch):
    from repos.git import GitError

    def boom(repo, refresh):
        raise GitError("Zugriff verweigert")

    monkeypatch.setattr("repos.views._snapshot", boom)
    u, repo, _ = setup
    client.login(username=u.username, password=PW)
    r = client.get(reverse("playbooks:roles", args=["web"]), {"repository": repo.pk})
    assert r.status_code == 200
    assert "Repository konnte nicht gelesen werden: Zugriff verweigert" in r.content.decode()


def test_options_tags_and_inventory_patterns(client, setup, project, tmp_path, settings):
    """Tags aus Playbooks und Task-Dateien, Gruppen und Hosts des gewählten Inventories"""
    u, _, inv = setup
    settings.TACHYON_GIT_TEST_ALLOW_FILE = True
    files = {
        "site.yml": "- hosts: all\n  tags: [base]\n  roles:\n    - {role: firewall, tags: fw}\n",
        "roles/firewall/tasks/main.yml": (
            "- name: a\n  debug: {}\n  tags: [audit, always, '{{ x }}']\n- block:\n    - debug: {}\n      tags: deep\n"
        ),
    }
    repo = Repository.objects.create(project=project, name="t", url=_git_repo(tmp_path, files).as_uri(), branch="main")
    client.login(username=u.username, password=PW)
    html = client.get(reverse("playbooks:roles", args=["web"]), {"repository": repo.pk, "inventory": inv.pk}).content
    html = html.decode()
    for tag in ("base", "fw", "audit", "deep"):
        assert f'data-value="{tag}"' in html
    assert 'data-value="always"' not in html and "{{ x }}" not in html
    assert 'data-for="id_limit"' in html and 'data-value="web"' in html and 'data-value="w1"' in html


def test_groups_know_their_hosts(setup):
    from repos.options import inventory_patterns

    inv = setup[2]
    inv.content = "frei\n[web]\nw1\nw2\n[db]\nd1\n[prod:children]\nweb\ndb\n"
    found = {p["value"]: p.get("hosts") for p in inventory_patterns(inv)}
    assert found["web"] == ["w1", "w2"] and sorted(found["prod"]) == ["d1", "w1", "w2"]
    assert found["frei"] is None and found["d1"] is None


def test_options_inventory_of_other_project_ignored(client, setup, project, tmp_path, settings, make_user):
    from inventories.models import Inventory
    from projects.models import Project

    u, _, _ = setup
    settings.TACHYON_GIT_TEST_ALLOW_FILE = True
    other = Project.objects.create(name="Andere", slug="andere")
    foreign = Inventory.objects.create(project=other, name="x", kind="static", fmt="ini", content="[geheim]\ng1\n")
    repo = Repository.objects.create(project=project, name="t", url=_git_repo(tmp_path, FILES).as_uri(), branch="main")
    client.login(username=u.username, password=PW)
    html = client.get(reverse("playbooks:roles", args=["web"]), {"repository": repo.pk, "inventory": foreign.pk})
    assert "geheim" not in html.content.decode()


def test_save_checks_files_against_read_repository(client, setup, project, tmp_path, settings):
    """Nach dem Lesen des Repositorys: nicht vorhandene Task-Datei, Rolle oder Playbook werden beim Speichern
    abgelehnt (Task-Datei einer anderen Rolle war vorher möglich)"""
    u, _, inv = setup
    settings.TACHYON_GIT_TEST_ALLOW_FILE = True
    files = {**FILES, "roles/fail2ban/tasks/main.yml": "[]\n"}
    repo = Repository.objects.create(project=project, name="v", url=_git_repo(tmp_path, files).as_uri(), branch="main")
    client.login(username=u.username, password=PW)
    html = client.get(reverse("playbooks:roles", args=["web"]), {"repository": repo.pk}).content.decode()
    assert 'data-role="roles/fail2ban"><option value="main">' in html  # Task-Dateien pro Rolle
    r = post(client, data(repo, inv, kind="role", playbook="", role_path="roles/fail2ban", role_tasks="audit"))
    assert r.status_code == 200 and "nicht in dieser Rolle gefunden" in r.content.decode()
    r = post(client, data(repo, inv, kind="role", playbook="", role_path="roles/gibtsnicht", role_tasks=""))
    assert "Rolle nicht im Repository gefunden" in r.content.decode()
    r = post(client, data(repo, inv, playbook="fehlt.yml"))
    assert "Playbook nicht im Repository gefunden" in r.content.decode()
    r = post(client, data(repo, inv, kind="role", playbook="", role_path="roles/firewall", role_tasks="audit"))
    assert r.status_code == 302


def test_save_rereads_branch_and_skips_truncated_repository(client, setup, project, tmp_path, settings, monkeypatch):
    """Gerade gepushtes Playbook wird gefunden; bei unvollständiger Dateiliste wird nicht abgelehnt"""
    u, _, inv = setup
    repo = Repository.objects.create(project=project, name="v", url="https://git.example.org/x.git", branch="main")
    old = {"commit": "a" * 40, "files": [("site.yml", 1)], "texts": {}, "truncated": False}
    new = {**old, "files": [("site.yml", 1), ("neu.yml", 1)]}
    monkeypatch.setattr("repos.views.snapshot_cached", lambda r: old)
    monkeypatch.setattr("repos.views._snapshot", lambda r, refresh: new)
    client.login(username=u.username, password=PW)
    assert post(client, data(repo, inv, playbook="neu.yml", name="A")).status_code == 302
    assert "Playbook nicht im Repository gefunden" in post(client, data(repo, inv, playbook="x.yml")).content.decode()
    monkeypatch.setattr("repos.views._snapshot", lambda r, refresh: {**new, "truncated": True})
    assert post(client, data(repo, inv, playbook="x.yml", name="B")).status_code == 302
