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
