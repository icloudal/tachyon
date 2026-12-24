"""Tachyon-Runner: führt genau einen Ansible-Lauf aus

Bewusst ohne Django und mit der Standardbibliothek (PyYAML aus ansible-core nur optional), damit dasselbe
Modul lokal (Entwicklung) und im Kubernetes-Pod läuft.
Die Spezifikation inklusive Geheimnissen kommt über stdin, nie über Argumente.

Ausgabeprotokoll (eine Zeile pro Ereignis):
  L|<Text>    Zeile der Ansible-Ausgabe, Geheimnisse maskiert
  C|<Commit>  geklonter Commit
  S|<JSON>    Statistik pro Host aus PLAY RECAP
  E|<Text>    Fehler des Runners
  X|<Code>    Ende mit Exit-Code von ansible-playbook, 250 bei Fehler des Runners selbst
"""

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
# Ergebnis-Zeilen von Ad-hoc-Befehlen, z. B. «web01 | CHANGED | rc=0 >>» oder «web01 | UNREACHABLE! => {»
ADHOC_RESULT = re.compile(r"^(?P<host>[^\s|]+) \| (?P<state>SUCCESS|CHANGED|FAILED!?|UNREACHABLE!)(?: |$)")
ADHOC_MODULE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){0,2}$")
ADHOC_PATTERN = re.compile(r"^[A-Za-z0-9_.*:!&,\[\]-]{1,500}$")
# Das Token geht nur an den Git-Server des Repositorys: eine Weiterleitung, ein Submodul oder eine .lfsconfig mit
# anderer Adresse bekommt es nie
ASKPASS = (
    "#!/bin/sh\nh=${1#*://}\nh=${h%%[/\\\"\\']*}\nh=${h##*@}\n"
    '[ "$h" = "$TACHYON_GIT_HOST" ] || exit 1\n'
    'case "$1" in\n'
    "  *[Uu]sername*) printf '%s\\n' \"tachyon\" ;;\n"
    "  *) printf '%s\\n' \"$TACHYON_GIT_TOKEN\" ;;\nesac\n"
)


RUNNER_ERROR = 250
# Server beenden die Verbindung nach 6 Versuchen (OpenSSH MaxAuthTries): ein Haupt-Schlüssel plus höchstens 4
MAX_EXTRA_SSH_KEYS = 4
REMOTE_USER = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@-]{0,63}$")

VAULT_HEADER = "$ANSIBLE_VAULT;"
# Dateinamen, die nach Ansible-Konvention Vault-Inhalte tragen (z. B. group_vars/all/vault.yml)
VAULT_NAMES = {"vault", "vault.yml", "vault.yaml", "vault.json"}
VAULT_SUFFIXES = (".vault.yml", ".vault.yaml", "_vault.yml", "_vault.yaml")
SCAN_SUFFIXES = ("", ".yml", ".yaml", ".json")
SCAN_MAX_FILES = 2000
SCAN_MAX_BYTES = 1024 * 1024
MASK_MIN_LEN = 6
INLINE_VAULT = re.compile(r"!vault\s*\|[-+]?\s*\n((?:[ \t]+\S.*\n?)+)")


# Umgebungsvariablen aus einem Environment: nur harmlose Namen. Was Tachyon selbst setzt oder was Sicherheit,
# Pfade oder den Interpreter steuert, ist gesperrt (zusätzlich gewinnen die Werte von Tachyon immer)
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


# «Rolle ausführen»: Pfad zur Rolle im Repository (…/roles/<name> oder ein Ordner aus roles_path)
# und Task-Datei ohne Endung (tasks_from)
_SEG = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
# Rollen dürfen in Unterordnern liegen (roles/windows/updates). Die Ordner einer Rolle selbst sind keine Rolle
ROLE_NAME = rf"{_SEG}(?:/(?!(?:tasks|handlers|vars|defaults|meta|files|templates|library)(?:/|$)){_SEG}){{0,3}}"
ROLE_PATH = re.compile(rf"^(?:(?P<base>(?:{_SEG}/)*)roles/)?(?P<name>{ROLE_NAME})$")
ROLE_TASKS = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*(?:/[A-Za-z0-9_][A-Za-z0-9_-]*)*$")


class RunnerError(Exception):
    pass


