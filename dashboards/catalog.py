"""Auswahl für «Widget hinzufügen» und die Vorlagen für neue Dashboards, geordnet nach der Frage, die sie beantworten"""

import json
from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _

from dashboards import query
from dashboards.widgets import CATALOG, clean_widget

TOPICS = {
    "errors": (_("Fehler"), _("Fehlerquellen und Schwerpunkte")),
    "success": (_("Erfolg und Status"), _("Zuverlässigkeit der Jobs")),
    "time": (_("Dauer und Wartezeit"), _("Laufzeiten und ihre Entwicklung")),
    "hosts": (_("Hosts"), _("Auffällige Server")),
    "activity": (_("Aktivität"), _("Nutzung nach Zeit und Person")),
    "control": (_("Kontrolle"), _("Geplantes, Abweichungen und Freigaben")),
    "other": (_("Text und Projekte"), _("Eigene Hinweise und Überblick")),
}
# Mitgelieferte Widgets (keine Diagramme aus dem Baukasten): Thema
WIDGET_TOPICS = {
    "fix": "errors", "overview": "success", "rate": "success", "counts": "success", "trend": "success",
    "volume": "success", "slow": "time", "hosts": "hosts", "recent": "activity", "running": "activity",
    "templates": "activity", "drift": "control", "schedules": "control", "approvals": "control",
    "cards": "control",
    "projects": "other", "note": "other",
}  # fmt: skip


@dataclass(frozen=True)
class Preset:
    topic: str
    title: str
    text: str
    w: int
    h: int
    opts: dict


def _p(topic, title, text, w, h, visual, metric, group="", **more) -> Preset:
    """Grösse in Zwölfteln der Breite, das Raster ist doppelt so fein"""
    return Preset(
        topic, title, text, 2 * w, 2 * h, query.clean_opts({"visual": visual, "metric": metric, "group": group, **more})
    )


