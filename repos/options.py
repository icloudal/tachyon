"""Auswahlwerte für Job-Templates aus dem Stand eines Repositorys: Playbooks, Rollen mit Task-Dateien, Tags
und Gruppen/Hosts eines Inventories. Es wird nur gelesen, nichts ausgeführt"""

from __future__ import annotations

import hashlib

from repos.browse import _load, _skip, analyze
from repos.git import ROLE_TASK_FILE

MAX_TAGS = 300
MAX_PATTERNS = 500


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


def template_options(snap: dict) -> dict:
    a = analyze(snap)
    roles: dict[str, set[str]] = {}
    for path, _size in snap["files"]:
        if not _skip(path) and (m := ROLE_TASK_FILE.fullmatch(path)):
            roles.setdefault(m.group("role"), set()).add(m.group("tasks"))
    tags: set[str] = set()
    task_files = [p for p, _s in snap["files"] if ROLE_TASK_FILE.fullmatch(p)]
    for path in [pb["path"] for pb in a.playbooks] + task_files:
        text = snap["texts"].get(path)
        if text and len(tags) < MAX_TAGS:
            _tags_in(_load(text), tags)
    return {
        "commit": a.commit,
        "playbooks": [pb["path"] for pb in a.playbooks],
        "roles": {r: sorted(t) for r, t in sorted(roles.items())},
        "tags": sorted(tags),
        "missing": sum(1 for f in a.findings if f.level == "error"),
    }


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
    key = f"inv-patterns2:{inv.pk}:{hashlib.sha256((content or '').encode()).hexdigest()[:24]}"
    cached = cache.get(key)
    if cached is not None:
        return cached
    try:
        tree = parse_static(content, fmt)
    except InventoryError:
        return []
    groups = [{"value": g, "kind": "group"} for g in sorted(tree.groups) if g not in ("all", "ungrouped")]
    result = (groups + [{"value": h, "kind": "host"} for h in tree.hosts])[:MAX_PATTERNS]
    cache.set(key, result, 300)
    return result
