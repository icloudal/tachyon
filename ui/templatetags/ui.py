import re

from django import template
from django.conf import settings
from django.templatetags.static import static
from django.utils.html import format_html
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from ui.sorting import STATUS_ORDER

register = template.Library()


@register.simple_tag
def icon(name: str, cls: str = "") -> str:
    """Symbol aus static/icons.svg, für Screenreader ausgeblendet"""
    return format_html(
        '<svg class="i {}" aria-hidden="true" focusable="false"><use href="{}#{}"></use></svg>',
        cls,
        static("icons.svg"),
        name,
    )


@register.filter
def pairs(data: dict) -> list[tuple]:
    """Schlüssel und Werte eines dict mit fremden Schlüsseln. «data.items» nähme im Template den Eintrag «items»,
    wenn es einen gibt. Listen als Text, sonst stünden Klammern und Anführungszeichen da"""
    return [(k, ", ".join(map(str, v)) if isinstance(v, list) else v) for k, v in (data or {}).items()]


@register.filter
def own_language(code: str) -> str:
    """«de» -> «Deutsch», so wie die Sprache sich selbst nennt"""
    return dict(settings.LANGUAGES).get(code, code)


@register.simple_tag
def info(text: str) -> str:
    """Info-Symbol mit Tooltip, per Tastatur erreichbar und für Screenreader lesbar"""
    return format_html(
        '<button type="button" class="info-tip" aria-label="{}" data-tip="{}" data-tip-wide>{}</button>',
        text,
        text,
        icon("info"),
    )


@register.simple_tag
def project_icon(project) -> str:
    """Bild, Symbol oder Anfangsbuchstaben eines Projekts"""
    from django.urls import reverse

    from board.templatetags.board import hue, initials
    from projects.icons import SYMBOLS

    if project.icon.startswith("img-"):
        url = reverse("projects:image", args=[project.slug, project.icon])
        return format_html('<img class="tile tile-lg tile-img" src="{}" alt="" width="40" height="40">', url)
    inner = icon(project.icon) if project.icon in SYMBOLS else initials(project.name)
    return format_html('<span class="tile tile-lg hue-{}" aria-hidden="true">{}</span>', hue(project.slug), inner)


@register.inclusion_tag("projects/_copy_button.html", takes_context=True)
def copy_button(context, art: str) -> dict:
    """Knopf «In anderes Projekt kopieren», nur wenn es ein Projekt gibt, in das jemand kopieren darf"""
    from projects.copying import targets

    project = context["project"]
    action = "manage_members" if art == "credential" else "edit"
    return {"project": project, "art": art, "show": bool(targets(context["request"].user, project, action))}


def _tachyon_error_prefixes() -> tuple[str, ...]:
    """«[Tachyon] Fehler:» in allen Sprachen (ein Job schreibt in der Sprache, in der er gestartet wurde)"""
    global _ERROR_PREFIXES
    if _ERROR_PREFIXES is None:
        from django.conf import settings
        from django.utils import translation

        found = set()
        for code, _name in settings.LANGUAGES:
            with translation.override(code):
                label = translation.pgettext("job output", "Fehler")
                found.add(f"[Tachyon] {label}:")
        _ERROR_PREFIXES = tuple(sorted(found))
    return _ERROR_PREFIXES


_ERROR_PREFIXES = None


@register.filter(is_safe=True)
def num(value):
    """Grosse Zahlen mit Tausendertrennzeichen, auch in einem fertigen Satz: 12427 wird 12’427"""
    return re.sub(r"\d(?=(?:\d{3})+(?!\d))", r"\g<0>’", str(value))


RESULT = re.compile(r"(ok|changed|failed|fatal): \[")


