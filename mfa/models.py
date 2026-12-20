from django.conf import settings
from django.db import models

from credentials import crypto


class TotpDevice(models.Model):
    """OTP-App einer Person. Geheimnisse nur verschlüsselt, an die Person gebunden (AAD)"""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="totp_device")
    key_id = models.CharField(max_length=64, blank=True)
    ciphertext = models.BinaryField(null=True)
    # Neu eingerichtetes Geheimnis, gilt erst nach Bestätigung mit einem Code
    pending_key_id = models.CharField(max_length=64, blank=True)
    pending_ciphertext = models.BinaryField(null=True)
    confirmed_at = models.DateTimeField(null=True)
    # Zuletzt angenommener Zeitschritt: verhindert, dass ein Code zweimal gilt
    last_timecode = models.BigIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self) -> str:
        return f"OTP-App von {self.user}"

    def _aad(self) -> bytes:
        return f"totp:{self.user_id}".encode()

    def secret(self) -> str:
        return crypto.decrypt(self.key_id, bytes(self.ciphertext), aad=self._aad()).decode()

    def pending_secret(self) -> str:
        return crypto.decrypt(self.pending_key_id, bytes(self.pending_ciphertext), aad=self._aad()).decode()

    def set_pending(self, secret: str) -> None:
        self.pending_key_id, self.pending_ciphertext = crypto.encrypt(secret.encode(), aad=self._aad())

    def activate_pending(self) -> None:
        self.key_id, self.ciphertext = crypto.encrypt(self.pending_secret().encode(), aad=self._aad())
        self.pending_key_id, self.pending_ciphertext = "", None


class RecoveryCode(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="recovery_codes")
    code_hash = models.CharField(max_length=256)
    used_at = models.DateTimeField(null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self) -> str:
        return f"Wiederherstellungscode von {self.user}"


class SecurityKey(models.Model):
    """FIDO2/WebAuthn-Key (z. B. YubiKey). Gespeichert wird nur der öffentliche Schlüssel"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="security_keys")
    name = models.CharField(max_length=64)
    credential_id = models.CharField(max_length=1400, unique=True)  # base64url, Spezifikation: max. 1023 Bytes
    public_key = models.BinaryField()
    sign_count = models.BigIntegerField(default=0)
    aaguid = models.CharField(max_length=36, blank=True)
    transports = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    last_used_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["created_at"]

    def __str__(self) -> str:
        return f"Security-Key {self.name} von {self.user}"
