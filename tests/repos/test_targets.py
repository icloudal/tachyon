"""Tags, system and batches per playbook and role: through the references, with every layout of the repository"""

import pytest

from repos.options import template_options
from repos.targets import batches

REBOOT = "- name: a\n  ansible.windows.win_updates: {}\n- name: b\n  ansible.windows.win_reboot: {}\n  tags: [never, reboot]\n"
LINUX = "- name: a\n  ansible.builtin.apt: {upgrade: safe}\n  tags: [upgrade]\n"


def _targets(files, **more):
    snap = {"commit": "a", "files": [(p, len(t)) for p, t in files.items()], "texts": files, **more}
    opts = template_options(snap)
    return {(t["path"], t["file"]): t for t in opts["targets"]}, opts


LAYOUTS = {
    "by system": ("playbooks/windows/updates.yml", "roles/windows_updates", "[defaults]\nroles_path = roles\n"),
    "everything in the main folder": ("win.yml", "roles/windows_updates", ""),
    "roles next to the playbook": ("server/win.yml", "server/roles/windows_updates", ""),
    "own_roler Rollenordner": (
        "play/win.yml",
        "building_blocks/windows_updates",
        "[defaults]\nroles_path = building_blocks\n",
    ),
    "roles in a subfolder": ("play/win.yml", "roles/ms/windows_updates", "[defaults]\nroles_path = roles/ms\n"),
}


@pytest.mark.parametrize("name", LAYOUTS)
def test_only_tags_of_the_chosen_playbook(name):
    playbook, role, cfg = LAYOUTS[name]
    files = {
        playbook: "- hosts: windows\n  serial: 1\n  roles:\n    - role: windows_updates\n",
        f"{role}/tasks/main.yml": REBOOT,
        "roles/updates/tasks/main.yml": LINUX,
        "linux.yml": "- hosts: linux\n  roles: [updates]\n",
        "ansible.cfg": cfg,
    }
    found, opts = _targets(files)
    win = found[playbook, ""]
    assert (win["tags"], win["never"], win["open"], win["serial"]) == ("reboot", "reboot", False, "one")
    assert found["linux.yml", ""]["tags"] == "upgrade" and found["linux.yml", ""]["serial"] == ""
    assert opts["systems"][playbook][0] == "windows" and opts["systems"]["linux.yml"][0] == "unix"
    assert opts["tags"] == ["reboot", "upgrade"]


def test_follows_every_kind_of_reference():
    files = {
        "site.yml": "- import_playbook: plays/web.yml\n- ansible.builtin.import_playbook: plays/db.yml\n",
        "plays/web.yml": (
            "- hosts: web\n  tags: play\n  pre_tasks:\n    - include_tasks: extra/pre.yml\n"
            "  tasks:\n    - block:\n        - include_role: {name: web, tasks_from: deploy, apply: {tags: [applied]}}\n"
            "      tags: [block]\n"
        ),
        "plays/extra/pre.yml": "- debug: {}\n  tags: pre\n",
        "plays/db.yml": "- hosts: db\n  roles:\n    - {role: db, tags: 'a, b'}\n",
        "roles/web/tasks/main.yml": "- debug: {}\n  tags: unused\n",
        "roles/web/tasks/deploy.yml": "- import_tasks: sub/x.yml\n- include_tasks: {file: 'os-{{ family }}.yml'}\n",
        "roles/web/tasks/sub/x.yml": "- debug: {}\n  tags: deep\n",
        "roles/web/tasks/os-Debian.yml": "- debug: {}\n  tags: debian\n",
        "roles/db/tasks/main.yml": "- debug: {}\n",
        "roles/db/meta/main.yml": "dependencies:\n  - role: common\n    tags: dep\n",
        "roles/common/tasks/main.yml": "- debug: {}\n  tags: [common]\n",
    }
    found, _ = _targets(files)
    site = found["site.yml", ""]
    assert site["tags"].split(",") == [
        "a", "applied", "b", "block", "common", "debian", "deep", "dep", "play", "pre"
    ]  # fmt: skip
    assert site["open"] is True  # the file name with Jinja is only known by the job
    assert found["plays/db.yml", ""]["open"] is False
    assert found["roles/web", "main"]["tags"] == "unused" and "unused" not in site["tags"]


def test_circles_and_missing_parts_do_no_harm():
    files = {
        "a.yml": "- import_playbook: b.yml\n- hosts: x\n  roles: [r, von.galaxy, 7, {tags: x}]\n",
        "b.yml": "- import_playbook: a.yml\n",
        "roles/r/tasks/main.yml": "- include_tasks: main.yml\n- include_role: {name: r}\n- include_tasks:\n- 5\n",
        "roles/r/meta/main.yml": "dependencies: [r]\n",
        "c.yml": "- hosts: x\n  tasks:\n    - include_tasks: ../../gone.yml\n    - include_role: {name: '{{ item }}'}\n",
    }
    found, _ = _targets(files)
    assert found["a.yml", ""]["open"] is True and found["c.yml", ""]["open"] is True


def test_role_from_a_collection_in_the_repository():
    files = {
        "p.yml": "- hosts: x\n  roles: [acme.tools.web]\n",
        "collections/ansible_collections/acme/tools/roles/web/tasks/main.yml": "- debug: {}\n  tags: web\n",
    }
    found, _ = _targets(files)
    assert found["p.yml", ""]["tags"] == "web" and found["p.yml", ""]["open"] is False


@pytest.mark.parametrize(
    "serial,text",
    [
        ([], ""), ([None, None], ""), ([[1]], "one"), ([[1], ["1"]], "one"), ([[1, "10%", "25%"]], "1, 10%, 25%"),
        ([["{{ n }}"]], "?"), ([[1], None], "?"), ([[1], [5]], "?"),
    ],
)  # fmt: skip
def test_batches(serial, text):
    assert batches(serial) == text
