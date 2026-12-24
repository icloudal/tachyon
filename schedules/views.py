from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from audit.record import record
from projects.permissions import can, get_project_or_404
from runs.bulk import picked
from runs.models import Run
from schedules import calendar
from schedules.cron import Cron, describe
from schedules.forms import ScheduleForm, WindowForm
from schedules.models import Schedule, Window
from schedules.plain import RhythmForm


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
            "windows": _window_rows(project),
            "may_manage": can(request.user, project, "manage_members"),
        },
    )


@login_required
@require_GET
def schedule_week(request, slug):
    """Die Starts einer Woche als Kalender"""
    project = get_project_or_404(request.user, slug, "view")
    start = calendar.monday(request.GET.get("ab", ""))
    context = {"project": project, "start": start, "may_edit": can(request.user, project, "edit")}
    return render(request, "schedules/week.html", {**context, **calendar.week(project, start), "view": "week"})


@login_required
@require_GET
def schedule_month(request, slug):
    """Die Starts eines Monats als Kalender"""
    project = get_project_or_404(request.user, slug, "view")
    first = calendar.first_of_month(request.GET.get("ab", ""))
    context = {"project": project, "first": first, "may_edit": can(request.user, project, "edit")}
    return render(request, "schedules/month.html", {**context, **calendar.month(project, first), "view": "month"})


def _window_rows(project) -> list[dict]:
    now = timezone.now()
    return [
        {"w": w, "active": w.enabled and w.active_until(now), "next": w.enabled and w.next_start(now)}
        for w in project.windows.prefetch_related("inventories")
    ]


def _window_data(w) -> dict:
    return {
        "kind": w.kind,
        "repeat": w.repeat,
        "enabled": w.enabled,
        "weekdays": w.weekdays,
        "from": str(w.start_time or w.starts_at),
        "to": str(w.end_time or w.ends_at),
        "inventories": [i.name for i in w.inventories.all()],
    }


@login_required
@require_http_methods(["GET", "POST"])
def window_edit(request, slug, pk=None):
    """Nur Owner: wer Apply ausführt, soll die Sperre nicht selbst aufheben können"""
    project = get_project_or_404(request.user, slug, "manage_members")
    instance = get_object_or_404(Window, pk=pk, project=project) if pk else None
    form = WindowForm(request.POST or None, instance=instance, project=project)
    if request.method == "POST" and form.is_valid():
        is_new = form.instance.pk is None
        obj = form.save(commit=False)
        if is_new:
            obj.created_by = request.user
        obj.save()
        form.save_m2m()
        record(
            "window.create" if is_new else "window.update",
            actor=request.user,
            project=project,
            target=obj.name,
            data=_window_data(obj),
            request=request,
        )
        return redirect("schedules:list", slug=slug)
    return render(request, "schedules/window_edit.html", {"project": project, "form": form})


@login_required
@require_POST
def window_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "manage_members")
    obj = get_object_or_404(Window, pk=pk, project=project)
    name, data = obj.name, _window_data(obj)
    obj.delete()
    record("window.delete", actor=request.user, project=project, target=name, data=data, request=request)
    return redirect("schedules:list", slug=slug)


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
    return render(
        request,
        "schedules/edit.html",
        {"project": project, "form": form},
    )


@login_required
@require_GET
def schedule_preview(request, slug):
    """Die nächsten drei Termine zur Auswahl im Formular"""
    project = get_project_or_404(request.user, slug, "edit")
    pk = request.GET.get("plan", "")
    known = project.schedules.filter(pk=pk).first() if pk.isdecimal() and len(pk) < 18 else None
    form = RhythmForm(request.GET, current=known.cron if known else "")
    times, words, at = [], "", timezone.now()
    if form.is_valid():
        cron, words = Cron.parse(form.cron), describe(form.cron)
        for _n in range(3):
            at = cron.next_after(at)
            times.append(at)
    hint = next((e[0] for e in form.errors.values()), "")
    context = {"times": times, "words": words, "time_zone": settings.TIME_ZONE, "hint": hint}
    return render(request, "schedules/_next.html", context)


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


