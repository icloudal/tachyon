from django import forms

from schedules.models import Schedule


class ScheduleForm(forms.ModelForm):
    class Meta:
        model = Schedule
        fields = ["template", "cron", "mode", "enabled"]
        widgets = {"cron": forms.TextInput(attrs={"spellcheck": "false", "placeholder": "0 3 * * *", "class": "mono"})}

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.project = project
        self.fields["template"].queryset = project.templates.order_by("name")
        self.fields["template"].empty_label = None
        self.fields["cron"].strip = True

    def clean_cron(self):
        return " ".join(self.cleaned_data["cron"].split())

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.project = self.project
        # Bei Änderung des Ausdrucks den nächsten Termin neu berechnen
        obj.next_run_at = obj.compute_next()
        if commit:
            obj.save()
        return obj
