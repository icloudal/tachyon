"""Auswahlwerte für Job-Templates aus dem Stand eines Repositorys: Playbooks, Rollen mit Task-Dateien, Tags
und Gruppen/Hosts eines Inventories. Es wird nur gelesen, nichts ausgeführt"""

from __future__ import annotations

import hashlib

from repos.browse import _load, analyze
from runner.job import ROLE_PATH, ROLE_TASKS

MAX_TAGS = 300
MAX_PATTERNS = 5000


def _tags_in(data, found: set[str]) -> None:
    """Alle Werte unter «tags» in Plays, Tasks, Blocks und Rollen-Einträgen"""
    stack = [data]
    while stack and len(found) < MAX_TAGS:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            for key, value in node.items():
                if key == "tags":
                    values = value if isinstance(value, list) else str(value).split(",")
                    for v in values:
                        v = str(v).strip()
                        # Jinja und Sondertags (always/never) sind keine sinnvolle Auswahl
                        if v and "{" not in v and v not in ("always", "never", "all", "tagged", "untagged"):
                            found.add(v)
                elif isinstance(value, (dict, list)):
                    stack.append(value)


# Module, die nur auf Unix-Systemen laufen; auf Windows gibt es dafür win_*
UNIX_MODULES = {
    "apt", "apt_key", "apt_repository", "dnf", "dnf5", "yum", "yum_repository", "zypper", "pacman", "homebrew",
    "package", "systemd", "systemd_service", "service", "user", "group", "cron", "file", "copy", "template",
    "lineinfile", "blockinfile", "command", "shell", "sysctl", "ufw", "firewalld", "iptables", "authorized_key",
    "hostname", "timezone", "mount", "ping", "stat", "service_facts", "package_facts",
}  # fmt: skip
UNIX_COLLECTIONS = ("ansible.builtin.", "ansible.posix.", "community.general.")


def modules_of(tasks) -> set[str]:
    """Modulnamen aus Tasks und Blöcken"""
    out, stack = set(), [tasks]
    while stack:
        node = stack.pop()
        if isinstance(node, list):
            stack.extend(node)
        elif isinstance(node, dict):
            blocks = [node[k] for k in ("block", "rescue", "always") if k in node]
            stack.extend(blocks)
            if not blocks:
                out.update(str(k) for k in node)
    return out


def system_of(modules: set[str]) -> tuple[str, str]:
    """(System, Beispielmodul): «windows», «unix» oder leer, wenn beides oder nichts Eindeutiges vorkommt"""
    windows = sorted(
        m for m in modules if m.startswith(("win_", "ansible.windows.", "community.windows.", "microsoft."))
    )
    plain = {m.removeprefix(p) for m in modules for p in UNIX_COLLECTIONS if m.startswith(p)} | modules
    unix = sorted(plain & UNIX_MODULES)
    if bool(windows) == bool(unix):
        return "", ""
    return ("windows", windows[0]) if windows else ("unix", unix[0])


def _systems(snap: dict, playbooks: list[dict], roles) -> dict[str, tuple[str, str]]:
    """Pfad von Rolle oder Playbook -> System. Bei Playbooks zählen auch ihre Rollen"""
    texts = snap["texts"]
    found = {
        r: {
            m
            for f in files
            for ext in (".yml", ".yaml")
            for m in modules_of(_load(texts.get(f"{r}/tasks/{f}{ext}", "")))
        }
        for r, files in roles.items()
    }
    out = {r: system_of(m) for r, m in found.items()}
    for pb in playbooks:
        plays = _load(texts.get(pb["path"], ""))
        modules = {
            m
            for role in pb["roles"]
            for r in found
            if r == role.get("where") or r.endswith("/" + role["name"])
            for m in found[r]
        }
        for play in plays if isinstance(plays, list) else []:
            if isinstance(play, dict):
                modules |= modules_of([play.get(k) or [] for k in ("pre_tasks", "tasks", "post_tasks", "handlers")])
        out[pb["path"]] = system_of(modules)
    return {k: v for k, v in out.items() if v[0]}


def template_options(snap: dict) -> dict:
    a = analyze(snap)
    # Dieselben Rollen wie in der Repository-Ansicht (analyze), damit sich beide nie widersprechen
    roles: dict[str, set[str]] = {}
    task_files = []
    known = [r for r in a.roles if ROLE_PATH.fullmatch(r)]
    for path, _size in snap["files"]:
        stem, dot, ext = path.rpartition(".")
        role, sep, tasks = stem.partition("/tasks/")
        if dot and sep and ext in ("yml", "yaml") and role in known and ROLE_TASKS.fullmatch(tasks):
            roles.setdefault(role, set()).add(tasks)
            task_files.append(path)
    tags: set[str] = set()
    for path in [pb["path"] for pb in a.playbooks] + task_files:
        text = snap["texts"].get(path)
        if text and len(tags) < MAX_TAGS:
            _tags_in(_load(text), tags)
    return {
        "commit": a.commit,
        "playbooks": [pb["path"] for pb in a.playbooks],
        "roles": {r: sorted(t) for r, t in sorted(roles.items())},
        "tags": sorted(tags),
        "systems": _systems(snap, a.playbooks, roles),
        "missing": sum(1 for f in a.findings if f.level == "error"),
    }


def _members(tree, name: str) -> list[str]:
    """Hosts einer Gruppe samt Untergruppen"""
    seen, todo, hosts = set(), [name], set()
    while todo:
        group = tree.groups.get(todo.pop())
        if group is None or group.name in seen:
            continue
        seen.add(group.name)
        hosts.update(group.hosts)
        todo.extend(group.children)
    return [h for h in tree.hosts if h in hosts]


def inventory_patterns(inv, snap_for=None) -> list[dict]:
    """Gruppen und Hosts für «Limit». Statische Inventories und Dateien aus einem Repository; dynamische und
    kombinierte erst beim Job bekannt (leere Liste). snap_for(repo) liefert den Stand eines Repositorys"""
    from django.core.cache import cache

    from inventories.parse import InventoryError, parse_static

    if inv is None or inv.kind not in ("static", "repo"):
        return []
    content, fmt = inv.content, inv.fmt
    if inv.kind == "repo":
        if not (inv.repository and snap_for):
            return []
        try:
            content = snap_for(inv.repository)["texts"].get(inv.path, "")
        except Exception:  # noqa: BLE001 - Vorschläge sind optional, Fehler zeigt die Repository-Prüfung
            return []
        fmt = "yaml" if inv.path.endswith((".yml", ".yaml")) else "ini"
    key = f"inv-patterns3:{inv.pk}:{hashlib.sha256((content or '').encode()).hexdigest()[:24]}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    try:
        tree = parse_static(content, fmt)
    except InventoryError:
        return []
    names = [g for g in sorted(tree.groups) if g not in ("all", "ungrouped")]
    groups = [{"value": g, "kind": "group", "hosts": _members(tree, g)} for g in names]
    result = (groups + [{"value": h, "kind": "host"} for h in tree.hosts])[:MAX_PATTERNS]
    cache.set(key, result, 300)
    return result
