"""Blocked periods and maintenance windows: when Apply is allowed on an inventory

Applies to every way of starting (web interface, API, schedule, workflow, webhook, callback, ad hoc) and once more
when a waiting job really starts. Check mode changes nothing and is always allowed"""

from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.formats import date_format
from django.utils.translation import gettext as _

from schedules.models import Window

MAX_STEPS = 50


def _inventory_ids(inventory) -> set[int]:
    """Combined inventories: the windows of their sources apply too"""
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
    """(blocking window, end of the block) or (None, None) if Apply is allowed"""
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
    """Reason why Apply must not start now, else empty"""
    if mode != "run":
        return ""
    now = now or timezone.now()
    windows = applicable(project_id, inventory)
    first, until = _state(windows, now)
    if first is None:
        return ""
    # Windows can follow each other directly: name the first time that is really free
    for _step in range(MAX_STEPS):
        if until is None:
            break
        w, later = _state(windows, until)
        if w is None:
            break
        until = later
    text = (
        _("Apply is blocked by the blocked period “%(name)s”")
        if first.kind == Window.Kind.BLOCK
        else _("Apply is only allowed in the maintenance window “%(name)s”")
    ) % {"name": first.name}
    if until is not None:
        when = date_format(timezone.localtime(until), "d.m.Y H:i")
        text += ". " + _("Possible again from %(when)s") % {"when": when}
    return text


def check(project, inventory, mode: str) -> None:
    if reason := blocked(project.pk, inventory, mode):
        raise ValidationError(reason)
