"""Umgebungsvariablen aus einem Environment: geprüft im Runner, Sicherheitseinstellungen von Tachyon gewinnen"""

import pytest

from runner.job import RunnerError, build_command

PLAYBOOK = "- hosts: all\n  tasks: []\n"


def _env(tmp_path, env):
    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    (repo / "site.yml").write_text(PLAYBOOK)
    work = tmp_path / "work"
    (work / "tmp").mkdir(parents=True, exist_ok=True)
    sp = {"playbook": "site.yml", "inventory": {"kind": "static", "fmt": "ini", "content": "h1\n"}, "env": env}
    return build_command(sp, work, repo)[1]


def test_env_passed_through(tmp_path):
    env = _env(tmp_path, {"HTTPS_PROXY": "http://p:3128", "ANSIBLE_STDOUT_CALLBACK": "yaml"})
    assert env["HTTPS_PROXY"] == "http://p:3128"
    assert env["ANSIBLE_STDOUT_CALLBACK"] == "yaml"
    assert env["ANSIBLE_HOST_KEY_CHECKING"] == "True"


@pytest.mark.parametrize(
    "name",
    ["PATH", "HOME", "LD_PRELOAD", "PYTHONPATH", "GIT_SSH_COMMAND", "ANSIBLE_HOST_KEY_CHECKING", "ANSIBLE_SSH_ARGS",
     "ANSIBLE_CONFIG", "TACHYON_X", "bad name", "1X", ""],
)  # fmt: skip
def test_blocked_names_stop_the_job(tmp_path, name):
    with pytest.raises(RunnerError):
        _env(tmp_path, {name: "x"})


def test_values_must_be_single_line_strings(tmp_path):
    with pytest.raises(RunnerError):
        _env(tmp_path, {"A": "x\ny"})
    with pytest.raises(RunnerError):
        _env(tmp_path, {"A": 1})


def test_no_env_is_fine(tmp_path):
    assert _env(tmp_path, {})["ANSIBLE_NOCOLOR"] == "1"
