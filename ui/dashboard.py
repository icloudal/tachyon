"""Kennzahlen für die Übersicht: Erfolgsquote, Zähler, Veränderung, Trend und was zuerst zu beheben ist

Gezählt werden nur Jobs aus dem übergebenen QuerySet (die Ansicht übergibt nur sichtbare Projekte).
Abgebrochene Jobs fließen nicht in die Erfolgsquote ein, sie sagen nichts über das Playbook aus.
"""

from bisect import bisect_right
from datetime import timedelta
from math import ceil, pi

from django.db.models import Count, Max, Q
from django.db.models.functions import TruncDay, TruncHour
from django.utils import formats, timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from hosts.models import HostResult
from runs.diagnose import hints
from runs.models import Run
from ui import timerange

FIX_FIRST_MAX = 6
TROUBLE_MAX = 5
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
        jobs, share = _("Jobs"), _("Anteil") + f": {round(100 * value / total)} %"
        out.append(
            {
                "cls": name,
                "dash": f"{length:.2f} {DONUT_C - length:.2f}",
                "offset": f"{-offset:.2f}",
                "tip": f"{S(name).label}\n{jobs}: {value}\n{share}",
            }
        )
        offset += length
    return out


def _tone(rate) -> str:
    return "good" if rate >= 80 else "warn" if rate >= 50 else "bad"


def _fmt(dt, fmt: str) -> str:
    return formats.date_format(timezone.localtime(dt), fmt)


def _y(rate: int) -> float:
    return TREND_TOP + (100 - rate) / 100 * (TREND_H - TREND_TOP - TREND_BOTTOM)


def _curve(xy: list[tuple[float, float]]) -> str:
    """Weiche Kurve genau durch alle Punkte (monotone kubische Interpolation nach Fritsch und Carlson).
    Zwischen zwei Punkten bleibt sie immer zwischen deren Werten, zeigt also nie mehr als 100 oder weniger als 0 %"""
    out = f"M{xy[0][0]:.1f} {xy[0][1]:.1f}"
    if len(xy) < 2:
        return out
    dx = [b[0] - a[0] for a, b in zip(xy, xy[1:], strict=False)]
    slope = [(b[1] - a[1]) / d for a, b, d in zip(xy, xy[1:], dx, strict=False)]
    tangent = [slope[0]]
    for h0, h1, s0, s1 in zip(dx, dx[1:], slope, slope[1:], strict=False):
        if s0 * s1 <= 0:
            tangent.append(0.0)  # Hoch- oder Tiefpunkt: waagrecht
        else:
            w0, w1 = 2 * h1 + h0, h1 + 2 * h0
            tangent.append((w0 + w1) / (w0 / s0 + w1 / s1))
    tangent.append(slope[-1])
    for i, d in enumerate(dx):
        (x0, y0), (x1, y1) = xy[i], xy[i + 1]
        out += (
            f" C{x0 + d / 3:.1f} {y0 + tangent[i] * d / 3:.1f}"
            f" {x1 - d / 3:.1f} {y1 - tangent[i + 1] * d / 3:.1f} {x1:.1f} {y1:.1f}"
        )
    return out


