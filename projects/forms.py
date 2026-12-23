from django import forms
from django.contrib.auth import get_user_model
from django.utils.translation import gettext_lazy as _

from projects.models import Project, Role


class ProjectForm(forms.ModelForm):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)

    class Meta:
        model = Project
        fields = ["name", "slug", "description"]
        help_texts = {"slug": _("Steht in Adressen und API-Aufrufen. Lässt sich später nicht ändern")}
        widgets = {"slug": forms.TextInput(attrs={"data-slug-from": "name"})}


class ProjectEditForm(ProjectForm):
    """Der Kurzname bleibt: er steht in Adressen, Webhooks und API-Aufrufen"""

    class Meta(ProjectForm.Meta):
        fields = ["name", "description"]
        help_texts = {}
        widgets = {}


class MemberForm(forms.Form):
    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        users = get_user_model().objects.filter(is_active=True).order_by("username")
        self.fields["username"].choices = [("", _("Benutzer wählen"))] + [
            (u.username, f"{u.username} ({u.display_name})" if u.display_name else u.username) for u in users
        ]

    username = forms.ChoiceField(label=_("Benutzer"), error_messages={"invalid_choice": _("Benutzer nicht gefunden")})
    role = forms.ChoiceField(label=_("Rolle"), choices=Role.choices, initial=Role.GUEST)

    def clean_username(self):
        name = self.cleaned_data["username"].strip()
        user = get_user_model().objects.filter(username=name, is_active=True).first()
        if user is None:
            raise forms.ValidationError(_(_("Benutzer nicht gefunden")))
        self.user = user
        return name
