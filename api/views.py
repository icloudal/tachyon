"""REST-API v1: JSON, nur mit Bearer-Token (keine Sitzung, deshalb ohne CSRF), gleiche Rechte wie in der Oberfläche"""

from functools import wraps

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt

from api.models import ApiToken
from audit.record import record
from playbooks.models import Template
from projects.permissions import can, get_project_or_404, role_of, visible_projects
from runs import service
from runs.models import Run
from tachyon.text import json_body

MAX_RUNS = 100
MAX_LINES = 5000
STATUS_FILTER = set(Run.Status.values)


def _error(status: int, message: str, **headers) -> JsonResponse:
    response = JsonResponse({"error": str(message)}, status=status)
    for k, v in headers.items():
        response[k] = v
    return response


def api(methods=("GET",), write=False):
    def deco(view):
        @csrf_exempt
        @wraps(view)
        def wrapper(request, *args, **kwargs):
            if request.method not in methods:
                return _error(405, _("Methode nicht erlaubt"), Allow=", ".join(methods))
            header = request.headers.get("Authorization", "")
            raw = header[7:].strip() if header.startswith("Bearer ") else ""
            token = ApiToken.authenticate(raw)
            if token is None:
                return _error(401, _("Token fehlt oder ist ungültig"), **{"WWW-Authenticate": "Bearer"})
            if write and token.read_only:
                return _error(403, _("Dieses Token darf nur lesen"))
            request.user = token.user
            request.api_token = token
            now = timezone.now()
            if token.last_used_at is None or (now - token.last_used_at).total_seconds() > 60:
                ApiToken.objects.filter(pk=token.pk).update(last_used_at=now)
            try:
                return view(request, *args, **kwargs)
            except Http404:
                return _error(404, _("Nicht gefunden"))
            except PermissionDenied:
                return _error(403, _("Keine Berechtigung"))

        return wrapper

    return deco


def _run_json(request, run: Run) -> dict:
    return {
        "id": run.pk,
        "project": run.project.slug,
        "template": run.template_name,
        "template_id": run.template_id,
        "mode": run.mode,
        "status": run.status,
        "finished": run.is_final,
        "commit": run.commit,
        "inventory": run.inventory_name,
        "environment": run.environment_name or None,
        "limit": run.limit,
        "created_by": run.created_by.get_username() if run.created_by else None,
        "created_at": run.created_at.isoformat(),
        "started_at": run.started_at.isoformat() if run.started_at else None,
        "finished_at": run.finished_at.isoformat() if run.finished_at else None,
        "exit_code": run.exit_code,
        "hosts": run.stats or {},
        "vars": run.launch_vars,
        "drift_hosts": run.drift_hosts(),
        "schedule_id": run.schedule_id,
        "line_count": run.line_count,
        "url": request.build_absolute_uri(reverse("runs:detail", args=[run.project.slug, run.pk])),
    }


@api()
def me(request):
    t = request.api_token
    return JsonResponse(
        {
            "username": request.user.get_username(),
            "is_admin": request.user.is_superuser,
            "token": {
                "name": t.name,
                "prefix": t.prefix,
                "read_only": t.read_only,
                "expires_at": t.expires_at.isoformat() if t.expires_at else None,
            },
        }
    )


@api()
def projects(request):
    items = [
        {"slug": p.slug, "name": p.name, "description": p.description, "role": role_of(request.user, p)}
        for p in visible_projects(request.user)
    ]
    return JsonResponse({"projects": items})


