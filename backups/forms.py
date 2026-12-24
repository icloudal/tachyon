from urllib.parse import urlsplit

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from backups import remote
from backups.guide import guides
from backups.models import BackupTarget, kind_text

K = BackupTarget.Kind
S3 = (K.AWS, K.R2, K.S3)
# Which fields belong to which kind, with required fields. tachyon.js shows only the matching ones (data-kinds)
FIELDS = {
    "endpoint": (K.R2, K.S3),
    "region": (K.AWS, K.S3),
    "bucket": S3,
    "access_key": S3,
    "host": (K.SFTP, K.SMB),
    "port": (K.SFTP, K.SMB),
    "share": (K.SMB,),
    "login": (K.SFTP, K.SMB),
    "private_key": (K.SFTP,),
    "host_key": (K.SFTP,),
    "ca_pem": (K.S3,),
}
# Name, help and example if they depend on the kind. tachyon.js sets them on change (data-label-smb etc.)
SECRET_KEY = ("Secret Access Key", "", "")
PER_KIND = {
    "name": {k: ("", "", kind_text(k)[0]) for k in K},
    "secret": {
        K.AWS: SECRET_KEY,
        K.R2: SECRET_KEY,
        K.S3: SECRET_KEY,
        K.AZURE: (
            _("SAS URL of the container"),
            _(
                "Create it in the Azure portal at the container under “Generate SAS”, with the permissions Read, "
"Create, Write, Delete and List"
            ),
            "https://account.blob.core.windows.net/backups?sv=…",
        ),
        K.SFTP: (_("Password"), "", ""),
        K.SMB: (_("Password"), _("The password of the Windows or NAS user"), ""),
    },
    "login": {K.SFTP: ("", "", "backup"), K.SMB: ("", _("Windows domain: DOMAIN\\user"), "")},
    "host": {K.SFTP: ("", "", "backup.example.com"), K.SMB: ("", "", "nas.example.com")},
    "region": {K.AWS: ("", "", "eu-central-2"), K.S3: ("", _("Only if the provider requires one"), "")},
    "endpoint": {
        K.R2: ("", "", "https://ACCOUNT-ID.r2.cloudflarestorage.com"),
        K.S3: ("", "", "https://s3.example.com:9000"),
    },
    "port": {K.SFTP: ("", "", "22"), K.SMB: ("", "", "445")},
}  # fmt: skip
# Only when needed: collapsed under "More options"
MORE = ("name", "port", "folder", "keep", "keep_months", "host_key", "ca_pem")
REQUIRED = ("endpoint", "bucket", "access_key", "host", "share", "login")
# If one of these changes, the secret must be entered again: otherwise it would go to another server
BOUND = ("kind", "endpoint", "host", "port", "login", "access_key")
# New location: it does not have the latest backup yet, the next run copies it
PLACE = ("kind", "endpoint", "host", "bucket", "share", "folder")


