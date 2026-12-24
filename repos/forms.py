from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from credentials.models import Credential, Kind
from inventories.known_hosts import validate_known_hosts
from repos.models import Repository
from repos.validators import is_ssh_url
from tachyon.text import to_lf

KNOWN_HOSTS_HELP = _(
    "Only for SSH: the line(s) from the Git server's known_hosts, e.g. obtained with ssh-keyscan and compared "
    "with the fingerprint on the provider's website"
)


class RepositoryForm(forms.ModelForm):
    class Meta:
        model = Repository
        fields = ["name", "description", "url", "branch", "credential", "ssh_known_hosts", "submodules", "lfs"]
        widgets = {
            "ssh_known_hosts": forms.Textarea(attrs={"rows": 3, "spellcheck": "false"}),
            "description": forms.TextInput(),
        }
        help_texts = {
            "url": _("https://… or git@host:path. Never put credentials in the URL"),
            "credential": _("Access token for https, SSH key for SSH. Empty for public repositories"),
            "ssh_known_hosts": KNOWN_HOSTS_HELP,
        }

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.project = project
        self.fields["credential"].queryset = Credential.objects.filter(
            project=project, kind__in=[Kind.TOKEN, Kind.SSH_KEY]
        )
        self.fields["credential"].empty_label = _("None")

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        qs = Repository.objects.filter(project=self.project, name=name)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise ValidationError(_("Name is already used in this project"))
        return name

    def clean_ssh_known_hosts(self):
        value = to_lf(self.cleaned_data.get("ssh_known_hosts", "")).strip()
        validate_known_hosts(value)
        return value

    def clean(self):
        data = super().clean()
        url = data.get("url") or ""
        cred = data.get("credential")
        if url and is_ssh_url(url):
            if cred is None or cred.kind != Kind.SSH_KEY:
                self.add_error("credential", _("SSH URLs need an SSH key as credential"))
            if not (data.get("ssh_known_hosts") or "").strip():
                self.add_error("ssh_known_hosts", _("Please enter the SSH host key of the Git server"))
        elif cred is not None and cred.kind != Kind.TOKEN:
            self.add_error("credential", _("https URLs need an access token as credential"))
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        obj.project = self.project
        if commit:
            obj.save()
        return obj
