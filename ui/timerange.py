"""Zeitraum für Auswertungen: feste Vorgaben oder ein eigener Bereich von/bis, wie in einem SIEM

Vorgaben in Tagen zählen ganze Kalendertage einschließlich heute. Die Auflösung der Zeitreihe
richtet sich nach der Länge: Stunden bis 2 Tage, Tage bis 92 Tage, darüber Wochen.
Ungültige Eingaben fallen auf die Standardvorgabe zurück, nie auf einen ungeprüften Wert.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

PRESETS = {
    "24h": gettext_lazy("24 Std."),
    "7": gettext_lazy("7 Tage"),
    "14": gettext_lazy("14 Tage"),
    "30": gettext_lazy("30 Tage"),
    "90": gettext_lazy("90 Tage"),
}
LABELS = {
    "24h": gettext_lazy("letzte 24 Std."),
    "7": gettext_lazy("letzte 7 Tage"),
    "14": gettext_lazy("letzte 14 Tage"),
    "30": gettext_lazy("letzte 30 Tage"),
    "90": gettext_lazy("letzte 90 Tage"),
}
CUSTOM = "eigen"
DEFAULT = "30"
MAX_DAYS = 366


@dataclass(frozen=True)
class Range:
    key: str
    start: datetime
    end: datetime
    von: date
    bis: date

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
        if self.von == self.bis:
            return self.von.strftime("%d.%m.%Y")
        return _("%(von)s bis %(bis)s") % {"von": f"{self.von:%d.%m.%Y}", "bis": f"{self.bis:%d.%m.%Y}"}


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
    """Liefert den Zeitraum und, falls ein eigener Bereich ungültig war, eine Fehlermeldung"""
    now = now or timezone.now()
    key = params.get("zeitraum") or DEFAULT
    if key in PRESETS:
        return _preset(key, now), None
    if key != CUSTOM:
        return _preset(DEFAULT, now), None

    tz = timezone.get_current_timezone()
    today = timezone.localtime(now, tz).date()
    von, bis = _parse(params.get("von")), _parse(params.get("bis"))
    error = None
    if not von or not bis:
        error = _("Bitte Start- und Enddatum angeben")
    elif von > bis:
        error = _("Das Startdatum liegt nach dem Enddatum")
    elif bis > today:
        error = _("Das Enddatum liegt in der Zukunft")
    elif (bis - von).days + 1 > MAX_DAYS:
        error = _("Der Zeitraum darf höchstens %(days)s Tage lang sein") % {"days": MAX_DAYS}
    if error:
        return _preset(DEFAULT, now), error
    end = min(_midnight(bis + timedelta(days=1), tz), now)
    return Range(CUSTOM, _midnight(von, tz), end, von, bis), None


def buckets(r: Range) -> list[tuple[datetime, datetime]]:
    """Lückenlose Abschnitte [Beginn, Ende) über den ganzen Zeitraum"""
    step = {"hour": timedelta(hours=1), "day": timedelta(days=1), "week": timedelta(days=7)}[r.bucket]
    tz = timezone.get_current_timezone()
    out, cur = [], r.start
    while cur < r.end:
        if r.bucket == "hour":
            nxt = cur + step
        else:
            # Kalenderschritte in Ortszeit, damit Sommerzeitwechsel keine Tage verschieben
            nxt = _midnight(timezone.localtime(cur, tz).date() + step, tz)
        out.append((cur, nxt))
        cur = nxt
    return out
