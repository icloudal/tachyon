import io
import json
import subprocess
import sys
from pathlib import Path

import pytest

from runner.job import RUNNER_ERROR, Masker, run, vault_secrets

PLAYBOOK = """
- hosts: all
  gather_facts: false
  tasks:
    - name: Datei schreiben
      ansible.builtin.copy:
        dest: "{{ target }}"
        content: "hallo\\n"
    - name: Geheimnis ausgeben
      ansible.builtin.debug:
        msg: "Passwort ist {{ ansible_become_password | default('keins') }}"
"""


def make_repo(tmp_path: Path, files: dict) -> Path:
    bare = tmp_path / "bare.git"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    for name, content in files.items():
        p = work / name
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(content, tuple):
            p.symlink_to(content[1])
        else:
            p.write_text(content)
    subprocess.run(["git", "-C", str(work), "add", "."], check=True)
    subprocess.run(
        ["git", "-C", str(work), "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"], check=True
    )
    subprocess.run(["git", "-C", str(work), "push", "-q", str(bare), "main"], check=True)
    return bare


def spec(bare: Path, target: Path, **kw):
    s = {
        "repo": {"url": bare.as_uri(), "branch": "main"},
        "allow_file_repo": True,
        "playbook": "site.yml",
        "inventory": {
            "kind": "static",
            "fmt": "ini",
            "content": f"localhost ansible_connection=local ansible_python_interpreter={sys.executable}\n",
        },
        "extra_vars": {"target": str(target)},
        "timeout": 120,
    }
    s.update(kw)
    return s


def execute(s):
    out = io.StringIO()
    code = run(s, out=out)
    events = [ln.split("|", 1) for ln in out.getvalue().splitlines()]
    return code, events


def lines(events, kind):
    return [t for k, t in events if k == kind]


def test_real_run_changes_and_reports(tmp_path):
    bare = make_repo(tmp_path, {"site.yml": PLAYBOOK})
    target = tmp_path / "out.txt"
    code, ev = execute(spec(bare, target))
    assert code == 0, ev
    assert target.read_text() == "hallo\n"
    assert len(lines(ev, "C")[0]) == 40
    stats = json.loads(lines(ev, "S")[0])
    assert stats["localhost"]["changed"] == 1
    assert stats["localhost"]["failed"] == 0
    assert lines(ev, "X") == ["0"]
    assert any("PLAY RECAP" in t for t in lines(ev, "L"))


def test_check_mode_changes_nothing(tmp_path):
    bare = make_repo(tmp_path, {"site.yml": PLAYBOOK})
    target = tmp_path / "out.txt"
    code, ev = execute(spec(bare, target, check=True))
    assert code == 0
    assert not target.exists()
    assert json.loads(lines(ev, "S")[0])["localhost"]["changed"] == 1


def test_secret_masked_in_output(tmp_path):
    bare = make_repo(tmp_path, {"site.yml": PLAYBOOK})
    code, ev = execute(spec(bare, tmp_path / "o", become_password="Sup3r-Geheim-Passwort"))
    out = "\n".join(lines(ev, "L"))
    assert "Sup3r-Geheim-Passwort" not in out
    assert "Passwort ist ***" in out


def test_symlink_escape_rejected(tmp_path):
    bare = make_repo(tmp_path, {"site.yml": ("link", "/etc/hostname")})
    code, ev = execute(spec(bare, tmp_path / "o"))
    assert code == RUNNER_ERROR
    assert "nicht im Repository" in lines(ev, "E")[0]


@pytest.mark.parametrize("pb", ["../x.yml", "/etc/passwd", "-x.yml"])
def test_bad_paths(tmp_path, pb):
    bare = make_repo(tmp_path, {"site.yml": PLAYBOOK})
    code, ev = execute(spec(bare, tmp_path / "o", playbook=pb))
    assert code == RUNNER_ERROR


def test_failure_reported(tmp_path):
    bare = make_repo(
        tmp_path,
        {
            "site.yml": "- hosts: all\n  gather_facts: false\n  tasks:\n    - ansible.builtin.fail:\n        msg: kaputt\n"
        },
    )
    code, ev = execute(spec(bare, tmp_path / "o"))
    assert code != 0
    assert json.loads(lines(ev, "S")[0])["localhost"]["failed"] == 1


