"""API-Tokens: zufällig, nur als SHA-256 gespeichert, einmal angezeigt, mit Ablaufdatum und Widerruf

Format: tch_<prefix>_<secret>. Das Präfix dient der Suche und Anzeige, das Geheimnis hat 256 Bit
"""

import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

PREFIX_LEN = 8


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


class ApiToken(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="api_tokens")
    name = models.CharField(_("Name"), max_length=100)
    prefix = models.CharField(max_length=PREFIX_LEN, unique=True)
    token_hash = models.CharField(max_length=64)
    read_only = models.BooleanField(_("Nur lesen"), default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.name} ({self.prefix})"

    @classmethod
    def issue(cls, user, *, name: str, days: int | None = 90, read_only: bool = False):
        """Neues Token anlegen. Liefert (Token, Klartext); der Klartext wird nirgends gespeichert"""
        while True:
            prefix = secrets.token_hex(PREFIX_LEN // 2)
            if not cls.objects.filter(prefix=prefix).exists():
                break
        raw = f"tch_{prefix}_{secrets.token_urlsafe(32)}"
        expires = timezone.now() + timedelta(days=days) if days else None
        obj = cls.objects.create(
            user=user, name=name, prefix=prefix, token_hash=_hash(raw), read_only=read_only, expires_at=expires
        )
        return obj, raw

    @classmethod
    def authenticate(cls, raw: str):
        parts = (raw or "").split("_", 2)
        if len(parts) != 3 or parts[0] != "tch" or len(parts[1]) != PREFIX_LEN:
            return None
        obj = cls.objects.select_related("user").filter(prefix=parts[1]).first()
        if obj is None or not hmac.compare_digest(obj.token_hash, _hash(raw)):
            return None
        if not obj.is_valid:
            return None
        return obj

    @property
    def is_valid(self) -> bool:
        if self.revoked_at is not None or not self.user.is_active:
            return False
        return self.expires_at is None or self.expires_at > timezone.now()

    def revoke(self) -> None:
        if self.revoked_at is None:
            self.revoked_at = timezone.now()
            self.save(update_fields=["revoked_at"])
