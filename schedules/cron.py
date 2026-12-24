"""Cron expressions with 5 fields (minute hour day month weekday), without an extra package

Supported: *, numbers, lists (1,15), ranges (1-5), steps (*/15, 0-30/10) and weekday 0 or 7 = Sunday. As with cron:
if day and weekday are both restricted, one match is enough. Calculated in the time zone of Tachyon (TIME_ZONE)"""

from dataclasses import dataclass
from datetime import datetime, time, timedelta

from django.utils import timezone
from django.utils.dates import WEEKDAYS_ABBR
from django.utils.translation import gettext as _

FIELDS = (("minute", 0, 59), ("hour", 0, 23), ("day", 1, 31), ("month", 1, 12), ("weekday", 0, 7))
MAX_DAYS = 366 * 4  # e.g. 29 February


class CronError(ValueError):
    pass


def _field(text: str, low: int, high: int) -> frozenset[int]:
    out: set[int] = set()
    for part in text.split(","):
        if not part:
            raise CronError(_("empty entry"))
        rng, _sep, step_s = part.partition("/")
        step = 1
        if _sep:
            if not step_s.isdigit() or int(step_s) < 1:
                raise CronError(_("invalid step: %(part)s") % {"part": part})
            step = int(step_s)
        if rng == "*":
            a, b = low, high
        elif "-" in rng:
            a_s, b_s = rng.split("-", 1)
            if not (a_s.isdigit() and b_s.isdigit()):
                raise CronError(_("invalid range: %(part)s") % {"part": part})
            a, b = int(a_s), int(b_s)
        elif rng.isdigit():
            a = int(rng)
            b = high if _sep else a
        else:
            raise CronError(_("invalid value: %(part)s") % {"part": part})
        if not (low <= a <= high and low <= b <= high and a <= b):
            raise CronError(_("outside %(low)s–%(high)s: %(part)s") % {"low": low, "high": high, "part": part})
        out.update(range(a, b + 1, step))
    return frozenset(out)


@dataclass(frozen=True)
class Cron:
    minutes: frozenset[int]
    hours: frozenset[int]
    days: frozenset[int]
    months: frozenset[int]
    weekdays: frozenset[int]  # 0 = Sunday
    day_any: bool
    weekday_any: bool

    @classmethod
    def parse(cls, expr: str) -> "Cron":
        parts = (expr or "").split()
        if len(parts) != 5:
            raise CronError(_("exactly 5 fields: minute hour day month weekday"))
        values = [_field(p, lo, hi) for p, (_n, lo, hi) in zip(parts, FIELDS, strict=True)]
        weekdays = frozenset(0 if d == 7 else d for d in values[4])
        return cls(values[0], values[1], values[2], values[3], weekdays, parts[2] == "*", parts[4] == "*")

    def _day_matches(self, d) -> bool:
        dom = d.day in self.days
        dow = (d.isoweekday() % 7) in self.weekdays
        if self.day_any and self.weekday_any:
            return True
        if self.day_any:
            return dow
        if self.weekday_any:
            return dom
        return dom or dow

    def times_on(self, day) -> list[datetime]:
        """All dates on one day"""
        if day.month not in self.months or not self._day_matches(day):
            return []
        tz = timezone.get_current_timezone()
        clock = [time(h, m) for h in sorted(self.hours) for m in sorted(self.minutes)]
        return [timezone.make_aware(datetime.combine(day, t), tz) for t in clock]

    def next_after(self, after: datetime) -> datetime:
        """Next time strictly after "after" (to the minute)"""
        tz = timezone.get_current_timezone()
        start = timezone.localtime(after, tz).replace(second=0, microsecond=0) + timedelta(minutes=1)
        day = start.date()
        for _day in range(MAX_DAYS):
            if day.month in self.months and self._day_matches(day):
                for h in sorted(self.hours):
                    for m in sorted(self.minutes):
                        candidate = timezone.make_aware(datetime.combine(day, time(h, m)), tz)
                        if candidate >= start:
                            return candidate
            day += timedelta(days=1)
        raise CronError(_("no matching time in the coming years"))


def describe(expr: str) -> str:
    """Common expressions in words ("Mon–Fri at 03:00"), else empty"""
    try:
        cron = Cron.parse(expr)
    except CronError:
        return ""
    minute, hour, _day, month, _weekday = expr.split()
    if month != "*" or not (cron.day_any or cron.weekday_any):
        return ""
    every_day = cron.day_any and cron.weekday_any
    if every_day and hour == "*":
        if minute.startswith("*/") and 60 % int(minute[2:]) == 0:
            return _("every %(n)s minutes") % {"n": int(minute[2:])}
        if minute == "0":
            return _("every hour")
        return _("every hour at :%(m)02d") % {"m": int(minute)} if minute.isdigit() else ""
    if every_day and minute == "0" and hour.startswith("*/") and 24 % int(hour[2:]) == 0:
        return _("every %(n)s hours") % {"n": int(hour[2:])}
    if not (minute.isdigit() and hour.isdigit()):
        return ""
    at = {"time": f"{int(hour):02d}:{int(minute):02d}"}
    if every_day:
        return _("daily at %(time)s") % at
    if cron.day_any:
        return _("%(days)s at %(time)s") % {**at, "days": _days(cron)}
    if len(cron.days) == 1:
        return _("day %(day)s of every month at %(time)s") % {**at, "day": min(cron.days)}
    return ""


def _days(cron: Cron) -> str:
    # Python counts from Monday, cron from Sunday
    days = sorted((d - 1) % 7 for d in cron.weekdays)
    names = [str(WEEKDAYS_ABBR[d]) for d in days]
    if len(days) > 2 and days == list(range(days[0], days[-1] + 1)):
        return f"{names[0]}–{names[-1]}"
    return ", ".join(names)