def test_timeout(tmp_path):
    bare = make_repo(
        tmp_path,
        {
            "site.yml": "- hosts: all\n  gather_facts: false\n  tasks:\n    - ansible.builtin.pause:\n        seconds: 60\n"
        },
    )
    code, ev = execute(spec(bare, tmp_path / "o", timeout=8))
    assert code == 124
    assert "Zeitüberschreitung" in lines(ev, "E")[0]


def test_file_repo_needs_flag(tmp_path):
    bare = make_repo(tmp_path, {"site.yml": PLAYBOOK})
    s = spec(bare, tmp_path / "o")
    s["allow_file_repo"] = False
    code, ev = execute(s)
    assert code == RUNNER_ERROR


def test_masker_multiline():
    m = Masker(["-----BEGIN KEY-----\nAAAABBBBCCCCDDDD\n-----END KEY-----"])
    assert m("x AAAABBBBCCCCDDDD y") == "x *** y"


def test_spec_never_in_argv(tmp_path, monkeypatch):
    import runner.job as job

    seen = []
    real = job.subprocess.Popen

    def spy(cmd, *a, **k):
        seen.append(cmd)
        return real(cmd, *a, **k)

    monkeypatch.setattr(job.subprocess, "Popen", spy)
    bare = make_repo(tmp_path, {"site.yml": PLAYBOOK})
    execute(spec(bare, tmp_path / "o", become_password="Sup3r-Geheim-Passwort", vault_password="Vault-Geheim-123"))
    flat = " ".join(" ".join(c) for c in seen)
    assert "Sup3r-Geheim-Passwort" not in flat and "Vault-Geheim-123" not in flat


def test_missing_program_reported_not_crashed(tmp_path, monkeypatch):
    # Fehlt ansible-playbook im Image, muss der Lauf eine lesbare Fehlerzeile zeigen statt still abzustürzen
    import runner.job as job

    real = job.subprocess.Popen

    def popen(cmd, *a, **k):
        if cmd[0] == "ansible-playbook":
            raise FileNotFoundError(2, "No such file or directory", "ansible-playbook")
        return real(cmd, *a, **k)

    monkeypatch.setattr(job.subprocess, "Popen", popen)
    bare = make_repo(tmp_path, {"site.yml": PLAYBOOK})
    code, ev = execute(spec(bare, tmp_path / "o"))
    assert code == RUNNER_ERROR
    assert any("ansible-playbook" in t for t in lines(ev, "E"))
    assert ev[-1] == ["X", str(RUNNER_ERROR)]


def test_missing_git_reported_not_crashed(tmp_path, monkeypatch):
    import runner.job as job

    def popen(cmd, *a, **k):
        raise FileNotFoundError(2, "No such file or directory", cmd[0])

    monkeypatch.setattr(job.subprocess, "Popen", popen)
    code, ev = execute(spec(tmp_path / "bare.git", tmp_path / "o"))
    assert code == RUNNER_ERROR
    assert any("git" in t for t in lines(ev, "E"))
    assert ev[-1] == ["X", str(RUNNER_ERROR)]


VAULT_PW = "pw-fuer-den-test"
DEBUG_SECRET = """
- hosts: all
  gather_facts: false
  tasks:
    - name: Geheimnis ausgeben
      ansible.builtin.debug:
        msg: "Wert ist {{ geheim }}"
"""


def _vault(tmp_path: Path, *args, stdin=None) -> str:
    pw = tmp_path / "vault-pw"
    if not pw.exists():
        pw.write_text(VAULT_PW)
    exe = Path(sys.executable).with_name("ansible-vault")
    out = subprocess.run(
        [str(exe), *args, "--vault-password-file", str(pw)],
        input=stdin,
        capture_output=True,
        text=True,
        check=True,
    )
    return out.stdout