def _labels(rng, start, end) -> tuple[str, str]:
    """(Tooltip-Text, Achsenbeschriftung) für einen Abschnitt"""
    if rng.bucket == "hour":
        return _("%(von)s bis %(bis)s") % {"von": _fmt(start, "D d.m. H:i"), "bis": _fmt(end, "H:i")}, _fmt(
            start, "H:i"
        )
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
    cols, points, bars = [], [], []
    peak = max((total for _ok, total in totals), default=0)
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
        # minor: auf schmalen Bildschirmen ausgeblendet, dort bleibt jede dritte Beschriftung
        cols.append(
            {
                "tip": tip, "axis": axis, "minor": bool((n - 1 - i) // step % 3),
                "from": str(int(a.timestamp())), "to": str(ceil(b.timestamp())),
            }
        )  # fmt: skip
        if total:
            # Breite 70 % eines Abschnitts; Höhen im Verhältnis zum Abschnitt mit den meisten Jobs
            good, all_ = 100 * ok / peak, 100 * total / peak
            x, width = f"{(i + 0.15) * TREND_W / n:.1f}", f"{0.7 * TREND_W / n:.1f}"
            if good:
                bars.append({"cls": "ok", "x": x, "w": width, "y": f"{100 - good:.1f}", "h": f"{good:.1f}"})
            if all_ > good:
                bars.append({"cls": "bad", "x": x, "w": width, "y": f"{100 - all_:.1f}", "h": f"{all_ - good:.1f}"})
        if rate is not None:
            # Koordinaten als Text: sonst setzt die deutsche Lokalisierung Kommas ein, die SVG nicht versteht
            points.append(
                {
                    "rate": rate,
                    "tone": _tone(rate),
                    "x": f"{(i + 0.5) * TREND_W / n:.1f}",
                    "y": f"{_y(rate):.1f}",
                    # Punkte in Prozent für eine eigene SVG-Ebene ohne Verzerrung (bleiben rund in jedem Browser)
                    "px": f"{(i + 0.5) * 100 / n:.2f}%",
                    "py": f"{_y(rate) * 100 / TREND_H:.2f}%",
                    "last": False,
                    "label": _labels(rng, a, b)[1],
                }
            )
    line = area = ""
    if points:
        points[-1]["last"] = True
        line = _curve([(float(p["x"]), float(p["y"])) for p in points])
        if len(points) > 1:
            base = f"{_y(0):.1f}"
            area = f"{line} L{points[-1]['x']} {base} L{points[0]['x']} {base} Z"
    return {
        "cols": cols,
        "bars": bars,
        "peak": peak,
        "points": points,
        "line": line,
        "area": area,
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


class Stats(dict):
    """Kennzahlen eines Zeitraums. Jede wird erst berechnet, wenn ein Widget sie braucht, und dann behalten"""

    def __init__(self, qs, rng):
        super().__init__(range=rng)
        self.qs, self.rng = qs, rng
        self.window = qs.filter(created_at__gte=rng.start, created_at__lt=rng.end)

    def __missing__(self, key):
        fn = getattr(self, f"_{key}", None)
        if fn is None:
            raise KeyError(key)
        self[key] = value = fn()
        return value

    def _counts(self):
        agg = self.window.aggregate(**{s: Count("id", filter=Q(status=s)) for s in S.values})
        return {k: agg[k] for k in ("success", "failed", "error", "canceled", "running", "queued")}

    def _scored(self):
        return sum(self["counts"][k] for k in ("success", "failed", "error"))

    def _rate(self):
        return _rate(self["counts"]["success"], self["scored"])

    def _donut(self):
        return _donut(self["counts"])

    def _donut_c(self):
        return f"{DONUT_C:.2f}"

    def _delta_failures(self):
        rng = self.rng
        prev = self.qs.filter(created_at__gte=rng.prev_start, created_at__lt=rng.prev_end, status__in=BAD).count()
        return self["counts"]["failed"] + self["counts"]["error"] - prev

    def _latest(self):
        """Pro Job-Template der letzte abgeschlossene Job im Zeitraum"""
        return list(
            self.window.filter(template__isnull=False, status__in=SCORED)
            .order_by("template_id", "-created_at", "-id")
            .distinct("template_id")
            .select_related("project")
            .defer("stats", "timeline")
        )

    def _fixed(self):
        good = [r.template_id for r in self["latest"] if r.status == S.SUCCESS]
        return self.window.filter(template__in=good, status__in=BAD).values("template").distinct().count()

    def _fix_first(self):
        rows = sorted((r for r in self["latest"] if r.status in BAD), key=lambda r: r.created_at, reverse=True)
        for r in rows[:FIX_FIRST_MAX]:
            found = hints(r)
            r.hint = found[0] if found else ""
        return rows[:FIX_FIRST_MAX]

    def _hosts(self):
        """Hosts mit mindestens einem Fehler, gleiche Namen in zwei Projekten sind zwei Hosts"""
        bad = HostResult.objects.filter(run__in=self.window, state__in=["failed", "unreachable"])
        return bad.values("project", "host").distinct().count()

    def _trouble(self):
        return list(
            HostResult.objects.filter(run__in=self.window, state__in=["failed", "unreachable"])
            .order_by()
            .values("host", "run__project__slug", "run__project__name")
            .annotate(n=Count("id"), last=Max("run_id"), when=Max("run__created_at"))
            .order_by("-n", "host")[:TROUBLE_MAX]
        )

    def _trend(self):
        return _trend(self.qs, self.rng)

    def _recent(self):
        return list(self.window.select_related("project", "created_by").defer("stats", "timeline")[:20])


def build(qs, rng) -> Stats:
    return Stats(qs, rng)
