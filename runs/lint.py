"""Check a repository with ansible-lint

ansible-lint loads plugins and settings from the repository. Therefore it runs isolated in the runner like every
job, without access to hosts: no inventory, no SSH keys, no vault password. The findings are stored with the
repository afterwards"""

import json

from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect
from django.utils import timezone
from django.views.decorators.http import require_POST

from audit.record import record
from projects.permissions import get_project_or_404
from repos.models import Repository
from runs.models import Run

MAX_FINDINGS = 500
LEVELS = ("error", "warning", "note")
DOCS = "https://docs.ansible.com/"
TIMEOUT = 900


def start_lint(project, repo, user, *, request=None, rerun_of=None, enqueue_fn=None) -> Run:
    from runs.service import enqueue

    with transaction.atomic():
        run = Run.objects.create(
            project=project,
            template=None,
            template_name=f"ansible-lint: {repo.name}"[:100],
            mode=Run.Mode.CHECK,
            adhoc={"lint": repo.pk},
            launched=True,
            created_by=user,
            rerun_of=rerun_of,
        )
        record(
            "repository.lint",
            actor=user,
            project=project,
            target=repo.name,
            data={"run": run.pk, "branch": repo.branch},
            request=request,
        )
        (enqueue_fn or enqueue)(run)
    return run


@login_required
@require_POST
def lint_view(request, slug, pk):
    from runs import views

    project = get_project_or_404(request.user, slug, "run")
    repo = get_object_or_404(Repository, pk=pk, project=project)
    # A check is already on its way: go there instead of starting a second one
    active = project.runs.filter(status__in=[Run.Status.QUEUED, Run.Status.RUNNING], adhoc__lint=repo.pk).first()
    run = active or start_lint(project, repo, request.user, request=request, enqueue_fn=lambda r: views.enqueue(r))
    return redirect("runs:detail", slug=slug, pk=run.pk)


def add_finding(run: Run, state: dict, text: str) -> None:
    """A finding from the runner. Code from the repository could write lines of its own: check form and length"""
    if not run.lint_repo:
        return
    state["lint_total"] = state.get("lint_total", 0) + 1
    items = state.setdefault("lint", [])
    if len(items) >= MAX_FINDINGS:
        return
    try:
        raw = json.loads(text)
        item = {
            "rule": str(raw["rule"])[:100],
            "path": str(raw.get("path") or "")[:500],
            "line": max(0, int(raw.get("line") or 0)),
            "level": raw.get("level") if raw.get("level") in LEVELS else "warning",
            "text": str(raw.get("text") or "")[:300],
            "url": str(raw.get("url") or "")[:300],
        }
    except (ValueError, KeyError, TypeError, AttributeError):
        return
    if not item["url"].startswith(DOCS):
        item["url"] = ""
    items.append(item)


def store_result(run: Run, state: dict) -> None:
    if not run.lint_repo or run.status != Run.Status.SUCCESS:
        return
    result = {
        "commit": run.commit,
        "at": timezone.now().isoformat(),
        "run": run.pk,
        "total": state.get("lint_total", 0),
        "items": state.get("lint", []),
    }
    Repository.objects.filter(pk=run.lint_repo, project_id=run.project_id).update(lint_result=result)


def result_of(run: Run) -> dict | None:
    """Findings for the page of this job; only as long as no newer check has replaced the result"""
    if not run.lint_repo or run.status != Run.Status.SUCCESS:
        return None
    repo = Repository.objects.filter(pk=run.lint_repo, project_id=run.project_id).first()
    return grouped(repo) if repo and (repo.lint_result or {}).get("run") == run.pk else None


def grouped(repo) -> dict | None:
    """Last result for the view: findings per rule, the most severe first"""
    from django.utils.dateparse import parse_datetime

    res = repo.lint_result
    if not res:
        return None
    rules: dict[str, dict] = {}
    for item in res.get("items", []):
        rule = rules.setdefault(
            item["rule"], {"rule": item["rule"], "level": item["level"], "url": item["url"], "items": []}
        )
        if LEVELS.index(item["level"]) < LEVELS.index(rule["level"]):
            rule["level"] = item["level"]
        rule["items"].append(item)
    order = sorted(rules.values(), key=lambda r: (LEVELS.index(r["level"]), -len(r["items"]), r["rule"]))
    return {**res, "at": parse_datetime(res["at"]), "rules": order, "shown": len(res.get("items", []))}
