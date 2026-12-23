from urllib.parse import urlsplit

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from backups import remote
from backups.models import BackupTarget

K = BackupTarget.Kind
S3 = (K.AWS, K.R2, K.S3)
# Welche Felder zu welcher Art gehören, mit Pflichtfeldern. tachyon.js zeigt nur die passenden (data-kinds)
FIELDS = {
    "endpoint": (K.R2, K.S3),
    "region": S3,
    "bucket": S3,
    "access_key": S3,
    "host": (K.SFTP, K.SMB),
    "port": (K.SFTP, K.SMB),
    "share": (K.SMB,),
    "login": (K.SFTP, K.SMB),
    "host_key": (K.SFTP,),
    "ca_pem": (K.S3,),
}
REQUIRED = ("endpoint", "bucket", "access_key", "host", "share", "login")
# Ändert sich eines davon, muss das Geheimnis neu eingegeben werden: sonst ginge es an einen anderen Server
BOUND = ("kind", "endpoint", "host", "port", "login", "access_key")


class BackupTargetForm(forms.ModelForm):
    secret = forms.CharField(
        label=_("Geheimnis"),
        required=False,
        strip=False,
        widget=forms.Textarea(attrs={"rows": 4, "autocomplete": "off", "spellcheck": "false"}),
        help_text=_(
            "S3 und R2: Secret Access Key. Azure: SAS-URL des Containers mit den Rechten Lesen, Erstellen, Schreiben, "
            "Löschen, Auflisten. SFTP: Passwort oder privater SSH-Schlüssel. SMB: Passwort. Wird verschlüsselt "
            "gespeichert und nie wieder angezeigt. Beim Bearbeiten leer lassen, um es zu behalten"
        ),
    )

    class Meta:
        model = BackupTarget
        fields = [
            "name", "kind", "endpoint", "region", "bucket", "access_key", "host", "port", "share", "login", "secret",
            "folder", "keep", "keep_months", "host_key", "ca_pem", "enabled",
        ]  # fmt: skip
        help_texts = {
            "endpoint": _("R2: https://KONTO-ID.r2.cloudflarestorage.com. Sonst die Adresse deines S3-Speichers"),
            "region": _("AWS: z. B. eu-central-2 (Zürich). R2 und MinIO: leer lassen"),
            "folder": _("Eigener Ordner für diese Installation. Leer: oberste Ebene"),
            "keep": _("Ältere werden am Ziel gelöscht. 0: nie löschen, etwa bei unveränderlichem Speicher"),
            "keep_months": _("So viele Monate bleibt zusätzlich das letzte Backup des Monats. 0: keine"),
            "login": _("Windows-Domäne: DOMÄNE\\benutzer"),
            "port": _("Leer: 22 für SFTP, 445 für SMB"),
            "host_key": _("Leer: wird beim Speichern vom Server geholt. Vergleiche danach den Fingerprint"),
            "ca_pem": _("Nur nötig, wenn der Speicher ein Zertifikat einer internen CA hat"),
        }
        widgets = {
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
        self.fetched_key = False
        for name, kinds in FIELDS.items():
            self.fields[name].widget.attrs["data-kinds"] = " ".join(k.value for k in kinds)

    def clean_folder(self):
        folder = self.cleaned_data["folder"].strip().replace("\\", "/")
        if ".." in folder.split("/"):
            raise ValidationError(_("Ungültiger Ordner"))
        return folder

    def clean_endpoint(self):
        url = self.cleaned_data["endpoint"].strip().rstrip("/")
        if not url or self.cleaned_data.get("kind") not in FIELDS["endpoint"]:
            return ""
        parts = urlsplit(url)
        local = settings.TACHYON_ENV != "prod" and parts.hostname in ("localhost", "127.0.0.1")
        if parts.scheme != "https" and not local:
            raise ValidationError(_("Die Adresse muss mit https:// beginnen"))
        if not parts.hostname or parts.username or parts.password or parts.query or parts.path:
            raise ValidationError(_("Nur Server und Port, z. B. https://s3.example.com:9000"))
        return url

    def clean_host(self):
        host = self.cleaned_data["host"].strip()
        if host and any(c in host for c in "/\\@ "):
            raise ValidationError(_("Nur Name oder IP-Adresse des Servers"))
        return host

    def clean_host_key(self):
        lines = [ln for ln in self.cleaned_data["host_key"].splitlines() if ln.strip() and not ln.startswith("#")]
        if not lines:
            return ""
        parts = lines[0].split()
        # Auch eine ganze Zeile aus known_hosts ist erlaubt, dann steht der Name vorne
        start = next((i for i, p in enumerate(parts) if p.startswith(("ssh-", "ecdsa-"))), None)
        key = " ".join(parts[start : start + 2]) if start is not None else ""
        if not remote.fingerprint(key):
            raise ValidationError(_("Kein gültiger SSH-Host-Key"))
        return key

    def clean(self):
        data = super().clean()
        kind = data.get("kind")
        for name, kinds in FIELDS.items():
            if kind not in kinds:
                data[name] = None if name == "port" else ""
                self._errors.pop(name, None)
            elif name in REQUIRED and not data.get(name) and name not in self.errors:
                self.add_error(name, _("Pflichtfeld"))
        if kind == K.AWS and not data.get("region"):
            self.add_error("region", _("Pflichtfeld"))
        secret = data.get("secret", "")
        moved = self.stored is not None and any((self.stored[f] or "") != (data.get(f) or "") for f in BOUND)
        if not secret.strip() and (moved or not self.instance.has_secret):
            self.add_error("secret", _("Bitte das Geheimnis eingeben"))
        if kind == K.AZURE and secret.strip():
            try:
                remote.validate_sas(secret.strip())
            except remote.TargetError as exc:
                self.add_error("secret", str(exc))
        if kind == K.SFTP and "PRIVATE KEY-----" in secret:
            try:
                remote.load_private_key(secret)
            except remote.TargetError as exc:
                self.add_error("secret", str(exc))
        if kind == K.SFTP and not self.errors and not data["host_key"]:
            try:
                data["host_key"] = remote.fetch_host_key(data["host"], data.get("port"))
                self.fetched_key = True
            except remote.TargetError as exc:
                self.add_error("host", str(exc))
        return data

    def save(self, commit=True):
        obj = super().save(commit=False)
        secret = self.cleaned_data.get("secret", "")
        if secret.strip():
            # Passwörter dürfen mit Leerzeichen beginnen oder enden, nur der Zeilenumbruch des Textfelds fällt weg
            obj.set_secret(secret.strip("\r\n") if obj.kind in (K.SFTP, K.SMB) else secret.strip())
            if obj.kind == K.AZURE:
                parts = urlsplit(secret.strip())
                obj.endpoint = f"{parts.netloc}{parts.path.rstrip('/')}"
        elif obj.kind == K.AZURE and self.stored:
            obj.endpoint = self.stored["endpoint"]
        if commit:
            obj.save()
        return obj
