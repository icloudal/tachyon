from django import forms
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.utils.text import format_lazy
from django.utils.translation import gettext_lazy as _

from .registry import GROUPS, ITEMS, TIPS
from .runtime import compute, db_values, server_values

ICONS = {
    "smtp": "send", "oidc": "key", "ldap": "users", "jobs": "play", "backups": "archive", "monitoring": "monitor",
    "targets": "shield",
}  # fmt: skip
# Without this value the whole group is switched off. For the others, default values apply otherwise
SWITCH = {
    "smtp": "TACHYON_SMTP_HOST", "oidc": "TACHYON_OIDC_ISSUER", "ldap": "TACHYON_LDAP_URL",
    "monitoring": "TACHYON_METRICS_TOKEN",
}  # fmt: skip
PEM_BEGIN = "-----BEGIN CERTIFICATE-----"


class GroupForm(forms.Form):
    """Fields of a group. Values set on the server are locked, secrets are never shown: leaving it empty = unchanged,
    "Remove" deletes the stored value"""

    def __init__(self, group, *args, editable=True, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.group = group
        self.title, self.description, self.items = next((t, d, i) for g, t, d, i in GROUPS if g == group)
        self.tips = TIPS
        self.locked = server_values()
        self.stored = db_values()
        for item in self.items:
            self.fields[item.key] = self._field(item)
            if item.kind == "secret" and item.key in self.stored and item.key not in self.locked:
                self.fields[f"clear_{item.key}"] = forms.BooleanField(label=_("Remove"), required=False)
        if not editable:  # Sign-in too old: do not let people type what cannot be saved
            for f in self.fields.values():
                f.disabled = True

    def _field(self, item):
        locked = item.key in self.locked
        common = {"label": item.label, "required": False, "help_text": item.help, "disabled": locked}
        current = self.locked.get(item.key, self.stored.get(item.key, ""))
        attrs = {"placeholder": item.placeholder} if item.placeholder else {}
        if item.kind == "secret":
            attrs["placeholder"] = (
                _("set on the server") if locked else _("saved, leave empty to keep") if item.key in self.stored else ""
            )
            return forms.CharField(
                widget=forms.PasswordInput(attrs={**attrs, "autocomplete": "new-password"}), **common
            )
        if item.kind == "bool":
            default = getattr(settings, item.key, None)
            standard = _("Standard")
            if isinstance(default, bool):  # show what applies without an own choice
                standard = format_lazy("{} ({})", standard, _("Yes") if default else _("No"))
            return forms.ChoiceField(
                choices=[("", standard), ("true", _("Yes")), ("false", _("No"))], initial=current, **common
            )
        if item.kind == "choice":
            return forms.ChoiceField(
                choices=[("", _("Standard"))] + [(c, c) for c in item.choices], initial=current, **common
            )
        if item.kind == "int":
            return forms.IntegerField(min_value=1, max_value=65535, initial=current or None, **common)
        if item.kind == "time":
            # A time field shows no placeholder: prefill the default as the value
            return forms.CharField(
                max_length=5,
                initial=current or item.placeholder,
                widget=forms.TimeInput(attrs={"type": "time", **attrs}, format="%H:%M"),
                **common,
            )
        if item.kind == "pem":
            return forms.CharField(
                widget=forms.Textarea(attrs={"rows": 4, "spellcheck": "false", **attrs}), initial=current, **common
            )
        return forms.CharField(
            max_length=500, initial=current, widget=forms.TextInput(attrs={"spellcheck": "false", **attrs}), **common
        )

    @property
    def icon(self) -> str:
        return ICONS.get(self.group, "sliders")

    @property
    def state(self) -> str:
        """on: set up, off: switched off, default: the default values apply"""
        have = {k for source in (self.stored, self.locked) for k, v in source.items() if v}
        if self.group in SWITCH:
            return "on" if SWITCH[self.group] in have else "off"
        return "on" if have & {i.key for i in self.items} else "default"

    def is_locked(self, key):
        return key in self.locked

    def new_values(self) -> dict:
        """All stored values after this change (only this group changes)"""
        values = dict(self.stored)
        for item in self.items:
            if item.key in self.locked:
                continue
            raw = self.cleaned_data.get(item.key)
            text = "" if raw is None else str(raw).strip()
            if item.kind == "secret":
                if self.cleaned_data.get(f"clear_{item.key}"):
                    values.pop(item.key, None)
                elif text:
                    values[item.key] = text
            elif text:
                values[item.key] = text
            else:
                values.pop(item.key, None)
        return values

    def clean(self):
        data = super().clean()
        for item in self.items:
            v = (data.get(item.key) or "") if item.kind in ("text", "pem", "list") else ""
            if any(c in str(v) for c in "\r\0") and item.kind != "pem":
                self.add_error(item.key, _("Invalid characters"))
            if item.kind == "pem" and v.strip() and not v.strip().startswith(PEM_BEGIN):
                self.add_error(item.key, _("Expects a certificate in PEM format (-----BEGIN CERTIFICATE-----)"))
        if not self.errors:
            from django.conf import settings

            try:
                compute(self.new_values(), settings.TACHYON_ENV)
            except ImproperlyConfigured as exc:
                raise forms.ValidationError(str(exc)) from exc
        return data


def changed_keys(before: dict, after: dict) -> list[str]:
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k) and k in ITEMS)
