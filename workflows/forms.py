from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Step, Workflow


class WorkflowForm(forms.ModelForm):
    class Meta:
        model = Workflow
        fields = ["name", "description"]
        widgets = {"description": forms.Textarea(attrs={"rows": 2})}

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
