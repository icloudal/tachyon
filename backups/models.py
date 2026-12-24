import uuid

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

from credentials import crypto


class BackupTarget(models.Model):
    """Zweiter Ort für Backups ausserhalb des Servers. Kopiert wird die verschlüsselte .tbk-Datei, das Ziel kann sie
    nicht lesen"""

    class Kind(models.TextChoices):
        AWS = "aws", "AWS S3"
        R2 = "r2", "Cloudflare R2"
        S3 = "s3", _("S3-kompatibel (MinIO, Wasabi, Backblaze B2 …)")
        AZURE = "azure", "Azure Blob Storage"
        SFTP = "sftp", _("SFTP (Linux-Server, NAS, Storage Box)")
        SMB = "smb", _("SMB (Windows-Freigabe, NAS)")

    S3_KINDS = (Kind.AWS, Kind.R2, Kind.S3)

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(_("Name"), max_length=100, unique=True)
    kind = models.CharField(_("Art"), max_length=10, choices=Kind.choices, default=Kind.AWS)
    endpoint = models.CharField(_("Endpunkt"), max_length=300, blank=True)
    region = models.CharField(_("Region"), max_length=60, blank=True)
    bucket = models.CharField(_("Bucket"), max_length=100, blank=True)
    access_key = models.CharField(_("Access Key ID"), max_length=200, blank=True)
    host = models.CharField(_("Server"), max_length=253, blank=True)
    port = models.PositiveIntegerField(_("Port"), null=True, blank=True)
    share = models.CharField(pgettext_lazy("SMB", "Freigabe"), max_length=100, blank=True)
    login = models.CharField(_("Benutzer"), max_length=200, blank=True)
    folder = models.CharField(_("Ordner"), max_length=300, blank=True)
    host_key = models.TextField(_("SSH-Host-Key"), blank=True, max_length=2000)
    ca_pem = models.TextField(_("CA-Zertifikat (PEM)"), blank=True, max_length=20000)
    keep = models.PositiveIntegerField(_("Neuste Backups behalten"), default=30)
    keep_months = models.PositiveSmallIntegerField(_("Monatsbackups behalten"), default=12)
    # Secret Access Key, SAS-URL, Passwort oder privater SSH-Schlüssel, verschlüsselt
    ciphertext = models.BinaryField(editable=False, default=b"")
    key_id = models.CharField(max_length=40, editable=False, blank=True)
    enabled = models.BooleanField(_("Aktiv"), default=True)
    last_backup = models.CharField(max_length=60, blank=True, editable=False)
    # Dieses Backup wurde beim Erstellen für das Ziel abgewählt, der Nachlauf holt es nicht nach
    skipped = models.CharField(max_length=60, blank=True, editable=False)
    stored = models.PositiveIntegerField(null=True, blank=True, editable=False)  # Anzahl Backups am Ziel
    last_ok_at = models.DateTimeField(null=True, blank=True, editable=False)
    last_try_at = models.DateTimeField(null=True, blank=True, editable=False)
    last_error = models.CharField(max_length=500, blank=True, editable=False)
    last_note = models.CharField(max_length=500, blank=True, editable=False)
    alerted_at = models.DateTimeField(null=True, blank=True, editable=False)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    def _aad(self) -> bytes:
        return f"backuptarget:{self.uid}".encode()

    @property
    def kind_name(self) -> str:
        return kind_text(self.kind)[0]

    @property
    def has_secret(self) -> bool:
        return bool(self.key_id)

    def set_secret(self, value: str) -> None:
        self.key_id, self.ciphertext = crypto.encrypt(value.encode(), aad=self._aad())

    def reveal_secret(self) -> str:
        return crypto.decrypt(self.key_id, bytes(self.ciphertext), aad=self._aad()).decode()

    @property
    def place(self) -> str:
        """Wohin kopiert wird, ohne Zugangsdaten"""
        folder = self.folder.strip("/")
        if self.kind in self.S3_KINDS:
            return "/".join(p for p in (self.bucket, folder) if p)
        if self.kind == self.Kind.SMB:
            return "\\\\" + "\\".join(p for p in (self.host, self.share, folder.replace("/", "\\")) if p)
        if self.kind == self.Kind.SFTP:
            return f"{self.host}:{self.folder}"
        return "/".join(p for p in (self.endpoint, folder) if p)


def kind_text(kind: str) -> tuple[str, str]:
    """Name und Erklärung einer Art: «SFTP (Linux-Server, NAS)» wird zu «SFTP» und «Linux-Server, NAS»"""
    more = {"aws": "Amazon Web Services", "r2": "Object Storage", "azure": "Microsoft Azure"}
    # Chinesisch und Japanisch schreiben die Klammer ohne Leerzeichen und in voller Breite
    name, _sep, rest = str(BackupTarget.Kind(kind).label).replace("（", " (").replace("）", ")").partition("(")
    return name.strip(), more.get(kind) or rest.rstrip(")")


class BackupStatus(models.Model):
    """Ein einziger Datensatz (pk=1): wann das letzte Backup gelang und ob das automatische zuletzt scheiterte"""

    last_ok_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=500, blank=True)
    alerted_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return self.last_error or "ok"

    @classmethod
    def load(cls) -> "BackupStatus":
        return cls.objects.get_or_create(pk=1)[0]


def problem_count() -> int:
    """Für den Hinweis in der Navigation: Ziele mit Fehler, dazu ein gescheitertes automatisches Backup"""
    return (
        BackupTarget.objects.filter(enabled=True).exclude(last_error="").count()
        + BackupStatus.objects.exclude(last_error="").count()
    )
