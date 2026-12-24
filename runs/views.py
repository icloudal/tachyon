import time

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404, JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from audit.record import record
from environments.models import validate_env_vars, validate_variables
from playbooks.models import Template, validate_extra_vars
from projects.permissions import can, get_project_or_404
from runs import service
from runs.diagnose import hints
from runs.diff import classify
from runs.failures import BAD, failures
from runs.lint import result_of
from runs.models import Run
from runs.tasks import blocking_run


def enqueue(run: Run) -> None:
    from runs.tasks import execute_run_task

    transaction.on_commit(lambda: execute_run_task.delay(run.pk))


def _secret_block(request, template):
    """Job templates with plain text secrets in extra_vars or in the environment do not start, even if they were
    created before the check existed. The same goes for invalid environment variables"""
    try:
        validate_extra_vars(template.extra_vars)
        if template.environment:
            validate_variables(template.environment.variables)
            validate_env_vars(template.environment.env_vars)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("playbooks:list", slug=template.project.slug)
    return None


def _start(request, template, mode, answers=None, rerun_of=None, full=False):
    """Shared start; enqueue through this module, so that tests can replace it"""
    return service.start_run(
        template,
        mode,
        request.user,
        request=request,
        answers=answers,
        rerun_of=rerun_of,
        enqueue_fn=lambda run: enqueue(run),
        full=full,
    )


@login_required
@require_POST
def run_start(request, slug, pk):
    project = get_project_or_404(request.user, slug, "run")
    template = get_object_or_404(Template, pk=pk, project=project)
    mode = request.POST.get("mode")
    if mode not in Run.Mode.values:
        raise Http404
    if template.needs_prompt:
        return redirect(f"{reverse('runs:launch', args=[slug, template.pk])}?mode={mode}")
    if blocked := _secret_block(request, template):
        return blocked
    try:
        run = _start(request, template, mode)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("playbooks:list", slug=slug)
    return redirect("runs:detail", slug=slug, pk=run.pk)


@login_required
@require_http_methods(["GET", "POST"])
def run_launch(request, slug, pk):
    """Start form: values the template asks for and survey questions, then check mode or Apply"""
    from playbooks.survey import LaunchForm

    project = get_project_or_404(request.user, slug, "run")
    template = get_object_or_404(Template, pk=pk, project=project)
    # Opened with the check or apply button: the mode is fixed and is not asked again
    fixed = request.POST.get("fixed") == "1" or bool(request.GET.get("mode"))
    mode = request.POST.get("mode") or request.GET.get("mode") or "check"
    if mode not in Run.Mode.values:
        raise Http404
    if blocked := _secret_block(request, template):
        return blocked
    # Editors (maintainer, owner) may change everything at the start, operators only what the template asks for
    full = can(request.user, project, "edit")
    form = LaunchForm(request.POST or None, template=template, full=full)
    if request.method == "POST" and form.is_valid():
        try:
            run = _start(request, template, mode, form.answers(), full=full)
        except ValidationError as exc:
            for msg in exc.messages:
                form.add_error(None, msg)
        else:
            return redirect("runs:detail", slug=slug, pk=run.pk)
    return render(
        request,
        "runs/launch.html",
        {"project": project, "template": template, "form": form, "mode": mode, "full": full, "fixed": fixed},
    )


def rerun(request, old: Run, answers=None) -> Run:
    """Restart a job with the same settings. ValidationError: not possible, PermissionDenied: no permission"""
    from runs.adhoc import start_adhoc
    from runs.lint import start_lint

    common = {"request": request, "rerun_of": old, "enqueue_fn": lambda run: enqueue(run)}
    if not old.is_final:
        raise ValidationError(_("The job has not finished yet"))
    if old.lint_repo:
        repo = old.project.repositories.filter(pk=old.lint_repo).first()
        if repo is None:
            raise ValidationError(_("The repository was deleted, rerun is not possible"))
        return start_lint(old.project, repo, request.user, **common)
    if old.adhoc:
        if not can(request.user, old.project, "edit"):
            raise PermissionDenied
        if old.inventory is None:
            raise ValidationError(_("The inventory was deleted, rerun is not possible"))
        return start_adhoc(old.project, old.inventory, old.adhoc, old.mode, request.user, **common)
    if old.template is None:
        raise ValidationError(_("The job template was deleted, rerun not possible"))
    return _start(request, old.template, old.mode, answers or service.answers_of(old), rerun_of=old)


@login_required
@require_POST
def run_rerun(request, slug, pk):
    project = get_project_or_404(request.user, slug, "run")
    old = get_object_or_404(Run, pk=pk, project=project)
    answers = None
    if request.POST.get("only") == "failed" and old.is_final and old.template and not old.adhoc:
        hosts = failed_hosts(old)
        if not hosts:
            messages.error(request, _("No failed hosts in this job"))
            return redirect("runs:detail", slug=slug, pk=old.pk)
        answers = {**service.answers_of(old), "limit": ",".join(hosts)}
    try:
        run = rerun(request, old, answers)
    except PermissionDenied:
        raise Http404 from None
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("runs:detail", slug=slug, pk=old.pk)
    return redirect("runs:detail", slug=slug, pk=run.pk)


