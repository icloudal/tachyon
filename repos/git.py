"""Git-Aufrufe für Tachyon

- Kein Shell-Aufruf, Argumente als Liste, «--» vor der Adresse
- Eigene, leere Umgebung: keine Geheimnisse der App (SECRET_KEY, DB-Passwort, Schlüssel) gelangen an git
- Token nur über GIT_ASKPASS und eine Umgebungsvariable, nie in Adresse oder Argumenten
- SSH immer mit StrictHostKeyChecking=yes und den hinterlegten Host-Schlüsseln
- Nur die Protokolle https und ssh (GIT_ALLOW_PROTOCOL), Zeitlimit mit Abbruch der ganzen Prozessgruppe
"""

import os
import re
import shutil
import signal
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from credentials.models import Kind
from repos.validators import validate_git_url

ASKPASS = """#!/bin/sh
case "$1" in
  *[Uu]sername*) printf '%s\\n' "tachyon" ;;
  *) printf '%s\\n' "$TACHYON_GIT_TOKEN" ;;
esac
"""


class GitError(Exception):
    pass


def _allow_file() -> bool:
    return bool(getattr(settings, "TACHYON_GIT_TEST_ALLOW_FILE", False)) and settings.TACHYON_ENV == "test"


def _check_url(url: str) -> None:
    if _allow_file() and url.startswith("file://"):
        return
    try:
        validate_git_url(url)
    except ValidationError as exc:
        raise GitError("; ".join(exc.messages)) from exc


def _write(path: Path, content: str, mode: int) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "w") as f:
        f.write(content)


@contextmanager
def git_env(repo):
    """Liefert (Umgebung, Arbeitsordner, Geheimnisse zum Maskieren); alles wird danach gelöscht"""
    with tempfile.TemporaryDirectory(prefix="tachyon-git-") as tmp:
        work = Path(tmp)
        env = {
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "HOME": str(work),
            "LANG": "C.UTF-8",
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_ALLOW_PROTOCOL": "file" if _allow_file() and repo.url.startswith("file://") else "https:ssh",
            "GIT_PROTOCOL_FROM_USER": "0",
            "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o StrictHostKeyChecking=yes",
        }
        secrets: list[str] = []
        cred = repo.credential
        if cred is not None and cred.kind == Kind.TOKEN:
            token = cred.reveal()
            secrets.append(token)
            askpass = work / "askpass.sh"
            _write(askpass, ASKPASS, 0o700)
            env["GIT_ASKPASS"] = str(askpass)
            env["TACHYON_GIT_TOKEN"] = token
        if cred is not None and cred.kind == Kind.SSH_KEY:
            key = work / "id_key"
            _write(key, cred.reveal(), 0o600)
            known = work / "known_hosts"
            _write(known, (repo.ssh_known_hosts or "").strip() + "\n", 0o600)
            env["GIT_SSH_COMMAND"] = (
                f"ssh -i {key} -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes "
                f"-o UserKnownHostsFile={known} -o GlobalKnownHostsFile=/dev/null"
            )
        yield env, work, secrets


def _mask(text: str, secrets: list[str]) -> str:
    for s in secrets:
        if s:
            text = text.replace(s, "***")
    return text


def run_git(args: list[str], env: dict, cwd: Path, secrets: list[str], timeout: int | None = None) -> str:
    timeout = timeout or int(getattr(settings, "TACHYON_GIT_TIMEOUT", 30))
    binary = getattr(settings, "TACHYON_GIT_BINARY", "git")
    resolved = shutil.which(binary, path=env.get("PATH"))
    if resolved is None:
        raise GitError(_("%(name)s nicht gefunden, ist git installiert?") % {"name": binary})
    proc = subprocess.Popen(  # noqa: S603 (feste Argumente, keine Shell)
        [resolved, *args],
        env=env,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        out, err = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise GitError(_("Zeitüberschreitung nach %(n)s Sekunden") % {"n": timeout}) from exc
    if proc.returncode != 0:
        msg = _mask((err or out or "").strip(), secrets)[-500:]
        raise GitError(msg or _("git beendet mit Code %(code)s") % {"code": proc.returncode})
    return out


def ls_remote(repo) -> list[str]:
    _check_url(repo.url)
    with git_env(repo) as (env, work, secrets):
        out = run_git(["ls-remote", "--heads", "--", repo.url], env, work, secrets)
    branches = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[1].startswith("refs/heads/"):
            branches.append(parts[1][len("refs/heads/") :])
    return sorted(branches)


ROLE_TASK_FILE = re.compile(
    r"^(?P<role>(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/)*roles/[A-Za-z0-9_][A-Za-z0-9_.-]*)/tasks/"
    r"(?P<tasks>[A-Za-z0-9_][A-Za-z0-9_-]*(?:/[A-Za-z0-9_][A-Za-z0-9_-]*)*)\.ya?ml$"
)
MAX_ROLE_FILES = 2000


def list_role_tasks(repo) -> dict[str, list[str]]:
    """Rollen und ihre Task-Dateien ({"roles/firewall": ["audit", "main"]}) aus dem Branch des Repositorys.
    Nur die Dateiliste (git ls-tree), es wird nichts ausgecheckt oder ausgeführt"""
    _check_url(repo.url)
    timeout = int(getattr(settings, "TACHYON_GIT_CLONE_TIMEOUT", 120))
    with git_env(repo) as (env, work, secrets):
        dest = work / "repo"
        run_git(
            ["clone", "--quiet", "--depth", "1", "--single-branch", "--no-checkout", "--branch", repo.branch, "--",
             repo.url, str(dest)],
            env, work, secrets, timeout=timeout,
        )  # fmt: skip
        out = run_git(["-C", str(dest), "ls-tree", "-r", "--name-only", "HEAD"], env, work, secrets)
    roles: dict[str, set[str]] = {}
    for n, path in enumerate(out.splitlines()):
        if n >= MAX_ROLE_FILES * 10:
            break
        if m := ROLE_TASK_FILE.fullmatch(path):
            roles.setdefault(m.group("role"), set()).add(m.group("tasks"))
    return {role: sorted(tasks) for role, tasks in sorted(roles.items())}
