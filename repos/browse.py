"""Struktur eines Repositorys verstehen, ohne etwas auszuführen

Erkennt Playbooks, Rollen, Collections, Inventories, requirements.yml und ansible.cfg und prüft, ob jede Rolle,
die ein Playbook verwendet, beim Job gefunden wird. Die Suchreihenfolge ist dieselbe wie im Runner
(runner/job.py: roles_path, collections_path).
"""

import configparser
import posixpath
import re
from dataclasses import dataclass, field

import yaml
from django.utils.translation import gettext as _

from runner.job import ROLE_PATH
from tachyon import safeyaml

SKIP_DIRS = (".git/", ".github/", ".gitlab/", "node_modules/")
PLAY_KEYS = {"hosts", "import_playbook", "ansible.builtin.import_playbook"}
ROLE_ACTIONS = {
    "include_role", "import_role", "ansible.builtin.include_role", "ansible.builtin.import_role",
    "ansible.legacy.include_role", "ansible.legacy.import_role",
}  # fmt: skip
TASK_LISTS = ("tasks", "pre_tasks", "post_tasks", "handlers", "block", "rescue", "always")
# Diese Einstellungen in ansible.cfg setzt Tachyon selbst (Sicherheit, Isolation)
CFG_OVERRIDDEN = {
    "host_key_checking", "ssh_args", "ssh_common_args", "retry_files_enabled", "local_tmp", "remote_tmp",
    "nocolor", "force_color", "inventory",
}  # fmt: skip
VAULT_HEADER = "$ANSIBLE_VAULT;"


@dataclass
class Finding:
    level: str  # ok, warn, error
    text: str
    path: str = ""


@dataclass
class Analysis:
    commit: str
    files: list
    tree: list
    playbooks: list = field(default_factory=list)
    roles: list = field(default_factory=list)
    collections: list = field(default_factory=list)
    inventories: list = field(default_factory=list)
    requirements: list = field(default_factory=list)
    vars_dirs: list = field(default_factory=list)
    vault_files: list = field(default_factory=list)
    cfg: dict = field(default_factory=dict)
    roles_search: list = field(default_factory=list)
    collections_search: list = field(default_factory=list)
    findings: list = field(default_factory=list)
    truncated: bool = False
    # find_role(name, ordner_des_playbooks): wo Ansible diese Rolle findet, siehe _resolve_role
    find_role: object = field(default=None, repr=False, compare=False)

    @property
    def problems(self) -> int:
        return sum(1 for f in self.findings if f.level != "ok")


def _skip(path: str) -> bool:
    return path.startswith(SKIP_DIRS) or "/.git/" in path


def _load(text: str):
    try:
        return safeyaml.safe_load(text)
    except yaml.YAMLError:
        return None


def build_tree(files: list[tuple[str, int]]) -> list:
    """Verschachtelte Liste für die Anzeige: Ordner zuerst, dann Dateien, jeweils alphabetisch"""
    root: dict = {}
    for path, size in files:
        node = root
        parts = path.split("/")
        for part in parts[:-1]:
            node = node.setdefault(part + "/", {})
        node[parts[-1]] = (path, size)

    def walk(node: dict, prefix: str) -> list:
        dirs = sorted((k for k in node if k.endswith("/")), key=str.lower)
        names = sorted((k for k in node if not k.endswith("/")), key=str.lower)
        out = [
            {"name": d[:-1], "path": prefix + d[:-1], "dir": True, "children": walk(node[d], prefix + d)} for d in dirs
        ]
        out += [{"name": n, "path": node[n][0], "dir": False, "size": node[n][1]} for n in names]
        return out

    return walk(root, "")


def _dirs(files) -> set[str]:
    out = set()
    for path, _size in files:
        parts = path.split("/")[:-1]
        for i in range(1, len(parts) + 1):
            out.add("/".join(parts[:i]))
    return out


def _cfg_paths(raw: str) -> tuple[list[str], list[str]]:
    """(im Repository, ignoriert) wie runner.job._repo_search_paths"""
    inside, ignored = [], []
    for part in raw.replace(",", ":").split(":"):
        part = part.strip()
        if not part:
            continue
        if part.startswith(("~", "/", "$")):
            ignored.append(part)
            continue
        norm = posixpath.normpath(part)
        if norm == ".." or norm.startswith("../"):
            ignored.append(part)
        else:
            inside.append("" if norm == "." else norm)
    return inside, ignored


