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

SSH_INVALID = _("Kein gültiger privater SSH-Key")
SSH_ENCRYPTED_MSG = _(
    "Passwortgeschützte SSH-Schlüssel werden nicht unterstützt, "
    "bitte einen eigenen Schlüssel ohne Passphrase für Tachyon erzeugen"
)


class Kind(models.TextChoices):
    SSH_KEY = "ssh_key", _("SSH-Key")
    PASSWORD = "password", _("Passwort")
    TOKEN = "token", _("Access-Token")
    VAULT_PASSWORD = "vault_password", _("Vault-Passwort")
    PROXMOX = "proxmox", _("Proxmox-API-Token")
    AZURE = "azure", _("Azure Service Principal")
    GALAXY = "galaxy", _("Galaxy / Automation Hub-Token")
    CUSTOM = "custom", _("Eigener Typ")


HTTPS_URL = re.compile(r"^https://[^\s/?#@]+(/[^\s]*)?$")
OPTIONAL_HTTPS_URL = re.compile(r"^(https://[^\s/?#@]+(/[^\s]*)?)?$")
UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
# Nicht geheime Angaben pro Art (das Geheimnis selbst bleibt verschlüsselt): Schlüssel, Bezeichnung, Muster, Hinweis
PARAMS = {
    "proxmox": [
        (
            "api_user",
            _("API-Benutzer"),
            re.compile(r"^[A-Za-z0-9_.-]{1,64}@[A-Za-z0-9_.-]{1,64}$"),
            _("Format user@realm, z. B. ansible@pve"),
        ),
        (
            "token_id",
            _("Token-ID"),
            re.compile(r"^[A-Za-z][A-Za-z0-9_.-]{0,63}$"),
            _("Name des API-Tokens, z. B. tachyon"),
        ),
    ],
    "azure": [
        ("tenant_id", _("Tenant-ID"), UUID_RE, _("Verzeichnis-ID (GUID) aus Entra ID")),
        ("client_id", _("Client-ID"), UUID_RE, _("Anwendungs-ID (GUID) des Service Principals")),
        ("subscription_id", _("Subscription-ID"), UUID_RE, _("GUID des Abonnements")),
    ],
    "galaxy": [
        (
            "url",
            _("Server-URL"),
            HTTPS_URL,
            _("z. B. https://console.redhat.com/api/automation-hub/content/published/"),
        ),
        (
            "auth_url",
            _("SSO-URL (optional)"),
            OPTIONAL_HTTPS_URL,
            _("Nur für Red Hat Automation Hub (Keycloak-Token-URL)"),
        ),
    ],
}


def _openssh_cipher(data: bytes) -> str | None:
    """Liest den Verschlüsselungsnamen aus dem Kopf eines OpenSSH-Schlüssels («none» = ohne Passphrase)"""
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


# Kein führender Bindestrich (sonst als SSH-Option lesbar), keine Leerzeichen oder Shell-Zeichen
REMOTE_USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.@-]{0,63}$")


def validate_remote_user(value: str) -> None:
    if value and not REMOTE_USER_RE.fullmatch(value):
        raise ValidationError(
            _("Ungültiger Benutzername: Buchstaben, Ziffern, _ . @ - erlaubt, nicht mit - beginnend, max. 64 Zeichen")
        )


def validate_ssh_private_key(value: str) -> None:
    data = value.strip().encode() + b"\n"
    try:
        if b"OPENSSH PRIVATE KEY" in data:
            cipher = _openssh_cipher(data)
            if cipher is None:
                raise ValueError(_("kein OpenSSH-Schlüssel"))
            if cipher != "none":
                raise TypeError("verschlüsselt")
            serialization.load_ssh_private_key(data, password=None)
        else:
            serialization.load_pem_private_key(data, password=None)
    except TypeError as exc:
        raise ValidationError(SSH_ENCRYPTED_MSG) from exc
    except (ValueError, UnsupportedAlgorithm) as exc:
        raise ValidationError(SSH_INVALID) from exc


def password_logins(project):
    """Credentials des Projekts, die ansible_password setzen, z. B. für Windows über WinRM"""
    return Credential.objects.filter(
        project=project, kind=Kind.CUSTOM, credential_type__injectors__extra_vars__has_key="ansible_password"
    )


class CredentialType(models.Model):
    """Von Admins definierte Art von Zugangsdaten, z. B. «Fortinet-API» mit URL und Token"""

    name = models.CharField(_("Name"), max_length=100, unique=True)
    description = models.TextField(_("Beschreibung"), blank=True, max_length=500)
    fields_yaml = models.TextField(_("Felder (YAML)"))
    injectors_yaml = models.TextField(_("Injektoren (YAML)"))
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
    kind = models.CharField(_("Art"), max_length=20, choices=Kind.choices)
    username = models.CharField(
        _("SSH-Benutzer"),
        max_length=64,
        blank=True,
        validators=[validate_remote_user],
        help_text=_(
            "Benutzer auf den Hosts, z. B. root. Hat Vorrang vor ansible_user im Inventory. "
            "Leer: Wert aus dem Inventory"
        ),
    )
    description = models.TextField(_("Beschreibung"), blank=True, max_length=500)
    # Nicht geheime Angaben, z. B. Tenant- und Client-ID bei Azure (siehe PARAMS)
    params = models.JSONField(default=dict, blank=True, editable=False)
    credential_type = models.ForeignKey(
        CredentialType, null=True, blank=True, on_delete=models.PROTECT, related_name="credentials"
    )
    ciphertext = models.BinaryField(editable=False, default=b"")
    key_id = models.CharField(max_length=40, editable=False, blank=True)
    # Statt verschlüsselt in Tachyon: zur Laufzeit aus einem externen Tresor lesen
    store = models.ForeignKey(
        "secretstores.SecretStore",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="credentials",
        verbose_name=_("Quelle"),
    )
    external_ref = models.CharField(
        _("Referenz im Tresor"),
        max_length=300,
        blank=True,
        help_text=_("Vault/OpenBao: pfad/zum/secret#schlüssel. Azure Key Vault: Name des Secrets"),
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
        """Alle Feldwerte eines eigenen Typs; geheime aus dem verschlüsselten Teil"""
        import json

        values = dict(self.params or {})
        if self.key_id:
            values.update(json.loads(self.reveal() or "{}"))
        return values

    def reveal(self) -> str:
        """Nur für die Ausführung von Läufen, nie für die Anzeige. Externe Secrets werden jedes Mal frisch gelesen"""
        if self.store_id:
            from secretstores import client

            if not self.store.projects.filter(pk=self.project_id).exists():
                raise client.SecretStoreError(
                    _("Secret-Store %(name)s ist für dieses Projekt nicht freigegeben") % {"name": self.store.name}
                )
            value = client.read(self.store, self.external_ref)
            if self.kind == Kind.SSH_KEY:
                value = to_lf(value)
                validate_ssh_private_key(value)
                value = value.strip() + "\n"
            return value
        return crypto.decrypt(self.key_id, bytes(self.ciphertext), aad=self._aad()).decode()
