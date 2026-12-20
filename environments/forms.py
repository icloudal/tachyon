from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from environments.models import Environment


class EnvironmentForm(forms.ModelForm):
    class Meta:
        model = Environment
        fields = ["name", "description", "variables", "env_vars"]
        widgets = {
            "description": forms.Textarea(attrs={"rows": 2}),
            "variables": forms.Textarea(attrs={"rows": 8, "spellcheck": "false", "data-yaml": "variables"}),
            "env_vars": forms.Textarea(attrs={"rows": 5, "spellcheck": "false"}),
        }

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.project = project

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Environment.objects.filter(project=self.project, name=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError(_("Name ist in diesem Projekt schon vergeben"))
        return name

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.project = self.project
        if commit:
            obj.save()
        return obj
