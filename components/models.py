from django.conf import settings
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

    def vuln_ids(self) -> set[str]:
        """Paket und Kennung jeder Schwachstelle, z. B. «demo:GHSA-aaaa»"""
        return {f"{c['name']}:{v['id']}" for c in (self.results or {}).get("components", []) for v in c["vulns"]}


class SeenVulns(models.Model):
    """Welche Schwachstellen eine Person schon gesehen hat: der Hinweis erscheint nur noch bei neuen"""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    ids = models.JSONField(default=list)

    def __str__(self) -> str:
        return f"{self.user_id}: {len(self.ids)}"


def unseen_count(user) -> int:
    scan = Scan.objects.filter(ok=True).only("results").first()
    if scan is None:
        return 0
    seen = SeenVulns.objects.filter(user=user).values_list("ids", flat=True).first() or []
    return len(scan.vuln_ids() - set(seen))


def mark_seen(user) -> None:
    if scan := Scan.objects.filter(ok=True).first():
        SeenVulns.objects.update_or_create(user=user, defaults={"ids": sorted(scan.vuln_ids())})
