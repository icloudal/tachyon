from django import forms
from django.utils.translation import gettext_lazy as _

DAYS = [("30", _("30 days")), ("90", _("90 days")), ("365", _("1 year")), ("0", _("No expiry"))]


class TokenForm(forms.Form):
    name = forms.CharField(label=_("Name"), max_length=100, help_text=_("Used for, e.g. “GitLab CI web-deploy”"))
    days = forms.ChoiceField(label=_("Valid for"), choices=DAYS, initial="90")
    read_only = forms.BooleanField(
        label=_("Read only"), required=False, help_text=_("Can view jobs, but not start or cancel them")
    )

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
