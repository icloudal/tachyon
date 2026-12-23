"""Kanban-Board pro Projekt: Verbesserungen und Aufgaben sammeln, planen und erledigen"""

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from playbooks.models import label_list, validate_labels
from projects.models import Project


class Board(models.Model):
    """Einstellungen des Boards. Fehlt der Eintrag, gelten die Standardwerte"""

    LIMIT = 3

    project = models.OneToOneField(Project, on_delete=models.CASCADE, related_name="board")
    # So viele Karten dürfen gleichzeitig in Arbeit sein, 0 = ohne Grenze
    limit = models.PositiveSmallIntegerField(default=LIMIT)

    def __str__(self) -> str:
        return f"Kanban {self.project}"


class Card(models.Model):
    class Column(models.TextChoices):
        IDEAS = "ideas", _("Ideen")
        TODO = "todo", _("Geplant")
        DOING = "doing", _("In Arbeit")
        DONE = "done", _("Erledigt")

    class Priority(models.IntegerChoices):
        HIGH = 1, _("Hoch")
        NORMAL = 2, _("Normal")
        LOW = 3, _("Tief")

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="cards")
    title = models.CharField(_("Titel"), max_length=150)
    text = models.TextField(_("Beschreibung"), blank=True, max_length=5000)
    column = models.CharField(_("Spalte"), max_length=8, choices=Column.choices, default=Column.IDEAS)
    priority = models.PositiveSmallIntegerField(_("Priorität"), choices=Priority.choices, default=Priority.NORMAL)
    assignee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name=_("Zuständig"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    due = models.DateField(_("Fällig am"), null=True, blank=True)
    template = models.ForeignKey(
        "playbooks.Template",
        verbose_name=_("Job-Template"),
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
    )
    # Der Job, aus dem die Karte entstanden ist
    run = models.ForeignKey("runs.Run", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    labels = models.CharField(_("Labels"), max_length=200, blank=True, validators=[validate_labels])
    # Checkliste: [{"text": "…", "done": false}, …]
    steps = models.JSONField(default=list, blank=True)
    position = models.PositiveIntegerField(default=0)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)
    moved_at = models.DateTimeField(default=timezone.now)
    done_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["position", "pk"]
        indexes = [models.Index(fields=["project", "column", "position"], name="card_order")]

    def __str__(self) -> str:
        return self.title

    @property
    def label_list(self) -> list[str]:
        return label_list(self.labels)

    @property
    def steps_done(self) -> int:
        return sum(1 for s in self.steps if s["done"])

    @property
    def days_here(self) -> int:
        """Seit wie vielen Tagen die Karte in dieser Spalte liegt"""
        return (timezone.localdate() - timezone.localdate(self.moved_at)).days

    @property
    def is_late(self) -> bool:
        return bool(self.due and self.column != self.Column.DONE and self.due < timezone.localdate())

    def place(self, column: str, before: int | None = None) -> None:
        """In eine Spalte legen, vor die Karte «before» oder ans Ende. Aufrufer hält die Transaktion"""
        others = [
            c
            for c in Card.objects.select_for_update().filter(project=self.project_id, column=column)
            if c.pk != self.pk
        ]
        at = next((i for i, c in enumerate(others) if c.pk == before), len(others))
        if column != self.column or self.done_at is None:
            self.done_at = timezone.now() if column == self.Column.DONE else None
        if column != self.column:
            self.moved_at = timezone.now()
        self.column = column
        others.insert(at, self)
        for i, c in enumerate(others, start=1):
            if c is not self and c.position != i:
                Card.objects.filter(pk=c.pk).update(position=i)
            elif c is self:
                self.position = i


class Comment(models.Model):
    card = models.ForeignKey(Card, on_delete=models.CASCADE, related_name="comments")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    text = models.TextField(max_length=2000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["pk"]

    def __str__(self) -> str:
        return self.text[:50]
