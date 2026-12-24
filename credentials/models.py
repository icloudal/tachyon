import base64
import binascii
import re
import uuid

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

from credentials import crypto
from projects.models import Project
from tachyon.text import to_lf

SSH_INVALID = _("Not a valid private SSH key")
SSH_ENCRYPTED_MSG = _(
    "Password-protected SSH keys are not supported, please create a separate key without passphrase for Tachyon"
)


class Kind(models.TextChoices):
    SSH_KEY = "ssh_key", _("SSH key")
    PASSWORD = "password", _("Password")
    TOKEN = "token", _("Access token")
    VAULT_PASSWORD = "vault_password", _("Vault password")
    PROXMOX = "proxmox", _("Proxmox API token")
    AZURE = "azure", _("Azure service principal")
    GALAXY = "galaxy", _("Galaxy / Automation Hub token")
    CUSTOM = "custom", _("Custom type")


HTTPS_URL = re.compile(r"^https://[^\s/?#@]+(/[^\s]*)?$")
OPTIONAL_HTTPS_URL = re.compile(r"^(https://[^\s/?#@]+(/[^\s]*)?)?$")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
# Non-secret details per kind (the secret itself stays encrypted): key, label, pattern, hint
PARAMS = {
    "proxmox": [
        (
            "api_user",
            _("API user"),
            re.compile(r"^[A-Za-z0-9_.-]{1,64}@[A-Za-z0-9_.-]{1,64}$"),
            _("Format user@realm, e.g. ansible@pve"),
        ),
        (
            "token_id",
            _("Token ID"),
            re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$"),
            _("Name of the API token, e.g. tachyon"),
        ),
    ],
    "azure": [
        ("tenant_id", _("Tenant ID"), UUID_RE, _("Directory ID (GUID) from Entra ID")),
        ("client_id", _("Client ID"), UUID_RE, _("Application ID (GUID) of the service principal")),
        ("subscription_id", _("Subscription ID"), UUID_RE, _("GUID of the subscription")),
    ],
    "galaxy": [
        (
            "url",
            _("Server URL"),
            HTTPS_URL,
            _("e.g. https://console.redhat.com/api/automation-hub/content/published/"),
        ),
        (
            "auth_url",
            _("SSO URL (optional)"),
            OPTIONAL_HTTPS_URL,
            _("Only for Red Hat Automation Hub (Keycloak token URL)"),
        ),
    ],
}


def _openssh_cipher(data: bytes) -> str | None:
    """Reads the cipher name from the header of an OpenSSH key ("none" = without passphrase)"""
    lines = [ln for ln in data.decode(errors="ignore").splitlines() if ln and not ln.startswith("-----")]
    try:
        raw = base64.b64decode("".join(lines), validate=True)
    except (binascii.Error, ValueError):
        return None
    magic = b"openssh-key-v1\0"
    if not raw.startswith(magic) or len(raw) < len(magic) + 4:
        return None
    n = int.from_bytes(raw[len(magic) : len(magic) + 4], "big")
    return raw[len(magic) + 4 : len(magic) + 4 + n].decode(errors="ignore")


# No leading dash (could be read as an SSH option), no spaces or shell characters
REMOTE_USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@-]{0,63}$")


def validate_remote_user(value: str) -> None:
    if value and not REMOTE_USER_RE.fullmatch(value):
        raise ValidationError(
            _("Invalid username: letters, digits, _ . @ - allowed, must not start with -, max. 64 characters")
        )


def validate_ssh_private_key(value: str) -> None:
    data = value.strip().encode() + b"\n"
    try:
        if b"OPENSSH PRIVATE KEY" in data:
            cipher = _openssh_cipher(data)
            if cipher is None:
                raise ValueError(_("not an OpenSSH key"))
            if cipher != "none":
                raise TypeError("encrypted")
            serialization.load_ssh_private_key(data, password=None)
        else:
            serialization.load_pem_private_key(data, password=None)
    except TypeError as exc:
        raise ValidationError(SSH_ENCRYPTED_MSG) from exc
    except (ValueError, UnsupportedAlgorithm) as exc:
        raise ValidationError(SSH_INVALID) from exc


