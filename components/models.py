from django.db import models


class Scan(models.Model):
    """Ergebnis einer Prüfung der installierten Komponenten gegen OSV.dev und PyPI"""

    created_at = models.DateTimeField(auto_now_add=True)
    ok = models.BooleanField(default=False)
    error = models.TextField(blank=True)
    results = models.JSONField(default=dict)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"Komponenten-Prüfung {self.created_at:%d.%m.%Y %H:%M}"

    @property
    def vuln_total(self) -> int:
        return sum((self.results or {}).get("counts", {}).values())
