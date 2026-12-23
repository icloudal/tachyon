from django.db import models, transaction
from django.utils.translation import gettext_lazy as _

from projects.models import Project
from runs.models import Run

from .results import parse


class HostResult(models.Model):
    """Ergebnis eines Hosts in einem abgeschlossenen Job. Grundlage für die Hosts-Ansicht"""

    class State(models.TextChoices):
        OK = "ok", "ok"
        CHANGED = "changed", "changed"
        FAILED = "failed", "failed"
        UNREACHABLE = "unreachable", "unreachable"

    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="host_results")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="+")
    host = models.CharField(_("Host"), max_length=255)
    state = models.CharField(max_length=12, choices=State.choices)
    mode = models.CharField(max_length=10)
    ok = models.PositiveIntegerField(default=0)
    changed = models.PositiveIntegerField(default=0)
    failed = models.PositiveIntegerField(default=0)
    unreachable = models.PositiveIntegerField(default=0)
    skipped = models.PositiveIntegerField(default=0)
    finished_at = models.DateTimeField(null=True)

    class Meta:
        ordering = ["-finished_at", "-run_id"]
        constraints = [models.UniqueConstraint(fields=["run", "host"], name="unique_host_result")]
        indexes = [models.Index(fields=["project", "host", "-finished_at"], name="host_latest")]

    def __str__(self) -> str:
        return f"{self.host} in Job #{self.run_id}: {self.state}"


def rows_from_run(run: Run) -> list[HostResult]:
    return [
        HostResult(
            run=run,
            project_id=run.project_id,
            host=host,
            state=state,
            mode=run.mode,
            finished_at=run.finished_at,
            **counts,
        )
        for host, state, counts in parse(run.stats)
    ]


def store(run: Run) -> None:
    """Ergebnisse eines abgeschlossenen Jobs speichern (ersetzt frühere Zeilen desselben Jobs)"""
    with transaction.atomic():
        HostResult.objects.filter(run=run).delete()
        HostResult.objects.bulk_create(rows_from_run(run))


class HostFacts(models.Model):
    """Zuletzt gesammelte Facts eines Hosts (Job-Template mit «Facts speichern»)"""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="+")
    host = models.CharField(_("Host"), max_length=255)
    facts = models.JSONField(default=dict)
    run = models.ForeignKey(Run, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["project", "host"], name="unique_host_facts")]

    def __str__(self) -> str:
        return self.host

    def get(self, name: str, default=""):
        """Fact mit oder ohne Präfix ansible_"""
        f = self.facts
        return f.get(f"ansible_{name}", f.get(name, default))

    def summary(self) -> list[tuple[str, str]]:
        ipv4 = self.get("default_ipv4", {}) or {}
        mem = self.get("memtotal_mb")
        rows = [
            (_("System"), " ".join(str(x) for x in (self.get("distribution"), self.get("distribution_version")) if x)),
            (_("Kernel"), self.get("kernel")),
            (_("Architektur"), self.get("architecture")),
            ("FQDN", self.get("fqdn")),
            (_("IPv4"), ipv4.get("address", "") if isinstance(ipv4, dict) else ""),
            (_("CPUs"), self.get("processor_vcpus")),
            (_("Arbeitsspeicher"), f"{mem} MB" if mem else ""),
            (
                _("Python"),
                (self.get("python", {}) or {}).get("executable", "")
                if isinstance(self.get("python", {}), dict)
                else "",
            ),
        ]
        return [(k, str(v)) for k, v in rows if v not in ("", None)]


class HostPatch(models.Model):
    """Update-Stand eines Hosts, wie ihn die Jobs gemeldet haben (hosts/patches.py)"""

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="+")
    host = models.CharField(_("Host"), max_length=255)
    patched_at = models.DateTimeField(null=True, blank=True)
    count = models.PositiveIntegerField(null=True, blank=True)
    failed = models.BooleanField(default=False)
    reboot = models.BooleanField(null=True, blank=True)
    # Job mit dem letzten Update oder dem letzten Versuch
    run = models.ForeignKey(Run, null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["project", "host"], name="unique_host_patch")]

    def __str__(self) -> str:
        return self.host


def store_facts(run: Run, text: str) -> None:
    """Zeile «F» des Runners: {"host": …, "facts": {…}}"""
    import json

    try:
        data = json.loads(text)
    except ValueError:
        return
    host, facts = data.get("host"), data.get("facts")
    if isinstance(host, str) and 0 < len(host) <= 255 and isinstance(facts, dict):
        HostFacts.objects.update_or_create(project_id=run.project_id, host=host, defaults={"facts": facts, "run": run})
