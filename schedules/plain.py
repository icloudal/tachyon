"""Zeitpläne ohne Cron-Kenntnisse: Rhythmus, Wochentage und Uhrzeit statt «0 3 * * 1-5»

Gespeichert wird weiter ein Cron-Ausdruck, die Person sieht ihn nie. Ein alter Ausdruck, den es hier nicht gibt, bleibt
unverändert, bis jemand einen anderen Rhythmus wählt
"""

from django import forms
from django.utils.dates import WEEKDAYS
from django.utils.translation import gettext_lazy as _

from schedules.cron import Cron, CronError, describe

DAILY, WEEKLY, MONTHLY, OFTEN, KEEP = "daily", "weekly", "monthly", "often", "keep"
RHYTHMS = [(DAILY, _("Täglich")), (WEEKLY, _("Wochentage")), (MONTHLY, _("Monatlich")), (OFTEN, _("Mehrmals am Tag"))]


MINUTES, HOURS = (5, 10, 15, 30), (2, 3, 4, 6, 8, 12)
INTERVALS = [*(f"*/{n} * * * *" for n in MINUTES), "0 * * * *", *(f"0 */{n} * * *" for n in HOURS)]


def split(expr: str) -> dict:
    """Felder des Formulars zu einem Ausdruck; Rhythmus «keep», wenn er sich so nicht ausdrücken lässt"""
    keep = {"rhythm": KEEP}
    try:
        cron = Cron.parse(expr)
    except CronError:
        return keep
    expr = " ".join(expr.split())
    if expr in INTERVALS:
        return {"rhythm": OFTEN, "interval": expr}
    if len(cron.minutes) != 1 or len(cron.hours) != 1 or len(cron.months) != 12:
        return keep
    out = {"time": f"{min(cron.hours):02d}:{min(cron.minutes):02d}"}
    if cron.day_any and cron.weekday_any:
        return {**out, "rhythm": DAILY}
    if cron.day_any:
        return {**out, "rhythm": WEEKLY, "weekdays": sorted((d - 1) % 7 for d in cron.weekdays)}
    if cron.weekday_any and len(cron.days) == 1 and max(cron.days) <= 28:
        return {**out, "rhythm": MONTHLY, "day": min(cron.days)}
    return keep


class RhythmForm(forms.Form):
    """Teil des Zeitplan-Formulars und zugleich die Prüfung der Vorschau"""

    rhythm = forms.ChoiceField(label=_("Rhythmus"), widget=forms.Select(attrs={"data-choice": ""}))
    weekdays = forms.TypedMultipleChoiceField(
        label=_("Wochentage"),
        choices=[(n, WEEKDAYS[n]) for n in range(7)],
        coerce=int,
        required=False,
        initial=list(range(5)),
        widget=forms.CheckboxSelectMultiple,
    )
    day = forms.TypedChoiceField(
        label=_("Tag im Monat"), choices=[(n, f"{n}.") for n in range(1, 29)], coerce=int, required=False, initial=1
    )
    time = forms.TimeField(
        label=_("Uhrzeit"),
        required=False,
        initial="03:00",
        widget=forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
    )
    interval = forms.ChoiceField(label=_("Intervall"), required=False, initial="0 * * * *")

    def __init__(self, *args, current: str = "", **kwargs):
        self.current = current
        if current:
            kwargs["initial"] = {**split(current), **(kwargs.get("initial") or {})}
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        # Erst hier in Worten, damit die Sprache der Person gilt
        self.fields["interval"].choices = [(expr, describe(expr)) for expr in INTERVALS]
        old = current and split(current)["rhythm"] == KEEP
        self.fields["rhythm"].choices = RHYTHMS + ([(KEEP, _("Individuell"))] if old else [])

    def clean(self):
        data = super().clean()
        rhythm = data.get("rhythm")
        if rhythm == WEEKLY and not data.get("weekdays") and "weekdays" not in self.errors:
            self.add_error("weekdays", _("Bitte mindestens einen Tag wählen"))
        if rhythm in (DAILY, WEEKLY, MONTHLY) and data.get("time") is None and "time" not in self.errors:
            self.add_error("time", _("Bitte eine Uhrzeit wählen"))
        if rhythm == OFTEN and not data.get("interval") and "interval" not in self.errors:
            self.add_error("interval", _("Bitte ein Intervall wählen"))
        return data

    @property
    def cron(self) -> str:
        data = self.cleaned_data
        if data["rhythm"] == KEEP:
            return self.current
        if data["rhythm"] == OFTEN:
            return data["interval"]
        at = f"{data['time'].minute} {data['time'].hour}"
        if data["rhythm"] == WEEKLY and len(data["weekdays"]) < 7:
            return f"{at} * * {','.join(str(d) for d in sorted((d + 1) % 7 for d in data['weekdays']))}"
        return f"{at} {data['day'] or 1} * *" if data["rhythm"] == MONTHLY else f"{at} * * *"
