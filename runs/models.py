from collections import Counter

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from playbooks.models import Template
from projects.models import Project


def launch_fingerprint(inventory_id, environment_name, limit, tags, skip_tags, variables, options) -> str:
    import hashlib
    import json

    data = [inventory_id, environment_name or "", limit or "", tags or "", skip_tags or "", variables, options]
    return hashlib.sha256(json.dumps(data, sort_keys=True, default=str).encode()).hexdigest()


class Run(models.Model):
    class Mode(models.TextChoices):
        CHECK = "check", _("Check-Mode")
        RUN = "run", _("Apply")

    class Status(models.TextChoices):
        QUEUED = "queued", _("Wartet")
        RUNNING = "running", _("Läuft")
        SUCCESS = "success", _("Erfolgreich")
        FAILED = "failed", _("Fehlgeschlagen")
        CANCELED = "canceled", _("Abgebrochen")
        ERROR = "error", _("Runner-Fehler")

    FINAL = {Status.SUCCESS, Status.FAILED, Status.CANCELED, Status.ERROR}

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="runs")
    template = models.ForeignKey(Template, null=True, on_delete=models.SET_NULL, related_name="runs")
    template_name = models.CharField(max_length=100)
    inventory_name = models.CharField(max_length=100, blank=True)
    environment_name = models.CharField(max_length=100, blank=True)
    limit = models.CharField(max_length=500, blank=True)
    mode = models.CharField(max_length=10, choices=Mode.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.QUEUED, db_index=True)
    commit = models.CharField(max_length=64, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    # Lebenszeichen des Workers, solange der Job läuft; fehlt es, gilt der Job als verloren (runs.tasks.reap)
    heartbeat_at = models.DateTimeField(null=True, blank=True, editable=False)
    exit_code = models.IntegerField(null=True, blank=True)
    stats = models.JSONField(default=dict, blank=True)
    error = models.TextField(blank=True)
    line_count = models.PositiveIntegerField(default=0)
    # Beginn jeder Überschrift im Output (PLAY, TASK): [[Zeile, Unix-Zeit], …], daraus die Dauer pro Task
    timeline = models.JSONField(default=list, blank=True, editable=False)
    output_deleted = models.BooleanField(default=False, editable=False)
    cancel_requested = models.BooleanField(default=False)
    # Wiederholung: neuer Lauf mit denselben Einstellungen, der alte bleibt im Verlauf
    rerun_of = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="reruns")
    # Werte dieses Jobs (beim Start festgehalten, auch für Reruns): Tags, Inventory und Survey-Antworten
    tags = models.CharField(max_length=500, blank=True)
    skip_tags = models.CharField(max_length=500, blank=True)
    inventory = models.ForeignKey(
        "inventories.Inventory", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    launch_vars = models.JSONField(default=dict, blank=True)
    # Passwort-Antworten verschlüsselt (AES-256-GCM), nie angezeigt
    launch_secret = models.BinaryField(default=b"", blank=True)
    launch_secret_key = models.CharField(max_length=40, blank=True)
    launched = models.BooleanField(default=False)
    # Beim Start geänderte Optionen (verbosity, forks, diff, become, timeout_seconds, environment, extra_vars)
    options = models.JSONField(default=dict, blank=True)
    # Ad-hoc-Befehl statt Playbook: module, args, pattern, credential, become, become_credential, forks, verbosity
    adhoc = models.JSONField(default=dict, blank=True)
    # Gestartet von einem Zeitplan (sonst von einer Person oder per API)
    schedule = models.ForeignKey(
        "schedules.Schedule", null=True, blank=True, on_delete=models.SET_NULL, related_name="runs"
    )

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self) -> str:
        return f"Job #{self.pk} {self.template_name}"

    @property
    def is_final(self) -> bool:
        return self.status in self.FINAL

    @property
    def duration(self):
        if self.started_at and self.finished_at:
            return self.finished_at - self.started_at
        return None

    @property
    def lint_repo(self) -> int | None:
        """Repository-ID, wenn der Job ein Repository mit ansible-lint prüft"""
        return (self.adhoc or {}).get("lint")

    def task_seconds(self) -> dict[int, float]:
        """Dauer pro Überschrift (Zeilennummer → Sekunden); die letzte offene nur, wenn der Job beendet ist"""
        marks = [(int(n), float(t)) for n, t in self.timeline or []]
        if self.finished_at:
            marks.append((0, self.finished_at.timestamp()))
        return {a[0]: round(max(0.0, b[1] - a[1]), 1) for a, b in zip(marks, marks[1:], strict=False)}

    def host_summary(self) -> dict:
        """Anzahl Hosts pro Zustand (nicht Tasks)"""
        total = {"ok": 0, "changed": 0, "failed": 0, "unreachable": 0}
        for _host, state in self.host_states():
            total[state] += 1
        return total

    def _secret_aad(self) -> bytes:
        return f"run-launch:{self.pk}:{self.project_id}".encode()

    def set_secret_vars(self, values: dict) -> None:
        import json

        from credentials import crypto

        if values:
            self.launch_secret_key, self.launch_secret = crypto.encrypt(
                json.dumps(values).encode(), aad=self._secret_aad()
            )
        else:
            self.launch_secret_key, self.launch_secret = "", b""

    def fingerprint(self) -> str:
        """Startwerte, die ein Check-Mode-Lauf für Apply freigibt"""
        opts = {k: v for k, v in (self.options or {}).items() if k not in ("check_run", "check_commit")}
        return launch_fingerprint(
            self.inventory_id,
            self.environment_name,
            self.limit,
            self.tags,
            self.skip_tags,
            {**self.launch_vars, **self.secret_vars()},
            opts,
        )

    def secret_vars(self) -> dict:
        import json

        from credentials import crypto

        if not self.launch_secret_key:
            return {}
        raw = crypto.decrypt(self.launch_secret_key, bytes(self.launch_secret), aad=self._secret_aad())
        return json.loads(raw)

    def drift_hosts(self) -> list[str]:
        """Hosts mit «changed» in einem abgeschlossenen Check-Mode-Lauf: Ist-Zustand weicht vom Playbook ab"""
        if self.mode != self.Mode.CHECK or not self.is_final or self.status == self.Status.CANCELED:
            return []
        return sorted(h for h, s in (self.stats or {}).items() if int(s.get("changed", 0)))

    HOST_ROWS = 500

    def host_page(self) -> dict:
        """Ergebnisse für die Job-Seite: Probleme zuerst, höchstens 500 Zeilen (grosse Inventories)"""
        order = {"unreachable": 0, "failed": 0, "changed": 1}
        rows = sorted(self.host_results.all(), key=lambda r: (order.get(r.state, 2), r.host))
        found = Counter(r.state for r in rows)
        states = [(s, found[s]) for s in ("unreachable", "failed", "changed", "ok") if found[s]]
        return {"rows": rows[: self.HOST_ROWS], "total": len(rows), "states": states}

    def host_states(self) -> list[tuple[str, str]]:
        """(Host, Zustand) mit Zustand unreachable > failed > changed > ok"""
        out = []
        for host, s in sorted((self.stats or {}).items()):
            if s.get("unreachable"):
                state = "unreachable"
            elif s.get("failed"):
                state = "failed"
            elif s.get("changed"):
                state = "changed"
            else:
                state = "ok"
            out.append((host, state))
        return out


