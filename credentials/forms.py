from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from credentials import custom
from credentials.models import PARAMS, Credential, CredentialType, Kind


def builtin_kinds() -> list[tuple]:
    return [c for c in Kind.choices if c[0] != Kind.CUSTOM]


def own_types() -> list[tuple]:
    return [(f"typ-{t.pk}", t.name) for t in CredentialType.objects.order_by("name")]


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
        self.fields["kind"].choices = [("", _("Bitte wählen")), *builtin_kinds()]
        if self.instance.pk is None:
            # Eigene Typen haben ein eigenes Formular, das Skript öffnet es bei der Auswahl. Gespeichert werden kann der
            # Wert hier nicht: das Modell kennt ihn nicht
            self.fields["kind"].widget.choices = [*self.fields["kind"].choices, *own_types()]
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


class CredentialTypeForm(forms.ModelForm):
    class Meta:
        model = CredentialType
        fields = ["name", "description", "fields_yaml", "injectors_yaml"]
        widgets = {
            "description": forms.TextInput(),
            "fields_yaml": forms.Textarea(
                attrs={"rows": 9, "spellcheck": "false", "placeholder": custom.FIELDS_EXAMPLE}
            ),
            "injectors_yaml": forms.Textarea(
                attrs={"rows": 7, "spellcheck": "false", "placeholder": custom.INJECTORS_EXAMPLE}
            ),
        }
        help_texts = {
            "fields_yaml": _("Liste der Felder: id, label, secret (geheim), required, help"),
            "injectors_yaml": _(
                "Wie die Werte in den Job kommen: env (Umgebungsvariablen) und extra_vars, Platzhalter {{ id }}"
            ),
        }

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        try:
            self.parsed_fields = custom.parse_fields(data.get("fields_yaml", ""))
        except ValidationError as exc:
            self.add_error("fields_yaml", exc)
            return data
        try:
            self.parsed_injectors = custom.parse_injectors(data.get("injectors_yaml", ""), self.parsed_fields)
        except ValidationError as exc:
            self.add_error("injectors_yaml", exc)
            return data
        if self.instance.pk and self.instance.credentials.exists():
            old = {f["id"]: f["secret"] for f in self.instance.fields}
            new = {f["id"]: f["secret"] for f in self.parsed_fields}
            if any(fid in old and old[fid] != secret for fid, secret in new.items()):
                self.add_error(
                    "fields_yaml",
                    _("Ein Feld kann nicht von geheim auf offen wechseln, solange Credentials den Typ nutzen"),
                )
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.fields = self.parsed_fields
        obj.injectors = self.parsed_injectors
        if commit:
            obj.save()
        return obj


class CustomCredentialForm(forms.Form):
    """Credential eines eigenen Typs: ein Eingabefeld pro definiertem Feld"""

    name = forms.CharField(label=_("Name"), max_length=100)
    description = forms.CharField(
        label=_("Beschreibung"), required=False, max_length=500, widget=forms.Textarea(attrs={"rows": 2})
    )

    def __init__(self, *args, project, ctype, instance=None, **kwargs):
        kwargs.setdefault("label_suffix", "")
        initial = kwargs.pop("initial", {}) or {}
        if instance is not None:
            initial.update({"name": instance.name, "description": instance.description})
            initial.update({k: v for k, v in (instance.params or {}).items()})
            initial = {("f_" + k if k not in ("name", "description") else k): v for k, v in initial.items()}
        super().__init__(*args, initial=initial, **kwargs)
        self.project, self.ctype, self.instance = project, ctype, instance
        for f in ctype.fields:
            has_secret = bool(instance and instance.key_id)
            if f["secret"]:
                field = forms.CharField(
                    label=f["label"],
                    required=False,
                    help_text=f["help"]
                    or (_("Beim Bearbeiten leer lassen, um den Wert zu behalten") if has_secret else ""),
                    widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}, render_value=False),
                )
            else:
                field = forms.CharField(
                    label=f["label"],
                    required=False,
                    help_text=f["help"],
                    max_length=2000,
                    widget=forms.TextInput(attrs={"spellcheck": "false", "autocomplete": "off"}),
                )
            self.fields["f_" + f["id"]] = field
        if instance is None:
            # Den Typ auch hier wechseln können: das Skript öffnet das passende Formular
            self.fields["kind"] = forms.ChoiceField(
                label=Credential._meta.get_field("kind").verbose_name,
                choices=[*builtin_kinds(), *own_types()],
                initial=f"typ-{ctype.pk}",
                required=False,
                widget=forms.Select(attrs={"data-own-type": ""}),
            )
        self.order_fields(["name", "kind", *["f_" + f["id"] for f in ctype.fields], "description"])

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Credential.objects.filter(project=self.project, name=name)
        if self.instance:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError(_("Name ist in diesem Projekt schon vergeben"))
        return name

    def clean(self):
        data = super().clean()
        old_secret = self.instance.custom_values() if self.instance and self.instance.key_id else {}
        self.params, self.secrets = {}, {}
        for f in self.ctype.fields:
            value = (data.get("f_" + f["id"]) or "").strip() if not f["secret"] else data.get("f_" + f["id"]) or ""
            if f["secret"]:
                value = value or old_secret.get(f["id"], "")
                if value:
                    self.secrets[f["id"]] = value
            elif value:
                self.params[f["id"]] = value
            if f["required"] and not value:
                self.add_error("f_" + f["id"], _("Pflichtfeld"))
        return data

    def save(self, user):
        import json

        obj = self.instance or Credential(project=self.project, kind=Kind.CUSTOM, created_by=user)
        obj.name = self.cleaned_data["name"]
        obj.description = self.cleaned_data.get("description", "")
        obj.kind, obj.credential_type, obj.params = Kind.CUSTOM, self.ctype, self.params
        if self.secrets:
            obj.set_secret(json.dumps(self.secrets))
        else:
            obj.key_id, obj.ciphertext = "", b""
        obj.save()
        return obj
