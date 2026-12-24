"""Tachyon runner: runs exactly one Ansible run

Deliberately without Django and with the standard library (PyYAML from ansible-core only optional), so that the same
module works locally (development) and in the Kubernetes pod. The specification including secrets comes through
stdin, never through arguments.

Output protocol (one line per event):
    L|<text>    line of the Ansible output, secrets masked
    C|<commit>  cloned commit
    S|<JSON>    statistics per host from PLAY RECAP
    E|<text>    error of the runner
    X|<code>    end with the exit code of ansible-playbook, 250 for an error of the runner itself"""

import json
import os
import re
import select
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from secrets import token_hex

from runner.i18n import set_lang, t

RECAP = re.compile(
    r"^(?P<host>\S+)\s*:\s*ok=(?P<ok>\d+)\s+changed=(?P<changed>\d+)\s+unreachable=(?P<unreachable>\d+)\s+"
    r"failed=(?P<failed>\d+)(?:\s+skipped=(?P<skipped>\d+))?(?:\s+rescued=(?P<rescued>\d+))?"
    r"(?:\s+ignored=(?P<ignored>\d+))?"
)
# Result lines of ad hoc commands, e.g. "web01 | CHANGED | rc=0 >>" or "web01 | UNREACHABLE! => {"
ADHOC_RESULT = re.compile(r"^(?P<host>[^\s|]+) \| (?P<state>SUCCESS|CHANGED|FAILED!?|UNREACHABLE!)(?: |$)")
ADHOC_MODULE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){0,2}$")
ADHOC_PATTERN = re.compile(r"^[A-Za-z0-9_.*:!&,\[\]-]{1,500}$")
# The token only goes to the Git server of the repository: a redirect, a submodule or an .lfsconfig with another
# address never gets it
ASKPASS = (
    "#!/bin/sh\nh=${1#*://}\nh=${h%%[/\\\"\\']*}\nh=${h##*@}\n"
    '[ "$h" = "$TACHYON_GIT_HOST" ] || exit 1\n'
    'case "$1" in\n'
    "  *[Uu]sername*) printf '%s\\n' \"tachyon\" ;;\n"
    "  *) printf '%s\\n' \"$TACHYON_GIT_TOKEN\" ;;\nesac\n"
)


RUNNER_ERROR = 250
# Servers end the connection after 6 attempts (OpenSSH MaxAuthTries): one main key plus at most 4
MAX_EXTRA_SSH_KEYS = 4
REMOTE_USER = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@-]{0,63}$")

VAULT_HEADER = "$ANSIBLE_VAULT;"
# File names that by Ansible convention hold vault content (e.g. group_vars/all/vault.yml)
VAULT_NAMES = {"vault", "vault.yml", "vault.yaml", "vault.json"}
VAULT_SUFFIXES = (".vault.yml", ".vault.yaml", "_vault.yml", "_vault.yaml")
SCAN_SUFFIXES = ("", ".yml", ".yaml", ".json")
SCAN_MAX_FILES = 2000
SCAN_MAX_BYTES = 1024 * 1024
MASK_MIN_LEN = 6
INLINE_VAULT = re.compile(r"!vault\s*\|[-+]?\s*\n((?:[ \t]+\S.*\n?)+)")


# Environment variables from an environment: harmless names only. What Tachyon sets itself or what controls
# security, paths or the interpreter is blocked (in addition, the values of Tachyon always win)
ENV_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,127}$")
ENV_VALUE_MAX = 4096
ENV_BLOCKED = {
    "PATH", "HOME", "LANG", "LANGUAGE", "SHELL", "USER", "LOGNAME", "TMPDIR", "TMP", "TEMP", "IFS", "ENV", "BASH_ENV",
    "ANSIBLE_CONFIG", "ANSIBLE_HOST_KEY_CHECKING", "ANSIBLE_SSH_ARGS", "ANSIBLE_SSH_COMMON_ARGS",
    "ANSIBLE_SSH_EXTRA_ARGS", "ANSIBLE_SCP_EXTRA_ARGS", "ANSIBLE_SFTP_EXTRA_ARGS", "ANSIBLE_SSH_EXECUTABLE",
    "ANSIBLE_PARAMIKO_HOST_KEY_AUTO_ADD", "ANSIBLE_PARAMIKO_LOOK_FOR_KEYS", "ANSIBLE_LOCAL_TEMP", "ANSIBLE_NOCOLOR",
    "ANSIBLE_FORCE_COLOR", "ANSIBLE_RETRY_FILES_ENABLED", "ANSIBLE_LOG_PATH", "ANSIBLE_PRIVATE_KEY_FILE",
    "ANSIBLE_VAULT_PASSWORD_FILE", "ANSIBLE_VAULT_IDENTITY_LIST", "ANSIBLE_BECOME_PASSWORD_FILE",
    "ANSIBLE_CONNECTION_PASSWORD_FILE", "ANSIBLE_NO_LOG", "ANSIBLE_DISPLAY_ARGS_TO_STDOUT",
}  # fmt: skip
ENV_BLOCKED_PARTS = ("SSH", "PARAMIKO", "SCP", "SFTP", "PRIVATE_KEY", "PASSWORD", "CONNECTION", "LIBSSH", "KNOWN_HOSTS")
ENV_BLOCKED_PREFIXES = ("LD_", "DYLD_", "PYTHON", "GIT_", "SSH_", "TACHYON_", "KUBERNETES_", "LC_")


# "Run role": path to the role in the repository (…/roles/<name> or a folder from roles_path) and task file without
# extension (tasks_from)
_SEG = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
# Roles may be in subfolders (roles/windows/updates). The folders of a role itself are not a role
ROLE_NAME = rf"{_SEG}(?:/(?!(?:tasks|handlers|vars|defaults|meta|files|templates|library)(?:/|$)){_SEG}){{0,3}}"
ROLE_PATH = re.compile(rf"^(?:(?P<base>(?:{_SEG}/)*)roles/)?(?P<name>{ROLE_NAME})$")
ROLE_TASKS = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*(?:/[A-Za-z0-9_][A-Za-z0-9_-]*)*$")


class RunnerError(Exception):
    pass


def env_name_problem(name, lang=None) -> str | None:
    """Reason why a name is not allowed as an environment variable, else None"""
    if not isinstance(name, str) or not ENV_NAME.fullmatch(name):
        return t("Invalid name (letters, digits, _; must not start with a digit)", lang)
    upper = name.upper()
    if upper in ENV_BLOCKED or upper.startswith(ENV_BLOCKED_PREFIXES):
        return t("set by Tachyon or security-relevant", lang)
    # All spellings of the host key check and the connection settings (e.g. ANSIBLE_SSH_HOST_KEY_CHECKING,
    # ANSIBLE_PARAMIKO_HOST_KEY_CHECKING); otherwise Ansible takes the variant found last
    if "HOST_KEY" in upper or (upper.startswith("ANSIBLE_") and any(p in upper for p in ENV_BLOCKED_PARTS)):
        return t("set by Tachyon or security-relevant", lang)
    return None