def env_name_problem(name, lang=None) -> str | None:
    """Grund, warum ein Name nicht als Umgebungsvariable erlaubt ist, sonst None"""
    if not isinstance(name, str) or not ENV_NAME.fullmatch(name):
        return t("Name ungültig (Buchstaben, Ziffern, _; nicht mit Ziffer beginnen)", lang)
    upper = name.upper()
    if upper in ENV_BLOCKED or upper.startswith(ENV_BLOCKED_PREFIXES):
        return t("von Tachyon festgelegt oder sicherheitsrelevant", lang)
    # Alle Schreibweisen der Host-Key-Prüfung und der Verbindungseinstellungen (z. B. ANSIBLE_SSH_HOST_KEY_CHECKING,
    # ANSIBLE_PARAMIKO_HOST_KEY_CHECKING); Ansible nimmt sonst die zuletzt gefundene Variante
    if "HOST_KEY" in upper or (upper.startswith("ANSIBLE_") and any(p in upper for p in ENV_BLOCKED_PARTS)):
        return t("von Tachyon festgelegt oder sicherheitsrelevant", lang)
    return None


def _user_env(env) -> dict:
    if not env:
        return {}
    if not isinstance(env, dict):
        raise RunnerError(t("Ungültige Umgebungsvariablen"))
    for name, value in env.items():
        if problem := env_name_problem(name):
            raise RunnerError(t("Umgebungsvariable {name} nicht erlaubt: {problem}", name=repr(name), problem=problem))
        if not isinstance(value, str) or len(value) > ENV_VALUE_MAX or any(c in value for c in "\r\n\0"):
            raise RunnerError(t("Ungültiger Wert für Umgebungsvariable {name}", name=name))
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
        # Ansible schreibt Ergebnisse als JSON: Anführungszeichen, Backslash und Umlaute stehen dort anders da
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
        raise RunnerError(t("Ungültiger Pfad: {path}", path=rel))
    target = (base / rel).resolve()
    if not str(target).startswith(str(base.resolve()) + os.sep) or not target.is_file():
        raise RunnerError(t("Datei nicht im Repository gefunden: {path}", path=rel))
    return target


def _base_env(work: Path) -> dict:
    return {
        "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
        "HOME": str(work),
        "LANG": "C.UTF-8",
        "TMPDIR": str(work / "tmp"),
    }


