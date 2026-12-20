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
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from secrets import token_hex

RECAP = re.compile(
    r"^(?P<host>\S+)\s*:\s*ok=(?P<ok>\d+)\s+changed=(?P<changed>\d+)\s+unreachable=(?P<unreachable>\d+)\s+"
    r"failed=(?P<failed>\d+)(?:\s+skipped=(?P<skipped>\d+))?(?:\s+rescued=(?P<rescued>\d+))?"
    r"(?:\s+ignored=(?P<ignored>\d+))?"
)
# Ergebnis-Zeilen von Ad-hoc-Befehlen, z. B. «web01 | CHANGED | rc=0 >>» oder «web01 | UNREACHABLE! => {»
ADHOC_RESULT = re.compile(r"^(?P<host>[^\s|]+) \| (?P<state>SUCCESS|CHANGED|FAILED!?|UNREACHABLE!)(?: |$)")
ADHOC_MODULE = re.compile(r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*){0,2}$")
ADHOC_PATTERN = re.compile(r"^[A-Za-z0-9_.*:!&,\[\]-]{1,500}$")
ASKPASS = (
    '#!/bin/sh\ncase "$1" in\n'
    "  *[Uu]sername*) printf '%s\\n' \"tachyon\" ;;\n"
    "  *) printf '%s\\n' \"$TACHYON_GIT_TOKEN\" ;;\nesac\n"
)


RUNNER_ERROR = 250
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
ENV_BLOCKED_PREFIXES = ("LD_", "DYLD_", "PYTHON", "GIT_", "SSH_", "TACHYON_", "KUBERNETES_", "LC_")


# «Rolle ausführen»: Pfad zur Rolle im Repository (…/roles/<name>) und Task-Datei ohne Endung (tasks_from)
_SEG = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
ROLE_PATH = re.compile(rf"^(?:(?P<base>(?:{_SEG}/)*)roles/)(?P<name>{_SEG})$")
ROLE_TASKS = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_-]*(?:/[A-Za-z0-9_][A-Za-z0-9_-]*)*$")


class RunnerError(Exception):
    pass


def env_name_problem(name) -> str | None:
    """Grund, warum ein Name nicht als Umgebungsvariable erlaubt ist, sonst None"""
    if not isinstance(name, str) or not ENV_NAME.fullmatch(name):
        return "Name ungültig (Buchstaben, Ziffern, _; nicht mit Ziffer beginnen)"
    upper = name.upper()
    if upper in ENV_BLOCKED or upper.startswith(ENV_BLOCKED_PREFIXES):
        return "von Tachyon festgelegt oder sicherheitsrelevant"
    return None


def _user_env(env) -> dict:
    if not env:
        return {}
    if not isinstance(env, dict):
        raise RunnerError("Ungültige Umgebungsvariablen")
    for name, value in env.items():
        if problem := env_name_problem(name):
            raise RunnerError(f"Umgebungsvariable {name!r} nicht erlaubt: {problem}")
        if not isinstance(value, str) or len(value) > ENV_VALUE_MAX or any(c in value for c in "\r\n\0"):
            raise RunnerError(f"Ungültiger Wert für Umgebungsvariable {name}")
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
        raise RunnerError(f"Ungültiger Pfad: {rel}")
    target = (base / rel).resolve()
    if not str(target).startswith(str(base.resolve()) + os.sep) or not target.is_file():
        raise RunnerError(f"Datei nicht im Repository gefunden: {rel}")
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
        raise RunnerError("Zeitüberschreitung beim Klonen") from exc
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
    return dest, commit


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
            f"Unverschlüsselte Vault-Datei im Repository: {', '.join(sorted(plain))}. "
            f"Verschlüssele sie mit «ansible-vault encrypt {first}» und committe neu. "
            "Der Klartext bleibt in der Git-Historie, rotiere die betroffenen Secrets"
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


def unsafe_yaml(values: dict) -> str:
    """Survey-Antworten als YAML-Datei mit !unsafe, damit Ansible darin kein Jinja ausführt"""
    lines = []
    for key, value in values.items():
        if not VAR_NAME.match(str(key)) or str(key).lower().startswith("ansible_"):
            raise ValueError(f"ungültiger Variablenname: {key!r}")
        if isinstance(value, list):
            lines.append(f"{key}: [" + ", ".join(_unsafe_scalar(v) for v in value) + "]")
        else:
            lines.append(f"{key}: {_unsafe_scalar(value)}")
    return "\n".join(lines) + "\n"