def _role_refs(data) -> list[str]:
    """Rollennamen aus Plays: roles:, include_role/import_role in allen Task-Listen"""
    refs: list[str] = []

    def tasks(items):
        if not isinstance(items, list):
            return
        for task in items:
            if not isinstance(task, dict):
                continue
            for key in ROLE_ACTIONS:
                if key in task:
                    val = task[key]
                    name = val.get("name") if isinstance(val, dict) else None
                    if isinstance(name, str):
                        refs.append(name)
            for key in TASK_LISTS:
                tasks(task.get(key))

    if not isinstance(data, list):
        return refs
    for play in data:
        if not isinstance(play, dict):
            continue
        for item in play.get("roles") or []:
            if isinstance(item, str):
                refs.append(item)
            elif isinstance(item, dict):
                name = item.get("role") or item.get("name")
                if isinstance(name, str):
                    refs.append(name)
        for key in TASK_LISTS:
            tasks(play.get(key))
    return refs


def _requirement_names(data) -> tuple[list[str], list[str]]:
    """(Collections, Rollen) aus einer requirements.yml"""
    cols, roles = [], []

    def name_of(item, key):
        if isinstance(item, str):
            return item
        if isinstance(item, dict):
            return item.get("name") or item.get(key) or ""
        return ""

    if isinstance(data, list):  # alte Form: nur Rollen
        roles = [name_of(i, "src") for i in data]
    elif isinstance(data, dict):
        cols = [name_of(i, "name") for i in data.get("collections") or []]
        roles = [name_of(i, "src") for i in data.get("roles") or []]
    return [c for c in cols if c], [r for r in roles if r]