def _git(args, env, cwd, timeout, mask):
    proc = subprocess.Popen(  # noqa: S603 (feste Argumente, keine Shell)
        ["git", *args],  # noqa: S607 (git aus dem PATH des Runner-Images)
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
        raise RunnerError(t("Zeitüberschreitung beim Klonen")) from exc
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
                "Der Branch steht nicht mehr auf dem geprüften Commit {expected} (jetzt {commit}). "
                "Bitte zuerst erneut im Check-Mode starten",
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
    """Host (mit Port) einer Git-Adresse: https://, ssh:// oder git@host:pfad; file:// hat keinen"""
    if "://" in url:
        return url.split("://", 1)[1].split("/", 1)[0].rsplit("@", 1)[-1]
    return url.split(":", 1)[0].rsplit("@", 1)[-1]


def _git_scheme(url: str) -> str:
    return url.split("://", 1)[0].lower() if "://" in url else "ssh"


def _same_server(url: str, main: str) -> bool:
    return (_git_scheme(url), _git_host(url).lower()) == (_git_scheme(main), _git_host(main).lower())


def _submodules(repo_dir: Path, main_url: str, env, work: Path, mask, depth: int = 0) -> list[Path]:
    """Submodule laden, auch verschachtelte. Nur vom gleichen Git-Server wie das Repository, weil nur dafür
    Zugangsdaten und Host-Key hinterlegt sind. Geprüft werden die von Git aufgelösten Adressen (auch ../name)"""
    if depth >= MAX_SUBMODULE_DEPTH or not (repo_dir / ".gitmodules").is_file():
        return []
    git = ["-C", str(repo_dir)]
    _git([*git, "submodule", "--quiet", "init"], env, work, 60, mask)
    listed = _git([*git, "config", "--local", "--list", "-z"], env, work, 30, mask)
    for entry in listed.split("\0"):
        key, _sep, url = entry.partition("\n")
        if key.startswith("submodule.") and key.endswith(".url") and not _same_server(url, main_url):
            name = key[len("submodule.") : -len(".url")]
            raise RunnerError(t("Submodul {name} liegt auf einem anderen Git-Server und wird nicht geladen", name=name))
    update = [*git, "submodule", "--quiet", "update"]
    try:
        _git([*update, "--depth", "1"], env, work, 300, mask)
    except RunnerError:
        # Nicht jeder Server gibt einzelne Commits heraus: dann mit ganzer Geschichte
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
            raise RunnerError(t("Zu viele Submodule (höchstens {n})", n=MAX_SUBMODULES))
    return folders


def _lfs_pull(folder: Path, main_url: str, env, work: Path, mask) -> None:
    """Git LFS: die Verweisdateien durch die echten Dateien ersetzen. Ohne «filter=lfs» gibt es nichts zu tun"""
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
                raise RunnerError(t("Git LFS: .lfsconfig verweist auf einen anderen Server"))
    if shutil.which("git-lfs", path=env.get("PATH")) is None:
        raise RunnerError(t("Git LFS ist im Runner nicht installiert (Paket git-lfs)"))
    # Ohne globale Git-Konfiguration kennt der Klon den LFS-Filter nicht; nur für diesen Klon einrichten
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
    """Bricht ab, wenn eine Vault-Datei unverschlüsselt im Repository liegt"""
    plain = [
        str(path.relative_to(repo_dir))
        for path, text in _repo_files(repo_dir)
        if _is_vault_name(path.name) and text.strip() and not text.lstrip().startswith(VAULT_HEADER)
    ]
    if plain:
        first = plain[0]
        raise RunnerError(
            t(
                "Unverschlüsselte Vault-Datei im Repository: {files}. "
                "Verschlüssele sie mit «ansible-vault encrypt {first}» und committe neu. "
                "Der Klartext bleibt in der Git-Historie, rotiere die betroffenen Secrets",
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
        import yaml  # kommt mit ansible-core, im Runner-Image immer vorhanden

        return list(_leaves(yaml.safe_load(text)))
    except Exception:  # noqa: BLE001 (Fallback: der ganze Klartext wird maskiert)
        return [text]


def _decrypt(cipher: str, work: Path, pw_file: Path) -> str | None:
    src = work / "tmp" / "vault-in"
    src.unlink(missing_ok=True)
    _write(src, cipher)
    try:
        proc = subprocess.run(  # noqa: S603 (feste Argumente, keine Shell)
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
    """Entschlüsselt alle Vault-Inhalte des Repositorys, nur um ihre Werte im Job-Output zu maskieren"""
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
        raise RunnerError(f"Ungültiger Wert für {name}")
    return value


VAR_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def _unsafe_scalar(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return json.dumps(value)
    # JSON-Strings sind gültige YAML-Strings in doppelten Anführungszeichen; !unsafe verhindert Jinja-Auswertung
    return "!unsafe " + json.dumps(str(value), ensure_ascii=True)


def _unsafe_value(value, depth: int = 0) -> str:
    """Verschachtelte Werte in YAML-Flow-Schreibweise; jeder Text und jeder Schlüssel mit !unsafe"""
    if depth > 32:
        raise RunnerError(t("Variablen zu tief verschachtelt"))
    if value is None:
        return "null"
    if isinstance(value, dict):
        items = (f"{_unsafe_scalar(str(k))}: {_unsafe_value(v, depth + 1)}" for k, v in value.items())
        return "{" + ", ".join(items) + "}"
    if isinstance(value, (list, tuple)):
        return "[" + ", ".join(_unsafe_value(v, depth + 1) for v in value) + "]"
    return _unsafe_scalar(value)


# Variablen, die die Host-Key-Prüfung aushebeln (gleiche Liste wie playbooks.models)
CONNECTION_BLOCKED_VARS = {
    "ansible_host_key_checking", "ansible_ssh_host_key_checking", "ansible_paramiko_host_key_checking",
    "ansible_ssh_executable", "ansible_ssh_args", "ansible_ssh_common_args", "ansible_ssh_extra_args",
    "ansible_scp_extra_args", "ansible_sftp_extra_args",
}  # fmt: skip


def unsafe_yaml(values: dict, allow_ansible: bool = False) -> str:
    """Survey-Antworten und Startvariablen als YAML-Datei mit !unsafe, damit Ansible darin kein Jinja ausführt.
    allow_ansible: Variablen aus Credentials eigener Typen dürfen ansible_* setzen (z. B. ansible_user)"""
    lines = []
    for key, value in values.items():
        name = str(key).lower()
        if (
            not VAR_NAME.match(str(key))
            or (name.startswith("ansible_") and not allow_ansible)
            or name in CONNECTION_BLOCKED_VARS
        ):
            raise RunnerError(t("ungültiger Variablenname: {name}", name=repr(key)))
        lines.append(f"{key}: {_unsafe_value(value)}")
    return "\n".join(lines) + "\n"


def _options(spec) -> list[str]:
    """Zusatzoptionen des Job-Templates, jede einzeln geprüft (Werte kommen nie in eine Shell)"""
    out = []
    if spec.get("skip_tags"):
        if not TAGS.fullmatch(spec["skip_tags"]):
            raise RunnerError(t("Ungültige Skip-Tags"))
        out += ["--skip-tags", spec["skip_tags"]]
    if spec.get("become"):
        out.append("--become")
    if spec.get("become_user"):
        if not REMOTE_USER.fullmatch(spec["become_user"]):
            raise RunnerError(t("Ungültiger become-Benutzer"))
        out += ["--become-user", spec["become_user"]]
    if "forks" in spec and spec["forks"] is not None:
        out += ["--forks", str(_int_in(spec["forks"], 1, 100, "Forks"))]
    if spec.get("verbosity"):
        out.append("-" + "v" * _int_in(spec["verbosity"], 0, 4, "Verbosity"))
    if spec.get("diff") and not spec.get("check"):
        out.append("--diff")
    return out


def role_play(spec_role, repo_dir: Path) -> Path:
    """Minimaler Play mit include_role, im Klon neben dem roles-Ordner (dort liegen auch group_vars/host_vars).
    Der Klon ist temporär, das Repository selbst wird nie verändert"""
    if not isinstance(spec_role, dict) or not isinstance(spec_role.get("path"), str):
        raise RunnerError(t("Ungültige Angabe der Rolle"))
    m = ROLE_PATH.fullmatch(spec_role["path"])
    tasks = spec_role.get("tasks")
    if not m or ".." in spec_role["path"].split("/"):
        raise RunnerError(t("Ungültiger Pfad zur Rolle: {path}", path=spec_role["path"]))
    if not isinstance(tasks, str) or not ROLE_TASKS.fullmatch(tasks):
        raise RunnerError(t("Ungültige Task-Datei der Rolle"))
    found = None
    for suffix in (".yml", ".yaml"):
        try:
            found = _inside(repo_dir, f"{spec_role['path']}/tasks/{tasks}{suffix}")
            break
        except RunnerError:
            continue
    if found is None:
        raise RunnerError(
            t("Task-Datei {path} nicht im Repository gefunden", path=f"{spec_role['path']}/tasks/{tasks}.yml")
        )
    base = (repo_dir / m.group("base")).resolve() if m.group("base") else repo_dir.resolve()
    # Ausserhalb von roles/ (roles_path in ansible.cfg): Ansible nimmt auch den ganzen Pfad zur Rolle
    include = m.group("name") if m.group("base") is not None else str(repo_dir.resolve() / spec_role["path"])
    play = [
        {
            "name": t("Tachyon: Rolle {name} ({tasks})", name=m.group("name"), tasks=tasks),
            "hosts": "all",
            "tasks": [
                {
                    "name": t("Rolle {name}, Tasks aus {tasks}", name=m.group("name"), tasks=tasks),
                    "ansible.builtin.include_role": {"name": include, "tasks_from": tasks},
                    # Damit --tags/--skip-tags auf die Tasks der Rolle wirken und nicht das include selbst ausfiltern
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
    """«ansible <muster> -m <modul> -a <argumente>»; Modul und Muster sind geprüft, Argumente ohne Jinja"""
    module, pattern, args = adhoc.get("module", ""), adhoc.get("pattern", "") or "all", adhoc.get("args", "")
    allowed = adhoc.get("allowed_modules") or []
    if not ADHOC_MODULE.fullmatch(module) or module not in allowed:
        raise RunnerError(t("Modul nicht erlaubt: {module}", module=module))
    if not ADHOC_PATTERN.fullmatch(pattern) or pattern.startswith("-"):
        raise RunnerError(t("Ungültiges Host-Muster"))
    if not isinstance(args, str) or len(args) > 4000 or any(d in args for d in ("{{", "{%", "{#")) or "\0" in args:
        raise RunnerError(t("Ungültige Modul-Argumente"))
    cmd = ["ansible", pattern, *_inv_args(inv_path), "-m", module]
    if args:
        cmd += ["-a", args]
    return cmd


def build_command(spec, work: Path, repo_dir: Path) -> tuple[list[str], dict]:
    user_env = _user_env(spec.get("env"))  # vor allen Dateien prüfen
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
        pass  # Filter und Limit werden vor dem Start zu einer Host-Liste aufgelöst (resolve_combined_limit)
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
            raise RunnerError(t("Ungültiger SSH-Benutzer im Credential"))
        # Als Extra-Var: hat Vorrang vor ansible_user im Inventory (-u würde verlieren)
        user_vars = _write(work / "remote_user.json", json.dumps({"ansible_user": spec["remote_user"]}))
        cmd += ["-e", "@" + str(user_vars)]
    if spec.get("ssh_key"):
        key = spec["ssh_key"].strip() + "\n"
        cmd += ["--private-key", str(_write(work / "host_key", key))]
    # Weitere Schlüssel: SSH probiert sie der Reihe nach, bis der Host einen annimmt
    more_keys = [
        _write(work / f"host_key_{i}", extra.strip() + "\n")
        for i, extra in enumerate((spec.get("ssh_keys_extra") or [])[:MAX_EXTRA_SSH_KEYS], 1)
    ]
    identities = "".join(f" -o IdentityFile={path}" for path in more_keys)
    # Zuerst die Variablen aus dem Environment, danach die von Tachyon: bei gleichem Namen gewinnt immer Tachyon
    env = user_env
    env.update(_base_env(work))
    env.update(
        {
            "ANSIBLE_NOCOLOR": "1",
            "ANSIBLE_FORCE_COLOR": "0",
            "ANSIBLE_HOST_KEY_CHECKING": "True",
            "ANSIBLE_SSH_COMMON_ARGS": f"-o UserKnownHostsFile={known} -o StrictHostKeyChecking=yes{identities}",
            "ANSIBLE_RETRY_FILES_ENABLED": "False",
            # Kann das Inventory nicht gelesen werden (z. B. Proxmox/Azure nicht erreichbar): Job schlägt fehl,
            # statt ohne Hosts «erfolgreich» zu enden
            "ANSIBLE_INVENTORY_UNPARSED_FAILED": "True",
            "ANSIBLE_INVENTORY_ANY_UNPARSED_IS_FAILED": "True",
            "ANSIBLE_LOCAL_TEMP": str(work / "tmp" / "ansible"),
            "PYTHONUNBUFFERED": "1",
            "PYTHONWARNINGS": "ignore",
            # Abhängigkeiten aus requirements.yml landen im Arbeitsordner dieses Jobs und verschwinden mit ihm
            # Danach die Collections aus dem Runner-Image (z. B. für dynamische Inventories)
            "ANSIBLE_COLLECTIONS_PATH": os.pathsep.join(collections_path(work, repo_dir)),
            "ANSIBLE_ROLES_PATH": os.pathsep.join(roles_path(work, repo_dir)),
        }
    )
    env.update(inv_env)
    if not adhoc:
        # Eigene Callbacks schreiben Dateien, die nach dem Lauf an Tachyon gemeldet werden: Update-Stand und Facts
        env.update(
            callback_env(env, repo_dir, ["tachyon_patch", *(["tachyon_facts"] if spec.get("store_facts") else [])])
        )
        env["TACHYON_PATCH_FILE"] = str(work / "patch.json")
        if spec.get("store_facts"):
            env["TACHYON_FACTS_FILE"] = str(work / "facts.json")
    return cmd, env


def callback_env(env: dict, repo_dir: Path, names: list[str]) -> dict:
    """Eigene Callbacks einschalten, ohne die des Repositorys auszuschalten: die Umgebungsvariable hätte sonst
    Vorrang vor callbacks_enabled in seiner ansible.cfg"""
    import configparser

    parser = configparser.ConfigParser(interpolation=None, strict=False)
    try:
        parser.read(repo_dir / "ansible.cfg", encoding="utf-8")
    except (configparser.Error, OSError, UnicodeDecodeError):
        parser = configparser.ConfigParser()
    enabled = env.get("ANSIBLE_CALLBACKS_ENABLED") or parser.get("defaults", "callbacks_enabled", fallback="")
    own = str(Path(__file__).resolve().parent / "callbacks")
    # Nur Ordner innerhalb des Repositorys, wie bei Rollen und Collections
    paths = _repo_search_paths(Path(own), repo_dir, "callback_plugins", ("callback_plugins",))
    listed = [x.strip() for x in enabled.split(",") if x.strip()]
    return {
        "ANSIBLE_CALLBACK_PLUGINS": os.pathsep.join(paths),
        "ANSIBLE_CALLBACKS_ENABLED": ",".join([*names, *(x for x in listed if x not in names)]),
    }


def _repo_search_paths(first: Path, repo_dir: Path, folder: str, cfg_keys: tuple[str, ...]) -> list[str]:
    """first, dann <folder>/ oben im Repository, dann die Pfade aus der ansible.cfg des Repositorys.
    Tachyon setzt die Umgebungsvariable, und die hat Vorrang vor ansible.cfg: ohne diese Liste fände Ansible
    Rollen und Collections im Repository nicht mehr. Nur Ordner innerhalb des Repositorys"""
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
    """Collections aus requirements.yml, aus dem Repository und zuletzt die des Runner-Images"""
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
        # Rohwerte maskieren, bevor JSON Umlaute, «"» oder «\» escaped (sonst findet der Masker sie nicht);
        # zusätzlich die fertige Zeile, falls ein Secret über mehrere Werte verteilt ist
        facts = _mask_tree(data[host], mask)
        line = json.dumps({"host": mask(host), "facts": facts}, separators=(",", ":"), default=str)
        if isinstance(facts, dict) and len(host) <= 255 and len(line) <= FACTS_MAX_BYTES:
            emit("F", mask(line))


PATCH_FIELDS = {"patched": bool, "failed": bool, "reboot": bool, "count": int, "errors": int}


def report_patches(work: Path, mask, emit) -> None:
    """Update-Stand pro Host, nur Wahrheitswerte und Zahlen (siehe callbacks/tachyon_patch.py)"""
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
# Erlaubte Inventory-Plugins: Dateiname (das Plugin erkennt seine Datei an der Endung) und Umgebungsvariablen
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
    """Konfigurationsdatei für das Inventory-Plugin schreiben; Zugangsdaten nur als Umgebungsvariablen"""
    plugin = inv.get("plugin")
    if plugin not in PLUGINS:
        raise RunnerError(t("Inventory-Plugin nicht erlaubt: {plugin}", plugin=plugin))
    filename, names = PLUGINS[plugin]
    content = inv.get("content") or ""
    # Ohne YAML-Bibliothek (nur Standardbibliothek): die Zeile «plugin: …» muss genau dieses Plugin nennen
    named = re.findall(r"^plugin:\s*['\"]?([\w.]+)['\"]?\s*$", content, re.MULTILINE)
    if named != [plugin]:
        raise RunnerError(t("Die Konfiguration passt nicht zum Inventory-Plugin"))
    env = inv.get("env") or {}
    if not isinstance(env, dict) or set(env) - names:
        raise RunnerError(t("Ungültige Zugangsdaten für das Inventory-Plugin"))
    for name, value in env.items():
        if not isinstance(value, str) or any(c in value for c in "\r\n\0"):
            raise RunnerError(f"Ungültiger Wert für {name}")
    return _write(work / filename, content), dict(env)


COMBINED_MAX_PARTS = 20


def combined_inventory(inv: dict, work: Path) -> tuple[list[Path], dict]:
    """Mehrere Inventories als mehrere -i; jede Quelle in einem eigenen Ordner"""
    parts = inv.get("parts")
    if not isinstance(parts, list) or not parts or len(parts) > COMBINED_MAX_PARTS:
        raise RunnerError(t("Kombiniertes Inventory ohne Quellen"))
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
                    raise RunnerError(t("Zwei dynamische Quellen derselben Art mit verschiedenen Zugangsdaten"))
                env[k] = v
            paths.append(path)
        else:
            raise RunnerError(t("Kombiniertes Inventory: nur statische und dynamische Quellen"))
    return paths, env


def _list_hosts(pattern: str, inv_args: list[str], env: dict, cwd: Path, timeout: int) -> set[str]:
    cmd = ["ansible", pattern, *inv_args, "--list-hosts"]
    out = subprocess.run(  # noqa: S603 - feste Argumente, Muster geprüft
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
    """Filter des kombinierten Inventories und Limit des Jobs als Schnittmenge, als Host-Liste für --limit @Datei"""
    inv = spec["inventory"]
    pattern = inv.get("pattern") or ""
    if not ADHOC_PATTERN.fullmatch(pattern) or pattern.startswith("-"):
        raise RunnerError(t("Ungültiger Filter im kombinierten Inventory"))
    inv_args = _inv_args([cmd[i + 1] for i, a in enumerate(cmd[:-1]) if a == "-i"])
    hosts = _list_hosts(pattern, inv_args, env, cwd, 120)
    limit = spec.get("limit") if not spec.get("adhoc") else (spec["adhoc"].get("pattern") or "all")
    if limit and hosts:
        if not ADHOC_PATTERN.fullmatch(limit) or limit.startswith("-"):
            raise RunnerError(t("Ungültiges Limit"))
        hosts &= _list_hosts(limit, inv_args, env, cwd, 120)
    if not hosts:
        raise RunnerError(t("Keine Hosts: Filter des kombinierten Inventories und Limit treffen keinen Host"))
    target = _write(work / "limit.txt", "\n".join(sorted(hosts)) + "\n")
    return [*cmd, "--limit", "@" + str(target)]


# Abhängigkeiten aus dem Repository: Collections und Rollen von Galaxy oder Git
REQUIREMENTS = (
    ("collections/requirements.yml", ["ansible-galaxy", "collection", "install", "-r"]),
    ("roles/requirements.yml", ["ansible-galaxy", "role", "install", "-r"]),
    ("requirements.yml", ["ansible-galaxy", "install", "-r"]),
)


def requirement_commands(repo_dir: Path) -> list[tuple[str, list[str]]]:
    out = []
    for rel, base in REQUIREMENTS:
        if (repo_dir / rel).is_file():
            path = _inside(repo_dir, rel)  # auch über Symlinks nie aus dem Repository hinaus
            out.append((rel, [*base, str(path)]))
    return out


GALAXY_TIMEOUT = 120
GALAXY_ATTEMPTS = 3
GALAXY_RETRY_WAIT = 10
GALAXY_URL = re.compile(r"^https://[^\s/?#@]+(/\S*)?$")


def galaxy_env(galaxy) -> dict:
    """Eigener Galaxy-Server oder Automation Hub mit Token zuerst, danach das öffentliche Galaxy"""
    if not galaxy:
        return {}
    url, auth_url, token = galaxy.get("url", ""), galaxy.get("auth_url", ""), galaxy.get("token", "")
    if not GALAXY_URL.fullmatch(url) or (auth_url and not GALAXY_URL.fullmatch(auth_url)):
        raise RunnerError(t("Ungültige URL im Galaxy-Credential"))
    if not token or any(c in token for c in "\r\n\0"):
        raise RunnerError(t("Ungültiges Token im Galaxy-Credential"))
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
    """Installiert vor dem Playbook, was die Requirements-Dateien verlangen. 0 = alles gut"""
    # Das Token nur für ansible-galaxy, nicht für das Playbook. Galaxy antwortet manchmal langsam: längere Frist
    env = {"ANSIBLE_GALAXY_SERVER_TIMEOUT": str(GALAXY_TIMEOUT), **env, **galaxy_env(galaxy)}
    for rel, cmd in requirement_commands(repo_dir):
        emit("L", t("[Tachyon] Installiere Abhängigkeiten aus {path}", path=rel))
        for attempt in range(1, GALAXY_ATTEMPTS + 1):
            remaining = int(deadline - time.monotonic())
            if remaining <= 0:
                emit("E", t("Zeitüberschreitung beim Installieren der Abhängigkeiten"))
                return 124
            code = stream(cmd, env, repo_dir, remaining, mask, emit)
            if code == 0 or attempt == GALAXY_ATTEMPTS:
                break
            # Meist ein Netzwerkfehler oder eine Zeitüberschreitung bei Galaxy: kurz warten, dann neu versuchen
            emit(
                "L",
                f"[Tachyon] Fehlgeschlagen (Exit {code}), neuer Versuch {attempt + 1}/{GALAXY_ATTEMPTS} "
                f"in {GALAXY_RETRY_WAIT} s",
            )
            time.sleep(GALAXY_RETRY_WAIT)
        if code != 0:
            emit(
                "E", t("Abhängigkeiten aus {path} konnten nicht installiert werden (Exit {code})", path=rel, code=code)
            )
            return code
    return 0


def cached_requirements(spec, repo_dir: Path, work: Path, env: dict, deadline: float, mask, emit) -> int:
    """requirements.yml installieren oder aus dem geprüften Cache des Projekts holen"""
    from runner import reqcache

    cache = spec.get("requirements_cache")
    rels = [rel for rel, _cmd in requirement_commands(repo_dir)]
    if not cache or not rels:
        return install_requirements(repo_dir, env, deadline, mask, emit, spec.get("galaxy"))
    cache_dir = Path(cache["dir"])
    key = reqcache.cache_key(cache["scope"], repo_dir, rels, (spec.get("galaxy") or {}).get("url", ""))
    trusted = cache.get("trusted") or {}
    if reqcache.load(cache_dir, key, trusted.get(key, ""), work):
        emit("L", t("[Tachyon] Abhängigkeiten aus dem Cache des Projekts (geprüft), keine neue Installation"))
        return 0
    code = install_requirements(repo_dir, env, deadline, mask, emit, spec.get("galaxy"))
    if code == 0:
        try:
            digest = reqcache.store(work, cache_dir, key)
            reqcache.prune(cache_dir, set(trusted) | {key}, float(cache.get("max_age", 86400)), time.time())
            emit("Q", f"{key} {digest}")
        except (OSError, ValueError) as exc:
            # Ein voller oder fehlender Cache oder ungewöhnliche Dateien dürfen den Job nicht stoppen
            reason = exc.strerror if isinstance(exc, OSError) and exc.strerror else exc
            emit("L", mask(t("[Tachyon] Cache nicht geschrieben: {reason}", reason=t(str(reason)))))
    return code


WINDOWS_COLLECTION = "collections:\n  - name: ansible.windows\n"


def windows_modules(spec, repo_dir: Path, work: Path, env: dict, deadline: float, mask, emit) -> int:
    """Ad-hoc-Module win_… stehen in der Collection ansible.windows. Fehlt sie im Runner und im Repository, wird sie
    wie eine Abhängigkeit installiert und im Cache des Projekts behalten"""
    if not spec["adhoc"]["module"].startswith(("win_", "ansible.windows.")):
        return 0
    if any((Path(p) / "ansible_collections/ansible/windows").is_dir() for p in collections_path(work, repo_dir)):
        return 0
    wanted = work / "windows"
    (wanted / "collections").mkdir(parents=True)
    _write(wanted / "collections/requirements.yml", WINDOWS_COLLECTION)
    return cached_requirements(spec, wanted, work, env, deadline, mask, emit)


def stream(cmd, env, cwd, timeout, mask, emit) -> int:
    proc = subprocess.Popen(  # noqa: S603 (Befehl aus festen Teilen, keine Shell)
        cmd, env=env, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, start_new_session=True
    )

    def stop(*_):
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            time.sleep(2)
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        emit("E", t("Lauf abgebrochen"))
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
            emit("E", t("Zeitüberschreitung nach {seconds} Sekunden", seconds=timeout))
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
    """ansible-lint mit denselben Suchpfaden wie ein Job; Einstellungen aus dem Repository (.ansible-lint) gelten"""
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
    """Ohne Arbeitsordner des Runners; die lange Liste der Suchpfade bei fehlenden Rollen hilft niemandem"""
    short = (rule.get("shortDescription") or {}).get("text", "").rstrip(".")
    where = text.removeprefix("Task/Handler: ")
    if short and (where != text or len(text) < 25) and text not in short:
        text = f"{short}: {where}"  # sonst stünde dort nur der Name des Tasks
    elif text in short:
        text = short
    text = re.sub(r" was not found in: .*", " was not found", text, flags=re.DOTALL)
    return text.replace(f"{repo_dir}/", "").replace(f"{work}/", "")[:300]


def report_lint(work: Path, repo_dir: Path, code: int, mask, emit) -> int:
    """Befunde einzeln melden (N). Befunde sind kein Fehler des Jobs: 0, wenn ansible-lint durchgelaufen ist"""
    path = work / "lint.sarif"
    if code == 5:  # keine prüfbaren Dateien im Repository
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
            # Alle Befunde ausser Hinweisen haben «error»; der Schweregrad der Regel ist aussagekräftiger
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
        # Die Textausgabe von ansible-lint nennt nur die Regel: hier mit Erklärung, zusätzlich als Daten
        emit("L", mask(f"{item['path']}:{item['line']}: {item['rule']}: {item['text']}".replace("\n", " ")))
        emit("N", mask(json.dumps(item, separators=(",", ":"))))
    return 0


def _soft(emit):
    """Fehler beim Installieren der Abhängigkeiten nur in die Ausgabe: geprüft wird trotzdem"""
    return lambda kind, text: emit("L", f"[Tachyon] {text}") if kind == "E" else emit(kind, text)


def run(spec: dict, out=sys.stdout) -> int:
    """Wie _run, aber jeder unerwartete Fehler endet mit einer lesbaren E-Zeile statt mit einem Traceback,
    den der Executor nicht anzeigen kann"""
    try:
        return _run(spec, out)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001 - letzter Schutz, damit der Lauf einen Grund anzeigt
        try:
            mask = _masker(spec)
        except Exception:  # noqa: BLE001
            mask = None
        text = t("Interner Fehler im Runner: {error}", error=f"{type(exc).__name__}: {exc}")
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
                # Ad-hoc mit statischem Inventory: kein Repository nötig
                repo_dir = work / "repo"
                repo_dir.mkdir()
            if not spec.get("lint"):
                check_plain_vault_files(repo_dir)
            mask.add(vault_secrets(repo_dir, work, spec.get("vault_password") or ""))
            cmd, env = lint_command(work, repo_dir) if spec.get("lint") else build_command(spec, work, repo_dir)
            galaxy_env(spec.get("galaxy"))  # Galaxy-Credential früh prüfen, verwendet wird es erst unten
        except RunnerError as exc:
            emit("E", str(exc))
            emit("X", str(RUNNER_ERROR))
            return RUNNER_ERROR
        except OSError as exc:
            emit(
                "E",
                mask(t("Vorbereitung fehlgeschlagen: {error} ({file})", error=exc.strerror or exc, file=exc.filename)),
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
            # Ab hier läuft Code aus dem Repository; er kann auf stdout schreiben. Der Executor nimmt
            # Steuerzeilen wie C und Q nur vor dieser Marke an
            emit("P", "")
            raw: list[str] = []
            # ansible-lint nennt in seiner Ausgabe nur Regel und Ort; report_lint schreibt sie lesbar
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
            # z. B. ansible-playbook fehlt im Image: lesbar melden statt still abzubrechen
            emit("E", mask(t("{cmd} konnte nicht gestartet werden: {error}", cmd=cmd[0], error=exc.strerror or exc)))
            emit("X", str(RUNNER_ERROR))
            return RUNNER_ERROR
        emit("X", str(code))
        return code


def main(argv=None) -> None:
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "--spec-file":
        # Im Kubernetes-Pod: Spezifikation aus dem schreibgeschützten Secret-Volume
        spec = json.loads(Path(argv[1]).read_text(encoding="utf-8"))
    else:
        spec = json.loads(sys.stdin.read())
    sys.exit(0 if run(spec) == 0 else 1)


if __name__ == "__main__":
    main()
