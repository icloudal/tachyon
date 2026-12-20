from django import forms
from django.contrib.auth import get_user_model

from projects.models import Project, Role

from .models import Team


class TeamForm(forms.ModelForm):
    class Meta:
        model = Team
        fields = ["name", "description", "sso_group"]

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)

    def clean_sso_group(self):
        value = self.cleaned_data.get("sso_group", "").strip()
        if any(c in value for c in "\r\n\0"):
            raise forms.ValidationError("")
        return value


class MemberForm(forms.Form):
    user = forms.ModelChoiceField(queryset=get_user_model().objects.filter(is_active=True).order_by("username"))

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["user"].label_from_instance = lambda u: u.get_username()


class GrantForm(forms.Form):
    project = forms.ModelChoiceField(queryset=Project.objects.order_by("name"))
    role = forms.ChoiceField(choices=Role.choices, initial=Role.GUEST)

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