def test_plain_vault_file_blocks_run(tmp_path):
    bare = make_repo(
        tmp_path, {"site.yml": PLAYBOOK, "group_vars/all/vault.yml": "vault_db_password: KlartextGeheim123\n"}
    )
    target = tmp_path / "out.txt"
    code, ev = execute(spec(bare, target))
    assert code == RUNNER_ERROR
    err = " ".join(lines(ev, "E"))
    assert "group_vars/all/vault.yml" in err
    assert "ansible-vault encrypt" in err
    assert "KlartextGeheim123" not in json.dumps(ev)
    assert not target.exists()


def test_encrypted_vault_file_values_are_masked(tmp_path):
    plain = tmp_path / "plain.yml"
    plain.write_text("geheim: Sup3rGeheim!42\n")
    _vault(tmp_path, "encrypt", str(plain))
    bare = make_repo(tmp_path, {"site.yml": DEBUG_SECRET, "group_vars/all/vault.yml": plain.read_text()})
    code, ev = execute(spec(bare, tmp_path / "x", vault_password=VAULT_PW))
    assert code == 0, ev
    output = "\n".join(lines(ev, "L"))
    assert "Sup3rGeheim!42" not in output
    assert "Wert ist " in output


def test_inline_vault_value_is_masked(tmp_path):
    enc = _vault(tmp_path, "encrypt_string", "--stdin-name", "geheim", stdin="Inl1neGeheim#7")
    bare = make_repo(tmp_path, {"site.yml": DEBUG_SECRET, "group_vars/all/vars.yml": enc})
    code, ev = execute(spec(bare, tmp_path / "x", vault_password=VAULT_PW))
    assert code == 0, ev
    output = "\n".join(lines(ev, "L"))
    assert "Inl1neGeheim#7" not in output
    assert "Wert ist " in output


def test_vault_secrets_finds_file_and_inline_values(tmp_path):
    plain = tmp_path / "plain.yml"
    plain.write_text("db:\n  passwort: DateiGeheim99\n  port: 5432\n")
    _vault(tmp_path, "encrypt", str(plain))
    inline = _vault(tmp_path, "encrypt_string", "--stdin-name", "api_token", stdin="Inl1neGeheim#7")
    repo = tmp_path / "repo"
    (repo / "group_vars" / "all").mkdir(parents=True)
    (repo / "group_vars" / "all" / "vault.yml").write_text(plain.read_text())
    (repo / "group_vars" / "all" / "vars.yml").write_text("normal: wert\n" + inline)
    work = tmp_path / "work"
    (work / "tmp").mkdir(parents=True)
    found = vault_secrets(repo, work, VAULT_PW)
    assert "DateiGeheim99" in found
    assert "Inl1neGeheim#7" in found
    assert "5432" not in found
    assert vault_secrets(repo, work, "falsches-passwort") == []
    assert vault_secrets(repo, work, "") == []
    assert list((work / "tmp").iterdir()) == []


def test_remote_user_overrides_inventory_ansible_user(tmp_path):
    pb = """
- hosts: all
  gather_facts: false
  tasks:
    - ansible.builtin.debug:
        msg: "benutzer={{ ansible_user }}"
"""
    bare = make_repo(tmp_path, {"site.yml": pb})
    sp = spec(bare, tmp_path / "o", remote_user="root")
    sp["inventory"]["content"] = sp["inventory"]["content"].strip() + " ansible_user=alex\n"
    code, ev = execute(sp)
    assert code == 0, ev
    out = "\n".join(lines(ev, "L"))
    assert "benutzer=root" in out and "benutzer=alex" not in out


def test_remote_user_with_dash_rejected(tmp_path):
    bare = make_repo(tmp_path, {"site.yml": PLAYBOOK})
    code, ev = execute(spec(bare, tmp_path / "o", remote_user="-oProxyCommand=x"))
    assert code == RUNNER_ERROR


def _cmd(tmp_path, **extra):
    from runner.job import build_command

    repo = tmp_path / "repo"
    repo.mkdir(exist_ok=True)
    (repo / "site.yml").write_text(PLAYBOOK)
    work = tmp_path / "work"
    (work / "tmp").mkdir(parents=True, exist_ok=True)
    sp = {"playbook": "site.yml", "inventory": {"kind": "static", "fmt": "ini", "content": "h1\n"}, **extra}
    cmd, _ = build_command(sp, work, repo)
    return cmd