def cancel(request, run: Run) -> None:
    if run.is_final:
        raise ValidationError(_("The job has already finished"))
    Run.objects.filter(pk=run.pk).update(cancel_requested=True)
    record("run.cancel", actor=request.user, project=run.project, target=str(run.pk), request=request)
    from runs.tasks import stop_without_worker

    stop_without_worker(run.pk)


def _get_run(request, slug, pk, action="view"):
    project = get_project_or_404(request.user, slug, action)
    return project, get_object_or_404(Run.objects.select_related("template", "created_by"), pk=pk, project=project)


DETAIL_LINES = 5000


@login_required
@require_GET
def run_detail(request, slug, pk):
    project, run = _get_run(request, slug, pk)
    # Only the last lines in the HTML; very long output completely as a file (otherwise the page becomes slow)
    lines = list(run.lines.order_by("-n").values_list("n", "text")[:DETAIL_LINES])[::-1]
    return render(
        request,
        "runs/detail.html",
        {
            "project": project,
            "run": run,
            "lines": classify(run.pk, lines),
            "hidden_lines": lines[0][0] - 1 if lines else 0,
            "max_lines": DETAIL_LINES,
            "last": lines[-1][0] if lines else 0,
            **_state(request, project, run),
            "reruns": run.reruns.order_by("pk"),
        },
    )


def failed_hosts(run) -> list[str]:
    return sorted(run.host_results.filter(state__in=["failed", "unreachable"]).values_list("host", flat=True))


def _state(request, project, run) -> dict:
    may_run = can(request.user, project, "run")
    return {
        "failed_hosts": failed_hosts(run) if run.is_final and run.template_id and not run.adhoc else [],
        "may_cancel": may_run and not run.is_final,
        "may_browse": may_run,
        "may_card": may_run and run.is_final and run.template_id is not None,
        "may_rerun": run.is_final
        and (
            (may_run and (run.template_id is not None or bool(run.lint_repo)))
            or (bool(run.adhoc) and run.inventory_id is not None and can(request.user, project, "edit"))
        ),
        "failure": failures(run),
        "lint": result_of(run),
        # For failures the hints are in the card "Causes of failure"
        "hints": [] if run.status in BAD else hints(run),
        "blocked_by": blocking_run(run) if run.status == Run.Status.QUEUED else None,
    }


@login_required
@require_GET
def run_download(request, slug, pk):
    """Whole output as a text file, streamed line by line"""
    _project, run = _get_run(request, slug, pk)
    lines = (f"{text}\n" for text in run.lines.order_by("n").values_list("text", flat=True).iterator(chunk_size=2000))
    response = StreamingHttpResponse(lines, content_type="text/plain; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="job-{run.pk}.txt"'
    return response


@login_required
@require_GET
def run_lines(request, slug, pk):
    """New lines from ?after=N on, plus status; htmx asks every second"""
    project, run = _get_run(request, slug, pk)
    try:
        after = max(0, int(request.GET.get("after", "0")))
    except ValueError:
        after = 0
    lines = list(run.lines.filter(n__gt=after).values_list("n", "text")[:2000])
    last = lines[-1][0] if lines else after
    lines = classify(run.pk, lines)
    response = render(request, "runs/_lines.html", {"project": project, "run": run, "lines": lines, "last": last})
    if run.is_final and last >= run.line_count:
        response["HX-Trigger"] = "run-finished"
    return response


@login_required
@require_GET
def run_tasks(request, slug, pk):
    """Duration per task in seconds, by line number of the heading"""
    _project, run = _get_run(request, slug, pk)
    started = run.timeline[-1][1] if run.timeline and not run.is_final else None
    # Since when the last task has been running: as a duration, the clock of the browser may be wrong
    return JsonResponse({"tasks": run.task_seconds(), "running": max(0, time.time() - started) if started else None})


@login_required
@require_GET
def run_status(request, slug, pk):
    project, run = _get_run(request, slug, pk)
    return render(
        request,
        "runs/_status.html",
        {
            "project": project,
            "run": run,
            **_state(request, project, run),
            # Update the commit and the hints as well (htmx out-of-band)
            "oob": True,
        },
    )


@login_required
@require_POST
def run_cancel(request, slug, pk):
    _project, run = _get_run(request, slug, pk, "run")
    if not run.is_final:
        cancel(request, run)
    return redirect("runs:detail", slug=slug, pk=run.pk)


@login_required
@require_POST
def failed_seen(request, slug):
    """Mark failed jobs as read: the counter in the navigation disappears"""
    from .models import FailedSeen

    project = get_project_or_404(request.user, slug, "view")
    FailedSeen.objects.update_or_create(user=request.user, project=project, defaults={"seen_at": timezone.now()})
    return redirect("runs:list", slug=slug)