@register.filter
def line_class(text: str) -> str:
    """CSS-Klasse für eine Zeile der Ansible-Ausgabe"""
    t = (text or "").lstrip()
    if t.startswith(("PLAY [", "PLAY RECAP")):
        return "l-play"
    if t.startswith(("TASK [", "RUNNING HANDLER [")):
        return "l-task"
    # Ergebniszeilen beginnen ganz links mit «ok: [host]». Eingerückt ist es ein Wert der Ausgabe, z. B. «failed: false»
    result = text if RESULT.match(text or "") else ""
    if result.startswith("changed:"):
        return "l-changed"
    if result.startswith(("fatal:", "failed:")):
        return "l-failed"
    if t.startswith(("ERROR!", "[ERROR]", *_tachyon_error_prefixes())) or "UNREACHABLE!" in t:
        return "l-failed"
    if t.startswith(("[WARNING]", "[DEPRECATION WARNING]")):
        return "l-warn"
    if t.startswith("[Tachyon]"):
        return "l-info"
    if result.startswith("ok:"):
        return "l-ok"
    if t.startswith("skipping:"):
        return "l-skip"
    return "l-text"


STATUS_ICON = {
    "queued": ("clock", "wait"),
    "running": ("", "run"),
    "success": ("check", "ok"),
    "failed": ("x", "fail"),
    "canceled": ("stop", "neutral"),
    "error": ("alert-circle", "fail"),
    "active": ("check", "ok"),
    "locked": ("lock", "fail"),
    # Workflows und ihre Schritte
    "waiting": ("clock", "wait"),
    "pending": ("clock", "neutral"),
    "approved": ("check", "ok"),
    "denied": ("x", "fail"),
    "expired": ("clock", "fail"),
    "skipped": ("chevron-down", "neutral"),
    # Webhook-Aufrufe
    "started": ("check", "ok"),
    "ignored": ("chevron-down", "neutral"),
    "invalid": ("x", "fail"),
}


@register.simple_tag
def status_icon(status: str, label: str) -> str:
    """Status als Symbol mit Tooltip, spart Platz in Tabellen. Für Screenreader mit Text"""
    name, tone = STATUS_ICON.get(status, ("info", "neutral"))
    inner = format_html('<i class="{}" aria-hidden="true"></i>', "spin") if status == "running" else icon(name)
    return format_html(
        '<span class="st st-{}" role="img" aria-label="{}" data-tip="{}" tabindex="0">{}</span>',
        tone,
        label,
        label,
        inner,
    )


@register.simple_tag
def status_badge(status: str, label: str) -> str:
    """Status mit Symbol und Text, für den Kopf einer Detailseite"""
    name, tone = STATUS_ICON.get(status, ("info", "neutral"))
    inner = format_html('<i class="{}" aria-hidden="true"></i>', "spin") if status == "running" else icon(name)
    return format_html('<span class="st-pill st-{}">{}<span>{}</span></span>', tone, inner, label)


@register.simple_tag
def mode_icon(mode: str, label: str) -> str:
    return format_html(
        '<span class="st st-mode" role="img" aria-label="{}" data-tip="{}" tabindex="0">{}</span>',
        label,
        label,
        icon("flask" if mode == "check" else "play"),
    )


