"""Auswertung statischer Inventare mit ansible-inventory

Nur die Plugins ini und yaml sind erlaubt (keine Skripte, keine dynamischen Plugins). ansible-inventory --list gibt
Variablen roh aus und wertet kein Jinja aus. Eigener Arbeitsordner, leere Umgebung, Zeitlimit
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

import yaml
from django.conf import settings
from django.utils.translation import gettext as _

from tachyon import safeyaml


class InventoryError(Exception):
    pass


@dataclass
class Group:
    name: str
    hosts: list[str] = field(default_factory=list)
    children: list[str] = field(default_factory=list)


@dataclass
class InventoryTree:
    groups: dict[str, Group]
    hosts: list[str]
    # Host -> (Adresse, Port) für SSH, aus ansible_host und ansible_port
    targets: dict[str, tuple[str, int]] = field(default_factory=dict)

    @property
    def host_count(self) -> int:
        return len(self.hosts)


def _check_yaml(content: str) -> None:
    try:
        data = safeyaml.safe_load(content)
    except yaml.YAMLError as exc:
        raise InventoryError(_("YAML ungültig: %(error)s") % {"error": exc}) from exc
    if isinstance(data, dict) and "plugin" in data:
        raise InventoryError(_("Plugins sind in statischen Inventories nicht erlaubt"))


def _run(path: Path, work: Path) -> str:
    binary = getattr(settings, "TACHYON_INVENTORY_BINARY", "ansible-inventory")
    timeout = int(getattr(settings, "TACHYON_INVENTORY_TIMEOUT", 20))
    # ansible-inventory liegt neben dem Interpreter (venv), auch wenn der Webserver es nicht aktiviert hat
    search_path = os.pathsep.join([os.path.dirname(sys.executable), os.environ.get("PATH", "/usr/bin:/bin")])
    env = {
        "PATH": search_path,
        "HOME": str(work),
        "LANG": "C.UTF-8",
        "ANSIBLE_CONFIG": str(work / "ansible.cfg"),
        "ANSIBLE_INVENTORY_ENABLED": "ini,yaml",
        "ANSIBLE_INVENTORY_UNPARSED_FAILED": "True",
        "ANSIBLE_INVENTORY_ANY_UNPARSED_IS_FAILED": "True",
        "ANSIBLE_LOCAL_TEMP": str(work / "tmp"),
        "ANSIBLE_NOCOLOR": "1",
        "ANSIBLE_DEPRECATION_WARNINGS": "False",
        "PYTHONWARNINGS": "ignore",
    }
    resolved = shutil.which(binary, path=search_path)
    if resolved is None:
        raise InventoryError(_("%(name)s nicht gefunden, ist ansible-core installiert?") % {"name": binary})
    proc = subprocess.Popen(  # noqa: S603 (feste Argumente, keine Shell)
        [resolved, "-i", str(path), "--list"],
        env=env,
        cwd=work,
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
        raise InventoryError(_("Zeitüberschreitung nach %(n)s Sekunden") % {"n": timeout}) from exc
    if proc.returncode != 0:
        lines = [ln for ln in (err or "").splitlines() if ln.strip() and "Warning" not in ln]
        raise InventoryError(_("Inventory ungültig: ") + (" ".join(lines)[-400:] or f"Code {proc.returncode}"))
    return out


def check_connection_vars(var_sets) -> None:
    from playbooks.models import connection_error, connection_var_problems

    bad = sorted({name for vs in var_sets for name in connection_var_problems(vs)})
    if bad:
        raise InventoryError(connection_error(bad))


def parse_static(content: str, fmt: str) -> InventoryTree:
    if not (content or "").strip():
        raise InventoryError(_("Das Inventory ist leer"))
    if fmt not in ("ini", "yaml"):
        raise InventoryError(_("Format muss ini oder yaml sein"))
    if fmt == "yaml":
        _check_yaml(content)
    with tempfile.TemporaryDirectory(prefix="tachyon-inv-") as tmp:
        work = Path(tmp)
        prepare_workdir(work)
        path = work / ("inventory.ini" if fmt == "ini" else "inventory.yml")
        path.write_text(content, encoding="utf-8")
        out = _run(path, work)
    return tree_from_json(out)


@lru_cache(maxsize=32)
def parse_saved(content: str, fmt: str) -> InventoryTree:
    """Wie parse_static, für gespeicherte Inventories: gleicher Inhalt wird nur einmal ausgewertet (0,4 Sekunden)

    Das Ergebnis nicht verändern, es wird geteilt. Fehler merkt sich der Zwischenspeicher nicht
    """
    return parse_static(content, fmt)


def prepare_workdir(work: Path) -> None:
    (work / "tmp").mkdir(exist_ok=True)
    (work / "ansible.cfg").write_text("[defaults]\n", encoding="utf-8")


def tree_from_json(out: str) -> InventoryTree:
    try:
        data = json.loads(out)
    except json.JSONDecodeError as exc:
        raise InventoryError(_("Antwort von ansible-inventory nicht lesbar")) from exc
    groups: dict[str, Group] = {}
    hosts: set[str] = set()
    for name, body in data.items():
        if name == "_meta" or not isinstance(body, dict):
            continue
        g = Group(name, sorted(body.get("hosts", [])), sorted(body.get("children", [])))
        groups[name] = g
        hosts.update(g.hosts)
    hostvars = (data.get("_meta") or {}).get("hostvars", {})
    hosts.update(hostvars.keys())
    check_connection_vars(
        [body.get("vars") for body in data.values() if isinstance(body, dict)] + list(hostvars.values())
    )
    targets = {}
    for h in sorted(hosts):
        hv = hostvars.get(h) or {}
        address = str(hv.get("ansible_host") or h)
        try:
            port = int(hv.get("ansible_port") or 22)
        except (TypeError, ValueError):
            port = 22
        targets[h] = (address, port)
    return InventoryTree(groups=groups, hosts=sorted(hosts), targets=targets)
