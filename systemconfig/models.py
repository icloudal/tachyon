from django.conf import settings
from django.db import models

from credentials import crypto


class ConfigValue(models.Model):
    """Ein in der Oberfläche gesetzter Wert. Geheime Werte nur verschlüsselt (AES-256-GCM, wie Credentials)"""

    key = models.CharField(max_length=64, primary_key=True)
    value = models.TextField(blank=True)
    key_id = models.CharField(max_length=32, blank=True)
    ciphertext = models.BinaryField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")

    def __str__(self) -> str:
        return self.key

    def _aad(self) -> bytes:
        return f"systemconfig:{self.key}".encode()

    def set_secret(self, plain: str) -> None:
        self.value = ""
        self.key_id, self.ciphertext = crypto.encrypt(plain.encode(), aad=self._aad())

    def plain(self) -> str:
        if self.ciphertext:
            return crypto.decrypt(self.key_id, bytes(self.ciphertext), aad=self._aad()).decode()
        return self.value
