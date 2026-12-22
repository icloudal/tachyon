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
     "ANSIBLE_CONFIG", "TACHYON_X", "bad name", "1X", "", "ANSIBLE_SSH_HOST_KEY_CHECKING",
     "ANSIBLE_PARAMIKO_HOST_KEY_CHECKING", "ansible_ssh_common_args", "ANSIBLE_CONNECTION_PASSWORD_FILE"],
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


def test_facts_masked_before_json_escaping(tmp_path):
    import json

    from runner.job import Masker, report_facts

    secret = 'Pässwört"\\x'
    (tmp_path / "facts.json").write_text(
        json.dumps({"h1": {"ansible_env": {"TOKEN": secret}, "nested": [secret]}}), encoding="utf-8"
    )
    lines = []
    report_facts(tmp_path, Masker([secret]), lambda k, t: lines.append(t))
    assert lines and secret not in json.loads(lines[0])["facts"]["ansible_env"]["TOKEN"]
    assert json.loads(lines[0])["facts"]["nested"] == ["***"]


def test_unsafe_yaml_nested_and_blocked_names():
    import yaml

    from runner.job import RunnerError, unsafe_yaml

    class L(yaml.SafeLoader):
        pass

    L.add_constructor("!unsafe", lambda loader, node: ("U", loader.construct_scalar(node)))
    text = unsafe_yaml({"a": {"k{{x}}": ["{{ x }}", 1, None, True]}})
    data = yaml.load(text, Loader=L)  # noqa: S506 - Testloader mit eigenem Tag
    assert data == {"a": {("U", "k{{x}}"): [("U", "{{ x }}"), 1, None, True]}}
    with pytest.raises(RunnerError):
        unsafe_yaml({"ansible_user": "x"})
    assert "ansible_user" in unsafe_yaml({"ansible_user": "x"}, allow_ansible=True)
    with pytest.raises(RunnerError):
        unsafe_yaml({"ansible_ssh_common_args": "x"}, allow_ansible=True)
