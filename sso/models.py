from django.conf import settings
from django.db import models


class ExternalIdentity(models.Model):
    """Verknüpft ein Tachyon-Konto mit einer externen Identität (OIDC: Issuer und Subject)"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="external_identities")
    provider = models.CharField(max_length=10, default="oidc")
    issuer = models.CharField(max_length=500)
    subject = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    last_login_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["provider", "issuer", "subject"], name="unique_external_identity")
        ]

    def __str__(self) -> str:
        return f"{self.provider}:{self.issuer}#{self.subject}"
