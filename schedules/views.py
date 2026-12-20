from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods, require_POST

from audit.record import record
from projects.permissions import can, get_project_or_404
from runs.models import Run
from schedules.forms import ScheduleForm
from schedules.models import Schedule


@login_required
def schedule_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    schedules = project.schedules.select_related("template", "last_run")
    return render(
        request,
        "schedules/list.html",
        {
            "project": project,
            "schedules": schedules,
            "may_edit": can(request.user, project, "edit"),
            "time_zone": settings.TIME_ZONE,
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def schedule_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "edit")
    instance = get_object_or_404(Schedule, pk=pk, project=project) if pk else None
    form = ScheduleForm(request.POST or None, instance=instance, project=project)
    if request.method == "POST" and form.is_valid():
        is_new = form.instance.pk is None
        obj = form.save(commit=False)
        if is_new:
            obj.created_by = request.user
        obj.save()
        record(
            "schedule.create" if is_new else "schedule.update",
            actor=request.user,
            project=project,
            target=str(obj.pk),
            data={"template": obj.template.name, "cron": obj.cron, "mode": obj.mode, "enabled": obj.enabled},
            request=request,
        )
        return redirect("schedules:list", slug=slug)
    return render(request, "schedules/edit.html", {"project": project, "form": form})


@login_required
@require_POST
def schedule_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    obj = get_object_or_404(Schedule, pk=pk, project=project)
    data = {"template": obj.template.name, "cron": obj.cron}
    target = str(obj.pk)
    obj.delete()
    record("schedule.delete", actor=request.user, project=project, target=target, data=data, request=request)
    return redirect("schedules:list", slug=slug)


def latest_checks(project) -> dict:
    """Pro Job-Template der letzte abgeschlossene Check-Mode-Lauf (abgebrochene zählen nicht)"""
    checks = (
        Run.objects.filter(project=project, mode=Run.Mode.CHECK, template__isnull=False)
        .filter(status__in=[Run.Status.SUCCESS, Run.Status.FAILED, Run.Status.ERROR])
        .order_by("template_id", "-created_at", "-id")
        .distinct("template_id")
        .only("pk", "template_id", "mode", "status", "stats", "created_at", "schedule_id")
    )
    return {r.template_id: r for r in checks}


def drift_count(project) -> int:
    return sum(1 for r in latest_checks(project).values() if r.drift_hosts())


def drift_rows(project) -> list[dict]:
    """Pro Job-Template der letzte Check-Mode-Lauf und seine Hosts mit Abweichung"""
    latest = latest_checks(project)
    rows = []
    for t in project.templates.order_by("name"):
        run = latest.get(t.pk)
        hosts = run.drift_hosts() if run else []
        if run is None:
            state = "never"
        elif hosts:
            state = "drift"
        elif run.status != Run.Status.SUCCESS:
            state = "error"
        else:
            state = "clean"
        rows.append({"template": t, "run": run, "hosts": hosts, "state": state})
    order = {"drift": 0, "error": 1, "never": 2, "clean": 3}
    rows.sort(key=lambda r: (order[r["state"]], r["template"].name.lower()))
    return rows


@login_required
def drift(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    rows = drift_rows(project)
    return render(
        request,
        "schedules/drift.html",
        {
            "project": project,
            "rows": rows,
            "drift_count": sum(1 for r in rows if r["state"] == "drift"),
            "may_edit": can(request.user, project, "edit"),
        },
    )
