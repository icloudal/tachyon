"""Was ein Playbook oder eine Rolle wirklich benutzt: Tags, Module und wie viele Hosts gleichzeitig

Verfolgt werden die Verweise selbst (import_playbook, roles, include_role, import_tasks, Abhängigkeiten in
meta/main.yml), nie Ordnernamen. So stimmt das Ergebnis bei jedem Aufbau eines Repositorys. Ausgeführt wird nichts.
Steht ein Name erst beim Job fest (Jinja), zählen alle passenden Dateien. Das Ergebnis gilt dann als unvollständig
"""

from __future__ import annotations

import posixpath
import re
from dataclasses import dataclass, field
from fnmatch import fnmatchcase

from repos.browse import _load

SPECIAL = ("always", "never", "all", "tagged", "untagged")
BLOCKS = ("block", "rescue", "always")
PLAY_TASKS = ("pre_tasks", "tasks", "post_tasks", "handlers")
ROLE_FILES = {"tasks_from": "tasks", "handlers_from": "handlers"}
EXT = ("", ".yml", ".yaml", ".json")
_JINJA = re.compile(r"\{\{.*?\}\}|\{%.*?%\}")


@dataclass
class Unit:
    """Eine Datei: eigene Tags und Module und worauf sie verweist"""

    tags: set = field(default_factory=set)
    modules: set = field(default_factory=set)
    links: list = field(default_factory=list)
    serial: list = field(default_factory=list)  # pro Play: Liste der Gruppen oder None
    never: set = field(default_factory=set)  # Tags, deren Tasks nur auf Wunsch laufen
    open: bool = False  # verweist auf etwas, das hier nicht zu sehen ist


@dataclass
class Target:
    tags: list
    modules: set
    serial: list
    never: list
    open: bool


def _short(key) -> str:
    return str(key).removeprefix("ansible.builtin.").removeprefix("ansible.legacy.")


def _pattern(text: str) -> str:
    """«setup-{{ ansible_os_family }}.yml» → «setup-*.yml»"""
    return _JINJA.sub("*", text).strip()


