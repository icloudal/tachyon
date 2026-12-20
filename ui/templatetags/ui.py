from django import template
from django.templatetags.static import static
from django.utils.html import format_html
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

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


@register.simple_tag
def info(text: str) -> str:
    """Info-Symbol mit Tooltip, per Tastatur erreichbar und für Screenreader lesbar"""
    return format_html(
        '<button type="button" class="info-tip" aria-label="{}" data-tip="{}" data-tip-wide>{}</button>',
        text,
        text,
        icon("info"),
    )


@register.filter
def line_class(text: str) -> str:
    """CSS-Klasse für eine Zeile der Ansible-Ausgabe"""
    t = (text or "").lstrip()
    if t.startswith(("PLAY [", "PLAY RECAP")):
        return "l-play"
    if t.startswith(("TASK [", "RUNNING HANDLER [")):
        return "l-task"
    if t.startswith("changed:"):
        return "l-changed"
    if t.startswith(("fatal:", "failed:", "ERROR!", "[Tachyon]")) or "UNREACHABLE!" in t:
        return "l-failed"
    if t.startswith("ok:"):
        return "l-ok"
    if t.startswith("skipping:"):
        return "l-skip"
    if t.startswith(("---", "+++", "@@")) or (t[:1] in "+-" and not t.startswith("- ")):
        return "l-diff"
    return "l-text"


STATUS_PILL = {
    "queued": "pill-wait",
    "running": "pill-run",
    "success": "pill-ok",
    "failed": "pill-fail",
    "canceled": "",
    "error": "pill-fail",
}


STATUS_ICON = {
    "queued": ("clock", "wait"),
    "running": ("", "run"),
    "success": ("check", "ok"),
    "failed": ("x", "fail"),
    "canceled": ("stop", "neutral"),
    "error": ("alert", "fail"),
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
def status_pill(status: str) -> str:
    return STATUS_PILL.get(status, "")


@register.filter
def duration(value) -> str:
    if value is None:
        return ""
    s = int(value.total_seconds())
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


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
