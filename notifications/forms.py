from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from notifications.models import Channel, validate_recipients, validate_webhook_url


class ChannelForm(forms.ModelForm):
    webhook_url = forms.CharField(
        label=_("Webhook-URL"),
        required=False,
        max_length=2000,
        widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "off", "spellcheck": "false"}),
        help_text=_("Wird verschlüsselt gespeichert. Beim Bearbeiten leer lassen, um sie zu behalten"),
    )

    class Meta:
        model = Channel
        fields = [
            "name",
            "kind",
            "webhook_url",
            "recipients",
            "on_failure",
            "on_drift",
            "on_success",
            "on_start",
            "on_approval",
            "on_alert",
            "on_backup",
            "language",
            "enabled",
        ]
        widgets = {"recipients": forms.Textarea(attrs={"rows": 3, "spellcheck": "false"})}

    def __init__(self, *args, project, admin=False, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.project = project
        self.order_fields(self.Meta.fields)
        # Backups betreffen die ganze Installation, darum wählt nur die Administration dieses Ereignis
        if not admin:
            del self.fields["on_backup"]

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Channel.objects.filter(project=self.project, name=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError(_("Name ist in diesem Projekt schon vergeben"))
        return name

    def clean(self):
        data = super().clean()
        kind = data.get("kind")
        url = (data.get("webhook_url") or "").strip()
        if kind and kind != Channel.Kind.EMAIL:
            if url:
                try:
                    validate_webhook_url(url)
                except ValidationError as exc:
                    self.add_error("webhook_url", exc)
            elif not (self.instance.pk and self.instance.has_url and self.instance.kind == kind):
                self.add_error("webhook_url", _("Webhook-URL angeben"))
        elif kind == Channel.Kind.EMAIL:
            from systemconfig.runtime import get

            if not get().smtp["host"] and "locmem" not in settings.EMAIL_BACKEND:
                self.add_error("kind", _("SMTP ist nicht eingerichtet (Administration › Einstellungen)"))
            try:
                validate_recipients(data.get("recipients", ""))
            except ValidationError as exc:
                self.add_error("recipients", exc)
        events = ("on_failure", "on_drift", "on_success", "on_start", "on_approval", "on_alert", "on_backup")
        if not any(data.get(e) for e in events) and not (self.instance.on_backup and "on_backup" not in data):
            raise ValidationError(_("Mindestens ein Ereignis wählen"))
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.project = self.project
        url = (self.cleaned_data.get("webhook_url") or "").strip()
        if obj.uses_url and url:
            obj.set_url(url)
        elif not obj.uses_url:
            obj.key_id, obj.ciphertext = "", b""
        if obj.uses_url:
            obj.recipients = ""
        if commit:
            obj.save()
        return obj