def _options(spec) -> list[str]:
    """Zusatzoptionen des Job-Templates, jede einzeln geprüft (Werte kommen nie in eine Shell)"""
    out = []
    if spec.get("skip_tags"):
        if not TAGS.fullmatch(spec["skip_tags"]):
            raise RunnerError("Ungültige Skip-Tags")
        out += ["--skip-tags", spec["skip_tags"]]
    if spec.get("become"):
        out.append("--become")
    if spec.get("become_user"):
        if not REMOTE_USER.fullmatch(spec["become_user"]):
            raise RunnerError("Ungültiger become-Benutzer")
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
        raise RunnerError("Ungültige Angabe der Rolle")
    m = ROLE_PATH.fullmatch(spec_role["path"])
    tasks = spec_role.get("tasks")
    if not m or ".." in spec_role["path"].split("/"):
        raise RunnerError(f"Ungültiger Pfad zur Rolle: {spec_role['path']}")
    if not isinstance(tasks, str) or not ROLE_TASKS.fullmatch(tasks):
        raise RunnerError("Ungültige Task-Datei der Rolle")
    found = None
    for suffix in (".yml", ".yaml"):
        try:
            found = _inside(repo_dir, f"{spec_role['path']}/tasks/{tasks}{suffix}")
            break
        except RunnerError:
            continue
    if found is None:
        raise RunnerError(f"Task-Datei {spec_role['path']}/tasks/{tasks}.yml nicht im Repository gefunden")
    base = (repo_dir / m.group("base")).resolve() if m.group("base") else repo_dir.resolve()
    play = [
        {
            "name": f"Tachyon: Rolle {m.group('name')} ({tasks})",
            "hosts": "all",
            "tasks": [
                {
                    "name": f"Rolle {m.group('name')}, Tasks aus {tasks}",
                    "ansible.builtin.include_role": {"name": m.group("name"), "tasks_from": tasks},
                    # Damit --tags/--skip-tags auf die Tasks der Rolle wirken und nicht das include selbst ausfiltern
                    "tags": ["always"],
                }
            ],
        }
    ]
    return _write(base / f".tachyon-role-{token_hex(8)}.yml", json.dumps(play, indent=2))


def adhoc_command(adhoc: dict, inv_path: Path) -> list[str]:
    """«ansible <muster> -m <modul> -a <argumente>»; Modul und Muster sind geprüft, Argumente ohne Jinja"""
    module, pattern, args = adhoc.get("module", ""), adhoc.get("pattern", "") or "all", adhoc.get("args", "")
    allowed = adhoc.get("allowed_modules") or []
    if not ADHOC_MODULE.fullmatch(module) or module not in allowed:
        raise RunnerError(f"Modul nicht erlaubt: {module}")
    if not ADHOC_PATTERN.fullmatch(pattern) or pattern.startswith("-"):
        raise RunnerError("Ungültiges Host-Muster")
    if not isinstance(args, str) or len(args) > 4000 or any(d in args for d in ("{{", "{%", "{#")) or "\0" in args:
        raise RunnerError("Ungültige Modul-Argumente")
    cmd = ["ansible", pattern, "-i", str(inv_path), "-m", module]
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
    else:
        inv_path = _inside(repo_dir, inv["path"])
    known = _write(work / "known_hosts", (spec.get("known_hosts") or "") + "\n")
    cmd = adhoc_command(adhoc, inv_path) if adhoc else ["ansible-playbook", "-i", str(inv_path), str(playbook)]
    if spec.get("check"):
        cmd += ["--check", "--diff"]
    if spec.get("limit") and not adhoc:
        cmd += ["--limit", spec["limit"]]
    if spec.get("tags") and not adhoc:
        cmd += ["--tags", spec["tags"]]
    cmd += _options(spec)
    if spec.get("extra_vars"):
        cmd += ["-e", "@" + str(_write(work / "extra_vars.json", json.dumps(spec["extra_vars"])))]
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
            raise RunnerError("Ungültiger SSH-Benutzer im Credential")
        # Als Extra-Var: hat Vorrang vor ansible_user im Inventory (-u würde verlieren)
        user_vars = _write(work / "remote_user.json", json.dumps({"ansible_user": spec["remote_user"]}))
        cmd += ["-e", "@" + str(user_vars)]
    if spec.get("ssh_key"):
        key = spec["ssh_key"].strip() + "\n"
        cmd += ["--private-key", str(_write(work / "host_key", key))]
    # Zuerst die Variablen aus dem Environment, danach die von Tachyon: bei gleichem Namen gewinnt immer Tachyon
    env = user_env
    env.update(_base_env(work))
    env.update(
        {
            "ANSIBLE_NOCOLOR": "1",
            "ANSIBLE_FORCE_COLOR": "0",
            "ANSIBLE_HOST_KEY_CHECKING": "True",
            "ANSIBLE_SSH_COMMON_ARGS": f"-o UserKnownHostsFile={known} -o StrictHostKeyChecking=yes",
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
            "ANSIBLE_COLLECTIONS_PATH": os.pathsep.join([str(work / "collections"), SYSTEM_COLLECTIONS]),
            "ANSIBLE_ROLES_PATH": str(work / "roles"),
        }
    )
    env.update(inv_env)
    if spec.get("store_facts") and not adhoc:
        # Facts pro Host als JSON-Datei; nach dem Lauf an Tachyon gemeldet (Hosts-Ansicht)
        env.update(
            {
                "ANSIBLE_CALLBACK_PLUGINS": str(Path(__file__).resolve().parent / "callbacks"),
                "ANSIBLE_CALLBACKS_ENABLED": "tachyon_facts",
                "TACHYON_FACTS_FILE": str(work / "facts.json"),
            }
        )
    return cmd, env


