"""Inhalt und Struktur eines Repositorys: Analyse ohne Ausführung, Ansicht, Dateivorschau"""

import re
import subprocess

import pytest
from django.urls import reverse

from projects.models import Membership, Role
from repos.browse import analyze, build_tree
from repos.models import Repository

from .conftest import PW

PLAY = "- hosts: all\n  roles:\n    - updates\n    - {role: geerlingguy.docker}\n    - community.general.foo\n"


def snap(files: dict) -> dict:
    return {"commit": "a" * 40, "files": [(p, len(t)) for p, t in files.items()], "texts": dict(files)}


def test_roles_resolved_like_runner():
    a = analyze(
        snap(
            {
                "playbooks/maintenance/updates.yml": PLAY,
                "roles/updates/tasks/main.yml": "- debug: {}\n",
                "requirements.yml": "roles:\n  - name: geerlingguy.docker\ncollections:\n  - community.general\n",
            }
        )
    )
    refs = {r["name"]: r["state"] for r in a.playbooks[0]["roles"]}
    assert refs == {"updates": "ok", "geerlingguy.docker": "requirements", "community.general.foo": "requirements"}
    assert a.roles == ["roles/updates"] and all(f.level == "ok" for f in a.findings)


def test_missing_role_and_cfg_paths():
    a = analyze(
        snap(
            {
                "site.yml": "- hosts: all\n  roles: [fehlt, eigene]\n",
                "ansible.cfg": "[defaults]\nroles_path = ./my_roles:/etc/ansible/roles\nhost_key_checking = False\n",
                "my_roles/eigene/tasks/main.yml": "- debug: {}\n",
                "sub/ansible.cfg": "[defaults]\n",
            }
        )
    )
    refs = {r["name"]: r["state"] for r in a.playbooks[0]["roles"]}
    assert refs == {"fehlt": "missing", "eigene": "ok"}
    texts = " ".join(f.text for f in a.findings)
    assert "fehlt" in texts and "/etc/ansible/roles" in texts and "host_key_checking" in texts
    assert "sub/ansible.cfg" in texts
    assert "my_roles/" in a.roles_search


def test_include_role_vault_and_collections_in_repo():
    play = "- hosts: all\n  tasks:\n    - block:\n        - ansible.builtin.include_role:\n            name: demo.tst.hallo\n"
    a = analyze(
        snap(
            {
                "site.yml": play,
                "collections/ansible_collections/demo/tst/roles/hallo/tasks/main.yml": "- debug: {}\n",
                "group_vars/all/vault.yml": "$ANSIBLE_VAULT;1.1;AES256\n3132\n",
                "inventories/prod/hosts.ini": "[web]\nw1\n",
            }
        )
    )
    assert a.playbooks[0]["roles"][0]["state"] == "collection"
    assert a.collections == [{"path": "collections/ansible_collections/demo/tst", "name": "demo.tst"}]
    assert a.vault_files == ["group_vars/all/vault.yml"] and "inventories/prod/hosts.ini" in a.inventories
    assert a.vars_dirs == ["group_vars"]


def test_alias_bomb_in_repository_is_harmless():
    bomb = "a: &a [x,x,x,x,x,x,x,x,x]\n" + "".join(
        f"{chr(98 + i)}: &{chr(98 + i)} [{','.join(['*' + chr(97 + i)] * 9)}]\n" for i in range(9)
    )
    a = analyze(snap({"bomb.yml": bomb, "site.yml": "- hosts: all\n"}))
    assert [p["path"] for p in a.playbooks] == ["site.yml"]


def test_tree_dirs_first():
    tree = build_tree([("b.yml", 1), ("a/x.yml", 1), ("A.txt", 1)])
    assert [n["name"] for n in tree] == ["a", "A.txt", "b.yml"]