@register.filter
def ago(value) -> str:
    """Kurze relative Zeit für Tabellen: vor 5 Min., vor 4 Std., vor 3 Tagen"""
    if not value:
        return ""
    from django.utils import timezone

    seconds = max(0, int((timezone.now() - value).total_seconds()))
    if seconds < 60:
        return _("gerade eben")
    if seconds < 3600:
        return _("vor %(n)s Min.") % {"n": seconds // 60}
    if seconds < 86400:
        return _("vor %(n)s Std.") % {"n": seconds // 3600}
    days = seconds // 86400
    return ngettext("vor %(n)s Tag", "vor %(n)s Tagen", days) % {"n": days}


@register.filter
def duration(value) -> str:
    if value is None:
        return ""
    s = int(value.total_seconds())
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


@register.filter
def seconds(value) -> str:
    """Kurze Dauer aus Sekunden: «3.2 s», «1:05»"""
    from dashboards.query import fmt

    return fmt(value, "time")


@register.filter
def get_item(mapping, key):
    return (mapping or {}).get(key)


HOST_ORDER = ("ok", "changed", "failed", "unreachable")
HOST_BAR_W = 80


@register.simple_tag
def host_bar(run) -> str:
    """Hosts als ein Balken fester Breite, anteilig nach Zustand. Bleibt gleich groß, egal wie viele Hosts"""
    states = [s for _, s in run.host_states()]
    if not states:
        return format_html('<span class="muted">{}</span>', "–")
    counts = {k: states.count(k) for k in HOST_ORDER}
    total = len(states)
    rects, x = [], 0.0
    for key in HOST_ORDER:
        if counts[key]:
            w = HOST_BAR_W * counts[key] / total
            rects.append(
                format_html('<rect class="hb-{}" x="{}" y="0" width="{}" height="8"/>', key, f"{x:.2f}", f"{w:.2f}")
            )
            x += w
    label = (
        ngettext("%(n)s Host", "%(n)s Hosts", total) % {"n": total}
        + ": "
        + ", ".join(f"{counts[k]} {k}" for k in HOST_ORDER if counts[k])
    )
    svg = format_html(
        '<svg class="host-bar" viewBox="0 0 {} 8" preserveAspectRatio="none" aria-hidden="true">{}</svg>',
        HOST_BAR_W,
        format_html("".join(["{}"] * len(rects)), *rects),
    )
    return format_html(
        '<span class="host-sum" role="img" aria-label="{}" data-tip="{}">{}<b>{}</b></span>', label, label, svg, total
    )


@register.filter
def checkbox_fields(fields):
    """Kontrollkästchen eines Abschnitts, im Formular als eigene Zeile unter den übrigen Feldern"""
    return [f for f in fields if f.widget_type == "checkbox"]


@register.simple_tag(takes_context=True)
def nav_sections(context):
    """Navigation der Seite: Bereiche, Zähler, Reiter und angeheftete Seiten"""
    from ui import nav

    return nav.build(context["request"], context)


@register.simple_tag
def sort_th(sorting, name: str, label: str, cls: str = "") -> str:
    """Spaltenüberschrift einer auf dem Server sortierten Liste, gleiche Optik wie static/js/tables.js"""
    if not sorting.enabled:
        return format_html('<th class="{}">{}</th>', cls, label)
    active = sorting.name == name
    down = sorting.descending if active else sorting.first_descending(name)
    aria = format_html(' aria-sort="{}"', "descending" if down else "ascending") if active else ""
    return format_html(
        '<th class="{} is-sortable"{}><a class="th-sort{}" href="{}">'
        '<span>{}<i aria-hidden="true"></i></span></a></th>',
        cls,
        aria,
        " is-down" if down else "",
        sorting.link(name),
        label,
    )


@register.filter
def status_rank(status: str) -> str:
    """Wert für data-sort: Probleme zuerst. Als Text, damit der erste Klick aufsteigend sortiert"""
    order = STATUS_ORDER.index(status) if status in STATUS_ORDER else len(STATUS_ORDER)
    return f"s{order:02d}"


SEVERITIES = ("critical", "high", "medium", "low", "unknown")


@register.simple_tag
def person(name, only: str = "") -> str:
    """Kürzel in der festen Farbe der Person, dahinter der Name (mit only nur das Kürzel)"""
    from board.templatetags.board import hue, initials

    tile = format_html('<span class="kb-who hue-{}" aria-hidden="true">{}</span>', hue(name), initials(name))
    return tile if only else format_html('<span class="person">{}{}</span>', tile, name)


@register.filter
def severity_rank(level: str) -> str:
    """Wert für data-sort: kritisch zuerst, ohne Befund ans Ende"""
    return f"s{SEVERITIES.index(level)}" if level in SEVERITIES else ""
