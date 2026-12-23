"""«Rolle ausführen»: der Runner erzeugt im Klon einen minimalen Play mit include_role, das Repository bleibt unverändert"""

import json

import pytest

from runner.job import RUNNER_ERROR, RunnerError, build_command

from .test_job import execute, lines, make_repo, spec

AUDIT = """
- name: Stand schreiben
  ansible.builtin.copy:
    dest: "{{ target }}"
    content: "{{ fw_default }} {{ fw_group }} {{ fw_host | default('-') }}\\n"
  tags: [audit]
"""
MAIN = """
- name: Konfiguration, darf bei tasks_from audit nicht laufen
  ansible.builtin.fail:
    msg: main.yml wurde ausgeführt
"""


def _repo(tmp_path, base=""):
    return make_repo(
        tmp_path,
        {
            f"{base}roles/firewall/tasks/audit.yml": AUDIT,
            f"{base}roles/firewall/tasks/main.yml": MAIN,
            f"{base}roles/firewall/defaults/main.yml": "fw_default: aus-defaults\nfw_group: aus-defaults\n",
            f"{base}group_vars/all.yml": "fw_group: aus-group-vars\n",
            "README.md": "x\n",
        },
    )


def _role_spec(bare, target, path="roles/firewall", tasks="audit", **kw):
    s = spec(bare, target, **kw)
    del s["playbook"]
    s["role"] = {"path": path, "tasks": tasks}
    return s


def test_role_runs_only_tasks_file_with_defaults_and_group_vars(tmp_path):
    bare = _repo(tmp_path)
    code, ev = execute(_role_spec(bare, tmp_path / "out.txt"))
    assert code == 0, lines(ev, "L") + lines(ev, "E")
    assert (tmp_path / "out.txt").read_text() == "aus-defaults aus-group-vars -\n"


def test_role_in_subdirectory(tmp_path):
    bare = _repo(tmp_path, base="ansible/")
    code, ev = execute(_role_spec(bare, tmp_path / "out.txt", path="ansible/roles/firewall"))
    assert code == 0, lines(ev, "L") + lines(ev, "E")
    assert (tmp_path / "out.txt").read_text() == "aus-defaults aus-group-vars -\n"


def test_role_with_tags_still_runs_tagged_tasks(tmp_path):
    bare = _repo(tmp_path)
    code, ev = execute(_role_spec(bare, tmp_path / "out.txt", tags="audit"))
    assert code == 0, lines(ev, "L") + lines(ev, "E")
    assert (tmp_path / "out.txt").exists()


def test_missing_tasks_file_is_runner_error(tmp_path):
    bare = _repo(tmp_path)
    code, ev = execute(_role_spec(bare, tmp_path / "out.txt", tasks="gibtsnicht"))
    assert code == RUNNER_ERROR
    assert any("gibtsnicht" in e for e in lines(ev, "E"))


def _cmd(tmp_path, role):
    repo = tmp_path / "repo"
    (repo / "roles" / "firewall" / "tasks").mkdir(parents=True, exist_ok=True)
    (repo / "roles" / "firewall" / "tasks" / "audit.yml").write_text(AUDIT)
    work = tmp_path / "work"
    (work / "tmp").mkdir(parents=True, exist_ok=True)
    sp = {"inventory": {"kind": "static", "fmt": "ini", "content": "h1\n"}, "role": role}
    return build_command(sp, work, repo)[0], repo


def test_generated_play(tmp_path):
    cmd, repo = _cmd(tmp_path, {"path": "roles/firewall", "tasks": "audit"})
    play_path = cmd[3]
    assert play_path.startswith(str(repo) + "/.tachyon-role-") and play_path.endswith(".yml")
    play = json.loads(open(play_path).read())
    task = play[0]["tasks"][0]
    assert play[0]["hosts"] == "all"
    assert task["ansible.builtin.include_role"] == {"name": "firewall", "tasks_from": "audit"}
    assert task["tags"] == ["always"]