def test_command_options(tmp_path):
    cmd = _cmd(tmp_path, become=True, become_user="postgres", skip_tags="slow,net", forks=20, verbosity=3, diff=True)
    assert "--become" in cmd and cmd[cmd.index("--become-user") + 1] == "postgres"
    assert cmd[cmd.index("--skip-tags") + 1] == "slow,net"
    assert cmd[cmd.index("--forks") + 1] == "20"
    assert "-vvv" in cmd and "--diff" in cmd


def test_command_defaults_add_nothing(tmp_path):
    cmd = _cmd(tmp_path)
    for flag in ("--become", "--become-user", "--skip-tags", "--forks", "--diff", "-v"):
        assert flag not in cmd


@pytest.mark.parametrize(
    "bad",
    [{"become_user": "-oX"}, {"forks": 0}, {"forks": 1000}, {"verbosity": 9}, {"skip_tags": "a b"}, {"forks": "5; id"}],
)
def test_command_rejects_bad_options(tmp_path, bad):
    from runner.job import RunnerError

    with pytest.raises(RunnerError):
        _cmd(tmp_path, **bad)


GALAXY_YML = """namespace: acme
name: demo
version: 1.0.0
readme: README.md
authors: [t]
"""


def test_requirements_installed_before_playbook(tmp_path):
    # Eine Collection aus dem Repository selbst (type: dir), damit der Test ohne Internet läuft
    target = tmp_path / "out.txt"
    bare = make_repo(
        tmp_path,
        {
            "site.yml": "- hosts: all\n  gather_facts: false\n  tasks:\n"
            "    - ansible.builtin.include_role: {name: acme.demo.hello}\n",
            "collections/requirements.yml": "collections:\n  - name: ./vendor/acme_demo\n    type: dir\n",
            "vendor/acme_demo/galaxy.yml": GALAXY_YML,
            "vendor/acme_demo/README.md": "demo\n",
            "vendor/acme_demo/roles/hello/tasks/main.yml": "- ansible.builtin.copy: {dest: '{{ target }}', content: hallo}\n",
        },
    )
    code, ev = execute(spec(bare, target))
    assert code == 0, lines(ev, "L") + lines(ev, "E")
    assert any("Installiere Abhängigkeiten aus collections/requirements.yml" in t for t in lines(ev, "L"))
    assert target.read_text() == "hallo"


def test_requirements_failure_stops_job(tmp_path):
    target = tmp_path / "out.txt"
    bare = make_repo(
        tmp_path,
        {"site.yml": PLAYBOOK, "requirements.yml": "collections:\n  - name: ./gibt/es/nicht\n    type: dir\n"},
    )
    code, ev = execute(spec(bare, target))
    assert code != 0 and not target.exists()
    assert any("requirements.yml" in t for t in lines(ev, "E"))


def test_requirements_can_be_disabled(tmp_path):
    target = tmp_path / "out.txt"
    bare = make_repo(
        tmp_path,
        {"site.yml": PLAYBOOK, "requirements.yml": "collections:\n  - name: ./gibt/es/nicht\n    type: dir\n"},
    )
    code, ev = execute(spec(bare, target, install_requirements=False))
    assert code == 0 and target.exists()


def adhoc_spec(**adhoc):
    return {
        "repo": None,
        "inventory": {
            "kind": "static",
            "fmt": "ini",
            "content": f"localhost ansible_connection=local ansible_python_interpreter={sys.executable}\n",
        },
        "adhoc": {"allowed_modules": ["ping", "command", "shell"], "pattern": "all", **adhoc},
        "timeout": 60,
    }


def test_adhoc_ping_and_command_without_repo(tmp_path):
    code, ev = execute(adhoc_spec(module="ping"))
    assert code == 0, lines(ev, "L") + lines(ev, "E")
    stats = json.loads(lines(ev, "S")[0])
    assert stats["localhost"]["ok"] == 1 and stats["localhost"]["failed"] == 0
    code, ev = execute(adhoc_spec(module="command", args="echo tachyon-adhoc"))
    assert code == 0 and any("tachyon-adhoc" in t for t in lines(ev, "L"))
    assert json.loads(lines(ev, "S")[0])["localhost"]["changed"] == 1


