from django import forms
from django.utils.translation import gettext_lazy as _

DAYS = [("30", _("30 Tage")), ("90", _("90 Tage")), ("365", _("1 Jahr")), ("0", _("Kein Ablauf"))]


class TokenForm(forms.Form):
    name = forms.CharField(label=_("Name"), max_length=100, help_text=_("Wofür, z. B. «GitLab CI web-deploy»"))
    days = forms.ChoiceField(label=_("Gültig"), choices=DAYS, initial="90")
    read_only = forms.BooleanField(
        label=_("Nur lesen"), required=False, help_text=_("Kann Jobs ansehen, aber nicht starten oder abbrechen")
    )

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
