"""Kennzahlen für die Übersicht: Erfolgsquote, Zähler, Veränderung, Trend und was zuerst zu beheben ist

Gezählt werden nur Jobs aus dem übergebenen QuerySet (die Ansicht übergibt nur sichtbare Projekte).
Abgebrochene Jobs fließen nicht in die Erfolgsquote ein, sie sagen nichts über das Playbook aus.
"""

from bisect import bisect_right
from datetime import timedelta
from math import ceil, pi

from django.db.models import Count, Q
from django.db.models.functions import TruncDay, TruncHour
from django.utils import formats, timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from runs.diagnose import hints
from runs.models import Run
from ui import timerange

FIX_FIRST_MAX = 6
S = Run.Status
BAD = [S.FAILED, S.ERROR]
SCORED = [S.SUCCESS, S.FAILED, S.ERROR]

# Ring: Radius 52 in einer 128er-Fläche
DONUT_R = 52
DONUT_C = 2 * pi * DONUT_R
# Trend: Linie mit Fläche in einer festen Zeichenfläche; CSS skaliert nur die Breite,
# Punkte bleiben rund (Nulllängen-Striche mit vector-effect="non-scaling-stroke")
TREND_W, TREND_H, TREND_TOP, TREND_BOTTOM = 1000, 100, 10, 6
AXIS_LABELS = 12


def _rate(success: int, scored: int):
    return round(100 * success / scored) if scored else None


def _donut(counts: dict) -> list[dict]:
    """Bögen für den Ring als stroke-dasharray, ohne Inline-Styles (CSP)"""
    parts = [("success", counts["success"]), ("failed", counts["failed"]), ("error", counts["error"])]
    total = sum(v for _, v in parts)
    out, offset = [], 0.0
    for name, value in parts:
        if not value:
            continue
        length = DONUT_C * value / total
        out.append({"cls": name, "dash": f"{length:.2f} {DONUT_C - length:.2f}", "offset": f"{-offset:.2f}"})
        offset += length
    return out


def _tone(rate) -> str:
    return "good" if rate >= 80 else "warn" if rate >= 50 else "bad"


def _fmt(dt, fmt: str) -> str:
    return formats.date_format(timezone.localtime(dt), fmt)


def _y(rate: int) -> float:
    return TREND_TOP + (100 - rate) / 100 * (TREND_H - TREND_TOP - TREND_BOTTOM)


def _labels(rng, start, end) -> tuple[str, str]:
    """(Tooltip-Text, Achsenbeschriftung) für einen Abschnitt"""
    if rng.bucket == "hour":
        return _("%(von)s bis %(bis)s") % {"von": _fmt(start, "D d.m. H:i"), "bis": _fmt(end, "H:i")}, _fmt(start, "H")
    if rng.bucket == "day":
        return _fmt(start, "D d.m."), _fmt(start, "d.m.")
    last = min(end, rng.end) - timedelta(seconds=1)
    return _("%(von)s bis %(bis)s") % {"von": _fmt(start, "d.m."), "bis": _fmt(last, "d.m.")}, _fmt(start, "d.m.")


