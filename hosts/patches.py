"""Update-Stand pro Host: letztes Update, ausstehender Neustart, wie lange es her ist

Grundlage ist, was die Jobs selbst melden (runner/callbacks/tachyon_patch.py). Ein Host, auf dem nie ein Update-Job
lief, ist «unbekannt»: Tachyon fragt die Server nicht von sich aus
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from ui import sorting

from .models import HostPatch, HostResult

DAYS = 30
STATES = ("failed", "reboot", "old", "unknown", "current")
LABELS = {
    "failed": _("Update fehlgeschlagen"),
    "reboot": _("Neustart ausstehend"),
    "old": _("Veraltet"),
    "unknown": _("Unbekannt"),
    "current": _("Aktuell"),
}
ICONS = {"failed": "alert-circle", "reboot": "rotate", "old": "clock", "unknown": "info", "current": "check"}


def store(run, text: str) -> None:
    """Zeile «U» des Runners: {"host": …, "patched": true, "count": 3, "reboot": false}"""
    try:
        data = json.loads(text)
    except ValueError:
        return
    host = data.get("host") if isinstance(data, dict) else None
    if not isinstance(host, str) or not 0 < len(host) <= 255:
        return
    values: dict = {}
    if data.get("failed") is True:
        values |= {"failed": True, "run": run}
    elif data.get("patched") is True:
        count = data.get("count")
        good = type(count) is int and 0 <= count < 2**31
        values |= {"failed": False, "run": run, "patched_at": timezone.now(), "count": count if good else None}
    if isinstance(data.get("reboot"), bool):
        values["reboot"] = data["reboot"]
    if values:
        HostPatch.objects.update_or_create(project_id=run.project_id, host=host, defaults=values)


@dataclass
class Row:
    host: str
    patched_at: datetime | None = None
    count: int | None = None
    failed: bool = False
    reboot: bool | None = None
    run: int | None = None

    @property
    def old(self) -> bool:
        return self.patched_at is not None and self.patched_at < timezone.now() - timedelta(days=DAYS)

    @property
    def state(self) -> str:
        """Das Dringendste zuerst"""
        if self.failed:
            return "failed"
        if self.reboot:
            return "reboot"
        if self.patched_at is None:
            return "unknown"
        return "old" if self.old else "current"

    @property
    def label(self) -> str:
        return LABELS[self.state]

    def matches(self, state: str) -> bool:
        return state not in STATES or self.state == state


def _row(p: HostPatch) -> Row:
    return Row(p.host, p.patched_at, p.count, p.failed, p.reboot, p.run_id)


def of_host(project, host: str) -> Row | None:
    found = HostPatch.objects.filter(project=project, host=host).first()
    return _row(found) if found else None


def rows(project) -> list[Row]:
    known = {p.host: _row(p) for p in HostPatch.objects.filter(project=project)}
    seen = HostResult.objects.filter(project=project).order_by().values_list("host", flat=True).distinct()
    out = [known.pop(h, None) or Row(h) for h in seen]
    out += known.values()
    out.sort(key=lambda r: (STATES.index(r.state), sorting.natural_key(r.host)))
    return out


def tiles(found: list[Row]) -> list[dict]:
    count = {s: 0 for s in STATES}
    for r in found:
        count[r.state] += 1
    return [{"key": s, "label": LABELS[s], "icon": ICONS[s], "n": count[s]} for s in STATES]


COLUMNS = {
    "host": (lambda r: sorting.natural_key(r.host), False),
    "stand": (lambda r: STATES.index(r.state), False),
    "update": (lambda r: r.patched_at, True),
    "anzahl": (lambda r: r.count, True),
    "neustart": (lambda r: {True: 0, False: 1}.get(r.reboot), False),
}