# Gewöhnliche «Eigene Diagramme» mit passenden Einstellungen, danach frei änderbar
PRESETS = [
    _p("errors", _("Zahl: Fehler"), _("Anzahl fehlgeschlagener Jobs"), 3, 3, "number", "failed"),
    _p(
        "errors",
        _("Fehler im Verlauf"),
        _("Entwicklung pro Tag, nach Job-Template"),
        6,
        5,
        "bars",
        "failed",
        "template",
    ),
    _p(
        "errors",
        _("Fehler pro Job-Template"),
        _("Job-Templates mit den meisten Fehlern"),
        4,
        5,
        "ranking",
        "failed",
        "template",
    ),
    _p(
        "errors",
        _("Fehler pro Inventory"),
        _("Inventories mit den meisten Fehlern"),
        4,
        5,
        "ranking",
        "failed",
        "inventory",
    ),
    _p("errors", _("Fehler pro Projekt"), _("Projekte mit den meisten Fehlern"), 4, 5, "ranking", "failed", "project"),
    _p(
        "errors",
        _("Fehler nach Person"),
        _("Fehlgeschlagene Jobs pro Person. «Automatisch» sind Zeitpläne und Webhooks"),
        4,
        5,
        "ranking",
        "failed",
        "user",
    ),
    _p(
        "errors",
        _("Anteil an den Fehlern"),
        _("Verteilung der Fehler auf die Job-Templates"),
        4,
        5,
        "donut",
        "failed",
        "template",
    ),
    _p(
        "errors",
        _("Fehler nach Wochentag und Stunde"),
        _("Häufungen nach Uhrzeit, etwa während Backups"),
        8,
        5,
        "heatmap",
        "failed",
    ),
    _p(
        "success",
        _("Tacho: Erfolgsquote"),
        _("Auf einen Blick: gut, mittel oder schlecht"),
        3,
        4,
        "gauge",
        "rate",
        warn=80,
        crit=50,
    ),
    _p(
        "success",
        _("Zahl: Erfolgsquote"),
        _("Quote mit Vergleich zum Vorzeitraum"),
        3,
        3,
        "number",
        "rate",
        warn=80,
        crit=50,
    ),
    _p(
        "success",
        _("Jobs nach Status"),
        _("Erfolgreich, fehlgeschlagen und abgebrochen pro Tag"),
        6,
        5,
        "bars",
        "jobs",
        "status",
    ),
    _p("success", _("Status als Ring"), _("Anteil der Status im Zeitraum"), 4, 5, "donut", "jobs", "status"),
    _p(
        "success",
        _("Status-Verlauf pro Job-Template"),
        _("Zeitpunkt, ab dem ein Template fehlschlägt"),
        8,
        5,
        "timeline",
        "jobs",
        "template",
        top=10,
    ),
    _p(
        "success",
        _("Erfolgsquote pro Job-Template"),
        _("Zuverlässigkeit der Job-Templates im Vergleich"),
        4,
        5,
        "ranking",
        "rate",
        "template",
        top=10,
    ),
    _p(
        "success",
        _("Erfolgsquote pro Inventory"),
        _("Stabilität der Umgebungen im Vergleich"),
        4,
        5,
        "ranking",
        "rate",
        "inventory",
        top=10,
    ),
    _p(
        "success",
        _("Erfolgsquote pro Projekt im Verlauf"),
        _("Projekte über die Zeit vergleichen"),
        6,
        5,
        "line",
        "rate",
        "project",
    ),
    _p(
        "success",
        _("Kennzahlen pro Job-Template"),
        _("Tabelle mit Jobs, Fehlern, Quote und Dauer"),
        8,
        6,
        "table",
        "jobs",
        "template",
        top=10,
    ),
    _p("time", _("Zahl: mittlere Dauer"), _("Durchschnittliche Dauer eines Jobs"), 3, 3, "number", "avg"),
    _p("time", _("Mittlere Dauer im Verlauf"), _("Entwicklung der Dauer über die Zeit"), 6, 5, "area", "avg"),
    _p(
        "time",
        _("Dauer pro Job-Template im Verlauf"),
        _("Entwicklung der Dauer pro Job-Template"),
        6,
        5,
        "line",
        "avg",
        "template",
    ),
    _p(
        "time",
        _("Längster Job pro Job-Template"),
        _("Ausreisser finden, etwa hängende Hosts"),
        4,
        5,
        "ranking",
        "max",
        "template",
    ),
    _p("time", _("Laufzeit pro Inventory"), _("Verteilung der gesamten Laufzeit"), 4, 5, "ranking", "sum", "inventory"),
    _p("time", _("Wartezeit im Verlauf"), _("Steigt die Wartezeit, helfen mehr Worker"), 6, 5, "line", "wait"),
    _p("time", _("Zahl: Wartezeit"), _("Durchschnittliche Wartezeit bis zum Start"), 3, 3, "number", "wait"),
    _p(
        "hosts",
        _("Fehler pro Host"),
        _("Hosts mit den häufigsten Fehlern"),
        4,
        5,
        "ranking",
        "failed",
        "host",
        top=10,
    ),
    _p(
        "hosts",
        _("Änderungen pro Host"),
        _("Hosts mit den meisten Änderungen"),
        4,
        5,
        "ranking",
        "changed",
        "host",
        top=10,
    ),
    _p("hosts", _("Änderungen im Verlauf"), _("Anzahl Änderungen pro Tag"), 6, 5, "bars", "changed"),
    _p(
        "hosts",
        _("Status-Verlauf pro Host"),
        _("Zeitpunkt, ab dem ein Host Fehler hat"),
        8,
        5,
        "timeline",
        "jobs",
        "host",
        top=10,
    ),
    _p(
        "hosts",
        _("Erfolgsquote pro Host"),
        _("Zuverlässigkeit der Hosts im Vergleich"),
        4,
        5,
        "ranking",
        "rate",
        "host",
        top=10,
    ),
    _p(
        "hosts",
        _("Kennzahlen pro Host"),
        _("Tabelle mit Jobs, Fehlern, Quote und Dauer"),
        8,
        6,
        "table",
        "jobs",
        "host",
        top=20,
    ),
    _p("activity", _("Zahl: Jobs"), _("Anzahl Jobs mit Vergleich zum Vorzeitraum"), 3, 3, "number", "jobs"),
    _p(
        "activity",
        _("Jobs pro Projekt im Verlauf"),
        _("Nutzung pro Projekt über die Zeit"),
        6,
        5,
        "area",
        "jobs",
        "project",
    ),
    _p(
        "activity",
        _("Meistbenutzte Job-Templates"),
        _("Rangliste nach Anzahl Jobs"),
        4,
        5,
        "ranking",
        "jobs",
        "template",
        top=10,
    ),
    _p(
        "activity", _("Anteil pro Projekt"), _("Verteilung der Jobs auf die Projekte"), 4, 5, "donut", "jobs", "project"
    ),
    _p("activity", _("Jobs pro Person"), _("Personen, Zeitpläne und Webhooks"), 4, 5, "ranking", "jobs", "user"),
    _p(
        "activity",
        _("Jobs nach Wochentag und Stunde"),
        _("Ruhige Zeiten für Wartungen finden"),
        8,
        5,
        "heatmap",
        "jobs",
    ),
    _p("control", _("Check-Mode und Apply"), _("Verhältnis von Prüfung und Ausführung"), 4, 5, "donut", "jobs", "mode"),
    _p(
        "control",
        _("Check-Mode und Apply im Verlauf"),
        _("Apply ändert Server, Check-Mode zeigt nur, was sich ändern würde"),
        6,
        5,
        "bars",
        "jobs",
        "mode",
    ),
    _p(
        "control",
        _("Apply pro Person"),
        _("Jobs mit Änderungen pro Person"),
        4,
        5,
        "ranking",
        "jobs",
        "user",
        mode="run",
    ),
]
BY_TITLE = {(p.opts["visual"], p.opts["metric"], p.opts["group"], p.opts["mode"]): p for p in PRESETS}