def _user_env(env) -> dict:
    if not env:
        return {}
    if not isinstance(env, dict):
        raise RunnerError(t("Invalid environment variables"))
    for name, value in env.items():
        if problem := env_name_problem(name):
            raise RunnerError(t("Environment variable {name} not allowed: {problem}", name=repr(name), problem=problem))
        if not isinstance(value, str) or len(value) > ENV_VALUE_MAX or any(c in value for c in "\r\n\0"):
            raise RunnerError(t("Invalid value for environment variable {name}", name=name))
    return dict(env)


class Masker:
    def __init__(self, secrets):
        self.parts = []
        self.add(secrets)

    def add(self, secrets):
        parts = set(self.parts)
        for s in secrets:
            if not s:
                continue
            parts.add(s)
            for line in s.splitlines():
                line = line.strip()
                if len(line) >= 8:
                    parts.add(line)
        # Ansible writes results as JSON: quotes, backslashes and umlauts look different there
        parts |= {json.dumps(p, ensure_ascii=a)[1:-1] for p in parts for a in (True, False)}
        self.parts = sorted(parts, key=len, reverse=True)

    def __call__(self, text: str) -> str:
        for p in self.parts:
            text = text.replace(p, "***")
        return text


def _write(path: Path, content: str, mode: int = 0o600) -> Path:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
    with os.fdopen(fd, "w") as f:
        f.write(content)
    return path


def _inside(base: Path, rel: str) -> Path:
    if not rel or rel.startswith(("/", "-")) or ".." in rel.split("/"):
        raise RunnerError(t("Invalid path: {path}", path=rel))
    target = (base / rel).resolve()
    if not str(target).startswith(str(base.resolve()) + os.sep) or not target.is_file():
        raise RunnerError(t("File not found in the repository: {path}", path=rel))
    return target


def _base_env(work: Path) -> dict:
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(work),
        "LANG": "C.UTF-8",
        "TMPDIR": str(work / "tmp"),
    }


