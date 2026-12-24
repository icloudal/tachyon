"""Procedure of a workflow: only one step is active at a time, the next one starts when the previous one is finished.

It moves on from three places: at the start, when a job ends (runs.tasks) and with a decision about an approval.
Every place locks the WorkflowRun (select_for_update), so that two steps never start at the same time."""

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from audit.record import record
from projects.permissions import can
from runs import service
from runs.models import Run

from .models import Step, StepRun, Workflow, WorkflowRun


def check_startable(workflow: Workflow) -> list[Step]:
    """Check all steps before anything starts. Job templates run with their default values"""
    from playbooks.survey import resolve

    steps = list(workflow.steps.select_related("template", "template__environment", "template__inventory"))
    if not steps:
        raise ValidationError(_("The workflow has no steps"))
    errors = []
    for s in steps:
        if s.kind != Step.Kind.TEMPLATE:
            continue
        if s.template is None:
            errors.append(_("Step %(n)s: the job template was deleted") % {"n": s.position})
            continue
        try:
            service.check_startable(s.template)
            resolve(s.template)
        except ValidationError as exc:
            errors.append(
                _("Step %(n)s (%(t)s): %(e)s") % {"n": s.position, "t": s.template.name, "e": " ".join(exc.messages)}
            )
    if errors:
        raise ValidationError(errors)
    return steps


def start(workflow: Workflow, user, *, request=None) -> WorkflowRun:
    steps = check_startable(workflow)
    with transaction.atomic():
        wrun = WorkflowRun.objects.create(
            project=workflow.project, workflow=workflow, workflow_name=workflow.name, created_by=user
        )
        StepRun.objects.bulk_create(
            StepRun(
                wrun=wrun,
                position=s.position,
                kind=s.kind,
                name=s.label(),
                template=s.template,
                mode=s.mode,
                on_failure=s.on_failure,
                run_when=s.run_when,
                timeout_hours=s.timeout_hours if s.kind == Step.Kind.APPROVAL else 0,
            )
            for s in steps
        )
        record(
            "workflow.start",
            actor=user,
            project=workflow.project,
            target=str(wrun.pk),
            data={"workflow": workflow.name},
            request=request,
        )
        advance(wrun)
    return wrun


def _locked(wrun_id: int) -> WorkflowRun:
    return WorkflowRun.objects.select_for_update().get(pk=wrun_id)


def _finish(wrun: WorkflowRun, status: str) -> None:
    now = timezone.now()
    wrun.steps.filter(status=StepRun.Status.PENDING).update(status=StepRun.Status.SKIPPED)
    wrun.status, wrun.finished_at = status, now
    wrun.save(update_fields=["status", "finished_at"])
    record("workflow.finish", project=wrun.project, target=str(wrun.pk), data={"status": status})


def advance(wrun: WorkflowRun) -> None:
    """Start the next open step or finish the workflow. Call only within a transaction"""
    wrun = _locked(wrun.pk)
    if wrun.is_final:
        return
    while True:
        step = wrun.steps.filter(status=StepRun.Status.PENDING).first()
        if step is None:
            failed = wrun.steps.filter(status=StepRun.Status.FAILED).exists()
            _finish(wrun, WorkflowRun.Status.FAILED if failed else WorkflowRun.Status.SUCCESS)
            return
        # A failure with "Stop workflow" switches to the failure branch: only "after failure" and "always" from then
        # on
        failing = wrun.steps.filter(status=StepRun.Status.FAILED, on_failure=Step.OnFailure.STOP).exists()
        wanted = {Step.RunWhen.ALWAYS, Step.RunWhen.FAILURE if failing else Step.RunWhen.SUCCESS}
        if step.run_when not in wanted:
            step.status, step.finished_at = StepRun.Status.SKIPPED, timezone.now()
            step.save(update_fields=["status", "finished_at"])
            continue
        step.started_at = timezone.now()
        if step.kind == Step.Kind.APPROVAL:
            step.status = StepRun.Status.WAITING
            step.save(update_fields=["status", "started_at"])
            wrun.status = WorkflowRun.Status.WAITING
            wrun.save(update_fields=["status"])
            from notifications.tasks import queue_approval

            transaction.on_commit(lambda s=step: queue_approval(s))
            return
        try:
            if step.template is None:
                raise ValidationError(_("The job template was deleted"))
            run = service.start_run(
                step.template,
                step.mode,
                wrun.created_by,
                audit={"workflow": wrun.workflow_name, "workflow_run": wrun.pk},
            )
        except ValidationError as exc:
            step.status, step.finished_at = StepRun.Status.FAILED, timezone.now()
            step.error = " ".join(exc.messages)[:500]
            step.save(update_fields=["status", "started_at", "finished_at", "error"])
            continue
        step.status, step.run = StepRun.Status.RUNNING, run
        step.save(update_fields=["status", "started_at", "run"])
        if wrun.status != WorkflowRun.Status.RUNNING:
            wrun.status = WorkflowRun.Status.RUNNING
            wrun.save(update_fields=["status"])
        return


