from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from audit.record import record
from projects.permissions import can, get_project_or_404
from ui import sorting

from . import engine
from .forms import NewWorkflowForm, StepForm, WorkflowForm
from .models import Step, StepRun, Workflow, WorkflowRun

HISTORY = 50
RUN_COLUMNS = {
    "lauf": ("pk", True),
    "gestartet": ("created_at", True),
    "workflow": (sorting.natural("workflow_name"), False),
    "von": (sorting.natural("created_by__username"), False),
    "status": (sorting.status(), False),
}


@login_required
@require_GET
def workflow_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    workflows = project.workflows.prefetch_related("steps__template")
    order = sorting.Sorting(RUN_COLUMNS, request.GET)
    wruns = list(order.order(project.workflow_runs.select_related("created_by"))[:HISTORY])
    return render(
        request,
        "workflows/list.html",
        {
            "project": project,
            "workflows": workflows,
            "wruns": wruns,
            "sorting": order.shown(wruns),
            "may_edit": can(request.user, project, "edit"),
            "may_run": can(request.user, project, "run"),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def workflow_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "edit")
    wf = get_object_or_404(Workflow, pk=pk, project=project) if pk else None
    form = (WorkflowForm if wf else NewWorkflowForm)(request.POST or None, instance=wf, project=project)
    if request.method == "POST" and form.is_valid():
        is_new = form.instance.pk is None
        obj = form.save(commit=False)
        obj.project = project
        with transaction.atomic():
            obj.save()
            if is_new:
                for step in form.steps():
                    step.workflow = obj
                    step.save()
        record(
            "workflow.create" if is_new else "workflow.update",
            actor=request.user,
            project=project,
            target=str(obj.pk),
            data={"name": obj.name},
            request=request,
        )
        return redirect("workflows:edit", slug=slug, pk=obj.pk)
    return render(request, "workflows/edit.html", _edit_context(project, wf, form, StepForm(project=project)))


def _guide(project, wf, steps) -> dict | None:
    """Was als Nächstes kommt, bis der Workflow einmal gestartet wurde"""
    if wf and wf.runs.exists():
        return None
    has_templates = project.templates.exists()
    todo = [
        {
            "key": "template",
            "title": _("Job-Template"),
            "text": _("Ein Workflow startet vorhandene Job-Templates nacheinander"),
            "done": has_templates or bool(steps),
            "url": reverse("playbooks:create", args=[project.slug]),
            "action": _("Anlegen"),
        },
        {
            "key": "create",
            "title": _("Name und Ablauf"),
            "text": _("Gib einen Namen ein, wähle den Ablauf und speichere"),
            "done": wf is not None,
        },
        {
            "key": "steps",
            "title": _("Schritte"),
            "text": _("Unten hinzufügen, was nacheinander laufen soll. Zum Ändern auf einen Schritt klicken"),
            "done": bool(steps),
        },
        {
            "key": "start",
            "title": _("Starten"),
            "text": _("Oben auf «Starten» klicken. Danach siehst du jeden Schritt mit seinem Ergebnis"),
            "done": False,
        },
    ]
    done = sum(s["done"] for s in todo)
    return {"steps": todo, "done": done, "total": 4, "current": next(s["key"] for s in todo if not s["done"])}


def _edit_context(project, wf, form, step_form):
    steps = list(wf.steps.select_related("template")) if wf else []
    return {
        "guide": _guide(project, wf, steps),
        "project": project,
        "wf": wf,
        "form": form,
        "step_form": step_form,
        "steps": steps,
    }


@login_required
@require_POST
def workflow_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    wf = get_object_or_404(Workflow, pk=pk, project=project)
    name, target = wf.name, str(wf.pk)
    wf.delete()
    record("workflow.delete", actor=request.user, project=project, target=target, data={"name": name}, request=request)
    return redirect("workflows:list", slug=slug)


@login_required
@require_POST
def step_add(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    wf = get_object_or_404(Workflow, pk=pk, project=project)
    step_form = StepForm(request.POST, project=project)
    if not step_form.is_valid():
        return render(
            request,
            "workflows/edit.html",
            _edit_context(project, wf, WorkflowForm(instance=wf, project=project), step_form),
        )
    with transaction.atomic():
        Workflow.objects.select_for_update().get(pk=wf.pk)
        step = step_form.save(commit=False)
        step.workflow, step.position = wf, wf.steps.count() + 1
        step.save()
    record(
        "workflow.step_add",
        actor=request.user,
        project=project,
        target=str(wf.pk),
        data={"name": wf.name, "position": step.position, "kind": step.kind, "step": step.label()},
        request=request,
    )
    return redirect("workflows:edit", slug=slug, pk=wf.pk)


def _renumber(wf) -> None:
    for i, s in enumerate(wf.steps.order_by("position", "pk"), start=1):
        if s.position != i:
            Step.objects.filter(pk=s.pk).update(position=i)


@login_required
@require_http_methods(["GET", "POST"])
def step_edit(request, slug, pk, step_pk):
    """Schritt an Ort und Stelle ändern: gleiche Seite, das Formular steht im Schritt"""
    project = get_project_or_404(request.user, slug, "edit")
    wf = get_object_or_404(Workflow, pk=pk, project=project)
    step = get_object_or_404(Step, pk=step_pk, workflow=wf)
    form = StepForm(request.POST or None, instance=step, project=project)
    if request.method == "POST" and form.is_valid():
        # Position nicht mitschreiben: jemand könnte die Schritte inzwischen verschoben haben
        form.save(commit=False).save(update_fields=[*form.Meta.fields])
        record(
            "workflow.step_update",
            actor=request.user,
            project=project,
            target=str(wf.pk),
            data={"name": wf.name, "position": step.position, "kind": step.kind, "step": step.label()},
            request=request,
        )
        return redirect(f"{reverse('workflows:edit', args=[slug, wf.pk])}#s{step.pk}")
    context = _edit_context(project, wf, WorkflowForm(instance=wf, project=project), form)
    return render(request, "workflows/edit.html", {**context, "editing": step.pk})


@login_required
@require_POST
def step_move(request, slug, pk, step_pk):
    """Ziehen (JavaScript, «to» ist der neue Platz, Antwort 204) oder Pfeilknöpfe («direction»)"""
    project = get_project_or_404(request.user, slug, "edit")
    wf = get_object_or_404(Workflow, pk=pk, project=project)
    with transaction.atomic():
        Workflow.objects.select_for_update().get(pk=wf.pk)
        step = get_object_or_404(Step, pk=step_pk, workflow=wf)
        order = [s for s in wf.steps.order_by("position", "pk") if s.pk != step.pk]
        to = request.POST.get("to", "")
        if to.isascii() and to.isdigit() and len(to) < 6:
            place = int(to)
        else:
            place = step.position + (-1 if request.POST.get("direction") == "up" else 1)
        place = min(max(place, 1), len(order) + 1)
        moved = place != step.position
        order.insert(place - 1, step)
        for i, s in enumerate(order, start=1):
            if s.position != i:
                Step.objects.filter(pk=s.pk).update(position=i)
    if moved:
        record(
            "workflow.step_move",
            actor=request.user,
            project=project,
            target=str(wf.pk),
            data={"name": wf.name, "from": step.position, "to": place},
            request=request,
        )
    if request.headers.get("X-Requested-With") == "fetch":
        return HttpResponse(status=204)
    return redirect("workflows:edit", slug=slug, pk=wf.pk)


@login_required
@require_POST
def step_delete(request, slug, pk, step_pk):
    project = get_project_or_404(request.user, slug, "edit")
    wf = get_object_or_404(Workflow, pk=pk, project=project)
    with transaction.atomic():
        Workflow.objects.select_for_update().get(pk=wf.pk)
        step = get_object_or_404(Step, pk=step_pk, workflow=wf)
        label = step.label()
        step.delete()
        _renumber(wf)
    record(
        "workflow.step_delete",
        actor=request.user,
        project=project,
        target=str(wf.pk),
        data={"name": wf.name, "step": label},
        request=request,
    )
    return redirect("workflows:edit", slug=slug, pk=wf.pk)


@login_required
@require_POST
def workflow_start(request, slug, pk):
    project = get_project_or_404(request.user, slug, "run")
    wf = get_object_or_404(Workflow, pk=pk, project=project)
    try:
        wrun = engine.start(wf, request.user, request=request)
    except ValidationError as exc:
        for m in exc.messages:
            messages.error(request, m)
        return redirect("workflows:list", slug=slug)
    return redirect("workflows:run", slug=slug, pk=wrun.pk)


def _get_wrun(request, slug, pk, action="view"):
    project = get_project_or_404(request.user, slug, action)
    return project, get_object_or_404(WorkflowRun.objects.select_related("created_by"), pk=pk, project=project)


def _run_context(request, project, wrun):
    steps = list(wrun.steps.select_related("run", "decided_by", "wrun"))
    for s in steps:
        s.may_decide = engine.may_decide(request.user, s)
    return {
        "project": project,
        "wrun": wrun,
        "steps": steps,
        "may_cancel": not wrun.is_final and can(request.user, project, "run"),
    }


@login_required
@require_GET
def wrun_detail(request, slug, pk):
    project, wrun = _get_wrun(request, slug, pk)
    return render(request, "workflows/run.html", _run_context(request, project, wrun))


@login_required
@require_GET
def wrun_steps(request, slug, pk):
    """Teil-Ansicht für htmx: Schritte und Status, solange der Workflow läuft"""
    project, wrun = _get_wrun(request, slug, pk)
    return render(request, "workflows/_steps.html", _run_context(request, project, wrun))


@login_required
@require_POST
def step_decide(request, slug, pk, step_pk):
    project, wrun = _get_wrun(request, slug, pk, "edit")
    step = get_object_or_404(StepRun.objects.select_related("wrun"), pk=step_pk, wrun=wrun)
    decision = request.POST.get("decision")
    if decision not in ("approve", "deny"):
        raise PermissionDenied
    engine.decide(step, request.user, decision == "approve", request.POST.get("comment", "").strip(), request=request)
    return redirect("workflows:run", slug=slug, pk=wrun.pk)


@login_required
@require_POST
def wrun_cancel(request, slug, pk):
    project, wrun = _get_wrun(request, slug, pk, "run")
    engine.cancel(wrun, request.user, request=request)
    return redirect("workflows:run", slug=slug, pk=wrun.pk)
