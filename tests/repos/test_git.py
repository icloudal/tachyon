import json
import stat
import subprocess
import textwrap
from pathlib import Path

import pytest
from django.test import override_settings

from credentials.models import Credential, Kind
from repos import git
from repos.models import Repository

TOKEN = "glpat-SEHRGEHEIM-123456"


@pytest.fixture
def fake_git(tmp_path):
    """Ein Ersatz für git, der Argumente und Umgebung protokolliert"""
    log = tmp_path / "log.json"
    script = tmp_path / "fakegit"
    script.write_text(
        textwrap.dedent(f"""\
        #!/usr/bin/env python3
        import json, os, sys, time
        mode = open({str(tmp_path / "mode")!r}).read().strip() if os.path.exists({str(tmp_path / "mode")!r}) else "ok"
        askpass = os.environ.get("GIT_ASKPASS")
        secret = ""
        if askpass:
            import subprocess
            secret = subprocess.run([askpass, "Password for https://x"], capture_output=True, text=True).stdout.strip()
        json.dump({{"argv": sys.argv[1:], "env": dict(os.environ), "askpass_secret": secret}}, open({str(log)!r}, "w"))
        if mode == "sleep":
            time.sleep(30)
        if mode == "fail":
            sys.stderr.write("fatal: Authentication failed for https://oauth2:" + secret + "@gitlab.example.com/a.git\\n")
            sys.exit(128)
        print("abc123\\trefs/heads/main")
        print("def456\\trefs/heads/feature/x")
    """)
    )
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    with override_settings(TACHYON_GIT_BINARY=str(script)):
        yield log


@pytest.fixture
def https_repo(project):
    c = Credential(project=project, name="tok", kind=Kind.TOKEN)
    c.set_secret(TOKEN)
    c.save()
    return Repository.objects.create(
        project=project, name="a", url="https://gitlab.example.com/a.git", branch="main", credential=c
    )


def test_ls_remote_parses_branches(fake_git, https_repo):
    assert git.ls_remote(https_repo) == ["feature/x", "main"]


def test_token_not_in_argv_but_via_askpass(fake_git, https_repo):
    git.ls_remote(https_repo)
    data = json.loads(fake_git.read_text())
    assert TOKEN not in " ".join(data["argv"])
    assert data["argv"][:3] == ["ls-remote", "--heads", "--"]
    assert data["askpass_secret"] == TOKEN
    env = data["env"]
    assert env["GIT_TERMINAL_PROMPT"] == "0"
    assert env["GIT_CONFIG_NOSYSTEM"] == "1"
    assert env["GIT_ALLOW_PROTOCOL"] == "https:ssh"
    assert "DJANGO_SECRET_KEY" not in env
    assert "TACHYON_ENCRYPTION_KEYS" not in env
    assert "DB_PASSWORD" not in env


def test_error_masks_token(fake_git, https_repo):
    (fake_git.parent / "mode").write_text("fail")
    with pytest.raises(git.GitError) as e:
        git.ls_remote(https_repo)
    assert TOKEN not in str(e.value)
    assert "***" in str(e.value)


def test_timeout(fake_git, https_repo):
    (fake_git.parent / "mode").write_text("sleep")
    with override_settings(TACHYON_GIT_TIMEOUT=1), pytest.raises(git.GitError, match="Zeitüberschreitung"):
        git.ls_remote(https_repo)


def test_ssh_env(fake_git, project):
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ed25519

    key = (
        ed25519.Ed25519PrivateKey.generate()
        .private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.OpenSSH, serialization.NoEncryption())
        .decode()
    )
    c = Credential(project=project, name="k", kind=Kind.SSH_KEY)
    c.set_secret(key)
    c.save()
    repo = Repository.objects.create(
        project=project,
        name="s",
        url="git@gitlab.example.com:a/b.git",
        branch="main",
        credential=c,
        ssh_known_hosts="gitlab.example.com ssh-ed25519 AAAAC3Nza",
    )
    git.ls_remote(repo)
    cmd = json.loads(fake_git.read_text())["env"]["GIT_SSH_COMMAND"]
    assert "StrictHostKeyChecking=yes" in cmd
    assert "BatchMode=yes" in cmd
    assert "IdentitiesOnly=yes" in cmd
    assert "StrictHostKeyChecking=no" not in cmd


def test_workdir_removed_after_call(fake_git, https_repo):
    git.ls_remote(https_repo)
    env = json.loads(fake_git.read_text())["env"]
    assert not Path(env["HOME"]).exists()


def test_real_git_against_local_bare_repo(tmp_path, project, settings):
    bare = tmp_path / "bare.git"
    work = tmp_path / "work"
    subprocess.run(["git", "init", "-q", "--bare", str(bare)], check=True)
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True)
    (work / "site.yml").write_text("- hosts: all\n")
    for cmd in (
        ["add", "."],
        ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "x"],
        ["push", "-q", str(bare), "main"],
    ):
        subprocess.run(["git", "-C", str(work), *cmd], check=True)
    settings.TACHYON_GIT_TEST_ALLOW_FILE = True
    repo = Repository(project=project, name="lokal", url=bare.as_uri(), branch="main")
    assert git.ls_remote(repo) == ["main"]


def test_file_protocol_blocked_outside_tests(project, settings):
    settings.TACHYON_GIT_TEST_ALLOW_FILE = False
    repo = Repository(project=project, name="lokal", url="file:///etc", branch="main")
    with pytest.raises(git.GitError):
        git.ls_remote(repo)


def test_missing_git_is_git_error(https_repo, settings):
    settings.TACHYON_GIT_BINARY = "/nicht/vorhanden/git"
    with pytest.raises(git.GitError, match="nicht gefunden"):
        git.ls_remote(https_repo)
