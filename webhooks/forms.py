from django import forms
from django.utils.translation import gettext_lazy as _

from repos.validators import validate_branch

from .models import Webhook


class WebhookForm(forms.ModelForm):
    target = forms.ChoiceField(label=_("Startet"))

    class Meta:
        model = Webhook
        fields = ["name", "kind", "target", "mode", "branch", "on_push", "on_merge", "enabled"]

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.project = project
        templates = [(f"t:{t.pk}", t.name) for t in project.templates.order_by("name")]
        flows = [(f"w:{w.pk}", w.name) for w in project.workflows.order_by("name")]
        self.fields["target"].choices = [
            ("", _("Bitte wählen")),
            (_("Job-Templates"), templates),
            (_("Workflows"), flows),
        ]
        if self.instance.pk:
            i = self.instance
            self.initial["target"] = f"w:{i.workflow_id}" if i.workflow_id else f"t:{i.template_id}"
        self.order_fields(["name", "kind", "target", "mode", "branch", "on_push", "on_merge", "enabled"])

    def clean_branch(self):
        branch = self.cleaned_data.get("branch", "").strip()
        if branch:
            validate_branch(branch)
        return branch

    def clean(self):
        data = super().clean()
        raw = data.get("target") or ""
        kind, _sep, pk = raw.partition(":")
        self.instance.template = self.instance.workflow = None
        if kind == "t" and pk.isdigit():
            self.instance.template = self.project.templates.filter(pk=pk).first()
        elif kind == "w" and pk.isdigit():
            self.instance.workflow = self.project.workflows.filter(pk=pk).first()
        if not (self.instance.template or self.instance.workflow):
            self.add_error("target", _("Bitte ein Job-Template oder einen Workflow wählen"))
        if not data.get("on_push") and not data.get("on_merge"):
            self.add_error("on_push", _("Mindestens ein Ereignis wählen"))
        return data
