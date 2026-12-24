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
    """Icon from static/icons.svg, hidden for screen readers"""
    return format_html(
        '<svg class="i {}" aria-hidden="true" focusable="false"><use href="{}#{}"></use></svg>',
        cls,
        static("icons.svg"),
        name,
    )


@register.filter
def pairs(data: dict) -> list[tuple]:
    """Keys and values of a dict with foreign keys. "data.items" in the template would take the entry "items" if there
    is one. Lists as text, otherwise brackets and quotes would be there"""
    return [(k, ", ".join(map(str, v)) if isinstance(v, list) else v) for k, v in (data or {}).items()]


@register.filter
def own_language(code: str) -> str:
    """ "de" -> "Deutsch", the way the language calls itself"""
    return dict(settings.LANGUAGES).get(code, code)


@register.simple_tag
def info(text: str) -> str:
    """Info symbol with a tooltip, reachable by keyboard and readable for screen readers"""
    return format_html(
        '<button type="button" class="info-tip" aria-label="{}" data-tip="{}" data-tip-wide>{}</button>',
        text,
        text,
        icon("info"),
    )


@register.simple_tag
def project_icon(project) -> str:
    """Picture, icon or initials of a project"""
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
    """Button "Copy to another project", only if there is a project into which someone may copy"""
    from projects.copying import targets

    project = context["project"]
    action = "manage_members" if art == "credential" else "edit"
    return {"project": project, "kind": art, "show": bool(targets(context["request"].user, project, action))}


def _tachyon_error_prefixes() -> tuple[str, ...]:
    """ "[Tachyon] Error:" in all languages (a job writes in the language in which it was started)"""
    global _ERROR_PREFIXES
    if _ERROR_PREFIXES is None:
        from django.conf import settings
        from django.utils import translation

        found = set()
        for code, _name in settings.LANGUAGES:
            with translation.override(code):
                label = translation.pgettext("job output", "Error")
                found.add(f"[Tachyon] {label}:")
        _ERROR_PREFIXES = tuple(sorted(found))
    return _ERROR_PREFIXES


_ERROR_PREFIXES = None


@register.filter(is_safe=True)
def num(value):
    """Large numbers with a thousands separator, also in a finished sentence: 12427 becomes 12’427"""
    return re.sub(r"\d(?=(?:\d{3})+(?!\d))", r"\g<0>’", str(value))


RESULT = re.compile(r"(ok|changed|failed|fatal): \[")


@register.filter
def line_class(text: str) -> str:
    """CSS class for a line of the Ansible output"""
    t = (text or "").lstrip()
    if t.startswith(("PLAY [", "PLAY RECAP")):
        return "l-play"
    if t.startswith(("TASK [", "RUNNING HANDLER [")):
        return "l-task"
    # Result lines start at the very left with "ok: [host]". Indented, it is a value of the output, e.g. "failed:
    # false"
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
    # Workflows and their steps
    "waiting": ("clock", "wait"),
    "pending": ("clock", "neutral"),
    "approved": ("check", "ok"),
    "denied": ("x", "fail"),
    "expired": ("clock", "fail"),
    "skipped": ("chevron-down", "neutral"),
    # Webhook calls
    "started": ("check", "ok"),
    "ignored": ("chevron-down", "neutral"),
    "invalid": ("x", "fail"),
}


@register.simple_tag
def status_icon(status: str, label: str) -> str:
    """Status as an icon with a tooltip, saves space in tables. With text for screen readers"""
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
    """Status with icon and text, for the header of a detail page"""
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
    """Short relative time for tables: 5 min ago, 4 h ago, 3 days ago"""
    if not value:
        return ""
    from django.utils import timezone

    seconds = max(0, int((timezone.now() - value).total_seconds()))
    if seconds < 60:
        return _("just now")
    if seconds < 3600:
        return _("%(n)s min. ago") % {"n": seconds // 60}
    if seconds < 86400:
        return _("%(n)s h ago") % {"n": seconds // 3600}
    days = seconds // 86400
    return ngettext("%(n)s day ago", "%(n)s days ago", days) % {"n": days}


@register.filter
def duration(value) -> str:
    if value is None:
        return ""
    s = int(value.total_seconds())
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"


@register.filter
def seconds(value) -> str:
    """Short duration from seconds: "3.2 s", "1:05" """
    from dashboards.query import fmt

    return fmt(value, "time")


@register.filter
def get_item(mapping, key):
    return (mapping or {}).get(key)


HOST_ORDER = ("ok", "changed", "failed", "unreachable")
HOST_BAR_W = 80


@register.simple_tag
def host_bar(run) -> str:
    """Hosts as one bar of fixed width, proportional by state. Stays the same size no matter how many hosts"""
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
        ngettext("%(n)s host", "%(n)s hosts", total) % {"n": total}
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
    """Checkboxes of a section, in the form as their own row below the other fields"""
    return [f for f in fields if f.widget_type == "checkbox"]


@register.simple_tag(takes_context=True)
def nav_sections(context):
    """Navigation of the page: areas, counters, tabs and pinned pages"""
    from ui import nav

    return nav.build(context["request"], context)


@register.simple_tag
def sort_th(sorting, name: str, label: str, cls: str = "") -> str:
    """Column title of a list sorted on the server, same look as static/js/tables.js"""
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
    """Value for data-sort: problems first. As text, so that the first click sorts ascending"""
    order = STATUS_ORDER.index(status) if status in STATUS_ORDER else len(STATUS_ORDER)
    return f"s{order:02d}"


SEVERITIES = ("critical", "high", "medium", "low", "unknown")


@register.simple_tag
def person(name, only: str = "") -> str:
    """Initials in the fixed color of the person, followed by the name (with only just the initials)"""
    from board.templatetags.board import hue, initials

    tile = format_html('<span class="kb-who hue-{}" aria-hidden="true">{}</span>', hue(name), initials(name))
    return tile if only else format_html('<span class="person">{}{}</span>', tile, name)


@register.filter
def severity_rank(level: str) -> str:
    """Value for data-sort: critical first, without a finding at the end"""
    return f"s{SEVERITIES.index(level)}" if level in SEVERITIES else ""