class Graph:
    def __init__(self, snap: dict, analysis):
        self.texts = snap["texts"]
        self.paths = {p for p, _s in snap["files"]}
        self.roles = list(analysis.roles)
        self.find_role = analysis.find_role
        # Rollen in Collections, die im Repository liegen: ns.name.rolle
        self.col_roles = {}
        for c in analysis.collections:
            head = c["path"] + "/roles/"
            for p in self.paths:
                if p.startswith(head):
                    role = p[len(head) :].split("/", 1)[0]
                    self.col_roles[f"{c['name']}.{role}"] = head + role
        self.units: dict[str, Unit] = {}

    # --- Verweise auflösen ---

    def _file(self, base: str) -> str | None:
        return next((base + e for e in EXT if base + e in self.paths), None)

    def _match(self, pattern: str) -> list[str]:
        return [p for p in self.paths if any(fnmatchcase(p, pattern + e) for e in EXT)]

    def _tasks_file(self, unit: Unit, here: str, role: str | None, name) -> None:
        if not isinstance(name, str) or not name.strip():
            unit.open = True
            return
        wanted = _pattern(name)
        # Wie Ansible: neben der Datei, dann tasks/ der Rolle, dann weiter oben bis zum Hauptordner
        bases = [posixpath.dirname(here)]
        if role:
            bases += [f"{role}/tasks", role]
        up = posixpath.dirname(here)
        while up:
            up = posixpath.dirname(up)
            bases.append(up)
        if wanted != name.strip():
            unit.open = True
            # Ganz unbekannt («{{ item }}»): nichts raten
            if not wanted.replace("*", "").replace("/", "").replace(".yml", "").replace(".yaml", ""):
                return
        for base in dict.fromkeys(bases):
            path = posixpath.normpath(posixpath.join(base, wanted))
            if path.startswith(".."):
                continue
            found = self._match(path) if "*" in wanted else [f for f in [self._file(path)] if f]
            if found:
                unit.links += [("tasks", f, role) for f in found]
                return
        unit.open = True

    def _role(self, unit: Unit, here: str, role: str | None, name, args: dict | None = None) -> None:
        if not isinstance(name, str) or not name.strip():
            unit.open = True
            return
        name, args = name.strip(), args or {}
        files = {}
        for key, folder in ROLE_FILES.items():
            value = args.get(key)
            files[folder] = value if isinstance(value, str) else "main"
        wanted = _pattern(name)
        if wanted != name:
            unit.open = True
            if wanted.strip("*./_-"):
                found = [r for r in self.roles if fnmatchcase(r.rsplit("/", 1)[-1], wanted.rsplit("/", 1)[-1])]
                unit.links += [("role", r, files) for r in found]
            return
        path = self.col_roles.get(name)
        if path is None:
            ref = self.find_role(name, posixpath.dirname(here))
            path = ref["where"] if ref["state"] == "ok" else None
        if path is None and role:
            beside = posixpath.normpath(posixpath.join(posixpath.dirname(role), name))
            path = beside if any(p.startswith(beside + "/") for p in self.paths) else None
        if path is None:
            unit.open = True  # aus requirements.yml, aus dem Image oder nicht vorhanden
        else:
            unit.links.append(("role", path, files))

    # --- Dateien lesen ---

    def _tags(self, unit: Unit, value) -> None:
        values = [str(v).strip() for v in (value if isinstance(value, list) else str(value).split(","))]
        named = {v for v in values if v and "{" not in v and v not in SPECIAL}
        unit.open = unit.open or any("{" in v for v in values)
        unit.tags |= named
        if "never" in values:
            unit.never |= named

    def _tasks(self, unit: Unit, here: str, role: str | None, data) -> None:
        stack = [data]
        while stack:
            node = stack.pop()
            if isinstance(node, list):
                stack.extend(node)
                continue
            if not isinstance(node, dict):
                continue
            if node.get("tags") is not None:
                self._tags(unit, node["tags"])
            blocks = [node[k] for k in BLOCKS if k in node]
            if blocks:
                stack.extend(blocks)
                continue
            for key, value in node.items():
                action = _short(key)
                if action in ("include_role", "import_role"):
                    args = value if isinstance(value, dict) else {}
                    self._role(unit, here, role, args.get("name") or args.get("role"), args)
                    self._apply(unit, args)
                elif action in ("include_tasks", "import_tasks", "include"):
                    name = value.get("file") if isinstance(value, dict) else value
                    self._tasks_file(unit, here, role, name)
                    self._apply(unit, value if isinstance(value, dict) else {})
                else:
                    unit.modules.add(str(key))

    def _apply(self, unit: Unit, args: dict) -> None:
        apply = args.get("apply")
        if isinstance(apply, dict) and apply.get("tags") is not None:
            self._tags(unit, apply["tags"])

    def _playbook(self, path: str) -> Unit:
        unit = Unit()
        plays = _load(self.texts.get(path, ""))
        if not isinstance(plays, list):
            unit.open = True
            return unit
        for play in plays:
            if not isinstance(play, dict):
                continue
            if play.get("tags") is not None:
                self._tags(unit, play["tags"])
            other = play.get("import_playbook") or play.get("ansible.builtin.import_playbook")
            if other is not None:
                target = posixpath.normpath(posixpath.join(posixpath.dirname(path), str(other)))
                if target in self.texts:
                    unit.links.append(("playbook", target, None))
                else:
                    unit.open = True  # aus einer Collection oder mit Jinja im Namen
                continue
            serial = play.get("serial")
            unit.serial.append(None if serial is None else serial if isinstance(serial, list) else [serial])
            for item in play.get("roles") or []:
                if isinstance(item, dict):
                    if item.get("tags") is not None:
                        self._tags(unit, item["tags"])
                    self._role(unit, path, None, item.get("role") or item.get("name"), item)
                else:
                    self._role(unit, path, None, item)
            for key in PLAY_TASKS:
                self._tasks(unit, path, None, play.get(key))
        return unit

    def _role_unit(self, role: str, files: dict) -> Unit:
        unit = Unit()
        for folder, name in files.items():
            wanted = _pattern(name)
            if wanted != name:
                unit.open = True
                unit.links += [("tasks", f, role) for f in self._match(f"{role}/{folder}/{wanted}")]
                continue
            found = self._file(f"{role}/{folder}/{name}")
            if found:
                unit.links.append(("tasks", found, role))
            elif folder == "tasks" and name != "main":
                unit.open = True
        meta = self._file(f"{role}/meta/main")
        data = _load(self.texts.get(meta, "")) if meta else None
        for item in (data.get("dependencies") or []) if isinstance(data, dict) else []:
            args = item if isinstance(item, dict) else {}
            if args.get("tags") is not None:
                self._tags(unit, args["tags"])
            self._role(unit, f"{role}/meta/main.yml", role, args.get("role") or args.get("name") or item, args)
        return unit

    def _unit(self, kind: str, path: str, extra) -> Unit:
        key = f"{kind}:{path}:{sorted(extra.items()) if isinstance(extra, dict) else extra}"
        if key not in self.units:
            if kind == "playbook":
                self.units[key] = self._playbook(path)
            elif kind == "role":
                self.units[key] = self._role_unit(path, extra)
            else:
                unit = Unit(open=path not in self.texts)  # zu gross oder kein Text
                self._tasks(unit, path, extra, _load(self.texts.get(path, "")))
                self.units[key] = unit
        return self.units[key]

    # --- Ergebnis ---

    def _walk(self, *start) -> Target:
        seen, todo = set(), [start]
        out = Target([], set(), [], [], False)
        tags: set[str] = set()
        never: set[str] = set()
        while todo:
            kind, path, extra = todo.pop()
            key = (kind, path, str(sorted(extra.items())) if isinstance(extra, dict) else extra)
            if key in seen:
                continue
            seen.add(key)
            unit = self._unit(kind, path, extra)
            tags |= unit.tags
            out.modules |= unit.modules
            out.serial += unit.serial
            never |= unit.never
            out.open = out.open or unit.open
            todo += unit.links
        out.tags, out.never = sorted(tags), sorted(never)
        return out

    def playbook(self, path: str) -> Target:
        return self._walk("playbook", path, None)

    def role(self, path: str, tasks: str = "main") -> Target:
        return self._walk("role", path, {"tasks": tasks, "handlers": "main"})


def batches(serial: list) -> str:
    """Wie viele Hosts gleichzeitig: «one» (nacheinander), «1, 10%» (Gruppen), «?» (erst beim Job bekannt) oder leer"""
    if not serial or all(s is None for s in serial):
        return ""
    if all(s is not None and all(str(x).strip() == "1" for x in s) for s in serial):
        return "one"
    if any(s is not None and any("{" in str(x) for x in s) for s in serial):
        return "?"
    found = list(dict.fromkeys(tuple(str(x) for x in s) for s in serial if s is not None))
    # Plays mit unterschiedlichen oder teils ohne Gruppen: keine einfache Aussage möglich
    return ", ".join(found[0]) if len(found) == 1 and None not in serial else "?"
