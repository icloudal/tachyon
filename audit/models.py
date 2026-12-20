"""Prüfprotokoll: Einträge werden nur angehängt, nie geändert oder gelöscht

Schutz doppelt: im ORM (Fehler) und in PostgreSQL (Trigger gegen UPDATE und DELETE).
Akteur und Projekt sind bewusst keine Fremdschlüssel: das Löschen eines Benutzers darf das Protokoll nicht verändern
"""

from django.db import models


class AuditImmutableError(Exception):
    pass


class AuditQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AuditImmutableError("Prüfprotokoll kann nicht geändert werden")

    def delete(self):
        raise AuditImmutableError("Prüfprotokoll kann nicht gelöscht werden")


class AuditEvent(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    actor_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    actor_name = models.CharField(max_length=150, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    action = models.CharField(max_length=100, db_index=True)
    project_id = models.BigIntegerField(null=True, blank=True, db_index=True)
    target = models.CharField(max_length=255, blank=True)
    data = models.JSONField(default=dict, blank=True)

    objects = AuditQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"{self.created_at:%Y-%m-%d %H:%M} {self.actor_name} {self.action}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AuditImmutableError("Prüfprotokoll kann nicht geändert werden")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AuditImmutableError("Prüfprotokoll kann nicht gelöscht werden")
