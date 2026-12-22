"""Submodule, Git LFS, mehrere SSH-Keys und das Git-Token nur für den eigenen Server"""

import os
import shutil
import subprocess

import pytest

from runner import job
from runner.i18n import set_lang

from .test_job import execute, lines, make_repo, spec


@pytest.fixture(autouse=True)
def german():
    """Der Runner merkt sich die Sprache des letzten Jobs"""
    yield
    set_lang("de")


GIT = ["git", "-c", "user.email=t@t", "-c", "user.name=t", "-c", "protocol.file.allow=always"]
SITE = "- hosts: all\n  gather_facts: false\n  roles: [gemeinsam]\n"
TASK = "- ansible.builtin.debug:\n    msg: aus dem Submodul\n"


def git(cwd, *args):
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}
    subprocess.run([*GIT, "-C", str(cwd), *args], check=True, capture_output=True, env=env)


def with_submodule(tmp_path, url=None):
    (tmp_path / "sub").mkdir()
    (tmp_path / "main").mkdir()
    sub = make_repo(tmp_path / "sub", {"tasks/main.yml": TASK})
    bare = make_repo(tmp_path / "main", {"site.yml": SITE})
    work = tmp_path / "main" / "work"
    git(work, "submodule", "add", "-q", "-b", "main", sub.as_uri(), "roles/gemeinsam")
    if url:
        git(work, "config", "-f", ".gitmodules", "submodule.roles/gemeinsam.url", url)
        git(work, "add", ".gitmodules")
    git(work, "commit", "-qm", "sub")
    git(work, "push", "-q", str(bare), "main")
    return bare


def test_submodule_loaded_only_when_enabled(tmp_path):
    bare = with_submodule(tmp_path)
    s = spec(bare, tmp_path / "x")
    _rc, events = execute(s)  # Ansible nimmt den leeren Ordner still als Rolle ohne Tasks hin
    assert "aus dem Submodul" not in "\n".join(lines(events, "L"))
    s["repo"]["submodules"] = True
    rc, events = execute(s)
    assert rc == 0, events
    assert "aus dem Submodul" in "\n".join(lines(events, "L"))


def test_submodule_on_other_server_refused(tmp_path):
    bare = with_submodule(tmp_path, "https://boese.example.org/x.git")
    s = spec(bare, tmp_path / "x")
    s["repo"]["submodules"] = True
    s["lang"] = "en"
    rc, events = execute(s)
    assert rc == job.RUNNER_ERROR
    assert lines(events, "E") == ["Submodule roles/gemeinsam is on a different Git server and is not loaded"]


@pytest.mark.parametrize(
    ("url", "main", "ok"),
    [
        ("https://git.example.org/a.git", "https://git.example.org/g/b.git", True),
        ("https://tachyon@git.example.org/a.git", "https://git.example.org/b.git", True),
        ("https://git.example.org:8443/a.git", "https://git.example.org/b.git", False),
        ("https://git.example.org.boese.ch/a.git", "https://git.example.org/b.git", False),
        ("https://git.example.org@boese.ch/a.git", "https://git.example.org/b.git", False),
        ("http://git.example.org/a.git", "https://git.example.org/b.git", False),
        ("git@git.example.org:a.git", "ssh://git@git.example.org/b.git", True),
        ("ext::sh -c id", "https://git.example.org/b.git", False),
    ],
)
def test_same_server(url, main, ok):
    assert job._same_server(url, main) is ok


@pytest.mark.parametrize(
    ("prompt", "ok"),
    [
        ("Password for 'https://tachyon@git.example.org': ", True),
        ('Password for "https://tachyon@git.example.org/g/b.git"', True),
        ("Password for 'https://git.example.org:8443': ", False),
        ("Password for 'https://git.example.org@boese.ch': ", False),
        ("Password for 'https://boese.ch/git.example.org': ", False),
        ("Password: ", False),
    ],
)
def test_askpass_answers_only_for_own_server(tmp_path, prompt, ok):
    script = tmp_path / "askpass.sh"
    script.write_text(job.ASKPASS)
    script.chmod(0o700)
    env = {"PATH": os.environ["PATH"], "TACHYON_GIT_TOKEN": "geheim", "TACHYON_GIT_HOST": "git.example.org"}
    out = subprocess.run([str(script), prompt], capture_output=True, text=True, env=env)
    assert (out.stdout == "geheim\n") is ok
    assert "geheim" not in out.stderr


@pytest.mark.skipif(not shutil.which("git-lfs"), reason="git-lfs nicht installiert")
def test_lfs_files_are_fetched(tmp_path):
    bare = make_repo(tmp_path, {"site.yml": "- hosts: all\n  gather_facts: false\n  tasks: []\n"})
    work = tmp_path / "work"
    git(work, "lfs", "install", "--local")
    git(work, "lfs", "track", "*.bin")
    (work / "paket.bin").write_text("echter Inhalt " * 50)
    git(work, "add", ".")
    git(work, "commit", "-qm", "lfs")
    git(work, "remote", "add", "origin", bare.as_uri())
    git(work, "lfs", "push", "origin", "main")
    git(work, "push", "-q", "origin", "main")
    for lfs, expected in ((False, "version https://git-lfs"), (True, "echter Inhalt")):
        run_dir = tmp_path / f"run{lfs}"
        run_dir.mkdir()
        s = spec(bare, tmp_path / "x")
        s["repo"]["lfs"] = lfs
        dest, _commit = job.clone(s, run_dir, str)
        assert (dest / "paket.bin").read_text().startswith(expected)
    (work / ".lfsconfig").write_text("[lfs]\n\turl = https://boese.example.org/lfs\n")
    git(work, "add", ".")
    git(work, "commit", "-qm", "cfg")
    git(work, "push", "-q", "--no-verify", "origin", "main")
    (tmp_path / "run3").mkdir()
    with pytest.raises(job.RunnerError, match="lfsconfig"):
        job.clone(s, tmp_path / "run3", str)


def test_extra_ssh_keys_offered_in_order(tmp_path):
    (tmp_path / "repo").mkdir()
    (tmp_path / "repo" / "site.yml").write_text("[]")
    s = {
        "playbook": "site.yml",
        "inventory": {"kind": "static", "fmt": "ini", "content": "a\n"},
        "ssh_key": "KEY0",
        "ssh_keys_extra": ["KEY1", "KEY2"],
    }
    cmd, env = job.build_command(s, tmp_path, tmp_path / "repo")
    args = env["ANSIBLE_SSH_COMMON_ARGS"]
    assert args.index("host_key_1") < args.index("host_key_2") and "StrictHostKeyChecking=yes" in args
    assert (tmp_path / "host_key_2").read_text() == "KEY2\n"
    assert (tmp_path / "host_key_2").stat().st_mode & 0o077 == 0
    assert "KEY1" not in job._masker(s)("x KEY1 y")
