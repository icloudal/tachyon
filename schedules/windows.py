"""Sperrzeiten und Wartungsfenster: wann Apply auf einem Inventory erlaubt ist

Gilt für jeden Startweg (Oberfläche, API, Zeitplan, Workflow, Webhook, Callback, Ad-hoc) und noch einmal, wenn ein
wartender Job wirklich startet. Der Check-Mode ändert nichts und ist immer erlaubt
"""

from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from schedules.models import Window

MAX_STEPS = 50


def _inventory_ids(inventory) -> set[int]:
    """Kombinierte Inventories: auch die Fenster ihrer Quellen gelten"""
    if inventory is None:
        return set()
    return {inventory.pk, *inventory.sources.values_list("pk", flat=True)}


def applicable(project_id: int, inventory) -> list[Window]:
    ids = _inventory_ids(inventory)
    rows = Window.objects.filter(project_id=project_id, enabled=True).prefetch_related("inventories")
    out = []
    for w in rows:
        wanted = {i.pk for i in w.inventories.all()}
        if not wanted or wanted & ids:
            out.append(w)
    return out


def _state(windows: list[Window], now) -> tuple[Window | None, object]:
    """(sperrendes Fenster, Ende der Sperre) oder (None, None), wenn Apply erlaubt ist"""
    for w in windows:
        if w.kind == Window.Kind.BLOCK and (until := w.active_until(now)):
            return w, until
    maintenance = [w for w in windows if w.kind == Window.Kind.MAINTENANCE]
    if maintenance and not any(w.active_until(now) for w in maintenance):
        starts = [(s, w) for w in maintenance if (s := w.next_start(now))]
        if starts:
            start, w = min(starts, key=lambda x: x[0])
            return w, start
        return maintenance[0], None
    return None, None


def blocked(project_id: int, inventory, mode: str, now=None) -> str:
    """Grund, warum Apply jetzt nicht starten darf, sonst leer"""
    if mode != "run":
        return ""
    now = now or timezone.now()
    windows = applicable(project_id, inventory)
    first, until = _state(windows, now)
    if first is None:
        return ""
    # Fenster können direkt aneinander anschliessen: den ersten wirklich freien Zeitpunkt nennen
    for _step in range(MAX_STEPS):
        if until is None:
            break
        w, later = _state(windows, until)
        if w is None:
            break
        until = later
    text = (
        _("Apply ist gesperrt durch die Sperrzeit «%(name)s»")
        if first.kind == Window.Kind.BLOCK
        else _("Apply ist nur im Wartungsfenster «%(name)s» erlaubt")
    ) % {"name": first.name}
    if until is not None:
        when = date_format(timezone.localtime(until), "d.m.Y H:i")
        text += ". " + _("Wieder möglich ab %(when)s") % {"when": when}
    return text


def check(project, inventory, mode: str) -> None:
    if reason := blocked(project.pk, inventory, mode):
        raise ValidationError(reason)
