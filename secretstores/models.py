import uuid
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from credentials import crypto
from projects.models import Project


def validate_address(value: str, kind: str) -> str:
    url = value.strip().rstrip("/")
    parts = urlsplit(url)
    local = settings.TACHYON_ENV != "prod" and parts.hostname in ("localhost", "127.0.0.1")
    if parts.scheme != "https" and not local:
        raise ValidationError(_("The address must start with https://"))
    if not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        raise ValidationError(_("Invalid address"))
    if kind == SecretStore.Kind.AZURE:
        if not parts.hostname.endswith(".vault.azure.net"):
            raise ValidationError(_("Azure Key Vault: address like https://NAME.vault.azure.net"))
        if parts.path not in ("", "/"):
            raise ValidationError(_("Invalid address"))
    return url


class SecretStore(models.Model):
    """External vault from which credentials are read when a job starts. Only the administration creates it and
    releases it for individual projects; the permissions in the vault (policy) should match exactly these projects"""

    class Kind(models.TextChoices):
        VAULT = "vault", _("HashiCorp Vault / OpenBao (KV v2)")
        AZURE = "azure", _("Azure Key Vault")

    class Auth(models.TextChoices):
        TOKEN = "token", _("Token")
        APPROLE = "approle", _("AppRole")
        CLIENT_SECRET = "client_secret", _("Service principal (client secret)")

    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(_("Name"), max_length=100, unique=True)
    kind = models.CharField(_("Type"), max_length=10, choices=Kind.choices, default=Kind.VAULT)
    address = models.CharField(
        _("Address"),
        max_length=300,
        help_text=_("e.g. https://vault.example.com:8200 or https://NAME.vault.azure.net"),
    )
    auth = models.CharField(_("Authentication"), max_length=20, choices=Auth.choices, default=Auth.APPROLE)
    mount = models.CharField(_("KV mount"), max_length=100, blank=True, default="secret")
    namespace = models.CharField(
        _("Namespace"), max_length=200, blank=True, help_text=_("Vault Enterprise / OpenBao only")
    )
    # AppRole: role_id. Azure: Tenant-ID und Client-ID
    role_id = models.CharField(_("Role ID"), max_length=200, blank=True)
    tenant_id = models.CharField(_("Tenant ID"), max_length=100, blank=True)
    client_id = models.CharField(_("Client ID"), max_length=100, blank=True)
    # Token, secret ID or client secret, encrypted
    ciphertext = models.BinaryField(editable=False, default=b"")
    key_id = models.CharField(max_length=40, editable=False, blank=True)
    projects = models.ManyToManyField(Project, blank=True, related_name="secret_stores", verbose_name=_("Projects"))
    last_check_at = models.DateTimeField(null=True, blank=True)
    last_check_error = models.CharField(max_length=500, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name

    def _aad(self) -> bytes:
        return f"secretstore:{self.uid}".encode()

    @property
    def has_secret(self) -> bool:
        return bool(self.key_id)

    def set_secret(self, value: str) -> None:
        self.key_id, self.ciphertext = crypto.encrypt(value.strip().encode(), aad=self._aad())

    def reveal_secret(self) -> str:
        return crypto.decrypt(self.key_id, bytes(self.ciphertext), aad=self._aad()).decode()