@login_required
@require_POST
def schedule_bulk(request, slug):
    """Mehrere Zeitpläne pausieren oder wieder einschalten"""
    project = get_project_or_404(request.user, slug, "edit")
    action = request.POST.get("action")
    if action not in ("on", "off"):
        return HttpResponseBadRequest()
    done = 0
    for obj in project.schedules.select_related("template").filter(pk__in=picked(request), enabled=action == "off"):
        obj.enabled = action == "on"
        # Nach einer Pause ab jetzt rechnen, verpasste Termine nicht nachholen
        obj.next_run_at = None
        obj.save()
        record(
            "schedule.update",
            actor=request.user,
            project=project,
            target=str(obj.pk),
            data={"template": obj.template.name, "enabled": obj.enabled},
            request=request,
        )
        done += 1
    if not done:
        messages.info(request, _("Nichts geändert"))
    elif action == "on":
        text = ngettext("%(n)s Zeitplan eingeschaltet", "%(n)s Zeitpläne eingeschaltet", done)
        messages.success(request, text % {"n": done})
    else:
        text = ngettext("%(n)s Zeitplan pausiert", "%(n)s Zeitpläne pausiert", done)
        messages.success(request, text % {"n": done})
    return redirect("schedules:list", slug=slug)


def latest_checks(project) -> dict:
    """Pro Job-Template der letzte abgeschlossene Check-Mode-Lauf (abgebrochene zählen nicht)"""
    checks = (
        Run.objects.filter(project=project, mode=Run.Mode.CHECK, template__isnull=False)
        .filter(status__in=[Run.Status.SUCCESS, Run.Status.FAILED, Run.Status.ERROR])
        .order_by("template_id", "-created_at", "-id")
        .distinct("template_id")
        .only("pk", "template_id", "mode", "status", "stats", "created_at", "schedule_id", "tags", "skip_tags")
    )
    return {r.template_id: r for r in checks}


def drift_count(project) -> int:
    return sum(1 for r in drift_rows(project) if r["state"] == "drift")


def _applied_since(checks) -> dict[int, dict[str, int]]:
    """Pro Template: Hosts, auf denen nach der Prüfung ein Apply mit denselben Tags fehlerfrei lief → Job-Nummer"""
    drifted = {tid: r for tid, r in checks.items() if r.drift_hosts()}
    out: dict[int, dict[str, int]] = {}
    if not drifted:
        return out
    oldest = min(r.created_at for r in drifted.values())
    applies = (
        Run.objects.filter(template_id__in=drifted, mode=Run.Mode.RUN, created_at__gt=oldest)
        .filter(status__in=[Run.Status.SUCCESS, Run.Status.FAILED])
        .only("pk", "template_id", "stats", "created_at", "tags", "skip_tags")
        .order_by("created_at", "pk")
    )
    for run in applies:
        check = drifted[run.template_id]
        if run.created_at <= check.created_at or (run.tags, run.skip_tags) != (check.tags, check.skip_tags):
            continue
        for host, s in (run.stats or {}).items():
            if not int(s.get("failed", 0)) and not int(s.get("unreachable", 0)):
                out.setdefault(run.template_id, {})[host] = run.pk
    return out


def drift_rows(project) -> list[dict]:
    """Pro Job-Template der letzte Check-Mode-Lauf und seine Hosts mit Abweichung"""
    latest = latest_checks(project)
    applied = _applied_since(latest)
    rows = []
    for t in project.templates.order_by("name"):
        run = latest.get(t.pk)
        found = run.drift_hosts() if run else []
        fixed = applied.get(t.pk, {})
        hosts = [h for h in found if h not in fixed]
        if run is None:
            state = "never"
        elif hosts:
            state = "drift"
        elif found:
            state = "applied"
        elif run.status != Run.Status.SUCCESS:
            state = "error"
        else:
            state = "clean"
        rows.append(
            {
                "template": t,
                "run": run,
                "hosts": hosts,
                "state": state,
                "applied_by": max((fixed[h] for h in found if h in fixed), default=None),
            }
        )
    order = {"drift": 0, "error": 1, "applied": 2, "never": 3, "clean": 4}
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
            "may_run": can(request.user, project, "run"),
            "may_edit": can(request.user, project, "edit"),
        },
    )