def groups() -> list[dict]:
    """Alles, was sich hinzufügen lässt, nach Thema"""
    out = []
    for key, (title, text) in TOPICS.items():
        items = [
            {"type": k, "w": s.w, "h": s.h, "title": s.title, "text": s.text, "icon": s.icon}
            for k, s in CATALOG.items()
            if WIDGET_TOPICS.get(k) == key
        ]
        items += [
            {"type": "chart", "w": p.w, "h": p.h, "title": p.title, "text": p.text, "visual": p.opts["visual"],
             "name": name(p),
             "opts": json.dumps(p.opts)}
            for p in PRESETS
            if p.topic == key
        ]  # fmt: skip
        out.append({"key": key, "title": title, "text": text, "items": items})
    return out


# ---------------------------------------------------------------- Vorlagen für neue Dashboards


def name(preset) -> str:
    """Titel des Widgets. «Zahl: Jobs» steht nur im Katalog, auf dem Dashboard genügt der Messwert (automatisch)"""
    return "" if preset.opts["visual"] in ("number", "gauge") else str(preset.title)


def _chart(w, h, visual, metric, group="", mode=""):
    p = BY_TITLE[visual, metric, group, mode]
    return {"type": "chart", "w": 2 * w, "h": 2 * h, "title": name(p), "opts": p.opts}


def _widget(kind, w, h):
    return {"type": kind, "w": 2 * w, "h": 2 * h}


