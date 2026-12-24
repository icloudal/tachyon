from django import forms
from django.db import models
from django.utils.translation import gettext_lazy as _

from .models import Step, Workflow


class WorkflowForm(forms.ModelForm):
    class Meta:
        model = Workflow
        fields = ["name", "description"]
        widgets = {"description": forms.TextInput()}

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.project = project

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Workflow.objects.filter(project=self.project, name=name).exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(_("Diesen Namen gibt es in diesem Projekt schon"))
        return name


class NewWorkflowForm(WorkflowForm):
    """Beim Anlegen: aus einem Job-Template gleich die üblichen Schritte machen"""

    class Plan(models.TextChoices):
        APPROVE = "approve", _("Prüfen, freigeben, ausführen")
        CHECK = "check", _("Prüfen, dann ausführen")
        OWN = "own", _("Eigener Ablauf")

    PLAN_HELP = {
        Plan.APPROVE: _("Eine zweite Person sieht das Ergebnis an und gibt frei"),
        Plan.CHECK: _("Läuft ohne Freigabe weiter, wenn die Prüfung keinen Fehler zeigt"),
        Plan.OWN: _("Schritte danach selbst hinzufügen, auch aus mehreren Job-Templates"),
    }
    PLAN_ICONS = {Plan.APPROVE: "lock", Plan.CHECK: "flask", Plan.OWN: "list"}

    plan = forms.ChoiceField(label=_("Ablauf"), choices=Plan.choices, initial=Plan.APPROVE, required=False)
    template = forms.ModelChoiceField(label=_("Job-Template"), queryset=None, required=False)

    def __init__(self, *args, project, **kwargs):
        super().__init__(*args, project=project, **kwargs)
        self.fields["template"].queryset = project.templates.order_by("name")
        self.fields["template"].empty_label = _("Bitte wählen")

    @property
    def plans(self) -> list[dict]:
        chosen, help_, icons = self["plan"].value(), self.PLAN_HELP, self.PLAN_ICONS
        return [
            {"value": p.value, "label": p.label, "help": help_[p], "icon": icons[p], "on": p == chosen}
            for p in self.Plan
        ]

    def clean(self):
        data = super().clean()
        data["plan"] = data.get("plan") or self.Plan.OWN
        if data["plan"] != self.Plan.OWN and not data.get("template") and "template" not in self.errors:
            self.add_error("template", _("Bitte ein Job-Template wählen"))
        return data

    def steps(self) -> list[Step]:
        """Die Schritte zum gewählten Ablauf, noch nicht gespeichert"""
        plan, template = self.cleaned_data["plan"], self.cleaned_data.get("template")
        if plan == self.Plan.OWN:
            return []
        out = [Step(kind=Step.Kind.TEMPLATE, template=template, mode="check", timeout_hours=0)]
        if plan == self.Plan.APPROVE:
            out.append(Step(kind=Step.Kind.APPROVAL, prompt=_("Änderungen ausführen?")))
        out.append(Step(kind=Step.Kind.TEMPLATE, template=template, mode="run", timeout_hours=0))
        for i, step in enumerate(out, start=1):
            step.position = i
        return out


class StepForm(forms.ModelForm):
    class Meta:
        model = Step
        fields = ["kind", "template", "mode", "on_failure", "run_when", "prompt", "timeout_hours"]
        widgets = {
            "kind": forms.RadioSelect,
            "prompt": forms.TextInput(attrs={"placeholder": _("z. B. Patch auf Produktion ausrollen?")}),
        }
        help_texts = {"timeout_hours": _("Ohne Entscheid bis dann gilt die Freigabe als abgelehnt. 0 = ohne Frist")}

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["template"].queryset = project.templates.order_by("name")
        self.fields["template"].empty_label = _("Bitte wählen")
        self.fields["timeout_hours"].max_value = 24 * 30
        self.fields["timeout_hours"].widget.attrs["max"] = 24 * 30
        self.fields["run_when"].required = False
        self.fields["run_when"].initial = Step.RunWhen.SUCCESS

    def clean(self):
        data = super().clean()
        data["run_when"] = data.get("run_when") or Step.RunWhen.SUCCESS
        if data.get("kind") == Step.Kind.TEMPLATE:
            if not data.get("template"):
                self.add_error("template", _("Bitte ein Job-Template wählen"))
            data["prompt"], data["timeout_hours"] = "", 0
        elif data.get("kind") == Step.Kind.APPROVAL:
            data["template"], data["mode"] = None, Step._meta.get_field("mode").default
        if (data.get("timeout_hours") or 0) > 24 * 30:
            self.add_error("timeout_hours", _("Höchstens 30 Tage"))
        return data
