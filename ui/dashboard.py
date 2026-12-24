"""Key figures for the overview: success rate, counters, change, trend and what to fix first

Only jobs from the given QuerySet are counted (the view passes only visible projects). Canceled jobs do not count
towards the success rate, they say nothing about the playbook."""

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

FIX_FIRST_MAX = 12
TROUBLE_MAX = 20
S = Run.Status
BAD = [S.FAILED, S.ERROR]
SCORED = [S.SUCCESS, S.FAILED, S.ERROR]

# Ring: radius 52 in an area of 128
DONUT_R = 52
DONUT_C = 2 * pi * DONUT_R
# Trend: line with area in a fixed drawing area; CSS only scales the width, points stay round (zero-length dashes
# with vector-effect="non-scaling-stroke")
TREND_W, TREND_H, TREND_TOP, TREND_BOTTOM = 1000, 100, 10, 6
AXIS_LABELS = 12


def _rate(success: int, scored: int):
    return round(100 * success / scored) if scored else None


def _donut(counts: dict) -> list[dict]:
    """Arcs for the ring as stroke-dasharray, without inline styles (CSP)"""
    parts = [("success", counts["success"]), ("failed", counts["failed"]), ("error", counts["error"])]
    total = sum(v for _, v in parts)
    out, offset = [], 0.0
    for name, value in parts:
        if not value:
            continue
        length = DONUT_C * value / total
        jobs, share = _("Jobs"), _("Share") + f": {round(100 * value / total)} %"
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
    """Smooth curve exactly through all points (monotone cubic interpolation by Fritsch and Carlson). Between two
    points it always stays between their values, so it never shows more than 100 or less than 0 %"""
    out = f"M{xy[0][0]:.1f} {xy[0][1]:.1f}"
    if len(xy) < 2:
        return out
    dx = [b[0] - a[0] for a, b in zip(xy, xy[1:], strict=False)]
    slope = [(b[1] - a[1]) / d for a, b, d in zip(xy, xy[1:], dx, strict=False)]
    tangent = [slope[0]]
    for h0, h1, s0, s1 in zip(dx, dx[1:], slope, slope[1:], strict=False):
        if s0 * s1 <= 0:
            tangent.append(0.0)  # High or low point: horizontal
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
    """(tooltip text, axis label) for a slice"""
    if rng.bucket == "hour":
        return _("%(start)s to %(end)s") % {"start": _fmt(start, "D d.m. H:i"), "end": _fmt(end, "H:i")}, _fmt(
            start, "H:i"
        )
    if rng.bucket == "day":
        return _fmt(start, "D d.m."), _fmt(start, "d.m.")
    last = min(end, rng.end) - timedelta(seconds=1)
    return _("%(start)s to %(end)s") % {"start": _fmt(start, "d.m."), "end": _fmt(last, "d.m.")}, _fmt(start, "d.m.")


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
    now_word = _("Now") if rng.bucket == "hour" else _("Today")
    cols, points, bars = [], [], []
    peak = max((total for _ok, total in totals), default=0)
    for i, ((a, b), (ok, total)) in enumerate(zip(spans, totals, strict=True)):
        rate = _rate(ok, total)
        tip, axis = _labels(rng, a, b)
        if rate is None:
            tip += ": " + _("no jobs")
        else:
            tip += ": " + ngettext("%(rate)s%% of %(total)s job", "%(rate)s%% of %(total)s jobs", total) % {
                "rate": rate,
                "total": total,
            }
        if (n - 1 - i) % step:
            axis = ""
        elif i == n - 1 and not rng.is_custom:
            axis = now_word
        # minor: hidden on narrow screens, every third label stays there
        cols.append(
            {
                "tip": tip, "axis": axis, "minor": bool((n - 1 - i) // step % 3),
                "from": str(int(a.timestamp())), "to": str(ceil(b.timestamp())),
            }
        )  # fmt: skip
        if total:
            # Width 70 % of a slice; heights in relation to the slice with the most jobs
            good, all_ = 100 * ok / peak, 100 * total / peak
            x, width = f"{(i + 0.15) * TREND_W / n:.1f}", f"{0.7 * TREND_W / n:.1f}"
            if good:
                bars.append({"cls": "ok", "x": x, "w": width, "y": f"{100 - good:.1f}", "h": f"{good:.1f}"})
            if all_ > good:
                bars.append({"cls": "bad", "x": x, "w": width, "y": f"{100 - all_:.1f}", "h": f"{all_ - good:.1f}"})
        if rate is not None:
            # Coordinates as text: otherwise the German localization inserts commas, which SVG does not understand
            points.append(
                {
                    "rate": rate,
                    "tone": _tone(rate),
                    "x": f"{(i + 0.5) * TREND_W / n:.1f}",
                    "y": f"{_y(rate):.1f}",
                    # Points in percent for a separate SVG layer without distortion (they stay round in every
                    # browser)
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
        "unit": {"hour": "hour", "day": "day", "week": "week"}[rng.bucket],
        "title": {
            "hour": _("Success rate per hour, %(range)s"),
            "day": _("Success rate per day, %(range)s"),
            "week": _("Success rate per week, %(range)s"),
        }[rng.bucket]
        % {"range": rng.label},
        "single_note": (
            {
                "hour": _("Jobs in only one hour (%(rate)s%%), a trend needs at least two"),
                "day": _("Jobs on only one day (%(rate)s%%), a trend needs at least two"),
                "week": _("Jobs in only one week (%(rate)s%%), a trend needs at least two"),
            }[rng.bucket]
            % {"rate": points[0]["rate"]}
            if len(points) == 1
            else ""
        ),
    }


class Stats(dict):
    """Key figures of a period. Each one is only calculated when a widget needs it, and then kept"""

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

    def _delta_failures(self):
        rng = self.rng
        prev = self.qs.filter(created_at__gte=rng.prev_start, created_at__lt=rng.prev_end, status__in=BAD).count()
        return self["counts"]["failed"] + self["counts"]["error"] - prev

    def _latest(self):
        """Per job template the last finished job in the period"""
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
        """Hosts with at least one failure, equal names in two projects are two hosts"""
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
        return list(self.window.select_related("project", "created_by").defer("stats", "timeline")[:50])


def build(qs, rng) -> Stats:
    return Stats(qs, rng)
