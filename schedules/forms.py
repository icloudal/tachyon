from django import forms
from django.utils.dates import WEEKDAYS
from django.utils.translation import gettext_lazy as _

from schedules.models import Schedule, Window
from schedules.plain import RhythmForm


class ScheduleForm(forms.ModelForm):
    class Meta:
        model = Schedule
        fields = ["template", "mode", "enabled"]

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.project = project
        self.fields["template"].queryset = project.templates.order_by("name")
        self.fields["template"].empty_label = None
        self.when = RhythmForm(self.data if self.is_bound else None, current=self.instance.cron)

    def is_valid(self):
        return all([super().is_valid(), self.when.is_valid()])

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.project = self.project
        obj.cron = self.when.cron
        # Bei Änderung des Rhythmus den nächsten Termin neu berechnen
        obj.next_run_at = obj.compute_next()
        if commit:
            obj.save()
        return obj


class WindowForm(forms.ModelForm):
    weekdays = forms.TypedMultipleChoiceField(
        label=_("Wochentage"),
        choices=[(n, WEEKDAYS[n]) for n in range(7)],
        coerce=int,
        required=False,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = Window
        fields = [
            "name", "kind", "repeat", "weekdays", "start_time", "end_time", "starts_at", "ends_at", "inventories",
            "enabled",
        ]  # fmt: skip
        widgets = {
            "start_time": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "end_time": forms.TimeInput(attrs={"type": "time"}, format="%H:%M"),
            "starts_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "ends_at": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
            "inventories": forms.CheckboxSelectMultiple,
        }

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.instance.project = project
        self.fields["inventories"].queryset = project.inventories.order_by("name")
        for name in ("starts_at", "ends_at"):
            self.fields[name].input_formats = ["%Y-%m-%dT%H:%M", "%Y-%m-%dT%H:%M:%S"]

    def clean(self):
        data = super().clean()
        if data.get("repeat") == Window.Repeat.ONCE:
            data.update(weekdays=[], start_time=None, end_time=None)
            for name in ("starts_at", "ends_at"):
                if not data.get(name) and name not in self.errors:
                    self.add_error(name, self.fields[name].error_messages["required"])
            if data.get("starts_at") and data.get("ends_at") and data["ends_at"] <= data["starts_at"]:
                self.add_error("ends_at", _("Das Ende muss nach dem Beginn liegen"))
        else:
            data.update(starts_at=None, ends_at=None)
            if not data.get("weekdays") and "weekdays" not in self.errors:
                self.add_error("weekdays", _("Mindestens einen Wochentag wählen"))
            for name in ("start_time", "end_time"):
                if data.get(name) is None and name not in self.errors:
                    self.add_error(name, self.fields[name].error_messages["required"])
        return data