def _trend(qs, rng) -> dict:
    spans = timerange.buckets(rng)
    starts = [a for a, _ in spans]
    trunc = TruncHour if rng.bucket == "hour" else TruncDay
    rows = (
        qs.filter(status__in=SCORED, created_at__gte=rng.start, created_at__lt=rng.end)
        .annotate(t=trunc("created_at", tzinfo=timezone.get_current_timezone()))
        .values("t")
        .annotate(total=Count("id"), ok=Count("id", filter=Q(status=S.SUCCESS)))
    )
    totals = [[0, 0] for _ in spans]
    for r in rows:
        i = bisect_right(starts, r["t"]) - 1
        if 0 <= i < len(spans):
            totals[i][0] += r["ok"]
            totals[i][1] += r["total"]

    n = len(spans)
    step = ceil(n / AXIS_LABELS)
    now_word = _("Jetzt") if rng.bucket == "hour" else _("Heute")
    cols, points = [], []
    for i, ((a, b), (ok, total)) in enumerate(zip(spans, totals, strict=True)):
        rate = _rate(ok, total)
        tip, axis = _labels(rng, a, b)
        if rate is None:
            tip += ": " + _("keine Jobs")
        else:
            tip += ": " + ngettext("%(rate)s%% von %(total)s Job", "%(rate)s%% von %(total)s Jobs", total) % {
                "rate": rate,
                "total": total,
            }
        if (n - 1 - i) % step:
            axis = ""
        elif i == n - 1 and not rng.is_custom:
            axis = now_word
        cols.append({"tip": tip, "axis": axis})
        if rate is not None:
            # Koordinaten als Text: sonst setzt die deutsche Lokalisierung Kommas ein, die SVG nicht versteht
            points.append(
                {
                    "rate": rate,
                    "tone": _tone(rate),
                    "x": f"{(i + 0.5) * TREND_W / n:.1f}",
                    "y": f"{_y(rate):.1f}",
                    "last": False,
                    "label": _labels(rng, a, b)[1],
                }
            )
    line = area = ""
    if points:
        points[-1]["last"] = True
        line = "M" + " L".join(f"{p['x']} {p['y']}" for p in points)
        if len(points) > 1:
            base = f"{TREND_H}"
            area = f"{line} L{points[-1]['x']} {base} L{points[0]['x']} {base} Z"
    delta = points[-1]["rate"] - points[0]["rate"] if len(points) >= 2 else None
    return {
        "cols": cols,
        "points": points,
        "line": line,
        "area": area,
        "delta": delta,
        "since": points[0]["label"] if delta is not None else "",
        "box": f"0 0 {TREND_W} {TREND_H}",
        "grid": [f"{_y(100):.1f}", f"{_y(50):.1f}", f"{_y(0):.1f}"],
        "single": len(points) == 1,
        "single_rate": points[0]["rate"] if len(points) == 1 else None,
        "unit": {"hour": "Stunde", "day": "Tag", "week": "Woche"}[rng.bucket],
        "title": {
            "hour": _("Erfolgsquote pro Stunde, %(range)s"),
            "day": _("Erfolgsquote pro Tag, %(range)s"),
            "week": _("Erfolgsquote pro Woche, %(range)s"),
        }[rng.bucket]
        % {"range": rng.label},
        "single_note": (
            {
                "hour": _("Nur in einer Stunde Jobs (%(rate)s%%), ein Verlauf entsteht ab zwei"),
                "day": _("Nur an einem Tag Jobs (%(rate)s%%), ein Verlauf entsteht ab zwei"),
                "week": _("Nur in einer Woche Jobs (%(rate)s%%), ein Verlauf entsteht ab zwei"),
            }[rng.bucket]
            % {"rate": points[0]["rate"]}
            if len(points) == 1
            else ""
        ),
    }


def build(qs, rng) -> dict:
    window = qs.filter(created_at__gte=rng.start, created_at__lt=rng.end)
    agg = window.aggregate(**{s: Count("id", filter=Q(status=s)) for s in S.values})
    counts = {k: agg[k] for k in ("success", "failed", "error", "canceled", "running", "queued")}
    scored = counts["success"] + counts["failed"] + counts["error"]

    prev = qs.filter(created_at__gte=rng.prev_start, created_at__lt=rng.prev_end, status__in=BAD).count()
    delta_failures = counts["failed"] + counts["error"] - prev

    # Pro Job-Template der letzte abgeschlossene Job im Zeitraum
    latest, had_bad = {}, set()
    for r in window.filter(template__isnull=False, status__in=SCORED).order_by("created_at", "id"):
        if r.status in BAD:
            had_bad.add(r.template_id)
        latest[r.template_id] = r
    fixed = sum(1 for tid, r in latest.items() if r.status == S.SUCCESS and tid in had_bad)
    fix_first = sorted((r for r in latest.values() if r.status in BAD), key=lambda r: r.created_at, reverse=True)
    fix_first = fix_first[:FIX_FIRST_MAX]
    for r in fix_first:
        found = hints(r)
        r.hint = found[0] if found else ""

    hosts = set()
    for stats in window.exclude(stats={}).values_list("stats", flat=True):
        hosts.update((stats or {}).keys())

    return {
        "range": rng,
        "counts": counts,
        "scored": scored,
        "rate": _rate(counts["success"], scored),
        "donut": _donut(counts),
        "donut_c": f"{DONUT_C:.2f}",
        "delta_failures": delta_failures,
        "fixed": fixed,
        "hosts": len(hosts),
        "fix_first": fix_first,
        "trend": _trend(qs, rng),
        "recent": list(window.select_related("project", "created_by")[:8]),
    }
