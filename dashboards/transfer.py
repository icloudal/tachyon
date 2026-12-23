"""Dashboards als JSON-Datei weitergeben

Die Datei enthält nur Aufbau und Einstellungen, nie Messwerte. Projekte stehen mit ihrem Kürzel darin, weil die Nummer
in einer anderen Installation etwas anderes bedeutet. Beim Laden gilt dieselbe Prüfung wie beim Speichern
"""

import json

from django.core.exceptions import ValidationError
from django.http import HttpResponse
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext as _

from dashboards.models import Dashboard
from dashboards.widgets import clean_layout
from projects.permissions import visible_projects

KIND, VERSION = "tachyon-dashboard", 2
MAX_BYTES = 256 * 1024
SETTINGS = {
    "color": Dashboard.COLORS,
    "period": Dashboard.PERIODS,
    "refresh": Dashboard.REFRESH,
    "slide": Dashboard.SLIDES,
}


def finer(widget: dict) -> dict:
    """Grösse und Platz aus dem früheren Raster mit 12 Spalten"""
    return {**widget, **{k: 2 * widget[k] for k in ("x", "y", "w", "h") if type(widget.get(k)) is int}}


def export(board, user) -> HttpResponse:
    slugs = dict(visible_projects(user).values_list("pk", "slug"))
    widgets = []
    for w in board.layout:
        out = {k: v for k, v in w.items() if k != "project" and v not in ("", None, {})}
        if w.get("project"):
            out["project"] = slugs.get(w["project"], "")  # leer: Projekt, das diese Person nicht sieht
        widgets.append(out)
    data = {
        "type": KIND,
        "version": VERSION,
        "name": board.name,
        **{key: getattr(board, key) for key in SETTINGS},
        "widgets": widgets,
    }
    response = HttpResponse(json.dumps(data, ensure_ascii=False, indent=2) + "\n", content_type="application/json")
    name = slugify(board.name) or "dashboard"
    response["Content-Disposition"] = f'attachment; filename="tachyon-{name}-{timezone.localdate():%Y%m%d}.json"'
    return response


def load(upload, user) -> tuple[dict, list[dict], int]:
    """(Einstellungen, geprüfte Anordnung, Anzahl Widgets, deren Projekt hier fehlt)"""
    if upload is None:
        raise ValidationError(_("Bitte eine Datei wählen"))
    if upload.size > MAX_BYTES:
        raise ValidationError(_("Die Datei ist zu gross (höchstens 256 KB)"))
    try:
        data = json.loads(upload.read().decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ValidationError(_("Die Datei ist kein gültiges JSON")) from exc
    if not isinstance(data, dict) or data.get("type") != KIND or not isinstance(data.get("widgets"), list):
        raise ValidationError(_("Die Datei enthält kein Tachyon-Dashboard"))
    if data.get("version") not in (1, VERSION):
        raise ValidationError(_("Die Datei stammt aus einer neueren Version von Tachyon"))
    pks = dict(visible_projects(user).values_list("slug", "pk"))
    widgets, missing = [], 0
    for w in data["widgets"]:
        if data["version"] == 1 and isinstance(w, dict):
            w = finer(w)
        if isinstance(w, dict) and "project" in w:
            found = pks.get(w["project"]) if isinstance(w["project"], str) else None
            missing += found is None
            w = {**w, "project": found}
        widgets.append(w)
    name = data.get("name")
    start = {"name": name.strip()[:60] if isinstance(name, str) else ""}
    for key, choices in SETTINGS.items():
        value = data.get(key)
        # bool ist in Python auch eine Zahl: True == 1
        if not isinstance(value, bool | list | dict) and value in [c for c, _label in choices]:
            start[key] = value
    return start, clean_layout(json.dumps(widgets)), missing
