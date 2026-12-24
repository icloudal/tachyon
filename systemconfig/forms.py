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
# Ohne diesen Wert ist die ganze Gruppe ausgeschaltet. Bei den übrigen gelten sonst Standardwerte
SWITCH = {
    "smtp": "TACHYON_SMTP_HOST", "oidc": "TACHYON_OIDC_ISSUER", "ldap": "TACHYON_LDAP_URL",
    "monitoring": "TACHYON_METRICS_TOKEN",
}  # fmt: skip
PEM_BEGIN = "-----BEGIN CERTIFICATE-----"


class GroupForm(forms.Form):
    """Felder einer Gruppe. Auf dem Server gesetzte Werte sind gesperrt, Geheimnisse werden nie angezeigt:
    leer lassen = unverändert, «Entfernen» löscht den gespeicherten Wert"""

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
                self.fields[f"clear_{item.key}"] = forms.BooleanField(label=_("Entfernen"), required=False)
        if not editable:  # Anmeldung zu alt: nichts eintippen lassen, was sich nicht speichern lässt
            for f in self.fields.values():
                f.disabled = True

    def _field(self, item):
        locked = item.key in self.locked
        common = {"label": item.label, "required": False, "help_text": item.help, "disabled": locked}
        current = self.locked.get(item.key, self.stored.get(item.key, ""))
        attrs = {"placeholder": item.placeholder} if item.placeholder else {}
        if item.kind == "secret":
            attrs["placeholder"] = (
                _("vom Server gesetzt")
                if locked
                else _("gespeichert, leer lassen = unverändert")
                if item.key in self.stored
                else ""
            )
            return forms.CharField(
                widget=forms.PasswordInput(attrs={**attrs, "autocomplete": "new-password"}), **common
            )
        if item.kind == "bool":
            default = getattr(settings, item.key, None)
            standard = _("Standard")
            if isinstance(default, bool):  # zeigen, was ohne eigene Wahl gilt
                standard = format_lazy("{} ({})", standard, _("Ja") if default else _("Nein"))
            return forms.ChoiceField(
                choices=[("", standard), ("true", _("Ja")), ("false", _("Nein"))], initial=current, **common
            )
        if item.kind == "choice":
            return forms.ChoiceField(
                choices=[("", _("Standard"))] + [(c, c) for c in item.choices], initial=current, **common
            )
        if item.kind == "int":
            return forms.IntegerField(min_value=1, max_value=65535, initial=current or None, **common)
        if item.kind == "time":
            # Ein Zeitfeld zeigt keinen Platzhalter: den Standard als Wert vorbelegen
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
        """on: eingerichtet, off: ausgeschaltet, default: es gelten die Standardwerte"""
        have = {k for source in (self.stored, self.locked) for k, v in source.items() if v}
        if self.group in SWITCH:
            return "on" if SWITCH[self.group] in have else "off"
        return "on" if have & {i.key for i in self.items} else "default"

    def is_locked(self, key):
        return key in self.locked

    def new_values(self) -> dict:
        """Alle gespeicherten Werte nach dieser Änderung (nur diese Gruppe ändert sich)"""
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
                self.add_error(item.key, _("Ungültige Zeichen"))
            if item.kind == "pem" and v.strip() and not v.strip().startswith(PEM_BEGIN):
                self.add_error(item.key, _("Erwartet ein Zertifikat im PEM-Format (-----BEGIN CERTIFICATE-----)"))
        if not self.errors:
            from django.conf import settings

            try:
                compute(self.new_values(), settings.TACHYON_ENV)
            except ImproperlyConfigured as exc:
                raise forms.ValidationError(str(exc)) from exc
        return data


def changed_keys(before: dict, after: dict) -> list[str]:
    return sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k) and k in ITEMS)