# Grössen in Zwölfteln: jede Zeile ergibt 12, damit nichts leer bleibt
TEMPLATES = {
    "overview": (
        _("Übersicht"),
        _("Das Wichtigste in einem Bild, für jeden Tag"),
        lambda: [
            # Wie läuft es?
            _chart(3, 4, "number", "jobs"),
            _chart(3, 4, "gauge", "rate"),
            _chart(3, 4, "number", "failed"),
            _chart(3, 4, "number", "avg"),
            _chart(8, 5, "bars", "jobs", "status"),
            _chart(4, 5, "donut", "jobs", "mode"),
            # Was ist zu tun?
            _widget("fix", 4, 5),
            _widget("running", 4, 5),
            _widget("approvals", 4, 5),
            # Wo klemmt es?
            _chart(8, 5, "timeline", "jobs", "template"),
            _widget("hosts", 4, 5),
            _widget("recent", 8, 6),
            _widget("schedules", 4, 6),
            _widget("drift", 4, 5),
            _chart(8, 5, "heatmap", "jobs"),
            _widget("cards", 6, 5),
            _widget("projects", 6, 5),
        ],
    ),
    "errors": (
        _("Fehler"),
        _("Fehler nach Job-Template, Host und Zeit"),
        lambda: [
            _chart(3, 4, "number", "failed"),
            _chart(3, 4, "gauge", "rate"),
            _widget("hosts", 6, 4),
            _chart(8, 5, "bars", "failed", "template"),
            _chart(4, 5, "ranking", "failed", "template"),
            _chart(8, 5, "timeline", "jobs", "template"),
            _chart(4, 5, "ranking", "failed", "inventory"),
            _widget("fix", 4, 5),
            _chart(8, 5, "heatmap", "failed"),
        ],
    ),
    "hosts": (
        _("Hosts"),
        _("Für den Serverbetrieb: Zustand und Änderungen pro Server"),
        lambda: [
            _chart(8, 7, "timeline", "jobs", "host"),
            _chart(4, 7, "ranking", "failed", "host"),
            _chart(8, 5, "bars", "changed"),
            _chart(4, 5, "ranking", "changed", "host"),
            _chart(12, 7, "table", "jobs", "host"),
        ],
    ),
    "time": (
        _("Dauer und Wartezeit"),
        _("Langsame Jobs und Auslastung der Worker"),
        lambda: [
            _chart(8, 8, "line", "avg", "template"),
            _chart(4, 4, "number", "avg"),
            _chart(4, 4, "number", "wait"),
            _chart(4, 5, "ranking", "max", "template"),
            _chart(8, 5, "line", "wait"),
            _chart(8, 5, "ranking", "sum", "inventory"),
            _chart(4, 5, "number", "jobs"),
        ],
    ),
    "control": (
        _("Kontrolle"),
        _("Drift, Freigaben und Änderungen pro Person"),
        lambda: [
            _widget("drift", 6, 5),
            _widget("approvals", 6, 5),
            _chart(8, 5, "bars", "jobs", "mode"),
            _chart(4, 5, "ranking", "jobs", "user", "run"),
            _widget("schedules", 4, 5),
            _widget("recent", 8, 5),
        ],
    ),
    "wall": (
        _("Wandbildschirm"),
        _("Grosse Zahlen, passt im Vollbild ohne Scrollen"),
        lambda: [
            _chart(4, 6, "gauge", "rate"),
            _chart(8, 6, "bars", "jobs", "status"),
            _chart(3, 4, "number", "jobs"),
            _chart(3, 4, "number", "failed"),
            _widget("running", 6, 4),
            _chart(8, 5, "timeline", "jobs", "template"),
            _chart(4, 5, "ranking", "failed", "template"),
        ],
    ),
    "empty": (_("Leer"), _("Selbst zusammenstellen"), lambda: []),
}


def template_layout(key: str) -> list[dict]:
    return [clean_widget(w) for w in TEMPLATES[key][2]()]


def standard() -> list[dict]:
    """Die Übersicht für alle, die kein eigenes Startdashboard haben, in der Sprache der Person"""
    return template_layout("overview")


def template_cards() -> list[dict]:
    """Für die Auswahl: jede Vorlage mit einer kleinen Skizze ihrer Anordnung"""
    out = []
    for key, (title, text, _layout) in TEMPLATES.items():
        blocks = [
            {"w": w["w"], "h": w["h"], "visual": w["opts"].get("visual"), "icon": CATALOG[w["type"]].icon}
            for w in template_layout(key)
        ]
        out.append({"key": key, "title": title, "text": text, "blocks": blocks})
    return out
