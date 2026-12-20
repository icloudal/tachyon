from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from projects.models import Project
from secretstores.models import SecretStore, validate_address

VAULT_AUTH = (SecretStore.Auth.TOKEN, SecretStore.Auth.APPROLE)


class SecretStoreForm(forms.ModelForm):
    secret = forms.CharField(
        label=_("Token, Secret-ID oder Client-Secret"),
        required=False,
        strip=True,
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "off"}),
        help_text=_(
            "Wird verschlüsselt gespeichert und nie wieder angezeigt. Beim Bearbeiten leer lassen, um es zu behalten"
        ),
    )
    projects = forms.ModelMultipleChoiceField(
        label=_("Freigegeben für Projekte"),
        queryset=Project.objects.order_by("name"),
        required=False,
        widget=forms.CheckboxSelectMultiple,
        help_text=_("Nur diese Projekte dürfen Credentials aus diesem Tresor verwenden"),
    )

    class Meta:
        model = SecretStore
        fields = ["name", "kind", "address", "auth", "mount", "namespace", "role_id", "tenant_id", "client_id"]
        widgets = {
            f: forms.TextInput(attrs={"spellcheck": "false", "autocomplete": "off"}) for f in fields[2:] if f != "auth"
        }

    field_order = [*Meta.fields, "secret", "projects"]

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            self.fields["projects"].initial = self.instance.projects.all()

    def clean(self):
        data = super().clean()
        kind, auth = data.get("kind"), data.get("auth")
        if data.get("address") and kind:
            try:
                data["address"] = validate_address(data["address"], kind)
            except ValidationError as exc:
                self.add_error("address", exc)
        if kind == SecretStore.Kind.VAULT:
            if auth not in VAULT_AUTH:
                self.add_error("auth", _("Vault/OpenBao: Token oder AppRole"))
            if auth == SecretStore.Auth.APPROLE and not data.get("role_id"):
                self.add_error("role_id", _("Role-ID angeben"))
            data["tenant_id"] = data["client_id"] = ""
        elif kind == SecretStore.Kind.AZURE:
            data["auth"] = SecretStore.Auth.CLIENT_SECRET
            for f in ("tenant_id", "client_id"):
                if not data.get(f):
                    self.add_error(f, _("Für Azure Key Vault nötig"))
            data["mount"] = data["namespace"] = data["role_id"] = ""
        auth_changed = self.instance.pk and auth != self.instance.auth
        if not data.get("secret") and (not self.instance.has_secret or auth_changed):
            self.add_error("secret", _("Bitte das Geheimnis eingeben"))
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        if self.cleaned_data.get("secret"):
            obj.set_secret(self.cleaned_data["secret"])
        if commit:
            obj.save()
            obj.projects.set(self.cleaned_data["projects"])
        return obj