def test_adhoc_failure_counts(tmp_path):
    code, ev = execute(adhoc_spec(module="command", args="false"))
    assert code != 0 and json.loads(lines(ev, "S")[0])["localhost"]["failed"] == 1


@pytest.mark.parametrize(
    "adhoc",
    [
        {"module": "raw"},
        {"module": "ping", "pattern": "-i /etc/passwd"},
        {"module": "command", "args": "echo {{ lookup('pipe', 'id') }}"},
        {"module": "ping", "pattern": "all; rm"},
    ],
)
def test_adhoc_rejected(adhoc):
    code, ev = execute(adhoc_spec(**adhoc))
    assert code == RUNNER_ERROR


def test_galaxy_env_and_validation():
    from runner.job import RunnerError, galaxy_env

    assert galaxy_env(None) == {}
    env = galaxy_env({"url": "https://hub.example.ch/api/galaxy/", "auth_url": "", "token": "t0k"})
    assert env["ANSIBLE_GALAXY_SERVER_LIST"] == "tachyon,galaxy"
    assert env["ANSIBLE_GALAXY_SERVER_TACHYON_TOKEN"] == "t0k"
    assert "ANSIBLE_GALAXY_SERVER_TACHYON_AUTH_URL" not in env
    for bad in (
        {"url": "http://x", "token": "t"},
        {"url": "https://x", "token": ""},
        {"url": "https://x", "token": "a\nb"},
    ):
        with pytest.raises(RunnerError):
            galaxy_env(bad)


def test_galaxy_token_used_for_requirements_and_masked(tmp_path, monkeypatch):
    """ansible-galaxy bekommt die Server-Liste mit Token, das Playbook nicht; das Token erscheint nie"""
    import runner.job as job

    seen = []

    def fake_stream(cmd, env, cwd, timeout, mask, emit):
        seen.append((cmd[0], env.get("ANSIBLE_GALAXY_SERVER_TACHYON_TOKEN")))
        emit("L", mask("token=hub-geheim-42"))
        return 0

    monkeypatch.setattr(job, "stream", fake_stream)
    bare = make_repo(
        tmp_path, {"site.yml": "- hosts: all\n  tasks: []\n", "collections/requirements.yml": "collections: []\n"}
    )
    s = spec(bare, tmp_path / "x")
    s["galaxy"] = {"url": "https://hub.example.ch/api/galaxy/", "auth_url": "", "token": "hub-geheim-42"}
    events = execute(s)
    assert seen == [("ansible-galaxy", "hub-geheim-42"), ("ansible-playbook", None)]
    assert "hub-geheim-42" not in json.dumps(events)


def test_requirements_retried_after_network_error(tmp_path, monkeypatch):
    """Galaxy antwortet nicht (Timeout): zweimal neu versuchen, danach normal weiter"""
    import runner.job as job

    calls = []

    def fake_stream(cmd, env, cwd, timeout, mask, emit):
        calls.append((cmd[0], env.get("ANSIBLE_GALAXY_SERVER_TIMEOUT")))
        return 250 if len(calls) < 3 else 0

    monkeypatch.setattr(job, "stream", fake_stream)
    monkeypatch.setattr(job, "GALAXY_RETRY_WAIT", 0)
    bare = make_repo(
        tmp_path, {"site.yml": "- hosts: all\n  tasks: []\n", "collections/requirements.yml": "collections: []\n"}
    )
    code, events = execute(spec(bare, tmp_path / "x"))
    assert calls[:3] == [("ansible-galaxy", "120")] * 3 and calls[3][0] == "ansible-playbook"
    assert sum("neuer Versuch" in t for _k, t in events) == 2


def test_requirements_give_up_after_three_attempts(tmp_path, monkeypatch):
    import runner.job as job

    calls = []
    monkeypatch.setattr(job, "stream", lambda *a: calls.append(1) or 250)
    monkeypatch.setattr(job, "GALAXY_RETRY_WAIT", 0)
    bare = make_repo(
        tmp_path, {"site.yml": "- hosts: all\n  tasks: []\n", "collections/requirements.yml": "collections: []\n"}
    )
    code, events = execute(spec(bare, tmp_path / "x"))
    assert len(calls) == 3 and code != 0


