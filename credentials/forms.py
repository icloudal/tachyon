from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from credentials.models import PARAMS, Credential, Kind


class CredentialForm(forms.ModelForm):
    secret = forms.CharField(
        label=_("Geheimnis"),
        required=False,
        strip=False,
        widget=forms.Textarea(attrs={"rows": 6, "autocomplete": "off", "spellcheck": "false"}),
        help_text=(
            _("Wird verschlüsselt gespeichert und nie wieder angezeigt. Beim Bearbeiten leer lassen, um es zu behalten")
        ),
    )

    field_order = ["name", "kind", "username", "store", "external_ref", "secret", "description"]

    class Meta:
        model = Credential
        fields = ["name", "kind", "username", "store", "external_ref", "description"]
        widgets = {
            "username": forms.TextInput(attrs={"autocomplete": "off", "spellcheck": "false", "placeholder": "root"}),
            "description": forms.Textarea(attrs={"rows": 2}),
        }

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.project = project
        self.fields["secret"].initial = ""
        self.fields["kind"].choices = [("", _("Bitte wählen")), *Kind.choices]
        stores = project.secret_stores.order_by("name")
        self.fields["store"].queryset = stores
        self.fields["store"].empty_label = _("Tachyon (verschlüsselt gespeichert)")
        self.fields["external_ref"].widget.attrs.update({"spellcheck": "false", "autocomplete": "off"})
        # Zusatzfelder pro Art (z. B. Azure: Tenant-, Client- und Subscription-ID); das Skript zeigt nur die passenden
        for kind, items in PARAMS.items():
            for key, label, _pattern, help_text in items:
                self.fields[f"param_{key}"] = forms.CharField(
                    label=label,
                    required=False,
                    help_text=help_text,
                    initial=(self.instance.params or {}).get(key, "") if self.instance.kind == kind else "",
                    widget=forms.TextInput(
                        attrs={"data-cred-kind": kind, "spellcheck": "false", "autocomplete": "off"}
                    ),
                )
        self.order_fields(["name", "kind", "username", *[f"param_{k}" for items in PARAMS.values() for k, *_ in items]])
        if not stores.exists() and not self.instance.store_id:
            # Ohne freigegebenen Tresor nur die gewohnten Felder zeigen
            del self.fields["store"]
            del self.fields["external_ref"]

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Credential.objects.filter(project=self.project, name=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError(_("Name ist in diesem Projekt schon vergeben"))
        return name

    def clean(self):
        data = super().clean()
        secret = data.get("secret", "")
        store = data.get("store")
        is_new = self.instance.pk is None
        if store:
            from secretstores.client import SecretStoreError, validate_ref

            try:
                validate_ref(store.kind, data.get("external_ref", ""))
            except SecretStoreError as exc:
                self.add_error("external_ref", str(exc))
            if secret:
                self.add_error("secret", _("Bei einem externen Tresor bleibt dieses Feld leer"))
        else:
            data["external_ref"] = ""
            kind_changed = not is_new and data.get("kind") != self.instance.kind
            had_local = bool(self.instance.key_id) and not self.instance.store_id
            if not secret and (is_new or kind_changed or not had_local):
                self.add_error("secret", _("Bitte das Geheimnis eingeben"))
        if data.get("kind") != Kind.SSH_KEY:
            data["username"] = ""
        self.params = {}
        for key, _label, pattern, _help in PARAMS.get(data.get("kind"), []):
            value = (data.get(f"param_{key}") or "").strip()
            if not pattern.fullmatch(value):
                self.add_error(f"param_{key}", _("Ungültiger Wert"))
            self.params[key] = value
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.project = self.project
        obj.params = self.params
        secret = self.cleaned_data.get("secret", "")
        if obj.store_id:
            # Nichts in Tachyon speichern, ein früher lokal gespeichertes Geheimnis wird entfernt
            obj.key_id, obj.ciphertext = "", b""
        elif secret:
            try:
                obj.set_secret(secret)
            except ValidationError as exc:
                self.add_error("secret", exc)
                raise
        if commit:
            obj.save()
        return obj