def analyze(snap: dict) -> Analysis:
    files = [(p, s) for p, s in snap["files"] if not _skip(p)]
    texts = snap["texts"]
    paths = {p for p, _s in files}
    dirs = _dirs(files)
    a = Analysis(commit=snap["commit"], files=files, tree=build_tree(files), truncated=snap.get("truncated", False))

    # ansible.cfg: nur die im Hauptordner gilt
    roles_cfg, cols_cfg = [], []
    if "ansible.cfg" in texts:
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read_string(texts["ansible.cfg"])
            defaults = dict(parser.items("defaults")) if parser.has_section("defaults") else {}
        except configparser.Error as exc:
            defaults = {}
            a.findings.append(Finding("error", _("ansible.cfg ist ungültig: %(e)s") % {"e": exc}, "ansible.cfg"))
        roles_cfg, ignored_r = _cfg_paths(defaults.get("roles_path", ""))
        raw_cols = defaults.get("collections_path", "") or defaults.get("collections_paths", "")
        cols_cfg, ignored_c = _cfg_paths(raw_cols)
        a.cfg = {"settings": sorted(defaults.items()), "overridden": sorted(k for k in defaults if k in CFG_OVERRIDDEN)}
        for p in roles_cfg:
            if p and p not in dirs:
                text = _("Den Ordner %(p)s aus roles_path gibt es im Repository nicht")
                a.findings.append(Finding("warn", text % {"p": p}, "ansible.cfg"))
        for p in ignored_r + ignored_c:
            a.findings.append(
                Finding(
                    "warn",
                    _("Pfad %(p)s in ansible.cfg liegt ausserhalb des Repositorys und wird ignoriert") % {"p": p},
                    "ansible.cfg",
                )
            )
        if a.cfg["overridden"]:
            a.findings.append(
                Finding(
                    "warn",
                    _("Diese Einstellungen in ansible.cfg legt Tachyon selbst fest: %(k)s")
                    % {"k": ", ".join(a.cfg["overridden"])},
                    "ansible.cfg",
                )
            )
    for p in sorted(paths):
        if p.endswith("/ansible.cfg"):
            a.findings.append(
                Finding("warn", _("%(p)s wird nicht gelesen: nur die ansible.cfg im Hauptordner gilt") % {"p": p}, p)
            )

    # Submodule und Git LFS: geladen wird nur, was beim Repository eingeschaltet ist
    modules = snap.get("submodules") or []
    loaded = tuple(modules) if snap.get("load_submodules") else ()
    if modules and not loaded:
        a.findings.append(
            Finding(
                "warn",
                _("Git-Submodule werden nicht geladen (beim Repository einschalten): %(m)s")
                % {"m": ", ".join(modules[:5]) + (" …" if len(modules) > 5 else "")},
                ".gitmodules",
            )
        )
    uses_lfs = [
        p for p in sorted(paths) if p.rsplit("/", 1)[-1] == ".gitattributes" and "filter=lfs" in texts.get(p, "")
    ]
    if uses_lfs and not snap.get("load_lfs"):
        a.findings.append(
            Finding("warn", _("Git-LFS-Dateien werden nicht geladen (beim Repository einschalten)"), uses_lfs[0])
        )

    # requirements.yml
    req_cols: list[str] = []
    req_roles: list[str] = []
    for rel in ("requirements.yml", "collections/requirements.yml", "roles/requirements.yml"):
        if rel in texts:
            data = _load(texts[rel])
            cols, roles = _requirement_names(data)
            if rel == "roles/requirements.yml" and isinstance(data, list):
                cols = []
            req_cols += cols
            req_roles += roles
            a.requirements.append({"path": rel, "collections": cols, "roles": roles, "valid": data is not None})
            if data is None:
                a.findings.append(Finding("error", _("%(p)s ist kein gültiges YAML") % {"p": rel}, rel))

    # Suchpfade wie im Runner
    a.roles_search = [_("Rollen aus requirements.yml")] + (["roles/"] if "roles" in dirs else [])
    a.roles_search += [f"{p}/" if p else "./" for p in roles_cfg if p != "roles"]
    a.collections_search = [_("Collections aus requirements.yml")] + (["collections/"] if "collections" in dirs else [])
    a.collections_search += [f"{p}/" if p else "./" for p in cols_cfg if p != "collections"]
    a.collections_search.append(_("Collections des Runner-Images"))

    # Rollen: Ordner mit tasks/, meta/, handlers/ … unterhalb eines Ordners «roles»
    def is_role(d: str) -> bool:
        if loaded and any(d == m or d.startswith(m + "/") for m in loaded):
            return True  # liegt in einem Submodul, das der Job lädt; hier nicht einsehbar
        return any(x in dirs for x in (f"{d}/tasks", f"{d}/meta", f"{d}/handlers", f"{d}/defaults"))

    role_parents = {"roles", *(p for p in roles_cfg if p)}
    role_dirs = {
        d
        for d in dirs
        if is_role(d)
        and "ansible_collections" not in d.split("/")
        and (((m := ROLE_PATH.fullmatch(d)) and m.group("base") is not None) or posixpath.dirname(d) in role_parents)
    }
    a.roles = sorted(role_dirs)

    # Collections im Repository: <pfad>/ansible_collections/<ns>/<name>
    for d in sorted(dirs):
        parts = d.split("/")
        if len(parts) >= 3 and parts[-3] == "ansible_collections":
            a.collections.append({"path": d, "name": f"{parts[-2]}.{parts[-1]}"})
    repo_cols = {c["name"] for c in a.collections}

    def find_role(name: str, base_dir: str) -> dict:
        return _resolve_role(name, base_dir, is_role, roles_cfg, req_roles, req_cols, repo_cols)

    a.find_role = find_role

    # Inventories, group_vars/host_vars, Vault-Dateien
    for p in sorted(paths):
        base = p.rsplit("/", 1)[-1]
        if "/roles/" in f"/{p}" or "ansible_collections/" in p:
            continue
        if base in ("hosts", "hosts.ini", "hosts.yml", "hosts.yaml", "inventory", "inventory.ini", "inventory.yml") or (
            "inventor" in p.lower()
            and base.endswith((".ini", ".yml", ".yaml"))
            and "group_vars" not in p
            and "host_vars" not in p
        ):
            a.inventories.append(p)
        if texts.get(p, "").startswith(VAULT_HEADER):
            a.vault_files.append(p)
    a.vars_dirs = sorted(d for d in dirs if d.rsplit("/", 1)[-1] in ("group_vars", "host_vars"))

    # Playbooks und ihre Rollen prüfen
    for p in sorted(paths):
        if not p.endswith((".yml", ".yaml")) or p not in texts:
            continue
        if any(seg in f"/{p}" for seg in ("/roles/", "/group_vars/", "/host_vars/", "/ansible_collections/")):
            continue
        if p.rsplit("/", 1)[-1] in ("requirements.yml", "galaxy.yml") or p.startswith((".github/", ".gitlab-ci")):
            continue
        data = _load(texts[p])
        if not (isinstance(data, list) and data and all(isinstance(x, dict) and PLAY_KEYS & set(x) for x in data)):
            continue
        base_dir = posixpath.dirname(p)
        refs = []
        for name in dict.fromkeys(_role_refs(data)):
            refs.append({"name": name, **find_role(name, base_dir)})
        a.playbooks.append({"path": p, "roles": refs})
        for ref in refs:
            if ref["state"] == "missing":
                a.findings.append(
                    Finding(
                        "error", _("Rolle %(r)s aus %(p)s wird beim Job nicht gefunden") % {"r": ref["name"], "p": p}, p
                    )
                )
            elif ref["state"] == "image":
                a.findings.append(
                    Finding(
                        "warn",
                        _("Collection für %(r)s steht nicht in requirements.yml: muss im Runner-Image sein")
                        % {"r": ref["name"]},
                        p,
                    )
                )
    _duplicates(a, texts)
    _unused_group_vars(a, texts)
    if not a.playbooks:
        a.findings.append(
            Finding("warn", _("Kein Playbook gefunden (YAML-Datei mit einer Liste von Plays mit hosts:)"))
        )
    if not a.findings:
        a.findings.append(Finding("ok", _("Alles gefunden: jede Rolle, die ein Playbook verwendet, ist erreichbar")))
    return a