class BackupTargetForm(forms.ModelForm):
    secret = forms.CharField(
        label=_("Password"),
        required=False,
        strip=False,
        max_length=8000,
        widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
    )
    private_key = forms.CharField(
        label=_("Or private SSH key"),
        required=False,
        widget=forms.Textarea(
            attrs={"rows": 3, "autocomplete": "off", "spellcheck": "false", "placeholder": "-----BEGIN"}
        ),
    )

    class Meta:
        model = BackupTarget
        fields = [
            "name", "kind", "endpoint", "region", "bucket", "access_key", "host", "port", "share", "login", "secret",
            "private_key", "folder", "keep", "keep_months", "host_key", "ca_pem", "enabled",
        ]  # fmt: skip
        help_texts = {
            "name": _("Only needed with several targets of the same type. Empty: name of the type"),
            "folder": _("A folder of its own for this installation. Empty: top level"),
            "keep": _("At most this many backups stay at the target, Tachyon deletes older ones. 0: never delete"),
            "keep_months": _("In addition, the last backup of each month stays, this many months back. 0: none"),
            "host_key": _("Empty: read from the server when saving. Compare the fingerprint afterwards"),
            "ca_pem": _("Only needed if the storage uses a certificate of an internal CA"),
        }
        widgets = {
            "kind": forms.RadioSelect,
            **{
                f: forms.TextInput(attrs={"spellcheck": "false", "autocomplete": "off"})
                for f in ("endpoint", "region", "bucket", "access_key", "host", "share", "login", "folder")
            },
            "host_key": forms.Textarea(attrs={"rows": 2, "spellcheck": "false"}),
            "ca_pem": forms.Textarea(attrs={"rows": 3, "spellcheck": "false"}),
        }

    field_order = Meta.fields

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.stored = {f: getattr(self.instance, f) for f in BOUND} if self.instance.pk else None
        self.before = {f: getattr(self.instance, f) for f in PLACE}
        self.fetched_key = False
        self.fields["name"].required = False
        for name, kinds in FIELDS.items():
            self.fields[name].widget.attrs["data-kinds"] = " ".join(k.value for k in kinds)
        now = self["kind"].value()
        for name, texts in PER_KIND.items():
            field = self.fields[name]
            for kind, (label, help_text, example) in texts.items():
                label = label or field.label
                field.widget.attrs |= {
                    f"data-label-{kind}": label, f"data-help-{kind}": help_text, f"data-example-{kind}": example,
                }  # fmt: skip
            label, _help, example = texts.get(now, ("", "", ""))
            field.label = label or field.label
            field.widget.attrs["placeholder"] = example
        if self.instance.pk and self.instance.has_secret:
            for kind in K:
                self.fields["secret"].widget.attrs[f"data-example-{kind}"] = _("saved, leave empty to keep")
            self.fields["secret"].widget.attrs["placeholder"] = _("saved, leave empty to keep")

    def main(self) -> list:
        return [f for f in self if f.name not in (*MORE, "kind", "enabled")]

    def more(self) -> list:
        return [self[name] for name in MORE]

    def more_open(self) -> bool:
        return any(name in self.errors for name in MORE)

    def kinds(self) -> list[dict]:
        """Cards to choose the kind"""
        chosen = self["kind"].value()
        return [
            {"value": k.value, "name": kind_text(k)[0], "text": kind_text(k)[1], "checked": k.value == chosen}
            for k in K
        ]

    def guides(self) -> list[dict]:
        return guides(self["kind"].value())

    def clean_folder(self):
        folder = self.cleaned_data["folder"].strip().replace("\\", "/")
        if ".." in folder.split("/"):
            raise ValidationError(_("Invalid folder"))
        return folder

    def clean_endpoint(self):
        url = self.cleaned_data["endpoint"].strip().rstrip("/")
        if not url or self.cleaned_data.get("kind") not in FIELDS["endpoint"]:
            return ""
        parts = urlsplit(url)
        local = settings.TACHYON_ENV != "prod" and parts.hostname in ("localhost", "127.0.0.1")
        if parts.scheme != "https" and not local:
            raise ValidationError(_("The address must start with https://"))
        # Cloudflare shows the address of a bucket with the bucket at the end: that is accepted too
        if parts.path.strip("/") and parts.path.strip("/") == self.data.get("bucket", "").strip():
            url = f"{parts.scheme}://{parts.netloc}"
            parts = urlsplit(url)
        if not parts.hostname or parts.username or parts.password or parts.query or parts.path:
            raise ValidationError(_("Only server and port, e.g. https://s3.example.com:9000"))
        return url

    def clean_host(self):
        host = self.cleaned_data["host"].strip()
        if host and any(c in host for c in "/\\@ "):
            raise ValidationError(_("Only the name or IP address of the server"))
        return host

    def clean_host_key(self):
        lines = [ln for ln in self.cleaned_data["host_key"].splitlines() if ln.strip() and not ln.startswith("#")]
        if not lines:
            return ""
        parts = lines[0].split()
        # A whole line from known_hosts is allowed too, then the name comes first
        start = next((i for i, p in enumerate(parts) if p.startswith(("ssh-", "ecdsa-"))), None)
        key = " ".join(parts[start : start + 2]) if start is not None else ""
        if not remote.fingerprint(key):
            raise ValidationError(_("Not a valid SSH host key"))
        return key

    def clean(self):
        data = super().clean()
        kind = data.get("kind")
        for name, kinds in FIELDS.items():
            if kind not in kinds:
                data[name] = None if name == "port" else ""
                self._errors.pop(name, None)
            elif name in REQUIRED and not data.get(name) and name not in self.errors:
                self.add_error(name, _("Required field"))
        if kind and not data.get("name") and "name" not in self.errors:
            data["name"] = self.free_name(str(kind_text(kind)[0]))
        if kind == K.AWS and not data.get("region"):
            self.add_error("region", _("Required field"))
        if data.get("private_key", "").strip():
            data["secret"] = data["private_key"].strip() + "\n"
        secret = data.get("secret", "")
        where = "private_key" if data.get("private_key") else "secret"
        moved = self.stored is not None and any((self.stored[f] or "") != (data.get(f) or "") for f in BOUND)
        if not secret.strip() and (moved or not self.instance.has_secret):
            self.add_error("secret", _("Required field"))
        if kind == K.AZURE and secret.strip():
            try:
                remote.validate_sas(secret.strip())
            except remote.TargetError as exc:
                self.add_error("secret", str(exc))
        if kind == K.SFTP and "PRIVATE KEY-----" in secret:
            try:
                remote.load_private_key(secret)
            except remote.TargetError as exc:
                self.add_error(where, str(exc))
        if kind == K.SFTP and not self.errors and not data["host_key"]:
            try:
                data["host_key"] = remote.fetch_host_key(data["host"], data.get("port"))
                self.fetched_key = True
            except remote.TargetError as exc:
                self.add_error("host", str(exc))
        return data

    def free_name(self, base: str) -> str:
        """ "Cloudflare R2", the second one "Cloudflare R2 2" """
        taken = set(BackupTarget.objects.exclude(pk=self.instance.pk).values_list("name", flat=True))
        return next(n for n in (base, *(f"{base} {i}" for i in range(2, len(taken) + 3))) if n not in taken)

    def save(self, commit=True):
        obj = super().save(commit=False)
        secret = self.cleaned_data.get("secret", "")
        if secret.strip():
            # Passwords may start or end with spaces, only the line break of the text field is removed
            obj.set_secret(secret.strip("\r\n") if obj.kind in (K.SFTP, K.SMB) else secret.strip())
            if obj.kind == K.AZURE:
                parts = urlsplit(secret.strip())
                obj.endpoint = f"{parts.netloc}{parts.path.rstrip('/')}"
        elif obj.kind == K.AZURE and self.stored:
            obj.endpoint = self.stored["endpoint"]
        if any(getattr(obj, f) != old for f, old in self.before.items()):
            obj.last_backup, obj.last_ok_at, obj.last_try_at, obj.stored, obj.skipped = "", None, None, None, ""
        if commit:
            obj.save()
        return obj
