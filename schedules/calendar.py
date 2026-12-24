"""Wochen- und Monatsansicht der Zeitpläne: was startet wann, was startet gleichzeitig und wann ist Apply gesperrt"""

from datetime import date, datetime, time, timedelta

from django.utils import timezone

from schedules.cron import Cron
from schedules.models import Window
from schedules.windows import _state, applicable

# Öfter als so viele Starts an einem Tag: eine Zeile pro Tag statt vieler Einträge
MANY = 6
MAX_WEEKS = 52
MAX_MONTHS = 12
PER_DAY = 4  # Einträge pro Tag im Monat, den Rest zeigt die Woche


def monday(value: str = "") -> date:
    """Montag der gewünschten Woche. Vergangene Wochen gibt es nicht: der Verlauf steht bei den Jobs"""
    this = timezone.localdate()
    this -= timedelta(days=this.weekday())
    try:
        wanted = date.fromisoformat(value)
    except ValueError:
        return this
    last = this + timedelta(weeks=MAX_WEEKS)
    if not this <= wanted <= last + timedelta(days=6):
        return this if wanted < this else last
    return wanted - timedelta(days=wanted.weekday())


def _events(schedules, days, now, project_id) -> list[dict]:
    rules: dict = {}
    out = []
    for s in schedules:
        inv = s.template.inventory
        if inv not in rules:
            rules[inv] = applicable(project_id, inv)
        cron = Cron.parse(s.cron)
        for index, day in enumerate(days):
            times = cron.times_on(day)
            many = len(times) > MANY
            for at in times[:1] if many else times:
                window = _state(rules[inv], at)[0] if s.mode == "run" and not many else None
                past = max(times) < now if many else at < now
                out.append(
                    {"s": s, "at": at, "day": index, "many": len(times) if many else 0, "past": past, "blocked": window}
                )
    out.sort(key=lambda e: (e["at"], e["s"].template.name.lower(), e["s"].pk))
    return out


def _windows(project, days) -> dict[tuple[int, int], dict]:
    """(Tag, Stunde) → {"block": Namen, "maintenance": Namen}"""
    found: dict[tuple[int, int], dict] = {}
    start = timezone.make_aware(datetime.combine(days[0], time(0)))
    for w in project.windows.filter(enabled=True):
        for begin, end in w.periods(start):
            for index, day in enumerate(days):
                for hour in range(24):
                    a = timezone.make_aware(datetime.combine(day, time(hour)))
                    if begin < a + timedelta(hours=1) and end > a:
                        names = found.setdefault((index, hour), {}).setdefault(w.kind, [])
                        if w.name not in names:
                            names.append(w.name)
    return found


def _mark_together(single: list[dict]) -> None:
    """Gleiche Minute, gleiches Inventory: beide Jobs ändern zur selben Zeit dieselben Hosts"""
    seen: dict = {}
    for e in single:
        seen.setdefault((e["at"], e["s"].template.inventory_id), []).append(e)
    for same in seen.values():
        for e in same:
            e["together"] = len(same) > 1 and e["s"].template.inventory_id is not None


def _shift(first: date, months: int) -> date:
    years, month = divmod(first.month - 1 + months, 12)
    return date(first.year + years, month + 1, 1)


def first_of_month(value: str = "") -> date:
    """Erster Tag des gewünschten Monats (2026-12), vom laufenden bis ein Jahr voraus"""
    this = timezone.localdate().replace(day=1)
    try:
        wanted = date.fromisoformat(f"{value}-01")
    except ValueError:
        return this
    return min(max(wanted, this), _shift(this, MAX_MONTHS))


def month(project, first: date) -> dict:
    now, today, this = timezone.now(), timezone.localdate(), timezone.localdate().replace(day=1)
    following = _shift(first, 1)
    start = first - timedelta(days=first.weekday())
    count = ((following - start).days + 6) // 7 * 7
    days = [start + timedelta(days=i) for i in range(count)]
    schedules = list(project.schedules.filter(enabled=True).select_related("template__inventory"))
    # Vergangene Tage bleiben leer: was wirklich lief, steht bei den Jobs
    events = [e for e in _events(schedules, days, now, project.pk) if days[e["day"]] >= today]
    _mark_together([e for e in events if not e["many"]])
    cells = [
        {"date": d, "today": d == today, "past": d < today, "other": d.month != first.month, "events": []} for d in days
    ]
    for e in events:
        cells[e["day"]]["events"].append(e)
    for c in cells:
        shown = PER_DAY if len(c["events"]) <= PER_DAY else PER_DAY - 1
        c["shown"], c["more"] = c["events"][:shown], len(c["events"][shown:])
    inside = [c for c in cells if not c["other"]]
    return {
        "weeks": [cells[i : i + 7] for i in range(0, count, 7)],
        "agenda": [c for c in inside if c["events"]],
        "count": sum(len(c["events"]) for c in inside),
        "previous": _shift(first, -1) if first > this else None,
        "next": following if first < _shift(this, MAX_MONTHS) else None,
        "is_current": first == this,
        "has_blocked": any(e["blocked"] for e in events),
        "has_together": any(e.get("together") for e in events),
    }


def week(project, start: date) -> dict:
    now = timezone.now()
    today = timezone.localdate()
    days = [start + timedelta(days=i) for i in range(7)]
    schedules = list(project.schedules.filter(enabled=True).select_related("template__inventory"))
    events = _events(schedules, days, now, project.pk)
    zones = _windows(project, days)
    single = [e for e in events if not e["many"]]
    _mark_together(single)
    cells: dict[tuple[int, int], list] = {}
    for e in single:
        cells.setdefault((e["day"], timezone.localtime(e["at"]).hour), []).append(e)
    used = {hour for _day, hour in cells}
    hours = range(min(used), max(used) + 1) if used else []
    rows, gap = [], []
    for hour in hours:
        if hour not in used:
            gap.append(hour)
            continue
        if len(gap) == 1:
            rows.append(_row(gap[0], days, cells, zones))
        elif gap:
            rows.append({"gap": (gap[0], gap[-1] + 1)})
        gap = []
        rows.append(_row(hour, days, cells, zones))
    head = [{"date": d, "today": d == today, "past": d < today} for d in days]
    always = [[e for e in events if e["many"] and e["day"] == i] for i in range(7)]
    agenda = [{**h, "events": always[i] + [e for e in single if e["day"] == i]} for i, h in enumerate(head)]
    first = today - timedelta(days=today.weekday())
    return {
        "days": head,
        "rows": rows,
        "always": always if any(always) else [],
        "agenda": agenda,
        "count": len(events),
        "previous": start - timedelta(days=7) if start > first else None,
        "next": start + timedelta(days=7) if start < first + timedelta(weeks=MAX_WEEKS) else None,
        "is_current": start == first,
        "end": days[-1],
        "has_block": any(Window.Kind.BLOCK in z for z in zones.values()),
        "has_maintenance": any(Window.Kind.MAINTENANCE in z for z in zones.values()),
        "has_blocked": any(e["blocked"] for e in events),
        "has_together": any(e.get("together") for e in events),
    }


def _row(hour: int, days, cells, zones) -> dict:
    return {
        "hour": hour,
        "cells": [
            {
                "events": cells.get((i, hour), []),
                "block": ", ".join(zones.get((i, hour), {}).get(Window.Kind.BLOCK, [])),
                "maintenance": ", ".join(zones.get((i, hour), {}).get(Window.Kind.MAINTENANCE, [])),
                "today": day == timezone.localdate(),
            }
            for i, day in enumerate(days)
        ],
    }