class RunLine(models.Model):
    run = models.ForeignKey(Run, on_delete=models.CASCADE, related_name="lines")
    n = models.PositiveIntegerField()
    text = models.TextField()

    class Meta:
        ordering = ["n"]
        constraints = [models.UniqueConstraint(fields=["run", "n"], name="unique_run_line")]

    def __str__(self) -> str:
        return f"{self.run_id}:{self.n}"


class FailedSeen(models.Model):
    """Bis wann eine Person die fehlgeschlagenen Jobs eines Projekts gesehen hat (Zähler in der Navigation)"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="+")
    seen_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "project"], name="unique_failed_seen")]

    def __str__(self) -> str:
        return f"{self.user_id}/{self.project_id}: {self.seen_at}"


class SavedFilter(models.Model):
    """Gespeicherter Filter der Jobliste, pro Person und Projekt"""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=60)
    query = models.CharField(max_length=1000)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["user", "project", "name"], name="unique_saved_filter")]

    def __str__(self) -> str:
        return self.name


class RequirementsCache(models.Model):
    """Prüfsumme eines Cache-Eintrags für requirements.yml, gemeldet vom Runner nach einer frischen Installation.

    Der Runner verwendet einen Eintrag nur, wenn die Kopie genau diese Prüfsumme hat. So kann ein Job einen
    Eintrag nicht unbemerkt verändern, auch nicht den eines anderen Projekts
    """

    project = models.ForeignKey("projects.Project", on_delete=models.CASCADE, related_name="+")
    key = models.CharField(max_length=64)
    digest = models.CharField(max_length=64)
    created_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["project", "key"], name="unique_requirements_cache_key")]

    def __str__(self) -> str:
        return self.key[:12]