@api()
def templates(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    items = [
        {
            "id": t.pk,
            "name": t.name,
            "description": t.description,
            "kind": t.kind,
            "target": str(t.target_label) if t.kind == Template.Kind.ROLE else t.playbook,
            "inventory": t.inventory.name,
            "environment": t.environment.name if t.environment else None,
        }
        for t in project.templates.select_related("inventory", "environment")
    ]
    return JsonResponse({"templates": items})


@api(methods=("POST",), write=True)
def start(request, slug, pk):
    project = get_project_or_404(request.user, slug, "run")
    template = get_object_or_404(Template, pk=pk, project=project)
    try:
        body = json_body(request)
    except (ValueError, UnicodeDecodeError):
        return _error(400, _("Body muss JSON sein"))
    mode = body.get("mode") if isinstance(body, dict) else None
    if mode not in Run.Mode.values:
        return _error(400, _("mode muss «check» oder «run» sein"))
    keys = ("limit", "tags", "skip_tags", "inventory", "vars", "extra_vars", "options", "environment")
    answers = {k: body[k] for k in keys if k in body}
    try:
        run = service.start_run(
            template,
            mode,
            request.user,
            request=request,
            audit={"via": "api", "client": request.api_token.name},
            answers=answers,
            full=can(request.user, project, "edit"),
        )
    except ValidationError as exc:
        return _error(400, " ".join(exc.messages))
    return JsonResponse(_run_json(request, run), status=201)


@api()
def runs(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    qs = project.runs.select_related("project", "created_by")
    status = request.GET.get("status")
    if status:
        if status not in STATUS_FILTER:
            return _error(400, _("Unbekannter Status"))
        qs = qs.filter(status=status)
    template = request.GET.get("template")
    if template:
        if not template.isdigit():
            return _error(400, _("template muss eine Zahl sein"))
        qs = qs.filter(template_id=int(template))
    return JsonResponse({"runs": [_run_json(request, r) for r in qs[:MAX_RUNS]]})


def _wrun_json(request, wrun) -> dict:
    return {
        "id": wrun.pk,
        "workflow": wrun.workflow_name,
        "workflow_id": wrun.workflow_id,
        "status": wrun.status,
        "finished": wrun.is_final,
        "created_by": wrun.created_by.get_username() if wrun.created_by else None,
        "created_at": wrun.created_at.isoformat(),
        "finished_at": wrun.finished_at.isoformat() if wrun.finished_at else None,
        "steps": [
            {"position": s.position, "kind": s.kind, "name": s.name, "status": s.status, "run": s.run_id}
            for s in wrun.steps.all()
        ],
        "url": request.build_absolute_uri(reverse("workflows:run", args=[wrun.project.slug, wrun.pk])),
    }


@api()
def workflows(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    return JsonResponse(
        {
            "workflows": [
                {"id": w.pk, "name": w.name, "description": w.description, "steps": w.steps.count()}
                for w in project.workflows.all()
            ]
        }
    )


@api(methods=("POST",), write=True)
def workflow_start(request, slug, pk):
    from workflows import engine
    from workflows.models import Workflow

    project = get_project_or_404(request.user, slug, "run")
    wf = get_object_or_404(Workflow, pk=pk, project=project)
    try:
        wrun = engine.start(wf, request.user, request=request)
    except ValidationError as exc:
        return _error(400, " ".join(exc.messages))
    return JsonResponse(_wrun_json(request, wrun), status=201)


@api()
def workflow_run(request, slug, pk):
    from workflows.models import WorkflowRun

    project = get_project_or_404(request.user, slug, "view")
    wrun = get_object_or_404(WorkflowRun.objects.select_related("project", "created_by"), pk=pk, project=project)
    return JsonResponse(_wrun_json(request, wrun))


HOST_STATES = {"ok", "changed", "failed", "unreachable"}


@api()
def hosts(request, slug):
    from hosts.views import latest_per_host

    project = get_project_or_404(request.user, slug, "view")
    state = request.GET.get("state", "")
    if state and state not in HOST_STATES:
        return _error(400, _("Unbekannter Zustand"))
    rows = latest_per_host(project, state, request.GET.get("q", "").strip()[:255])
    return JsonResponse(
        {
            "hosts": [
                {
                    "host": h["host"],
                    "state": h["state"],
                    "last_run": h["run"],
                    "template": h["template"],
                    "finished_at": h["finished_at"].isoformat() if h["finished_at"] else None,
                    "runs": h["runs"],
                    "counts": {k: getattr(h["result"], k) for k in ("ok", "changed", "failed", "unreachable")},
                }
                for h in rows
            ]
        }
    )


def _get_run(request, slug, pk, action="view"):
    project = get_project_or_404(request.user, slug, action)
    return get_object_or_404(Run.objects.select_related("project", "created_by"), pk=pk, project=project)


@api()
def run_detail(request, slug, pk):
    return JsonResponse(_run_json(request, _get_run(request, slug, pk)))


@api()
def run_output(request, slug, pk):
    run = _get_run(request, slug, pk)
    try:
        after = max(0, int(request.GET.get("after", "0")))
    except ValueError:
        return _error(400, _("after muss eine Zahl sein"))
    lines = [{"n": n, "text": t} for n, t in run.lines.filter(n__gt=after).values_list("n", "text")[:MAX_LINES]]
    return JsonResponse(
        {"lines": lines, "last": lines[-1]["n"] if lines else after, "finished": run.is_final, "status": run.status}
    )


@api(methods=("POST",), write=True)
def run_cancel(request, slug, pk):
    run = _get_run(request, slug, pk, "run")
    if not run.is_final:
        Run.objects.filter(pk=run.pk).update(cancel_requested=True)
        record(
            "run.cancel",
            actor=request.user,
            project=run.project,
            target=str(run.pk),
            data={"via": "api", "client": request.api_token.name},
            request=request,
        )
    return JsonResponse({"id": run.pk, "cancel_requested": not run.is_final}, status=202)


@api()
def host_facts(request, slug):
    from hosts.models import HostFacts

    project = get_project_or_404(request.user, slug, "view")
    f = HostFacts.objects.filter(project=project, host=request.GET.get("name", "")[:255]).first()
    if f is None:
        return _error(404, _("Keine Facts für diesen Host"))
    return JsonResponse({"host": f.host, "updated_at": f.updated_at.isoformat(), "run": f.run_id, "facts": f.facts})
