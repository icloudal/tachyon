"""Auswahl für «Widget hinzufügen» und die Vorlagen für neue Dashboards, geordnet nach der Frage, die sie beantworten"""

import json
from dataclasses import dataclass

from django.utils.translation import gettext_lazy as _

from dashboards import query
from dashboards.widgets import CATALOG, STANDARD, clean_widget

TOPICS = {
    "errors": (_("Fehler"), _("Was geht schief, und wo zuerst hinschauen?")),
    "success": (_("Erfolg und Status"), _("Laufen die Jobs zuverlässig?")),
    "time": (_("Dauer und Wartezeit"), _("Was ist langsam, und wird es langsamer?")),
    "hosts": (_("Hosts"), _("Welche Server fallen auf?")),
    "activity": (_("Aktivität"), _("Wie viel läuft, wann und von wem?")),
    "control": (_("Kontrolle"), _("Was steht an, was weicht ab, was wartet auf dich?")),
    "other": (_("Text und Projekte"), _("Eigene Hinweise und Überblick")),
}
# Mitgelieferte Widgets (keine Diagramme aus dem Baukasten): Thema
WIDGET_TOPICS = {
    "fix": "errors", "overview": "success", "rate": "success", "counts": "success", "trend": "success",
    "volume": "success", "slow": "time", "hosts": "hosts", "recent": "activity", "running": "activity",
    "templates": "activity", "drift": "control", "schedules": "control", "approvals": "control",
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
    return Preset(
        topic, title, text, w, h, query.clean_opts({"visual": visual, "metric": metric, "group": group, **more})
    )


# Gewöhnliche «Eigene Diagramme» mit passenden Einstellungen, danach frei änderbar
PRESETS = [
    _p("errors", _("Zahl: Fehler"), _("Wie viele Jobs sind fehlgeschlagen?"), 3, 3, "number", "failed"),
    _p("errors", _("Fehler im Verlauf"), _("Werden es mehr oder weniger?"), 6, 5, "bars", "failed", "template"),
    _p(
        "errors",
        _("Fehler pro Job-Template"),
        _("Welches Playbook macht am meisten Probleme?"),
        4,
        5,
        "ranking",
        "failed",
        "template",
    ),
    _p(
        "errors",
        _("Fehler pro Inventory"),
        _("In welcher Umgebung geht am meisten schief?"),
        4,
        5,
        "ranking",
        "failed",
        "inventory",
    ),
    _p("errors", _("Fehler pro Projekt"), _("Welches Team braucht Hilfe?"), 4, 5, "ranking", "failed", "project"),
    _p(
        "errors",
        _("Fehler nach Person"),
        _("Bei wem schlagen Jobs fehl? «Automatisch» sind Zeitpläne und Webhooks"),
        4,
        5,
        "ranking",
        "failed",
        "user",
    ),
    _p(
        "errors",
        _("Anteil an den Fehlern"),
        _("Wie verteilen sich die Fehler auf die Job-Templates?"),
        4,
        5,
        "donut",
        "failed",
        "template",
    ),
    _p(
        "errors",
        _("Wann schlagen Jobs fehl"),
        _("Häufen sich Fehler zu einer Uhrzeit, etwa während Backups?"),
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
        _("Seit wann ist ein Template rot?"),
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
        _("Auf welche Playbooks ist Verlass?"),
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
        _("Ist Produktion so stabil wie Test?"),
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
    _p("time", _("Zahl: mittlere Dauer"), _("Wie lange dauert ein Job im Durchschnitt?"), 3, 3, "number", "avg"),
    _p("time", _("Mittlere Dauer im Verlauf"), _("Werden Jobs mit der Zeit langsamer?"), 6, 5, "area", "avg"),
    _p(
        "time",
        _("Dauer pro Job-Template im Verlauf"),
        _("Welches Template wird langsamer?"),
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
    _p("time", _("Laufzeit pro Inventory"), _("Wo geht die Rechenzeit hin?"), 4, 5, "ranking", "sum", "inventory"),
    _p("time", _("Wartezeit im Verlauf"), _("Stauen sich Jobs? Dann helfen mehr Worker"), 6, 5, "line", "wait"),
    _p("time", _("Zahl: Wartezeit"), _("Wie lange wartet ein Job, bis er startet?"), 3, 3, "number", "wait"),
    _p(
        "hosts",
        _("Fehler pro Host"),
        _("Welche Server machen am häufigsten Probleme?"),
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
        _("Wo ändert Ansible am meisten?"),
        4,
        5,
        "ranking",
        "changed",
        "host",
        top=10,
    ),
    _p("hosts", _("Änderungen im Verlauf"), _("An welchen Tagen wurde viel geändert?"), 6, 5, "bars", "changed"),
    _p(
        "hosts",
        _("Status-Verlauf pro Host"),
        _("Seit wann hat ein Server Probleme?"),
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
        _("Wie zuverlässig ist jeder Server?"),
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
    _p("activity", _("Zahl: Jobs"), _("Wie viele Jobs liefen, mit Vergleich zum Vorzeitraum"), 3, 3, "number", "jobs"),
    _p(
        "activity", _("Jobs pro Projekt im Verlauf"), _("Wer nutzt Tachyon wie stark?"), 6, 5, "area", "jobs", "project"
    ),
    _p(
        "activity",
        _("Meistbenutzte Job-Templates"),
        _("Was wird wirklich gebraucht?"),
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
    _p("activity", _("Wer startet Jobs"), _("Personen, Zeitpläne und Webhooks"), 4, 5, "ranking", "jobs", "user"),
    _p("activity", _("Wann laufen Jobs"), _("Ruhige Zeiten für Wartungen finden"), 8, 5, "heatmap", "jobs"),
    _p("control", _("Check-Mode und Apply"), _("Wird vor dem Ändern geprüft?"), 4, 5, "donut", "jobs", "mode"),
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
    _p("control", _("Apply pro Person"), _("Wer hat Server geändert?"), 4, 5, "ranking", "jobs", "user", mode="run"),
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
             "opts": json.dumps(p.opts)}
            for p in PRESETS
            if p.topic == key
        ]  # fmt: skip
        out.append({"key": key, "title": title, "text": text, "items": items})
    return out


# ---------------------------------------------------------------- Vorlagen für neue Dashboards


def _chart(w, h, visual, metric, group="", mode=""):
    p = BY_TITLE[visual, metric, group, mode]
    return {"type": "chart", "w": w, "h": h, "title": str(p.title), "opts": p.opts}


def _widget(kind, w, h):
    return {"type": kind, "w": w, "h": h}


# Jede Zeile ergibt 12 Spalten, damit nichts leer bleibt
TEMPLATES = {
    "overview": (_("Übersicht"), _("Das Wichtigste in einem Bild, für jeden Tag"), lambda: STANDARD),
    "errors": (
        _("Fehler"),
        _("Für die Fehlersuche: was, wo und seit wann"),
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
        _("Für die Optimierung: was langsam ist und ob die Worker reichen"),
        lambda: [
            _chart(4, 4, "number", "avg"),
            _chart(4, 4, "number", "wait"),
            _chart(4, 4, "number", "jobs"),
            _chart(8, 5, "line", "avg", "template"),
            _chart(4, 5, "ranking", "max", "template"),
            _chart(8, 5, "line", "wait"),
            _chart(4, 5, "ranking", "sum", "inventory"),
        ],
    ),
    "control": (
        _("Kontrolle"),
        _("Für Verantwortliche: Drift, Freigaben und wer was ändert"),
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
            _chart(3, 4, "number", "jobs"),
            _chart(3, 4, "number", "failed"),
            _chart(3, 4, "gauge", "rate"),
            _widget("running", 3, 4),
            _chart(8, 6, "bars", "jobs", "status"),
            _chart(4, 6, "ranking", "failed", "template"),
            _chart(12, 5, "timeline", "jobs", "template"),
        ],
    ),
    "empty": (_("Leer"), _("Selbst zusammenstellen"), lambda: []),
}


def template_layout(key: str) -> list[dict]:
    return [clean_widget(w) for w in TEMPLATES[key][2]()]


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