# Module, die fast überall vorkommen: gleiche davon sagen nichts über doppelten Code
COMMON_MODULES = {
    "apt", "assert", "async_status", "blockinfile", "command", "copy", "debug", "dnf", "dnf5", "fail", "fetch",
    "file", "find", "gather_facts", "get_url", "group", "import_playbook", "import_role", "import_tasks",
    "include_role", "include_tasks", "include_vars", "lineinfile", "meta", "package", "package_facts", "pause",
    "ping", "raw", "reboot", "replace", "script", "service", "service_facts", "set_fact", "set_stats", "setup",
    "shell", "slurp", "stat", "systemd", "systemd_service", "template", "unarchive", "uri", "user", "wait_for",
    "wait_for_connection", "win_command", "win_copy", "win_file", "win_package", "win_ping", "win_powershell",
    "win_reboot", "win_reg_stat", "win_regedit", "win_service", "win_service_info", "win_shell", "win_stat",
    "win_template", "yum",
}  # fmt: skip
TASK_WORDS = {
    "action", "any_errors_fatal", "args", "async", "become", "become_exe", "become_flags", "become_method",
    "become_user", "changed_when", "check_mode", "collections", "connection", "debugger", "delay",
    "delegate_facts", "delegate_to", "diff", "environment", "failed_when", "ignore_errors",
    "ignore_unreachable", "listen", "local_action", "loop", "loop_control", "module_defaults", "name", "no_log",
    "notify", "poll", "port", "register", "remote_user", "retries", "run_once", "tags", "throttle", "timeout",
    "until", "vars", "when",
}  # fmt: skip


def _modules(tasks) -> set[str]:
    """Module einer Task-Liste mit ihrem kurzen Namen, auch in Blöcken"""
    found: set[str] = set()
    for task in tasks if isinstance(tasks, list) else ():
        if not isinstance(task, dict):
            continue
        for key in task:
            if key in TASK_LISTS:
                found |= _modules(task[key])
            elif isinstance(key, str) and key not in TASK_WORDS and not key.startswith("with_"):
                found.add(key.rsplit(".", 1)[-1])
    return found