@pytest.fixture
def local_repo(project, tmp_path, settings):
    bare, work = tmp_path / "bare.git", tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    (work / "playbooks").mkdir()
    (work / "playbooks" / "site.yml").write_text("- hosts: all\n  roles: [web]\n")
    (work / "roles" / "web" / "tasks").mkdir(parents=True)
    (work / "roles" / "web" / "tasks" / "main.yml").write_text("- ansible.builtin.ping:\n")
    subprocess.run(["git", "-C", str(work), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(work), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"], check=True
    )
    subprocess.run(["git", "-C", str(work), "push", "-q", str(bare), "main"], check=True)
    settings.TACHYON_GIT_TEST_ALLOW_FILE = True
    return Repository.objects.create(project=project, name="lokal", url=bare.as_uri(), branch="main")


def test_browse_page_and_file_preview(client, project, local_repo, make_user):
    u = make_user("runner")
    Membership.objects.create(project=project, user=u, role=Role.RUNNER)
    client.login(username="runner", password=PW)
    html = client.get(reverse("repos:browse", args=["web", local_repo.pk])).content.decode()
    assert "playbooks/site.yml" in html and "roles/web" in html
    # Die Navigation darf die Abschnitte der Seite nicht überschreiben
    assert re.search(r'struct-count">[1-9]', html)
    pb = client.get(reverse("repos:file", args=["web", local_repo.pk]), {"pfad": "playbooks/site.yml"})
    assert "file-roles" in pb.content.decode() and "role-ok" in pb.content.decode()  # Rollen in der Vorschau
    # Befund anklicken: die Zeile ist markiert, eine unsinnige Angabe stört nicht
    for line, hits in (("1", 1), ("x", 0), ("999999999999", 0)):
        page = client.get(
            reverse("repos:file", args=["web", local_repo.pk]), {"pfad": "playbooks/site.yml", "zeile": line}
        )
        assert page.content.decode().count("is-hit") == hits
    r = client.get(reverse("repos:file", args=["web", local_repo.pk]), {"pfad": "roles/web/tasks/main.yml"})
    assert "ansible.builtin.ping" in r.content.decode()
    assert client.get(reverse("repos:file", args=["web", local_repo.pk]), {"pfad": "../etc/passwd"}).status_code == 404
    local_repo.refresh_from_db()
    assert local_repo.check_ok is True and local_repo.checked_at


def test_browse_needs_run_right(client, project, local_repo, make_user):
    g = make_user("gast")
    Membership.objects.create(project=project, user=g, role=Role.GUEST)
    client.login(username="gast", password=PW)
    assert client.get(reverse("repos:browse", args=["web", local_repo.pk])).status_code == 403
    assert client.get(reverse("repos:file", args=["web", local_repo.pk]), {"pfad": "x"}).status_code == 403


def test_sections_scale_with_many_entries():
    """Lange Listen: wenige Zeilen sichtbar, der Rest aufklappbar; Pfade in Ordner und Dateiname geteilt"""
    from repos.views import SECTION_VISIBLE, _sections

    files = {f"roles/r{i}/tasks/main.yml": "- debug: {}\n" for i in range(40)}
    files["inventories/very/long/path/to/production.yml"] = "all: {}\n"
    files["requirements.yml"] = "collections:\n" + "".join(f"  - ns.c{i}\n" for i in range(30)) + "  - ns.c1\n"
    secs = {s["key"]: s for s in _sections(analyze(snap(files)))}
    roles = secs["roles"]
    assert roles["count"] == 40
    assert len(roles["rows"]) == SECTION_VISIBLE and len(roles["more"]) == 40 - SECTION_VISIBLE
    assert roles["rows"][0]["path"].endswith("tasks/main.yml")
    assert secs["req"]["count"] == 30  # doppelte Einträge nur einmal
    inv = secs["inv"]["rows"][0]
    assert inv["dir"] == "inventories/very/long/path/to/" and inv["base"] == "production.yml"
    assert secs["search"]["more"] == []


def test_submodules_and_lfs_findings():
    files = {
        "site.yml": "- hosts: all\n  roles: [gemeinsam]\n",
        ".gitattributes": "*.bin filter=lfs diff=lfs merge=lfs -text\n",
    }
    base = {**snap(files), "submodules": ["roles/gemeinsam"]}
    messages = " ".join(f.text for f in analyze(base).findings)
    assert "Submodule werden nicht geladen" in messages and "LFS-Dateien werden nicht geladen" in messages
    on = analyze({**base, "load_submodules": True, "load_lfs": True})
    assert [f.level for f in on.findings] == ["ok"]
    assert on.playbooks[0]["roles"][0]["state"] == "ok"


def test_roles_in_subfolders():
    from playbooks.models import Template, as_role
    from repos.options import template_options

    data = snap(
        {
            "playbooks/win.yml": "- hosts: all\n  roles: [windows/updates]\n",
            "roles/linux/updates/tasks/main.yml": "- apt: {name: a}\n",
            "roles/windows/updates/tasks/main.yml": "- ansible.windows.win_updates: {}\n",
            "roles/windows/updates/tasks/sub/reboot.yml": "- ansible.windows.win_reboot: {}\n",
            "roles/base/tasks/main.yml": "- debug: {}\n",
        }
    )
    a = analyze(data)
    assert a.roles == ["roles/base", "roles/linux/updates", "roles/windows/updates"]
    assert a.playbooks[0]["roles"][0]["where"] == "roles/windows/updates" and all(f.level == "ok" for f in a.findings)
    o = template_options(data)
    assert o["roles"]["roles/windows/updates"] == ["main", "sub/reboot"] and set(o["roles"]) == set(a.roles)
    assert o["systems"]["playbooks/win.yml"][0] == o["systems"]["roles/windows/updates"][0] == "windows"
    assert o["systems"]["roles/linux/updates"][0] == "unix"
    assert as_role("roles/windows/updates/tasks/main.yml") == ("roles/windows/updates", "main")
    assert as_role("roles/windows/updates/tasks/sub/reboot.yml") is None
    assert Template(role_path="ansible/roles/windows/updates").role_name == "windows/updates"


def test_folders_per_system_with_roles_path():
    a = analyze(
        snap(
            {
                "ansible.cfg": "[defaults]\nroles_path = roles/linux:roles/windows\n",
                "playbooks/linux/updates.yml": "- hosts: all\n  roles: [updates]\n",
                "playbooks/windows/updates.yml": "- hosts: all\n  roles: [windows_updates]\n",
                "roles/linux/updates/tasks/main.yml": "- apt: {name: a}\n",
                "roles/windows/windows_updates/tasks/main.yml": "- ansible.windows.win_updates: {}\n",
            }
        )
    )
    assert [p["roles"][0]["where"] for p in a.playbooks] == [
        "roles/linux/updates",
        "roles/windows/windows_updates",
    ]
    assert not [f for f in a.findings if f.level == "error"]


LAYOUTS = {
    "flach": ("", ["roles/a", "roles/b"]),
    "pro System": ("", ["roles/linux/a", "roles/windows/b"]),
    "pro System mit roles_path": ("roles/linux:roles/windows", ["roles/linux/a", "roles/windows/b"]),
    "gemischt": ("roles:roles/windows", ["roles/a", "roles/windows/b"]),
    "drei Ebenen": ("", ["roles/windows/sql/a", "roles/windows/b"]),
    "eigener Ordner": ("my_roles", ["my_roles/a", "roles/b"]),
    "im Unterordner": ("", ["ansible/roles/a", "ansible/roles/linux/b"]),
}


@pytest.mark.parametrize("name", LAYOUTS)
def test_template_offers_exactly_the_roles_of_the_repository_view(name):
    """Repository-Ansicht, Auswahl im Job-Template und Formularprüfung müssen dieselben Rollen kennen"""
    from playbooks.models import validate_role_path
    from repos.options import template_options

    roles_path, roles = LAYOUTS[name]
    files = {f"{r}/tasks/main.yml": "- debug: {}\n" for r in roles}
    files |= {f"{r}/templates/x.j2": "x" for r in roles} | {"playbooks/tasks/main.yml": "- debug: {}\n"}
    if roles_path:
        files["ansible.cfg"] = f"[defaults]\nroles_path = {roles_path}\n"
    data = snap(files)
    assert analyze(data).roles == sorted(roles)
    assert template_options(data)["roles"] == {r: ["main"] for r in sorted(roles)}
    for r in roles:
        validate_role_path(r)
