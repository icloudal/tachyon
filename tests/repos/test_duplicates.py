"""Hinweise in der Repository-Prüfung: doppelter Code, group_vars ohne Gruppe, falscher roles_path"""

from repos.browse import analyze

ROLE = "- ansible.windows.win_updates:\n    state: installed\n- ansible.windows.win_reboot:\n"
PLAY = "- hosts: windows\n  tasks:\n    - block:\n        - ansible.windows.win_updates:\n"


def _texts(files):
    snap = {"commit": "a", "files": [(p, len(t)) for p, t in files.items()], "texts": files}
    return [(f.path, f.text) for f in analyze(snap).findings if f.level == "warn"]


def test_playbook_repeats_role():
    files = {"roles/windows_updates/tasks/main.yml": ROLE, "playbooks/patch.yml": PLAY}
    found = _texts(files)
    assert len(found) == 1 and found[0][0] == "playbooks/patch.yml" and "win_updates" in found[0][1]
    # Ruft es die Rolle auf, ist alles gut; gewöhnliche Module zählen nicht
    assert not _texts(
        {**files, "playbooks/patch.yml": PLAY.replace("  tasks:", "  roles: [windows_updates]\n  tasks:")}
    )
    assert not _texts(
        {"roles/a/tasks/main.yml": "- apt: {name: x}\n", "p.yml": "- hosts: x\n  tasks:\n    - apt: {name: y}\n"}
    )


def test_group_vars_without_group():
    files = {
        "p.yml": "- hosts: all\n  tasks: []\n",
        "inventories/win/production.yml": "windows:\n  children:\n    sql_servers:\n      hosts: {a: {}}\n",
        "inventories/win/group_vars/sql.yml": "a: 1\n",
        "inventories/win/group_vars/sql_servers.yml": "a: 1\n",
        "inventories/win/group_vars/all.yml": "a: 1\n",
    }
    assert [p for p, _t in _texts(files)] == ["inventories/win/group_vars/sql.yml"]
    files["inventories/win/production.yml"] = "plugin: community.proxmox.proxmox\n"
    assert not _texts(files)


def test_roles_path_must_exist():
    files = {
        "ansible.cfg": "[defaults]\nroles_path = roles/linux:roles\n",
        "roles/a/tasks/main.yml": "[]",
        "p.yml": "- hosts: a\n",
    }
    assert ["roles/linux" in t for _p, t in _texts(files)] == [True]