def _duplicates(a: Analysis, texts: dict) -> None:
    """Playbook, das dieselbe Arbeit selbst macht wie eine Rolle im selben Repository"""
    roles = {}
    for role in a.roles:
        own = set()
        for path, text in texts.items():
            if path.startswith(f"{role}/tasks/") and path.endswith((".yml", ".yaml")):
                own |= _modules(_load(text))
        if special := own - COMMON_MODULES:
            roles[role] = special
    for pb in a.playbooks:
        own = set()
        for play in _load(texts[pb["path"]]) or []:
            for key in TASK_LISTS:
                own |= _modules(play.get(key))
        used = {r["where"] for r in pb["roles"]}
        for role, special in roles.items():
            shared = sorted(own & special)
            # Mindestens die Hälfte der besonderen Module der Rolle, sonst ist es wohl Zufall
            if role in used or not shared or 2 * len(shared) < len(special):
                continue
            text = _("Doppelt: %(p)s nutzt %(m)s selbst wie die Rolle %(r)s. Besser ruft das Playbook die Rolle auf")
            values = {"p": pb["path"].rsplit("/", 1)[-1], "m": ", ".join(shared[:3]), "r": role.rsplit("/", 1)[-1]}
            a.findings.append(Finding("warn", text % values, pb["path"]))


def _groups(path: str, text: str) -> set[str] | None:
    """Gruppen eines statischen Inventorys; None, wenn es sich nicht lesen lässt oder dynamisch ist"""
    if path.endswith((".yml", ".yaml")):
        data = _load(text)
        if not isinstance(data, dict) or "plugin" in data:
            return None
        found: set[str] = set()

        def walk(node):
            for name, body in node.items() if isinstance(node, dict) else ():
                found.add(str(name))
                walk(body.get("children") if isinstance(body, dict) else None)

        walk(data)
        return found
    return {m.split(":", 1)[0] for m in re.findall(r"^\s*\[([^\]\s]+)\]", text, re.MULTILINE)}


def _unused_group_vars(a: Analysis, texts: dict) -> None:
    """group_vars/x.yml ohne Gruppe x im Inventory daneben: Ansible liest die Datei nie"""
    for folder in (d for d in a.vars_dirs if d.rsplit("/", 1)[-1] == "group_vars"):
        base = posixpath.dirname(folder)
        beside = [p for p in a.inventories if posixpath.dirname(p) == base and p in texts]
        known = [_groups(p, texts[p]) for p in beside]
        if not known or None in known:
            continue
        groups = set().union({"all", "ungrouped"}, *known)
        names = {}
        for path, _size in a.files:
            if path.startswith(folder + "/"):
                first = path[len(folder) + 1 :].split("/", 1)[0]
                names.setdefault(re.sub(r"\.(ya?ml|json)$", "", first), path)
        for name, path in sorted(names.items()):
            if name not in groups and not name.startswith("."):
                text = _("Wird nie gelesen: im Inventory gibt es keine Gruppe «%(g)s»")
                a.findings.append(Finding("warn", text % {"g": name}, path))


JINJA = re.compile(r"{{|{%")


def _resolve_role(name, base_dir, is_role, roles_cfg, req_roles, req_cols, repo_cols) -> dict:
    """Wo findet Ansible die Rolle? state: ok (Pfad), requirements, collection, image, dynamic, missing"""
    if JINJA.search(name):
        return {"state": "dynamic", "where": ""}
    if name in req_roles or any(name == r.rsplit("/", 1)[-1].removesuffix(".git") for r in req_roles):
        return {"state": "requirements", "where": "requirements.yml"}
    if name.count(".") >= 2 and "/" not in name:
        col = ".".join(name.split(".")[:2])
        if col in repo_cols:
            return {"state": "collection", "where": col}
        if col in req_cols:
            return {"state": "requirements", "where": col}
        return {"state": "image", "where": col}
    candidates = []
    if "/" in name:
        candidates.append(posixpath.normpath(posixpath.join(base_dir, name)))
    candidates += [
        posixpath.normpath(posixpath.join(base_dir, "roles", name)),
        posixpath.normpath(posixpath.join(base_dir, name)),
        f"roles/{name}",
        *(posixpath.normpath(posixpath.join(p, name)) if p else name for p in roles_cfg),
    ]
    for c in candidates:
        if not c.startswith("..") and is_role(c):
            return {"state": "ok", "where": c}
    return {"state": "missing", "where": ""}
