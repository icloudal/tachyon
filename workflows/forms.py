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
            raise forms.ValidationError(_("This name already exists in this project"))
        return name


class NewWorkflowForm(WorkflowForm):
    """When creating: turn a job template into the usual steps right away"""

    class Plan(models.TextChoices):
        APPROVE = "approve", _("Check, approve, apply")
        CHECK = "check", _("Check, then apply")
        OWN = "own", _("Own flow")

    PLAN_HELP = {
        Plan.APPROVE: _("A second person looks at the result and approves"),
        Plan.CHECK: _("Continues without approval if the check shows no error"),
        Plan.OWN: _("Add the steps yourself afterwards, also from several job templates"),
    }
    PLAN_ICONS = {Plan.APPROVE: "lock", Plan.CHECK: "flask", Plan.OWN: "list"}

    plan = forms.ChoiceField(label=_("Flow"), choices=Plan.choices, initial=Plan.APPROVE, required=False)
    template = forms.ModelChoiceField(label=_("Job template"), queryset=None, required=False)

    def __init__(self, *args, project, **kwargs):
        super().__init__(*args, project=project, **kwargs)
        self.fields["template"].queryset = project.templates.order_by("name")
        self.fields["template"].empty_label = _("Please choose")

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
            self.add_error("template", _("Please choose a job template"))
        return data

    def steps(self) -> list[Step]:
        """The steps for the chosen flow, not saved yet"""
        plan, template = self.cleaned_data["plan"], self.cleaned_data.get("template")
        if plan == self.Plan.OWN:
            return []
        out = [Step(kind=Step.Kind.TEMPLATE, template=template, mode="check", timeout_hours=0)]
        if plan == self.Plan.APPROVE:
            out.append(Step(kind=Step.Kind.APPROVAL, prompt=_("Apply the changes?")))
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
            "prompt": forms.TextInput(attrs={"placeholder": _("e.g. Roll out the patch to production?")}),
        }
        help_texts = {"timeout_hours": _("Without a decision by then, the approval counts as denied. 0 = no deadline")}

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["template"].queryset = project.templates.order_by("name")
        self.fields["template"].empty_label = _("Please choose")
        self.fields["timeout_hours"].max_value = 24 * 30
        self.fields["timeout_hours"].widget.attrs["max"] = 24 * 30
        self.fields["run_when"].required = False
        self.fields["run_when"].initial = Step.RunWhen.SUCCESS

    def clean(self):
        data = super().clean()
        data["run_when"] = data.get("run_when") or Step.RunWhen.SUCCESS
        if data.get("kind") == Step.Kind.TEMPLATE:
            if not data.get("template"):
                self.add_error("template", _("Please choose a job template"))
            data["prompt"], data["timeout_hours"] = "", 0
        elif data.get("kind") == Step.Kind.APPROVAL:
            data["template"], data["mode"] = None, Step._meta.get_field("mode").default
        if (data.get("timeout_hours") or 0) > 24 * 30:
            self.add_error("timeout_hours", _("At most 30 days"))
        return data
