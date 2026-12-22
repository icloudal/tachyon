"""Alarme auf Messwerte: alle fünf Minuten geprüft, gemeldet wird nur der Wechsel (ausgelöst, wieder in Ordnung)"""

from datetime import timedelta

from celery import shared_task
from django import forms
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from audit.record import record
from dashboards import query
from dashboards.models import Alert
from projects.permissions import get_project_or_404
from ui import timerange


def _query(alert: Alert, now) -> query.Query:
    start = now - timedelta(hours=alert.hours)
    rng = timerange.Range("alert", start, now, timezone.localtime(start).date(), timezone.localtime(now).date())
    opts = {"visual": "number", "metric": alert.metric, "template": alert.template, "inventory": alert.inventory}
    return query.Query([alert.project], rng, query.clean_opts(opts), alert.project_id)


def shown(alert: Alert, value) -> str:
    return query.fmt(value, query.METRICS[alert.metric][1])


def limit(alert: Alert) -> str:
    unit = query.METRICS[alert.metric][1]
    return query.fmt(alert.threshold * 60 if unit == "time" else alert.threshold, unit)


def evaluate(alert: Alert, now) -> tuple[str, float | None]:
    """Neuer Zustand und Wert. Ohne genug Jobs für eine Quote oder Dauer bleibt der bisherige Zustand"""
    _label, unit, additive, _direction = query.METRICS[alert.metric]
    parts = _query(alert, now).total()
    value = parts.value(alert.metric)
    if not additive and (value is None or parts.n < alert.min_jobs):
        return alert.state, value
    value = value or 0
    compare = value / 60 if unit == "time" else value
    hit = compare > alert.threshold if alert.direction == "above" else compare < alert.threshold
    return (Alert.State.FIRING if hit else Alert.State.OK), value


def message(alert: Alert, now):
    from notifications.service import Message

    firing = alert.state == Alert.State.FIRING
    title = (_("Alarm: %(name)s") if firing else _("Wieder in Ordnung: %(name)s")) % {"name": alert.name}
    base = settings.TACHYON_BASE_URL
    return Message(
        title=f"Tachyon: {title}",
        facts=[
            (_("Projekt"), alert.project.name),
            (str(query.METRICS[alert.metric][0]), shown(alert, alert.value)),
            (_("Grenze"), f"{alert.get_direction_display()} {limit(alert)}"),
            (_("Zeitraum"), str(alert.get_hours_display())),
        ],
        url=f"{base}{_query(alert, now).link()}" if base else "",
        color="attention" if firing else "good",
        event="alert",
        data={
            "alert": {
                "name": alert.name, "state": alert.state, "metric": alert.metric, "value": alert.value,
                "threshold": alert.threshold, "direction": alert.direction, "project": alert.project.slug,
            }
        },
    )  # fmt: skip


def check_all(now=None) -> int:
    """Alle aktiven Alarme prüfen; gibt die Zahl der Zustandswechsel zurück"""
    from notifications.service import _notify

    now = now or timezone.now()
    changed = 0
    for pk in Alert.objects.filter(enabled=True).values_list("pk", flat=True):
        with transaction.atomic():
            alert = (
                Alert.objects.select_for_update(skip_locked=True, of=("self",))
                .select_related("project")
                .filter(pk=pk, enabled=True)
                .first()
            )
            if alert is None:
                continue
            state, alert.value = evaluate(alert, now)
            alert.checked_at = now
            switched = state != alert.state
            if switched:
                alert.state, alert.changed_at = state, now
            alert.save(update_fields=["state", "value", "changed_at", "checked_at"])
        if switched:
            changed += 1
            _notify(alert.project_id, "alert", lambda a=alert: message(a, now))
    return changed


@shared_task(name="dashboards.alerts", ignore_result=True)
def check_task() -> int:
    return check_all()


class AlertForm(forms.ModelForm):
    metric = forms.ChoiceField()

    class Meta:
        model = Alert
        fields = ["name", "metric", "direction", "threshold", "hours", "min_jobs", "template", "inventory", "enabled"]

    def __init__(self, *args, project, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.project = project
        self.fields["metric"].label = _("Messwert")
        self.fields["metric"].choices = [(k, m[0]) for k, m in query.METRICS.items()]
        self.fields["threshold"].validators.append(MinValueValidator(0))
        self.fields["threshold"].widget.attrs.update(min=0, step="any")

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        if self.project.alerts.filter(name=name).exclude(pk=self.instance.pk).exists():
            raise ValidationError(_("Name ist in diesem Projekt schon vergeben"))
        return name


def rows(project) -> list[dict]:
    return [
        {
            "a": a, "metric": query.METRICS[a.metric][0], "limit": limit(a),
            "value": shown(a, a.value) if a.checked_at else "–",
        }
        for a in project.alerts.all()
    ]  # fmt: skip


@login_required
@require_http_methods(["GET", "POST"])
def alert_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "edit")
    instance = get_object_or_404(Alert, pk=pk, project=project) if pk else None
    form = AlertForm(request.POST or None, instance=instance, project=project)
    if request.method == "POST" and form.is_valid():
        is_new = form.instance.pk is None
        obj = form.save(commit=False)
        obj.project = project
        if is_new:
            obj.created_by = request.user
        # Geänderte Grenze: Zustand neu bestimmen, eine alte Auslösung gilt nicht weiter
        obj.state, obj.value, obj.checked_at, obj.changed_at = Alert.State.OK, None, None, None
        obj.save()
        record(
            "alert.create" if is_new else "alert.update",
            actor=request.user,
            project=project,
            target=obj.name,
            data={k: form.cleaned_data[k] for k in AlertForm.Meta.fields},
            request=request,
        )
        return redirect("notifications:list", slug=slug)
    return render(request, "dashboards/alert_edit.html", {"project": project, "form": form})


@login_required
@require_POST
def alert_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    obj = get_object_or_404(Alert, pk=pk, project=project)
    name = obj.name
    obj.delete()
    record("alert.delete", actor=request.user, project=project, target=name, request=request)
    return redirect("notifications:list", slug=slug)