def password_logins(project):
    """Credentials of the project that set ansible_password, e.g. for Windows over WinRM"""
    return Credential.objects.filter(
        project=project, kind=Kind.CUSTOM, credential_type__injectors__extra_vars__has_key="ansible_password"
    )


class CredentialType(models.Model):
    """Kind of credentials defined by admins, e.g. "Fortinet API" with URL and token"""

    name = models.CharField(_("Name"), max_length=100, unique=True)
    description = models.TextField(_("Description"), blank=True, max_length=500)
    fields_yaml = models.TextField(_("Fields (YAML)"))
    injectors_yaml = models.TextField(_("Injectors (YAML)"))
    fields = models.JSONField(default=list, editable=False)
    injectors = models.JSONField(default=dict, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self) -> str:
        return self.name


class Credential(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="credentials")
    uid = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    name = models.CharField(_("Name"), max_length=100)
    kind = models.CharField(_("Type"), max_length=20, choices=Kind.choices)
    username = models.CharField(
        _("SSH user"),
        max_length=64,
        blank=True,
        validators=[validate_remote_user],
        help_text=_(
            "User on the hosts, e.g. root. Takes precedence over ansible_user in the inventory. Empty: value "
            "from the inventory"
        ),
    )
    description = models.TextField(_("Description"), blank=True, max_length=500)
    # Non-secret details, e.g. tenant and client ID for Azure (see PARAMS)
    params = models.JSONField(default=dict, blank=True, editable=False)
    credential_type = models.ForeignKey(
        CredentialType, null=True, blank=True, on_delete=models.PROTECT, related_name="credentials"
    )
    ciphertext = models.BinaryField(editable=False, default=b"")
    key_id = models.CharField(max_length=40, editable=False, blank=True)
    # Instead of storing it encrypted in Tachyon: read from an external vault at run time
    store = models.ForeignKey(
        "secretstores.SecretStore",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="credentials",
        verbose_name=_("Source"),
    )
    external_ref = models.CharField(
        _("Reference in the vault"),
        max_length=300,
        blank=True,
        help_text=_("Vault/OpenBao: path/to/secret#key. Azure Key Vault: name of the secret"),
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["project", "name"], name="unique_credential_name")]

    def __str__(self) -> str:
        return self.name

    @property
    def icon(self) -> str:
        icons = {Kind.PASSWORD: "lock", Kind.VAULT_PASSWORD: "lock", Kind.TOKEN: "git", Kind.PROXMOX: "server"}
        icons |= {Kind.AZURE: "server", Kind.GALAXY: "download", Kind.CUSTOM: "sliders"}
        return icons.get(self.kind, "key")

    def _aad(self) -> bytes:
        return f"credential:{self.uid}:{self.project_id}".encode()

    def set_secret(self, value: str) -> None:
        if self.kind == Kind.SSH_KEY:
            value = to_lf(value)
            validate_ssh_private_key(value)
            value = value.strip() + "\n"
        self.key_id, self.ciphertext = crypto.encrypt(value.encode(), aad=self._aad())

    def custom_values(self) -> dict:
        """All field values of a custom type; secret ones from the encrypted part"""
        import json

        values = dict(self.params or {})
        if self.key_id:
            values.update(json.loads(self.reveal() or "{}"))
        return values

    def reveal(self) -> str:
        """Only for running jobs, never for display. External secrets are read fresh every time"""
        if self.store_id:
            from secretstores import client

            if not self.store.projects.filter(pk=self.project_id).exists():
                raise client.SecretStoreError(
                    _("Secret store %(name)s is not enabled for this project") % {"name": self.store.name}
                )
            value = client.read(self.store, self.external_ref)
            if self.kind == Kind.SSH_KEY:
                value = to_lf(value)
                validate_ssh_private_key(value)
                value = value.strip() + "\n"
            return value
        return crypto.decrypt(self.key_id, bytes(self.ciphertext), aad=self._aad()).decode()
