import uuid

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

from credentials import crypto


class BackupTarget(models.Model):
    """Second location for backups outside the server. The encrypted .tbk file is copied, the target cannot read it"""

    class Kind(models.TextChoices):
        AWS = "aws", "AWS S3"
        R2 = "r2", "Cloudflare R2"
        S3 = "s3", _("S3-compatible (MinIO, Wasabi, Backblaze B2 …)")
        AZURE = "azure", "Azure Blob Storage"
        SFTP = "sftp", _("SFTP (Linux server, NAS, Storage Box)")
        SMB = "smb", _("SMB (Windows share, NAS)")

    S3_KINDS = (Kind.AWS, Kind.R2, Kind.S3)

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(_("Name"), max_length=100, unique=True)
    kind = models.CharField(_("Type"), max_length=10, choices=Kind.choices, default=Kind.AWS)
    endpoint = models.CharField(_("Endpoint"), max_length=300, blank=True)
    region = models.CharField(_("Region"), max_length=60, blank=True)
    bucket = models.CharField(_("Bucket"), max_length=100, blank=True)
    access_key = models.CharField(_("Access Key ID"), max_length=200, blank=True)
    host = models.CharField(_("Server"), max_length=253, blank=True)
    port = models.PositiveIntegerField(_("Port"), null=True, blank=True)
    share = models.CharField(pgettext_lazy("SMB", "Share"), max_length=100, blank=True)
    login = models.CharField(_("User"), max_length=200, blank=True)
    folder = models.CharField(_("Folder"), max_length=300, blank=True)
    host_key = models.TextField(_("SSH host key"), blank=True, max_length=2000)
    ca_pem = models.TextField(_("CA certificate (PEM)"), blank=True, max_length=20000)
    keep = models.PositiveIntegerField(_("Newest backups to keep"), default=30)
    keep_months = models.PositiveSmallIntegerField(_("Monthly backups to keep"), default=12)
    # Secret access key, SAS URL, password or private SSH key, encrypted
    ciphertext = models.BinaryField(editable=False, default=b"")
    key_id = models.CharField(max_length=40, editable=False, blank=True)
    enabled = models.BooleanField(_("Active"), default=True)
    last_backup = models.CharField(max_length=60, blank=True, editable=False)
    # This backup was deselected for the target when it was created, the follow-up run does not copy it later
    skipped = models.CharField(max_length=60, blank=True, editable=False)
    stored = models.PositiveIntegerField(null=True, blank=True, editable=False)  # Number of backups at the target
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
    def has_secret(self) -> bool:
        return bool(self.key_id)

    def set_secret(self, value: str) -> None:
        self.key_id, self.ciphertext = crypto.encrypt(value.encode(), aad=self._aad())

    def reveal_secret(self) -> str:
        return crypto.decrypt(self.key_id, bytes(self.ciphertext), aad=self._aad()).decode()

    @property
    def place(self) -> str:
        """Where copies go, without credentials"""
        folder = self.folder.strip("/")
        if self.kind in self.S3_KINDS:
            return "/".join(p for p in (self.bucket, folder) if p)
        if self.kind == self.Kind.SMB:
            return "\\\\" + "\\".join(p for p in (self.host, self.share, folder.replace("/", "\\")) if p)
        if self.kind == self.Kind.SFTP:
            return f"{self.host}:{self.folder}"
        return "/".join(p for p in (self.endpoint, folder) if p)


def kind_text(kind: str) -> tuple[str, str]:
    """Name and explanation of a kind: "SFTP (Linux server, NAS)" becomes "SFTP" and "Linux server, NAS" """
    more = {"aws": "Amazon Web Services", "r2": "Object Storage", "azure": "Microsoft Azure"}
    # Chinese and Japanese write the bracket without a space and in full width
    name, _sep, rest = str(BackupTarget.Kind(kind).label).replace("（", " (").replace("）", ")").partition("(")
    return name.strip(), more.get(kind) or rest.rstrip(")")


class BackupStatus(models.Model):
    """A single record (pk=1): when the last backup succeeded and whether the last automatic one failed"""

    last_ok_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=500, blank=True)
    alerted_at = models.DateTimeField(null=True, blank=True)

    def __str__(self) -> str:
        return self.last_error or "ok"

    @classmethod
    def load(cls) -> "BackupStatus":
        return cls.objects.get_or_create(pk=1)[0]


def problem_count() -> int:
    """For the hint in the navigation: targets with an error, plus a failed automatic backup"""
    return (
        BackupTarget.objects.filter(enabled=True).exclude(last_error="").count()
        + BackupStatus.objects.exclude(last_error="").count()
    )