def run_finished(run: Run) -> None:
    """Called by runs.tasks when a job ends (also canceled or with a runner error)"""
    step = StepRun.objects.filter(run=run).only("pk", "wrun_id").first()
    if step is None:
        return
    with transaction.atomic():
        wrun = _locked(step.wrun_id)
        step = StepRun.objects.get(pk=step.pk)
        if wrun.is_final or step.status != StepRun.Status.RUNNING:
            return
        ok = run.status == Run.Status.SUCCESS
        step.status = StepRun.Status.SUCCESS if ok else StepRun.Status.FAILED
        step.finished_at = timezone.now()
        step.save(update_fields=["status", "finished_at"])
        if run.status == Run.Status.CANCELED:
            _finish(wrun, WorkflowRun.Status.CANCELED)
        else:
            advance(wrun)


def may_decide(user, step: StepRun) -> bool:
    """Maintainers and owners, but never the person who started the workflow (four-eyes principle)"""
    wrun = step.wrun
    return (
        step.status == StepRun.Status.WAITING
        and can(user, wrun.project, "edit")
        and (wrun.created_by_id is None or wrun.created_by_id != user.pk)
    )


def decide(step: StepRun, user, approve: bool, comment: str = "", *, request=None) -> None:
    with transaction.atomic():
        wrun = _locked(step.wrun_id)
        step = StepRun.objects.select_related("wrun").get(pk=step.pk)
        if wrun.is_final or not may_decide(user, step):
            raise PermissionDenied
        step.status = StepRun.Status.APPROVED if approve else StepRun.Status.DENIED
        step.decided_by, step.comment, step.finished_at = user, comment[:500], timezone.now()
        step.save(update_fields=["status", "decided_by", "comment", "finished_at"])
        record(
            "workflow.approve" if approve else "workflow.deny",
            actor=user,
            project=wrun.project,
            target=str(wrun.pk),
            data={"workflow": wrun.workflow_name, "step": step.position, "comment": comment[:500]},
            request=request,
        )
        if approve:
            advance(wrun)
        else:
            _finish(wrun, WorkflowRun.Status.DENIED)


def cancel(wrun: WorkflowRun, user, *, request=None) -> None:
    with transaction.atomic():
        wrun = _locked(wrun.pk)
        if wrun.is_final:
            return
        for step in wrun.steps.filter(status__in=[StepRun.Status.RUNNING, StepRun.Status.WAITING]):
            if step.run_id:
                Run.objects.filter(pk=step.run_id, status__in=[Run.Status.QUEUED, Run.Status.RUNNING]).update(
                    cancel_requested=True
                )
            step.status, step.finished_at = StepRun.Status.CANCELED, timezone.now()
            step.save(update_fields=["status", "finished_at"])
        record("workflow.cancel", actor=user, project=wrun.project, target=str(wrun.pk), request=request)
        _finish(wrun, WorkflowRun.Status.CANCELED)


def expire_approvals(now=None) -> int:
    """Reject approvals after the deadline (Celery Beat, every minute)"""
    now = now or timezone.now()
    n = 0
    for step in StepRun.objects.filter(status=StepRun.Status.WAITING, timeout_hours__gt=0).select_related("wrun"):
        if step.deadline and step.deadline <= now:
            with transaction.atomic():
                wrun = _locked(step.wrun_id)
                step.refresh_from_db()
                if wrun.is_final or step.status != StepRun.Status.WAITING:
                    continue
                step.status, step.finished_at = StepRun.Status.EXPIRED, now
                step.save(update_fields=["status", "finished_at"])
                _finish(wrun, WorkflowRun.Status.DENIED)
                n += 1
    return n


def waiting_for(user, project) -> int:
    """Number of approvals this person may decide on (badge in the navigation)"""
    if not can(user, project, "edit"):
        return 0
    return (
        StepRun.objects.filter(wrun__project=project, status=StepRun.Status.WAITING)
        .exclude(wrun__created_by=user)
        .count()
    )
