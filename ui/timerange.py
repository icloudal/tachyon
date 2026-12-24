"""Period for evaluations: fixed presets or an own range from/to, as in a SIEM

Presets in days count whole calendar days including today. The resolution of the time series depends on the length:
hours up to 2 days, days up to 92 days, weeks above that. Invalid input falls back to the default preset, never to
an unchecked value."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

PRESETS = {
    "24h": gettext_lazy("24 h"),
    "7": gettext_lazy("7 days"),
    "14": gettext_lazy("14 days"),
    "30": gettext_lazy("30 days"),
    "90": gettext_lazy("90 days"),
}
LABELS = {
    "24h": gettext_lazy("last 24 h"),
    "7": gettext_lazy("last 7 days"),
    "14": gettext_lazy("last 14 days"),
    "30": gettext_lazy("last 30 days"),
    "90": gettext_lazy("last 90 days"),
}
CUSTOM = "custom"
DEFAULT = "30"
MAX_DAYS = 366


@dataclass(frozen=True)
class Range:
    key: str
    start: datetime
    end: datetime
    first: date
    last: date

    @property
    def bucket(self) -> str:
        span = self.end - self.start
        if span <= timedelta(days=2):
            return "hour"
        return "day" if span <= timedelta(days=92) else "week"

    @property
    def prev_end(self) -> datetime:
        return self.start

    @property
    def prev_start(self) -> datetime:
        return self.start - (self.end - self.start)

    @property
    def is_custom(self) -> bool:
        return self.key == CUSTOM

    @property
    def label(self) -> str:
        if self.key in PRESETS:
            return str(LABELS[self.key])
        if self.first == self.last:
            return self.first.strftime("%d.%m.%Y")
        return _("%(start)s to %(end)s") % {"start": f"{self.first:%d.%m.%Y}", "end": f"{self.last:%d.%m.%Y}"}


def _midnight(d: date, tz) -> datetime:
    return datetime.combine(d, time.min, tzinfo=tz)


def _preset(key: str, now: datetime) -> Range:
    tz = timezone.get_current_timezone()
    local = timezone.localtime(now, tz)
    if key == "24h":
        start = local.replace(minute=0, second=0, microsecond=0) - timedelta(hours=23)
    else:
        start = _midnight(local.date() - timedelta(days=int(key) - 1), tz)
    return Range(key, start, now, timezone.localtime(start, tz).date(), local.date())


def _parse(value) -> date | None:
    try:
        return date.fromisoformat(str(value or ""))
    except ValueError:
        return None


def resolve(params, now: datetime | None = None) -> tuple[Range, str | None]:
    """Returns the period and, if an own range was invalid, an error message"""
    now = now or timezone.now()
    key = params.get("period") or DEFAULT
    if key in PRESETS:
        return _preset(key, now), None
    if key != CUSTOM:
        return _preset(DEFAULT, now), None

    tz = timezone.get_current_timezone()
    today = timezone.localtime(now, tz).date()
    first, last = _parse(params.get("from")), _parse(params.get("to"))
    error = None
    if not first or not last:
        error = _("Please enter start and end date")
    elif first > last:
        error = _("The start date is after the end date")
    elif last > today:
        error = _("The end date is in the future")
    elif (last - first).days + 1 > MAX_DAYS:
        error = _("The period may be at most %(days)s days long") % {"days": MAX_DAYS}
    if error:
        return _preset(DEFAULT, now), error
    end = min(_midnight(last + timedelta(days=1), tz), now)
    return Range(CUSTOM, _midnight(first, tz), end, first, last), None


def buckets(r: Range) -> list[tuple[datetime, datetime]]:
    """Slices [start, end) without gaps over the whole period"""
    step = {"hour": timedelta(hours=1), "day": timedelta(days=1), "week": timedelta(days=7)}[r.bucket]
    tz = timezone.get_current_timezone()
    out, cur = [], r.start
    while cur < r.end:
        if r.bucket == "hour":
            nxt = cur + step
        else:
            # Calendar steps in local time, so that daylight saving changes do not shift days
            nxt = _midnight(timezone.localtime(cur, tz).date() + step, tz)
        out.append((cur, nxt))
        cur = nxt
    return out
