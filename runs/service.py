"""Start jobs, shared by the web interface and the REST API"""

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from audit.record import record
from environments.models import validate_env_vars, validate_variables
from playbooks.models import validate_extra_vars
from runs.models import Run
from schedules import windows


def enqueue(run: Run) -> None:
    from runs.tasks import execute_run_task

    transaction.on_commit(lambda: execute_run_task.delay(run.pk))


def check_startable(template) -> None:
    """Plain text secrets in extra_vars or in the environment and invalid environment variables prevent the start"""
    validate_extra_vars(template.extra_vars)
    if template.environment:
        validate_variables(template.environment.variables)
        validate_env_vars(template.environment.env_vars)


def start_run(
    template,
    mode: str,
    user,
    *,
    request=None,
    audit: dict | None = None,
    schedule=None,
    answers: dict | None = None,
    rerun_of=None,
    enqueue_fn=None,
    full: bool = False,
) -> Run:
    """Creates the job and queues it. answers: values from the start form, the API or (for a rerun) from the old job"""
    from playbooks.survey import resolve

    if mode not in Run.Mode.values:
        raise ValidationError("mode")
    check_startable(template)
    launch = resolve(template, answers, replay=rerun_of is not None, full=full)
    if mode == Run.Mode.RUN and template.require_check_hours:
        from runs.models import launch_fingerprint

        fingerprint = launch_fingerprint(
            launch.inventory.pk if launch.inventory else None,
            launch.environment.name if launch.environment else "",
            launch.limit,
            launch.tags,
            launch.skip_tags,
            {**launch.vars, **launch.secret_vars},
            launch.options,
        )
        check = template.last_good_check(fingerprint)
        if check is None:
            raise ValidationError(
                _(
                    "Apply is locked: first run in check mode with the same values (inventory, limit, tags, "
                    "variables). A successful check-mode run since the last change and within the last %(h)s "
                    "hours unlocks apply"
                )
                % {"h": template.require_check_hours}
            )
        # Apply only runs on the checked commit and only as long as the template is unchanged
        launch.options = {**launch.options, "check_run": check.pk, "check_commit": check.commit}
    if launch.environment is not None and launch.environment != template.environment:
        validate_variables(launch.environment.variables)
        validate_env_vars(launch.environment.env_vars)
    windows.check(template.project, launch.inventory, mode)
    with transaction.atomic():
        run = Run.objects.create(
            project=template.project,
            template=template,
            template_name=template.name,
            inventory=launch.inventory,
            inventory_name=launch.inventory.name,
            environment_name=launch.environment.name if launch.environment else "",
            options=launch.options,
            limit=launch.limit,
            tags=launch.tags,
            skip_tags=launch.skip_tags,
            launch_vars=launch.vars,
            launched=True,
            mode=mode,
            created_by=user,
            schedule=schedule,
            rerun_of=rerun_of,
        )
        if launch.secret_vars:
            run.set_secret_vars(launch.secret_vars)
            run.save(update_fields=["launch_secret", "launch_secret_key"])
        record(
            "run.rerun" if rerun_of else "run.start",
            actor=user,
            project=template.project,
            target=str(run.pk),
            data={
                "template": template.name,
                "mode": mode,
                **({"rerun_of": rerun_of.pk} if rerun_of else {}),
                **({"limit": launch.limit} if launch.limit != template.limit else {}),
                **({"inventory": launch.inventory.name} if launch.inventory != template.inventory else {}),
                **(launch.audit() if (launch.vars or launch.secret_vars or launch.options) else {}),
                **(audit or {}),
            },
            request=request,
        )
        (enqueue_fn or enqueue)(run)
    return run


def answers_of(run: Run) -> dict:
    """Values of an old job for a rerun with the same settings"""
    if not run.launched:
        return {"limit": run.limit}
    opts = run.options or {}
    out = {
        "limit": run.limit,
        "tags": run.tags,
        "skip_tags": run.skip_tags,
        "inventory": run.inventory_id or "",
        "vars": {**run.launch_vars, **run.secret_vars()},
        "options": {k: opts[k] for k in ("verbosity", "forks", "timeout_seconds", "diff", "become") if k in opts},
    }
    if "environment" in opts:
        out["environment"] = opts["environment"] or ""
    if opts.get("extra_vars"):
        out["extra_vars"] = opts["extra_vars"]
    return out