def _req_repo(tmp_path):
    return make_repo(
        tmp_path,
        {
            "site.yml": "- hosts: all\n  gather_facts: false\n  tasks:\n"
            "    - ansible.builtin.include_role: {name: acme.demo.hello}\n",
            "collections/requirements.yml": "collections:\n  - name: ./vendor/acme_demo\n    type: dir\n",
            "vendor/acme_demo/galaxy.yml": GALAXY_YML,
            "vendor/acme_demo/README.md": "demo\n",
            "vendor/acme_demo/roles/hello/tasks/main.yml": "- ansible.builtin.copy: {dest: '{{ target }}', content: hallo}\n",
        },
    )


def test_requirements_cache_reused_only_with_trusted_digest(tmp_path):
    bare = _req_repo(tmp_path)
    cache_dir = tmp_path / "cache"
    target = tmp_path / "out.txt"
    cache = {"dir": str(cache_dir / "project-1"), "scope": "project-1", "trusted": {}, "max_age": 3600}

    code, ev = execute({**spec(bare, target), "requirements_cache": cache})
    assert code == 0, lines(ev, "L") + lines(ev, "E")
    reported = [t for k, t in ev if k == "Q"]
    assert len(reported) == 1
    key, digest = reported[0].split()
    assert (cache_dir / "project-1" / key / "collections").is_dir()

    # Mit bekannter Prüfsumme: keine Installation, Playbook läuft trotzdem
    target.unlink()
    code, ev = execute({**spec(bare, target), "requirements_cache": {**cache, "trusted": {key: digest}}})
    assert code == 0 and target.read_text() == "hallo"
    assert any("aus dem Cache" in t for t in lines(ev, "L"))
    assert not any("Installiere" in t for t in lines(ev, "L"))
    assert not [t for k, t in ev if k == "Q"]

    # Verändert ein anderer Job den Eintrag, wird neu installiert
    tasks = next((cache_dir / "project-1" / key).rglob("main.yml"))
    tasks.write_text("- ansible.builtin.fail: {msg: manipuliert}\n")
    target.unlink()
    code, ev = execute({**spec(bare, target), "requirements_cache": {**cache, "trusted": {key: digest}}})
    assert code == 0 and target.read_text() == "hallo"
    assert any("Installiere" in t for t in lines(ev, "L"))


def test_requirements_cache_rejects_symlinks(tmp_path):
    from runner import reqcache

    root = tmp_path / "entry"
    (root / "collections").mkdir(parents=True)
    (root / "collections" / "x").symlink_to("/etc/passwd")
    assert reqcache.load(tmp_path, "entry", "abc", tmp_path / "work") is False


def test_requirements_cache_key_changes_with_content(tmp_path):
    from runner import reqcache

    (tmp_path / "requirements.yml").write_text("a")
    k1 = reqcache.cache_key("project-1", tmp_path, ["requirements.yml"])
    assert reqcache.cache_key("project-2", tmp_path, ["requirements.yml"]) != k1
    (tmp_path / "requirements.yml").write_text("b")
    assert reqcache.cache_key("project-1", tmp_path, ["requirements.yml"]) != k1


FACTS_PLAYBOOK = "- hosts: all\n  gather_facts: true\n  gather_subset: [min]\n  tasks: []\n"


def test_facts_reported_when_enabled(tmp_path):
    bare = make_repo(tmp_path, {"site.yml": FACTS_PLAYBOOK})
    code, ev = execute(spec(bare, tmp_path / "x", store_facts=True))
    assert code == 0, lines(ev, "L") + lines(ev, "E")
    facts = [json.loads(t) for k, t in ev if k == "F"]
    assert [f["host"] for f in facts] == ["localhost"]
    data = facts[0]["facts"]
    assert any(k in data for k in ("ansible_system", "system"))


def test_facts_not_reported_by_default(tmp_path):
    bare = make_repo(tmp_path, {"site.yml": FACTS_PLAYBOOK})
    code, ev = execute(spec(bare, tmp_path / "x"))
    assert code == 0 and not [t for k, t in ev if k == "F"]