FACTS_MAX_HOSTS = 1000
FACTS_MAX_BYTES = 512 * 1024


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
        facts = data[host]
        line = json.dumps({"host": host, "facts": facts}, separators=(",", ":"), default=str)
        if isinstance(facts, dict) and len(host) <= 255 and len(line) <= FACTS_MAX_BYTES:
            emit("F", mask(line))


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
        raise RunnerError(f"Inventory-Plugin nicht erlaubt: {plugin}")
    filename, names = PLUGINS[plugin]
    content = inv.get("content") or ""
    # Ohne YAML-Bibliothek (nur Standardbibliothek): die Zeile «plugin: …» muss genau dieses Plugin nennen
    named = re.findall(r"^plugin:\s*['\"]?([\w.]+)['\"]?\s*$", content, re.MULTILINE)
    if named != [plugin]:
        raise RunnerError("Die Konfiguration passt nicht zum Inventory-Plugin")
    env = inv.get("env") or {}
    if not isinstance(env, dict) or set(env) - names:
        raise RunnerError("Ungültige Zugangsdaten für das Inventory-Plugin")
    for name, value in env.items():
        if not isinstance(value, str) or any(c in value for c in "\r\n\0"):
            raise RunnerError(f"Ungültiger Wert für {name}")
    return _write(work / filename, content), dict(env)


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
        raise RunnerError("Ungültige URL im Galaxy-Credential")
    if not token or any(c in token for c in "\r\n\0"):
        raise RunnerError("Ungültiges Token im Galaxy-Credential")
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
        emit("L", f"[Tachyon] Installiere Abhängigkeiten aus {rel}")
        for attempt in range(1, GALAXY_ATTEMPTS + 1):
            remaining = int(deadline - time.monotonic())
            if remaining <= 0:
                emit("E", "Zeitüberschreitung beim Installieren der Abhängigkeiten")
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
            emit("E", f"Abhängigkeiten aus {rel} konnten nicht installiert werden (Exit {code})")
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
        emit("L", "[Tachyon] Abhängigkeiten aus dem Cache des Projekts (geprüft), keine neue Installation")
        return 0
    code = install_requirements(repo_dir, env, deadline, mask, emit, spec.get("galaxy"))
    if code == 0:
        try:
            digest = reqcache.store(work, cache_dir, key)
            reqcache.prune(cache_dir, set(trusted) | {key}, float(cache.get("max_age", 86400)), time.time())
            emit("Q", f"{key} {digest}")
        except OSError as exc:
            # Ein voller oder fehlender Cache darf den Job nicht stoppen
            emit("L", mask(f"[Tachyon] Cache nicht geschrieben: {exc.strerror or exc}"))
    return code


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
        emit("E", "Lauf abgebrochen")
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
            emit("E", f"Zeitüberschreitung nach {timeout} Sekunden")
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


def run(spec: dict, out=sys.stdout) -> int:
    def emit(kind, text):
        out.write(f"{kind}|{text}\n")
        out.flush()

    secrets = [
        (spec.get("repo") or {}).get("token"),
        (spec.get("repo") or {}).get("ssh_key"),
        spec.get("ssh_key"),
        spec.get("vault_password"),
        spec.get("become_password"),
        *((spec.get("inventory") or {}).get("secrets") or []),
        (spec.get("galaxy") or {}).get("token"),
    ]
    mask = Masker([s for s in secrets if s])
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
            check_plain_vault_files(repo_dir)
            mask.add(vault_secrets(repo_dir, work, spec.get("vault_password") or ""))
            cmd, env = build_command(spec, work, repo_dir)
            galaxy_env(spec.get("galaxy"))  # Galaxy-Credential früh prüfen, verwendet wird es erst unten
        except RunnerError as exc:
            emit("E", str(exc))
            emit("X", str(RUNNER_ERROR))
            return RUNNER_ERROR
        except OSError as exc:
            emit("E", mask(f"Vorbereitung fehlgeschlagen: {exc.strerror or exc} ({exc.filename})"))
            emit("X", str(RUNNER_ERROR))
            return RUNNER_ERROR
        timeout = int(spec.get("timeout", 3600))
        deadline = time.monotonic() + timeout
        try:
            if spec.get("install_requirements", True) and not spec.get("adhoc"):
                code = cached_requirements(spec, repo_dir, work, env, deadline, mask, emit)
                if code != 0:
                    emit("X", str(code))
                    return code
            code = stream(cmd, env, repo_dir, max(1, int(deadline - time.monotonic())), mask, emit)
            if spec.get("store_facts"):
                report_facts(work, mask, emit)
        except OSError as exc:
            # z. B. ansible-playbook fehlt im Image: lesbar melden statt still abzubrechen
            emit("E", mask(f"{cmd[0]} konnte nicht gestartet werden: {exc.strerror or exc}"))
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