def _git(args, env, cwd, timeout, mask):
    proc = subprocess.Popen(  # noqa: S603 (fixed arguments, no shell)
        ["git", *args],  # noqa: S607 (git from the PATH of the runner image)
        env=env,
        cwd=cwd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        start_new_session=True,
    )
    try:
        out, _ = proc.communicate(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        os.killpg(proc.pid, signal.SIGKILL)
        proc.communicate()
        raise RunnerError(t("Timeout while cloning")) from exc
    if proc.returncode != 0:
        raise RunnerError("git: " + mask(out.strip())[-500:])
    return out.strip()


def clone(spec, work: Path, mask) -> tuple[Path, str]:
    repo = spec["repo"]
    env = _base_env(work)
    allow_file = bool(spec.get("allow_file_repo")) and repo["url"].startswith("file://")
    env.update(
        {
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_ALLOW_PROTOCOL": "file" if allow_file else "https:ssh",
            "GIT_PROTOCOL_FROM_USER": "0",
            "GIT_SSH_COMMAND": "ssh -o BatchMode=yes -o StrictHostKeyChecking=yes",
        }
    )
    if repo.get("token"):
        env["GIT_ASKPASS"] = str(_write(work / "askpass.sh", ASKPASS, 0o700))
        env["TACHYON_GIT_TOKEN"] = repo["token"]
        env["TACHYON_GIT_HOST"] = _git_host(repo["url"])
    if repo.get("ssh_key"):
        key = _write(work / "repo_key", repo["ssh_key"])
        known = _write(work / "repo_known_hosts", (repo.get("known_hosts") or "") + "\n")
        env["GIT_SSH_COMMAND"] = (
            f"ssh -i {key} -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes "
            f"-o UserKnownHostsFile={known} -o GlobalKnownHostsFile=/dev/null"
        )
    dest = work / "repo"
    _git(
        [
            "clone",
            "--quiet",
            "--depth",
            "1",
            "--single-branch",
            "--branch",
            repo["branch"],
            "--",
            repo["url"],
            str(dest),
        ],
        env,
        work,
        300,
        mask,
    )
    commit = _git(["-C", str(dest), "rev-parse", "HEAD"], env, work, 30, mask)
    expected = repo.get("expect_commit")
    if expected and commit != expected:
        raise RunnerError(
            t(
                "The branch is no longer at the checked commit {expected} (now {commit}). Please run in "
                "check mode again first",
                expected=expected[:12],
                commit=commit[:12],
            )
        )
    folders = [dest]
    if repo.get("submodules"):
        folders += _submodules(dest, repo["url"], env, work, mask)
    if repo.get("lfs"):
        for folder in folders:
            _lfs_pull(folder, repo["url"], env, work, mask)
    return dest, commit


MAX_SUBMODULES = 50
MAX_SUBMODULE_DEPTH = 4


def _git_host(url: str) -> str:
    """Host (with port) of a Git address: https://, ssh:// or git@host:path; file:// has none"""
    if "://" in url:
        return url.split("://", 1)[1].split("/", 1)[0].rsplit("@", 1)[-1]
    return url.split(":", 1)[0].rsplit("@", 1)[-1]


def _git_scheme(url: str) -> str:
    return url.split("://", 1)[0].lower() if "://" in url else "ssh"


def _same_server(url: str, main: str) -> bool:
    return (_git_scheme(url), _git_host(url).lower()) == (_git_scheme(main), _git_host(main).lower())


def _submodules(repo_dir: Path, main_url: str, env, work: Path, mask, depth: int = 0) -> list[Path]:
    """Load submodules, also nested ones. Only from the same Git server as the repository, because credentials and host
    key are only stored for that one. The addresses resolved by Git are checked (also ../name)"""
    if depth >= MAX_SUBMODULE_DEPTH or not (repo_dir / ".gitmodules").is_file():
        return []
    git = ["-C", str(repo_dir)]
    _git([*git, "submodule", "--quiet", "init"], env, work, 60, mask)
    listed = _git([*git, "config", "--local", "--list", "-z"], env, work, 30, mask)
    for entry in listed.split("\0"):
        key, _sep, url = entry.partition("\n")
        if key.startswith("submodule.") and key.endswith(".url") and not _same_server(url, main_url):
            name = key[len("submodule.") : -len(".url")]
            raise RunnerError(t("Submodule {name} is on a different Git server and is not loaded", name=name))
    update = [*git, "submodule", "--quiet", "update"]
    try:
        _git([*update, "--depth", "1"], env, work, 300, mask)
    except RunnerError:
        # Not every server hands out single commits: then with the whole history
        _git(update, env, work, 600, mask)
    root = repo_dir.resolve()
    folders: list[Path] = []
    for line in _git([*git, "ls-files", "--stage", "-z"], env, work, 60, mask).split("\0"):
        if not line.startswith("160000 "):
            continue
        folder = repo_dir / line.partition("\t")[2]
        if folder.is_symlink() or root not in folder.resolve().parents or not (folder / ".git").exists():
            continue
        folders += [folder, *_submodules(folder, main_url, env, work, mask, depth + 1)]
        if len(folders) > MAX_SUBMODULES:
            raise RunnerError(t("Too many submodules (at most {n})", n=MAX_SUBMODULES))
    return folders


def _lfs_pull(folder: Path, main_url: str, env, work: Path, mask) -> None:
    """Git LFS: replace the pointer files with the real files. Without "filter=lfs" there is nothing to do"""
    if not any(
        "filter=lfs" in p.read_text(encoding="utf-8", errors="replace")
        for p in folder.rglob(".gitattributes")
        if p.is_file() and not p.is_symlink()
    ):
        return
    if (folder / ".lfsconfig").exists():
        raw = _git(["config", "--file", str(folder / ".lfsconfig"), "--list", "-z"], env, work, 30, mask)
        for entry in raw.split("\0"):
            key, _sep, value = entry.partition("\n")
            if key.endswith("url") and "://" in value and _git_host(value).lower() != _git_host(main_url).lower():
                raise RunnerError(t("Git LFS: .lfsconfig points to a different server"))
    if shutil.which("git-lfs", path=env.get("PATH")) is None:
        raise RunnerError(t("Git LFS is not installed in the runner (package git-lfs)"))
    # Without a global Git configuration the clone does not know the LFS filter; set it up only for this clone
    _git(["-C", str(folder), "lfs", "install", "--local"], env, work, 60, mask)
    _git(["-C", str(folder), "lfs", "pull"], env, work, 900, mask)


def _repo_files(repo_dir: Path):
    count = 0
    for root, dirs, files in os.walk(repo_dir):
        dirs[:] = [d for d in dirs if d != ".git"]
        for name in files:
            path = Path(root) / name
            if path.is_symlink() or path.suffix.lower() not in SCAN_SUFFIXES:
                continue
            count += 1
            if count > SCAN_MAX_FILES:
                return
            try:
                if path.stat().st_size > SCAN_MAX_BYTES:
                    continue
                yield path, path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue


def _is_vault_name(name: str) -> bool:
    name = name.lower()
    return name in VAULT_NAMES or name.endswith(VAULT_SUFFIXES)


def check_plain_vault_files(repo_dir: Path) -> None:
    """Stops if a vault file is unencrypted in the repository"""
    plain = [
        str(path.relative_to(repo_dir))
        for path, text in _repo_files(repo_dir)
        if _is_vault_name(path.name) and text.strip() and not text.lstrip().startswith(VAULT_HEADER)
    ]
    if plain:
        first = plain[0]
        raise RunnerError(
            t(
                "Unencrypted vault file in the repository: {files}. Encrypt it with «ansible-vault "
                "encrypt {first}» and commit again. The plain text stays in the Git history, rotate the "
                "affected secrets",
                files=", ".join(sorted(plain)),
                first=first,
            )
        )


def _leaves(value):
    if isinstance(value, dict):
        for v in value.values():
            yield from _leaves(v)
    elif isinstance(value, list):
        for v in value:
            yield from _leaves(v)
    elif isinstance(value, (str, int, float)) and not isinstance(value, bool):
        yield str(value)


def _plain_values(text: str) -> list[str]:
    try:
        import yaml  # comes with ansible-core, always present in the runner image

        return list(_leaves(yaml.safe_load(text)))
    except Exception:  # noqa: BLE001 (fallback: the whole plain text is masked)
        return [text]


def _decrypt(cipher: str, work: Path, pw_file: Path) -> str | None:
    src = work / "tmp" / "vault-in"
    src.unlink(missing_ok=True)
    _write(src, cipher)
    try:
        proc = subprocess.run(  # noqa: S603 (fixed arguments, no shell)
            ["ansible-vault", "view", "--vault-password-file", str(pw_file), str(src)],  # noqa: S607
            env=_base_env(work),
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    finally:
        src.unlink(missing_ok=True)
    return proc.stdout if proc.returncode == 0 else None


def vault_secrets(repo_dir: Path, work: Path, password: str) -> list[str]:
    """Decrypts all vault content of the repository, only to mask its values in the job output"""
    if not password:
        return []
    pw_file = work / "tmp" / "vault-mask-pass"
    _write(pw_file, password)
    found = []
    try:
        for _, text in _repo_files(repo_dir):
            ciphers = []
            if text.lstrip().startswith(VAULT_HEADER):
                ciphers.append(text)
            elif "!vault" in text:
                for block in INLINE_VAULT.findall(text):
                    ciphers.append("\n".join(line.strip() for line in block.splitlines()) + "\n")
            for cipher in ciphers:
                plain = _decrypt(cipher, work, pw_file)
                if plain is None:
                    continue
                values = _plain_values(plain) if text.lstrip().startswith(VAULT_HEADER) else [plain]
                found += [v.strip() for v in values if len(v.strip()) >= MASK_MIN_LEN]
    finally:
        pw_file.unlink(missing_ok=True)
    return found


TAGS = re.compile(r"^[A-Za-z0-9_.\-]+(,[A-Za-z0-9_.\-]+)*$")


def _int_in(value, low: int, high: int, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
        raise RunnerError(t("Invalid value for {name}", name=name))
    return value


VAR_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def _unsafe_scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    # JSON strings are valid YAML strings in double quotes; !unsafe prevents Jinja evaluation
    return "!unsafe " + json.dumps(str(value), ensure_ascii=True)


def _unsafe_value(value, depth: int = 0) -> str:
    """Nested values in YAML flow style; every text and every key with !unsafe"""
    if depth > 32:
        raise RunnerError(t("Variables nested too deeply"))
    if value is None:
        return "null"
    if isinstance(value, dict):
        items = (f"{_unsafe_scalar(str(k))}: {_unsafe_value(v, depth + 1)}" for k, v in value.items())
        return "{" + ", ".join(items) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_unsafe_value(v, depth + 1) for v in value) + "]"
    return _unsafe_scalar(value)


# Variables that bypass the host key check (same list as playbooks.models)
CONNECTION_BLOCKED_VARS = {
    "ansible_host_key_checking", "ansible_ssh_host_key_checking", "ansible_paramiko_host_key_checking",
    "ansible_ssh_executable", "ansible_ssh_args", "ansible_ssh_common_args", "ansible_ssh_extra_args",
    "ansible_scp_extra_args", "ansible_sftp_extra_args",
}  # fmt: skip


def unsafe_yaml(values: dict, allow_ansible: bool = False) -> str:
    """Survey answers and start variables as a YAML file with !unsafe, so that Ansible runs no Jinja in them.
    allow_ansible: variables from credentials of custom types may set ansible_* (e.g. ansible_user)"""
    lines = []
    for key, value in values.items():
        name = str(key).lower()
        if (
            not VAR_NAME.match(str(key))
            or (name.startswith("ansible_") and not allow_ansible)
            or name in CONNECTION_BLOCKED_VARS
        ):
            raise RunnerError(t("invalid variable name: {name}", name=repr(key)))
        lines.append(f"{key}: {_unsafe_value(value)}")
    return "\n".join(lines) + "\n"


def _options(spec) -> list[str]:
    """Extra options of the job template, each checked individually (values never get into a shell)"""
    out = []
    if spec.get("skip_tags"):
        if not TAGS.fullmatch(spec["skip_tags"]):
            raise RunnerError(t("Invalid skip tags"))
        out += ["--skip-tags", spec["skip_tags"]]
    if spec.get("become"):
        out.append("--become")
    if spec.get("become_user"):
        if not REMOTE_USER.fullmatch(spec["become_user"]):
            raise RunnerError(t("Invalid become user"))
        out += ["--become-user", spec["become_user"]]
    if "forks" in spec and spec["forks"] is not None:
        out += ["--forks", str(_int_in(spec["forks"], 1, 100, "Forks"))]
    if spec.get("verbosity"):
        out.append("-" + "v" * _int_in(spec["verbosity"], 0, 4, "Verbosity"))
    if spec.get("diff") and not spec.get("check"):
        out.append("--diff")
    return out


def role_play(spec_role, repo_dir: Path) -> Path:
    """Minimal play with include_role, in the clone next to the roles folder (group_vars/host_vars are there too). The
    clone is temporary, the repository itself is never changed"""
    if not isinstance(spec_role, dict) or not isinstance(spec_role.get("path"), str):
        raise RunnerError(t("Invalid role"))
    m = ROLE_PATH.fullmatch(spec_role["path"])
    tasks = spec_role.get("tasks")
    if not m or ".." in spec_role["path"].split("/"):
        raise RunnerError(t("Invalid role path: {path}", path=spec_role["path"]))
    if not isinstance(tasks, str) or not ROLE_TASKS.fullmatch(tasks):
        raise RunnerError(t("Invalid task file of the role"))
    found = None
    for suffix in (".yml", ".yaml"):
        try:
            found = _inside(repo_dir, f"{spec_role['path']}/tasks/{tasks}{suffix}")
            break
        except RunnerError:
            continue
    if found is None:
        raise RunnerError(
            t("Task file {path} not found in the repository", path=f"{spec_role['path']}/tasks/{tasks}.yml")
        )
    base = (repo_dir / m.group("base")).resolve() if m.group("base") else repo_dir.resolve()
    # Outside of roles/ (roles_path in ansible.cfg): Ansible also accepts the whole path to the role
    include = m.group("name") if m.group("base") is not None else str(repo_dir.resolve() / spec_role["path"])
    play = [
        {
            "name": t("Tachyon: role {name} ({tasks})", name=m.group("name"), tasks=tasks),
            "hosts": "all",
            "tasks": [
                {
                    "name": t("Role {name}, tasks from {tasks}", name=m.group("name"), tasks=tasks),
                    "ansible.builtin.include_role": {"name": include, "tasks_from": tasks},
                    # So that --tags/--skip-tags act on the tasks of the role and do not filter out the include
                    # itself
                    "tags": ["always"],
                }
            ],
        }
    ]
    return _write(base / f".tachyon-role-{token_hex(8)}.yml", json.dumps(play, indent=2))


def _inv_args(inv_path) -> list[str]:
    paths = inv_path if isinstance(inv_path, list) else [inv_path]
    return [arg for p in paths for arg in ("-i", str(p))]


def adhoc_command(adhoc: dict, inv_path) -> list[str]:
    """ "ansible <pattern> -m <module> -a <arguments>"; module and pattern are checked, arguments without Jinja"""
    module, pattern, args = adhoc.get("module", ""), adhoc.get("pattern", "") or "all", adhoc.get("args", "")
    allowed = adhoc.get("allowed_modules") or []
    if not ADHOC_MODULE.fullmatch(module) or module not in allowed:
        raise RunnerError(t("Module not allowed: {module}", module=module))
    if not ADHOC_PATTERN.fullmatch(pattern) or pattern.startswith("-"):
        raise RunnerError(t("Invalid host pattern"))
    if not isinstance(args, str) or len(args) > 4000 or any(d in args for d in ("{{", "{%", "{#")) or "\0" in args:
        raise RunnerError(t("Invalid module arguments"))
    cmd = ["ansible", pattern, *_inv_args(inv_path), "-m", module]
    if args:
        cmd += ["-a", args]
    return cmd


def build_command(spec, work: Path, repo_dir: Path) -> tuple[list[str], dict]:
    user_env = _user_env(spec.get("env"))  # check before all files
    adhoc = spec.get("adhoc")
    if adhoc:
        playbook = None
    elif spec.get("role") is not None:
        playbook = role_play(spec["role"], repo_dir)
    else:
        playbook = _inside(repo_dir, spec["playbook"])
    inv = spec["inventory"]
    inv_env = {}
    if inv["kind"] == "static":
        inv_path = _write(
            work / ("inventory.ini" if inv.get("fmt", "ini") == "ini" else "inventory.yml"), inv["content"]
        )
    elif inv["kind"] == "plugin":
        inv_path, inv_env = plugin_inventory(inv, work)
    elif inv["kind"] == "combined":
        inv_path, inv_env = combined_inventory(inv, work)
    else:
        inv_path = _inside(repo_dir, inv["path"])
    known = _write(work / "known_hosts", (spec.get("known_hosts") or "") + "\n")
    cmd = adhoc_command(adhoc, inv_path) if adhoc else ["ansible-playbook", *_inv_args(inv_path), str(playbook)]
    if spec.get("check"):
        cmd += ["--check", "--diff"]
    if inv["kind"] == "combined" and inv.get("pattern"):
        pass  # Filter and limit are resolved to a host list before the start (resolve_combined_limit)
    elif spec.get("limit") and not adhoc:
        cmd += ["--limit", spec["limit"]]
    if spec.get("tags") and not adhoc:
        cmd += ["--tags", spec["tags"]]
    cmd += _options(spec)
    if spec.get("extra_vars"):
        cmd += ["-e", "@" + str(_write(work / "extra_vars.json", json.dumps(spec["extra_vars"])))]
    if spec.get("credential_vars"):
        cmd += ["-e", "@" + str(_write(work / "credential_vars.yml", unsafe_yaml(spec["credential_vars"], True)))]
    if spec.get("unsafe_vars"):
        cmd += ["-e", "@" + str(_write(work / "survey.yml", unsafe_yaml(spec["unsafe_vars"])))]
    if spec.get("become_password"):
        cmd += [
            "-e",
            "@" + str(_write(work / "become.json", json.dumps({"ansible_become_password": spec["become_password"]}))),
        ]
    if spec.get("vault_password"):
        cmd += ["--vault-password-file", str(_write(work / "vault_pass", spec["vault_password"]))]
    if spec.get("remote_user"):
        if not REMOTE_USER.fullmatch(spec["remote_user"]):
            raise RunnerError(t("Invalid SSH user in the credential"))
        # As an extra var: takes precedence over ansible_user in the inventory (-u would lose)
        user_vars = _write(work / "remote_user.json", json.dumps({"ansible_user": spec["remote_user"]}))
        cmd += ["-e", "@" + str(user_vars)]
    if spec.get("ssh_key"):
        key = spec["ssh_key"].strip() + "\n"
        cmd += ["--private-key", str(_write(work / "host_key", key))]
    # More keys: SSH tries them in order until the host accepts one
    more_keys = [
        _write(work / f"host_key_{i}", extra.strip() + "\n")
        for i, extra in enumerate((spec.get("ssh_keys_extra") or [])[:MAX_EXTRA_SSH_KEYS], 1)
    ]
    identities = "".join(f" -o IdentityFile={path}" for path in more_keys)
    # First the variables from the environment, then those of Tachyon: with the same name Tachyon always wins
    env = user_env
    env.update(_base_env(work))
    env.update(
        {
            "ANSIBLE_NOCOLOR": "1",
            "ANSIBLE_FORCE_COLOR": "0",
            "ANSIBLE_HOST_KEY_CHECKING": "True",
            "ANSIBLE_SSH_COMMON_ARGS": f"-o UserKnownHostsFile={known} -o StrictHostKeyChecking=yes{identities}",
            "ANSIBLE_RETRY_FILES_ENABLED": "False",
            # If the inventory cannot be read (e.g. Proxmox/Azure unreachable): the job fails instead of ending
            # "successfully" without hosts
            "ANSIBLE_INVENTORY_UNPARSED_FAILED": "True",
            "ANSIBLE_INVENTORY_ANY_UNPARSED_IS_FAILED": "True",
            "ANSIBLE_LOCAL_TEMP": str(work / "tmp" / "ansible"),
            "PYTHONUNBUFFERED": "1",
            "PYTHONWARNINGS": "ignore",
            # Dependencies from requirements.yml end up in the working folder of this job and disappear with it.
            # After them the collections from the runner image (e.g. for dynamic inventories)
            "ANSIBLE_COLLECTIONS_PATH": os.pathsep.join(collections_path(work, repo_dir)),
            "ANSIBLE_ROLES_PATH": os.pathsep.join(roles_path(work, repo_dir)),
        }
    )
    env.update(inv_env)
    if not adhoc:
        # Own callbacks write files that are reported to Tachyon after the run: update state and facts
        env.update(
            callback_env(env, repo_dir, ["tachyon_patch", *(["tachyon_facts"] if spec.get("store_facts") else [])])
        )
        env["TACHYON_PATCH_FILE"] = str(work / "patch.json")
        if spec.get("store_facts"):
            env["TACHYON_FACTS_FILE"] = str(work / "facts.json")
    return cmd, env


def callback_env(env: dict, repo_dir: Path, names: list[str]) -> dict:
    """Switch on own callbacks without switching off those of the repository: otherwise the environment variable would
    take precedence over callbacks_enabled in its ansible.cfg"""
    import configparser

    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read(repo_dir / "ansible.cfg", encoding="utf-8")
    except (configparser.Error, OSError, UnicodeDecodeError):
        parser = configparser.ConfigParser()
    enabled = env.get("ANSIBLE_CALLBACKS_ENABLED") or parser.get("defaults", "callbacks_enabled", fallback="")
    own = str(Path(__file__).resolve().parent / "callbacks")
    # Only folders inside the repository, as with roles and collections
    paths = _repo_search_paths(Path(own), repo_dir, "callback_plugins", ("callback_plugins",))
    listed = [x.strip() for x in enabled.split(",") if x.strip()]
    return {
        "ANSIBLE_CALLBACK_PLUGINS": os.pathsep.join(paths),
        "ANSIBLE_CALLBACKS_ENABLED": ",".join([*names, *(x for x in listed if x not in names)]),
    }


def _repo_search_paths(first: Path, repo_dir: Path, folder: str, cfg_keys: tuple[str, ...]) -> list[str]:
    """first, then <folder>/ at the top of the repository, then the paths from the ansible.cfg of the repository.
    Tachyon sets the environment variable, and that takes precedence over ansible.cfg: without this list Ansible
    would no longer find roles and collections in the repository. Only folders inside the repository"""
    import configparser

    paths = [str(first)]
    root = repo_dir.resolve()

    def add(candidate: Path) -> None:
        try:
            real = candidate.resolve()
        except OSError:
            return
        if (real == root or root in real.parents) and real.is_dir() and str(real) not in paths:
            paths.append(str(real))

    add(repo_dir / folder)
    cfg = repo_dir / "ansible.cfg"
    if cfg.is_file():
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read(cfg, encoding="utf-8")
            raw = ":".join(parser.get("defaults", key, fallback="") for key in cfg_keys)
        except (configparser.Error, UnicodeDecodeError):
            raw = ""
        for part in raw.replace(",", ":").split(":"):
            part = part.strip()
            if part and not part.startswith(("~", "/", "$")):
                add(repo_dir / part)
    return paths


def roles_path(work: Path, repo_dir: Path) -> list[str]:
    return _repo_search_paths(work / "roles", repo_dir, "roles", ("roles_path",))


def collections_path(work: Path, repo_dir: Path) -> list[str]:
    """Collections from requirements.yml, from the repository and last those of the runner image"""
    paths = _repo_search_paths(work / "collections", repo_dir, "collections", ("collections_path", "collections_paths"))
    return [*paths, SYSTEM_COLLECTIONS]


FACTS_MAX_HOSTS = 1000
FACTS_MAX_BYTES = 512 * 1024


def _mask_tree(value, mask, depth: int = 0):
    if depth > 64:
        return None
    if isinstance(value, dict):
        return {mask(str(k)): _mask_tree(v, mask, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [_mask_tree(v, mask, depth + 1) for v in value]
    if isinstance(value, str):
        return mask(value)
    return value


def report_facts(work: Path, mask, emit) -> None:
    path = work / "facts.json"
    if path.is_symlink() or not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    for host in sorted(data)[:FACTS_MAX_HOSTS]:
        # Mask raw values before JSON escapes umlauts, '"' or "\" (otherwise the masker does not find them); also
        # the finished line, in case a secret is spread over several values
        facts = _mask_tree(data[host], mask)
        line = json.dumps({"host": mask(host), "facts": facts}, separators=(",", ":"), default=str)
        if isinstance(facts, dict) and len(host) <= 255 and len(line) <= FACTS_MAX_BYTES:
            emit("F", mask(line))


PATCH_FIELDS = {"patched": bool, "failed": bool, "reboot": bool, "count": int, "errors": int}


def report_patches(work: Path, mask, emit) -> None:
    """Update state per host, only booleans and numbers (see callbacks/tachyon_patch.py)"""
    path = work / "patch.json"
    if path.is_symlink() or not path.is_file():
        return
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    for host in sorted(data)[:FACTS_MAX_HOSTS] if isinstance(data, dict) else ():
        raw = data[host] if isinstance(data[host], dict) else {}
        found = {k: raw[k] for k, kind in PATCH_FIELDS.items() if type(raw.get(k)) is kind}
        if found and len(host) <= 255:
            emit("U", json.dumps({"host": mask(host), **found}, separators=(",", ":")))


# Collections im Runner-Image (deploy/Dockerfile.runner)
SYSTEM_COLLECTIONS = "/usr/share/ansible/collections"
# Allowed inventory plugins: file name (the plugin recognizes its file by the ending) and environment variables
PLUGINS = {
    "community.proxmox.proxmox": (
        "tachyon.proxmox.yml",
        {"PROXMOX_USER", "PROXMOX_TOKEN_ID", "PROXMOX_TOKEN_SECRET"},
    ),
    "azure.azcollection.azure_rm": (
        "tachyon.azure_rm.yml",
        {"AZURE_TENANT", "AZURE_CLIENT_ID", "AZURE_SUBSCRIPTION_ID", "AZURE_SECRET"},
    ),
}


def plugin_inventory(inv: dict, work: Path) -> tuple[Path, dict]:
    """Write the configuration file for the inventory plugin; credentials only as environment variables"""
    plugin = inv.get("plugin")
    if plugin not in PLUGINS:
        raise RunnerError(t("Inventory plugin not allowed: {plugin}", plugin=plugin))
    filename, names = PLUGINS[plugin]
    content = inv.get("content") or ""
    # Without a YAML library (standard library only): the line "plugin: …" must name exactly this plugin
    named = re.findall(r"^plugin:\s*['\"]?([\w.]+)['\"]?\s*$", content, re.MULTILINE)
    if named != [plugin]:
        raise RunnerError(t("The configuration does not match the inventory plugin"))
    env = inv.get("env") or {}
    if not isinstance(env, dict) or set(env) - names:
        raise RunnerError(t("Invalid credentials for the inventory plugin"))
    for name, value in env.items():
        if not isinstance(value, str) or any(c in value for c in "\r\n\0"):
            raise RunnerError(t("Invalid value for {name}", name=name))
    return _write(work / filename, content), dict(env)


COMBINED_MAX_PARTS = 20


def combined_inventory(inv: dict, work: Path) -> tuple[list[Path], dict]:
    """Several inventories as several -i; every source in its own folder"""
    parts = inv.get("parts")
    if not isinstance(parts, list) or not parts or len(parts) > COMBINED_MAX_PARTS:
        raise RunnerError(t("Combined inventory without sources"))
    paths, env = [], {}
    for i, part in enumerate(parts):
        kind = part.get("kind") if isinstance(part, dict) else None
        folder = work / f"inventory-{i}"
        folder.mkdir()
        if kind == "static":
            name = "inventory.ini" if part.get("fmt", "ini") == "ini" else "inventory.yml"
            paths.append(_write(folder / name, part.get("content") or ""))
        elif kind == "plugin":
            path, part_env = plugin_inventory(part, folder)
            for k, v in part_env.items():
                if k in env and env[k] != v:
                    raise RunnerError(t("Two dynamic sources of the same kind with different credentials"))
                env[k] = v
            paths.append(path)
        else:
            raise RunnerError(t("Combined inventory: static and dynamic sources only"))
    return paths, env


def _list_hosts(pattern: str, inv_args: list[str], env: dict, cwd: Path, timeout: int) -> set[str]:
    cmd = ["ansible", pattern, *inv_args, "--list-hosts"]
    out = subprocess.run(  # noqa: S603 - fixed arguments, pattern checked
        cmd,
        env=env,
        cwd=cwd,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )
    if out.returncode != 0:
        return set()
    lines = out.stdout.splitlines()
    return {ln.strip() for ln in lines[1:] if ln.strip()} if lines and "hosts (" in lines[0] else set()


def resolve_combined_limit(spec, cmd: list[str], env: dict, work: Path, cwd: Path) -> list[str]:
    """Filter of the combined inventory and limit of the job as an intersection, as a host list for --limit @file"""
    inv = spec["inventory"]
    pattern = inv.get("pattern") or ""
    if not ADHOC_PATTERN.fullmatch(pattern) or pattern.startswith("-"):
        raise RunnerError(t("Invalid filter in the combined inventory"))
    inv_args = _inv_args([cmd[i + 1] for i, a in enumerate(cmd[:-1]) if a == "-i"])
    hosts = _list_hosts(pattern, inv_args, env, cwd, 120)
    limit = spec.get("limit") if not spec.get("adhoc") else (spec["adhoc"].get("pattern") or "all")
    if limit and hosts:
        if not ADHOC_PATTERN.fullmatch(limit) or limit.startswith("-"):
            raise RunnerError(t("Invalid limit"))
        hosts &= _list_hosts(limit, inv_args, env, cwd, 120)
    if not hosts:
        raise RunnerError(t("No hosts: the filter of the combined inventory and the limit match no host"))
    target = _write(work / "limit.txt", "\n".join(sorted(hosts)) + "\n")
    return [*cmd, "--limit", "@" + str(target)]


# Dependencies from the repository: collections and roles from Galaxy or Git
REQUIREMENTS = (
    ("collections/requirements.yml", ["ansible-galaxy", "collection", "install", "-r"]),
    ("roles/requirements.yml", ["ansible-galaxy", "role", "install", "-r"]),
    ("requirements.yml", ["ansible-galaxy", "install", "-r"]),
)


def requirement_commands(repo_dir: Path) -> list[tuple[str, list[str]]]:
    out = []
    for rel, base in REQUIREMENTS:
        if (repo_dir / rel).is_file():
            path = _inside(repo_dir, rel)  # never out of the repository, not even through symlinks
            out.append((rel, [*base, str(path)]))
    return out


GALAXY_TIMEOUT = 120
GALAXY_ATTEMPTS = 3
GALAXY_RETRY_WAIT = 10
GALAXY_URL = re.compile(r"^https://[^\s/?#@]+(/\S*)?$")


def galaxy_env(galaxy) -> dict:
    """Own Galaxy server or Automation Hub with token first, then the public Galaxy"""
    if not galaxy:
        return {}
    url, auth_url, token = galaxy.get("url", ""), galaxy.get("auth_url", ""), galaxy.get("token", "")
    if not GALAXY_URL.fullmatch(url) or (auth_url and not GALAXY_URL.fullmatch(auth_url)):
        raise RunnerError(t("Invalid URL in the Galaxy credential"))
    if not token or any(c in token for c in "\r\n\0"):
        raise RunnerError(t("Invalid token in the Galaxy credential"))
    env = {
        "ANSIBLE_GALAXY_SERVER_LIST": "tachyon,galaxy",
        "ANSIBLE_GALAXY_SERVER_TACHYON_URL": url,
        "ANSIBLE_GALAXY_SERVER_TACHYON_TOKEN": token,
        "ANSIBLE_GALAXY_SERVER_GALAXY_URL": "https://galaxy.ansible.com/",
    }
    if auth_url:
        env["ANSIBLE_GALAXY_SERVER_TACHYON_AUTH_URL"] = auth_url
    return env


def install_requirements(repo_dir: Path, env: dict, deadline: float, mask, emit, galaxy=None) -> int:
    """Installs what the requirements files ask for before the playbook. 0 = all good"""
    # The token only for ansible-galaxy, not for the playbook. Galaxy sometimes answers slowly: longer time limit
    env = {"ANSIBLE_GALAXY_SERVER_TIMEOUT": str(GALAXY_TIMEOUT), **env, **galaxy_env(galaxy)}
    for rel, cmd in requirement_commands(repo_dir):
        emit("L", t("[Tachyon] Installing dependencies from {path}", path=rel))
        for attempt in range(1, GALAXY_ATTEMPTS + 1):
            remaining = int(deadline - time.monotonic())
            if remaining <= 0:
                emit("E", t("Timeout while installing the dependencies"))
                return 124
            code = stream(cmd, env, repo_dir, remaining, mask, emit)
            if code == 0 or attempt == GALAXY_ATTEMPTS:
                break
            # Usually a network error or a timeout at Galaxy: wait briefly, then try again
            emit(
                "L",
                t(
                    "[Tachyon] Failed (exit {code}), attempt {n}/{all} in {wait} s",
                    code=code,
                    n=attempt + 1,
                    all=GALAXY_ATTEMPTS,
                    wait=GALAXY_RETRY_WAIT,
                ),
            )
            time.sleep(GALAXY_RETRY_WAIT)
        if code != 0:
            emit("E", t("Dependencies from {path} could not be installed (exit {code})", path=rel, code=code))
            return code
    return 0


def cached_requirements(spec, repo_dir: Path, work: Path, env: dict, deadline: float, mask, emit) -> int:
    """Install requirements.yml or take it from the verified cache of the project"""
    from runner import reqcache

    cache = spec.get("requirements_cache")
    rels = [rel for rel, _cmd in requirement_commands(repo_dir)]
    if not cache or not rels:
        return install_requirements(repo_dir, env, deadline, mask, emit, spec.get("galaxy"))
    cache_dir = Path(cache["dir"])
    key = reqcache.cache_key(cache["scope"], repo_dir, rels, (spec.get("galaxy") or {}).get("url", ""))
    trusted = cache.get("trusted") or {}
    if reqcache.load(cache_dir, key, trusted.get(key, ""), work):
        emit("L", t("[Tachyon] Dependencies from the project cache (verified), no new installation"))
        return 0
    code = install_requirements(repo_dir, env, deadline, mask, emit, spec.get("galaxy"))
    if code == 0:
        try:
            digest = reqcache.store(work, cache_dir, key)
            reqcache.prune(cache_dir, set(trusted) | {key}, float(cache.get("max_age", 86400)), time.time())
            emit("Q", f"{key} {digest}")
        except (OSError, ValueError) as exc:
            # A full or missing cache or unusual files must not stop the job
            reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else exc
            emit("L", mask(t("[Tachyon] Cache not written: {reason}", reason=t(str(reason)))))
    return code


WINDOWS_COLLECTION = "collections:\n  - name: ansible.windows\n"


def windows_modules(spec, repo_dir: Path, work: Path, env: dict, deadline: float, mask, emit) -> int:
    """Ad hoc modules win_… are in the collection ansible.windows. If it is missing in the runner and in the
    repository, it is installed like a dependency and kept in the cache of the project"""
    if not spec["adhoc"]["module"].startswith(("win_", "ansible.windows.")):
        return 0
    if any((Path(p) / "ansible_collections/ansible/windows").is_dir() for p in collections_path(work, repo_dir)):
        return 0
    wanted = work / "windows"
    (wanted / "collections").mkdir(parents=True)
    _write(wanted / "collections/requirements.yml", WINDOWS_COLLECTION)
    return cached_requirements(spec, wanted, work, env, deadline, mask, emit)


def stream(cmd, env, cwd, timeout, mask, emit) -> int:
    proc = subprocess.Popen(  # noqa: S603 (command from fixed parts, no shell)
        cmd, env=env, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True
    )

    def stop(*_):
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            time.sleep(2)
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        emit("E", t("Job canceled"))
        emit("X", "130")
        sys.exit(130)

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    deadline = time.monotonic() + timeout
    buf = b""
    stats = {}
    fd = proc.stdout.fileno()
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait()
            emit("E", t("Timeout after {seconds} seconds", seconds=timeout))
            return 124
        ready, _, _ = select.select([fd], [], [], min(remaining, 1.0))
        if not ready:
            if proc.poll() is not None:
                break
            continue
        chunk = os.read(fd, 65536)
        if not chunk:
            break
        buf += chunk
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            text = mask(line.decode("utf-8", "replace").rstrip("\r"))
            m = RECAP.match(text.strip())
            if m:
                stats[m.group("host")] = {k: int(v or 0) for k, v in m.groupdict().items() if k != "host"}
            elif a := ADHOC_RESULT.match(text):
                key = {"SUCCESS": "ok", "CHANGED": "changed", "UNREACHABLE!": "unreachable"}.get(a["state"], "failed")
                host = stats.setdefault(a["host"], {"ok": 0, "changed": 0, "unreachable": 0, "failed": 0})
                host[key] += 1
                if key == "changed":
                    host["ok"] += 1
            emit("L", text)
    if buf:
        emit("L", mask(buf.decode("utf-8", "replace")))
    code = proc.wait()
    if stats:
        emit("S", json.dumps(stats, sort_keys=True))
    return code


LINT_MAX = 2000
LINT_LEVELS = {"error": "error", "warning": "warning", "note": "note", "none": "note"}


def lint_command(work: Path, repo_dir: Path) -> tuple[list[str], dict]:
    """ansible-lint with the same search paths as a job; settings from the repository (.ansible-lint) apply"""
    cmd = ["ansible-lint", "--offline", "--nocolor", "-q", "-f", "quiet", "--sarif-file", str(work / "lint.sarif")]
    env = _base_env(work)
    env.update(
        {
            "ANSIBLE_NOCOLOR": "1",
            "ANSIBLE_DEPRECATION_WARNINGS": "False",
            "ANSIBLE_LOCAL_TEMP": str(work / "tmp" / "ansible"),
            "ANSIBLE_COLLECTIONS_PATH": os.pathsep.join(collections_path(work, repo_dir)),
            "ANSIBLE_ROLES_PATH": os.pathsep.join(roles_path(work, repo_dir)),
            "PYTHONUNBUFFERED": "1",
            "PYTHONWARNINGS": "ignore",
        }
    )
    return cmd, env


def _lint_text(text: str, rule: dict, work: Path, repo_dir: Path) -> str:
    """Without the working folder of the runner; the long list of search paths for missing roles helps nobody"""
    short = (rule.get("shortDescription") or {}).get("text", "").rstrip(".")
    where = text.removeprefix("Task/Handler: ")
    if short and (where != text or len(text) < 25) and text not in short:
        text = f"{short}: {where}"  # otherwise only the name of the task would be there
    elif text in short:
        text = short
    text = re.sub(r" was not found in: .*", " was not found", text, flags=re.DOTALL)
    return text.replace(f"{repo_dir}/", "").replace(f"{work}/", "")[:300]


def report_lint(work: Path, repo_dir: Path, code: int, mask, emit) -> int:
    """Report findings one by one (N). Findings are not an error of the job: 0 if ansible-lint ran to the end"""
    path = work / "lint.sarif"
    if code == 5:  # no files to check in the repository
        return 0
    if code not in (0, 2) or path.is_symlink() or not path.is_file():
        return code or 1
    try:
        run_data = json.loads(path.read_text(encoding="utf-8"))["runs"][0]
        rules = {r["id"]: r for r in run_data["tool"]["driver"].get("rules", [])}
        results = run_data.get("results", [])
    except (OSError, ValueError, KeyError, IndexError, TypeError):
        return code or 1
    for res in results[:LINT_MAX]:
        try:
            place = res["locations"][0]["physicalLocation"]
            rule = rules.get(res["ruleId"], {})
            # All findings except hints have "error"; the severity of the rule says more
            level = (
                rule.get("defaultConfiguration", {}).get("level") if res.get("level") == "error" else res.get("level")
            )
            item = {
                "rule": res["ruleId"],
                "path": place["artifactLocation"]["uri"],
                "line": (place.get("region") or {}).get("startLine", 0),
                "level": LINT_LEVELS.get(level, "warning"),
                "text": _lint_text(res["message"]["text"], rule, work, repo_dir),
                "url": rule.get("helpUri", ""),
            }
        except (KeyError, IndexError, TypeError, AttributeError):
            continue
        # The text output of ansible-lint only names the rule: here with an explanation, additionally as data
        emit("L", mask(f"{item['path']}:{item['line']}: {item['rule']}: {item['text']}".replace("\n", " ")))
        emit("N", mask(json.dumps(item, separators=(",", ":"))))
    return 0


def _soft(emit):
    """Errors when installing the dependencies only go into the output: the check runs anyway"""
    return lambda kind, text: emit("L", f"[Tachyon] {text}") if kind == "E" else emit(kind, text)


def run(spec: dict, out=sys.stdout) -> int:
    """Like _run, but every unexpected error ends with a readable E line instead of a traceback that the executor
    cannot show"""
    try:
        return _run(spec, out)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - last safeguard, so that the run shows a reason
        try:
            mask = _masker(spec)
        except Exception:  # noqa: BLE001
            mask = None
        text = t("Internal runner error: {error}", error=f"{type(exc).__name__}: {exc}")
        out.write(f"E|{mask(text) if mask else type(exc).__name__}\n")
        out.write(f"X|{RUNNER_ERROR}\n")
        out.flush()
        return RUNNER_ERROR


def _masker(spec: dict):
    secrets = [
        (spec.get("repo") or {}).get("token"),
        (spec.get("repo") or {}).get("ssh_key"),
        spec.get("ssh_key"),
        *(spec.get("ssh_keys_extra") or []),
        spec.get("vault_password"),
        spec.get("become_password"),
        *((spec.get("inventory") or {}).get("secrets") or []),
        *[sec for part in (spec.get("inventory") or {}).get("parts") or [] for sec in (part.get("secrets") or [])],
        (spec.get("galaxy") or {}).get("token"),
        *(spec.get("secrets") or []),
    ]
    return Masker([s for s in secrets if s])


def _run(spec: dict, out) -> int:
    set_lang(spec.get("lang"))

    def emit(kind, text):
        out.write(f"{kind}|{text}\n")
        out.flush()

    mask = _masker(spec)
    base = spec.get("workdir") or None
    with tempfile.TemporaryDirectory(prefix="tachyon-run-", dir=base) as tmp:
        work = Path(tmp)
        (work / "tmp" / "ansible").mkdir(parents=True)
        try:
            if spec.get("repo"):
                repo_dir, commit = clone(spec, work, mask)
                emit("C", commit)
            else:
                # Ad hoc with a static inventory: no repository needed
                repo_dir = work / "repo"
                repo_dir.mkdir()
            if not spec.get("lint"):
                check_plain_vault_files(repo_dir)
            mask.add(vault_secrets(repo_dir, work, spec.get("vault_password") or ""))
            cmd, env = lint_command(work, repo_dir) if spec.get("lint") else build_command(spec, work, repo_dir)
            galaxy_env(spec.get("galaxy"))  # Check the Galaxy credential early, it is only used further down
        except RunnerError as exc:
            emit("E", str(exc))
            emit("X", str(RUNNER_ERROR))
            return RUNNER_ERROR
        except OSError as exc:
            emit(
                "E",
                mask(t("Preparation failed: {error} ({file})", error=exc.strerror or exc, file=exc.filename)),
            )
            emit("X", str(RUNNER_ERROR))
            return RUNNER_ERROR
        timeout = int(spec.get("timeout", 3600))
        deadline = time.monotonic() + timeout
        lint = bool(spec.get("lint"))
        try:
            if spec.get("install_requirements", True) and not spec.get("adhoc"):
                code = cached_requirements(spec, repo_dir, work, env, deadline, mask, _soft(emit) if lint else emit)
                if code != 0 and not lint:
                    emit("X", str(code))
                    return code
            if spec.get("adhoc"):
                code = windows_modules(spec, repo_dir, work, env, deadline, mask, emit)
                if code != 0:
                    emit("X", str(code))
                    return code
            if spec["inventory"].get("kind") == "combined" and spec["inventory"].get("pattern"):
                try:
                    cmd = resolve_combined_limit(spec, cmd, env, work, repo_dir)
                except RunnerError as exc:
                    emit("E", str(exc))
                    emit("X", str(RUNNER_ERROR))
                    return RUNNER_ERROR
            # From here on code from the repository runs; it can write to stdout. The executor only accepts control
            # lines such as C and Q before this mark
            emit("P", "")
            raw: list[str] = []
            # ansible-lint only names rule and place in its output; report_lint writes them in a readable way
            quiet = (lambda kind, text: raw.append(text) if kind == "L" else emit(kind, text)) if lint else emit
            code = stream(cmd, env, repo_dir, max(1, int(deadline - time.monotonic())), mask, quiet)
            report_patches(work, mask, emit)
            if spec.get("store_facts"):
                report_facts(work, mask, emit)
            if lint:
                code = report_lint(work, repo_dir, code, mask, emit)
                if code != 0:
                    for text in raw[-200:]:
                        emit("L", text)
        except OSError as exc:
            # e.g. ansible-playbook is missing in the image: report it readably instead of stopping silently
            emit("E", mask(t("{cmd} could not be started: {error}", cmd=cmd[0], error=exc.strerror or exc)))
            emit("X", str(RUNNER_ERROR))
            return RUNNER_ERROR
        emit("X", str(code))
        return code


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "--spec-file":
        # In the Kubernetes pod: specification from the read-only secret volume
        spec = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    else:
        spec = json.loads(sys.stdin.read())
    sys.exit(0 if run(spec) == 0 else 1)


if __name__ == "__main__":
    main()