@pytest.mark.parametrize(
    "role",
    [
        {"path": "../roles/firewall", "tasks": "audit"},
        {"path": "/etc/roles/firewall", "tasks": "audit"},
        {"path": "roles/firewall/tasks", "tasks": "audit"},
        {"path": "playbooks/firewall", "tasks": "audit"},
        {"path": "roles/firewall", "tasks": "../../x"},
        {"path": "roles/firewall", "tasks": "-x"},
        {"path": "roles/fire wall", "tasks": "audit"},
        {"path": "roles/firewall"},
        "roles/firewall",
    ],
)
def test_invalid_role_spec_rejected(tmp_path, role):
    with pytest.raises(RunnerError):
        _cmd(tmp_path, role)


def test_role_in_a_folder_per_system(tmp_path):
    """roles/windows/updates: direkt gestartet und aus einem Playbook aufgerufen"""
    write = "- ansible.builtin.copy: {dest: '{{ target }}', content: '{{ who }}'}\n"
    files = {
        "playbooks/windows/updates.yml": "- hosts: all\n  gather_facts: false\n  roles: [windows/updates]\n",
        "README.md": "x\n",
    }
    for system in ("linux", "windows"):
        files[f"roles/{system}/updates/tasks/main.yml"] = write
        files[f"roles/{system}/updates/defaults/main.yml"] = f"who: {system}\n"
    bare = make_repo(tmp_path, files)
    for n, system in enumerate(("linux", "windows")):
        out = tmp_path / f"out{n}.txt"
        code, ev = execute(_role_spec(bare, out, path=f"roles/{system}/updates", tasks="main"))
        assert code == 0, lines(ev, "L") + lines(ev, "E")
        assert out.read_text() == system
    s = spec(bare, tmp_path / "pb.txt")
    s["playbook"] = "playbooks/windows/updates.yml"
    code, ev = execute(s)
    assert code == 0, lines(ev, "L") + lines(ev, "E")
    assert (tmp_path / "pb.txt").read_text() == "windows"


def test_folders_per_system_with_roles_path(tmp_path):
    """roles_path = roles/linux:roles/windows: Playbooks rufen die Rollen mit dem kurzen Namen auf"""
    write = "- ansible.builtin.copy: {dest: '{{ target }}', content: '{{ role_name }}'}\n"
    bare = make_repo(
        tmp_path,
        {
            "ansible.cfg": "[defaults]\nroles_path = roles/linux:roles/windows\n",
            "playbooks/linux/updates.yml": "- hosts: all\n  gather_facts: false\n  roles: [updates]\n",
            "playbooks/windows/updates.yml": "- hosts: all\n  gather_facts: false\n  roles: [windows_updates]\n",
            "roles/linux/updates/tasks/main.yml": write,
            "roles/windows/windows_updates/tasks/main.yml": write,
        },
    )
    for system, role in (("linux", "updates"), ("windows", "windows_updates")):
        s = spec(bare, tmp_path / f"{system}.txt")
        s["playbook"] = f"playbooks/{system}/updates.yml"
        code, ev = execute(s)
        assert code == 0, lines(ev, "L") + lines(ev, "E")
        assert (tmp_path / f"{system}.txt").read_text() == role


@pytest.mark.parametrize("path", ["my_roles/hello", "roles/windows/sql/hello", "ansible/roles/linux/hello"])
def test_role_anywhere_in_the_repository(tmp_path, path):
    bare = make_repo(
        tmp_path,
        {
            "ansible.cfg": "[defaults]\nroles_path = my_roles\n",
            f"{path}/tasks/main.yml": "- ansible.builtin.copy: {dest: '{{ target }}', content: '{{ who }}'}\n",
            f"{path}/defaults/main.yml": "who: defaults\n",
        },
    )
    code, ev = execute(_role_spec(bare, tmp_path / "out.txt", path=path, tasks="main"))
    assert code == 0, lines(ev, "L") + lines(ev, "E")
    assert (tmp_path / "out.txt").read_text() == "defaults"
