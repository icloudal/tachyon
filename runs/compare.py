"""Zwei Jobs vergleichen: Einstellungen, Ergebnis pro Host und Tasks"""

import difflib
import re

from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET

from projects.permissions import can, get_project_or_404
from runs.models import Run
from ui.templatetags.ui import duration

HEADING = re.compile(r"^((?:TASK|RUNNING HANDLER) \[.*\])\s*\**\s*$")
MAX_LINES = 100_000
MAX_ROWS = 500


def previous_good(run: Run):
    """Letzter erfolgreicher Job desselben Templates vor diesem, im gleichen Modus"""
    if run.template_id is None:
        return None
    return (
        Run.objects.filter(template_id=run.template_id, mode=run.mode, status=Run.Status.SUCCESS, pk__lt=run.pk)
        .order_by("-pk")
        .first()
    )


def tasks_of(run: Run) -> list[dict]:
    """Tasks in ihrer Reihenfolge mit Anzahl Hosts pro Ergebnis und Dauer"""
    seconds = run.task_seconds()
    out: list[dict] = []
    current = None
    last_failed = False
    for n, text in run.lines.order_by("n").values_list("n", "text")[:MAX_LINES].iterator():
        if m := HEADING.match(text):
            current = {"name": m.group(1), "ok": 0, "changed": 0, "failed": 0, "seconds": seconds.get(n)}
            out.append(current)
        elif text.startswith("PLAY "):
            current = None
        elif current is not None:
            head = text.lstrip()
            if head.startswith("ok:"):
                current["ok"] += 1
            elif head.startswith("changed:"):
                current["changed"] += 1
            elif head.startswith(("fatal:", "failed:")):
                current["failed"] += 1
                last_failed = True
                continue
            elif head.strip() == "...ignoring" and last_failed:
                current["failed"] -= 1
            else:
                continue
        last_failed = False
    return out


def _result(task) -> tuple:
    return (task["ok"], task["changed"], task["failed"])


def compare_tasks(a: list[dict], b: list[dict]) -> list[dict]:
    """Gleiche Tasks nebeneinander; zusätzliche und fehlende stehen allein in ihrer Spalte"""
    rows = []
    names = [t["name"] for t in a], [t["name"] for t in b]
    for op, i1, i2, j1, j2 in difflib.SequenceMatcher(None, *names, autojunk=False).get_opcodes():
        if op == "equal":
            for x, y in zip(a[i1:i2], b[j1:j2], strict=True):
                rows.append({"name": x["name"], "a": x, "b": y, "diff": _result(x) != _result(y)})
        else:
            rows += [{"name": x["name"], "a": x, "b": None, "diff": True} for x in a[i1:i2]]
            rows += [{"name": y["name"], "a": None, "b": y, "diff": True} for y in b[j1:j2]]
    return rows


def _settings(run: Run, full: bool) -> list[tuple[str, str]]:
    opts = {k: v for k, v in (run.options or {}).items() if k not in ("check_run", "check_commit", "extra_vars")}
    rows = [
        (_("Status"), str(run.get_status_display())),
        (_("Gestartet"), f"{timezone.localtime(run.created_at):%d.%m.%Y %H:%M}"),
        (_("Dauer"), duration(run.duration) or "–"),
        (_("Commit"), run.commit[:8] or "–"),
        (_("Modus"), str(run.get_mode_display())),
        (_("Inventory"), run.inventory_name or "–"),
        (_("Environment"), run.environment_name or "–"),
        (_("Limit"), run.limit or "–"),
        (_("Tags"), run.tags or "–"),
        (_("Tags überspringen"), run.skip_tags or "–"),
        (_("Optionen"), ", ".join(f"{k}={v}" for k, v in sorted(opts.items())) or "–"),
    ]
    if full:
        # Antworten des Start-Formulars; Passwörter stehen getrennt und verschlüsselt und kommen hier nie vor
        values = {**(run.launch_vars or {}), **((run.options or {}).get("extra_vars") or {})}
        rows.append((_("Variablen"), ", ".join(f"{k}={v}" for k, v in sorted(values.items()))[:1000] or "–"))
    return rows


@login_required
@require_GET
def compare_view(request, slug, pk):
    project = get_project_or_404(request.user, slug, "view")
    run = get_object_or_404(project.runs.select_related("template", "created_by"), pk=pk)
    wanted = request.GET.get("mit", "")
    if wanted:
        if not wanted.isdigit():
            raise Http404
        other = get_object_or_404(project.runs, pk=int(wanted))
    else:
        other = previous_good(run)
    full = can(request.user, project, "edit")
    ctx = {"project": project, "run": run, "other": other}
    if run.template_id:
        ctx["choices"] = (
            project.runs.filter(template_id=run.template_id, status__in=Run.FINAL)
            .exclude(pk=run.pk)
            .defer("stats", "timeline")[:50]
        )
    if other is not None:
        left, right = _settings(other, full), _settings(run, full)
        ctx["settings"] = [
            # Zeit und Dauer sind immer verschieden: zeigen, aber nicht hervorheben. In beiden leer: weglassen
            {"name": name, "a": x, "b": y, "diff": x != y and i not in (1, 2)}
            for i, ((name, x), (_n, y)) in enumerate(zip(left, right, strict=True))
            if (x, y) != ("–", "–")
        ]
        states_a, states_b = dict(other.host_states()), dict(run.host_states())
        hosts = [
            {"host": h, "a": states_a.get(h), "b": states_b.get(h)}
            for h in sorted(states_a.keys() | states_b.keys())
            if states_a.get(h) != states_b.get(h)
        ]
        no_output = run.output_deleted or other.output_deleted
        tasks = [] if no_output else compare_tasks(tasks_of(other), tasks_of(run))
        changed = [t for t in tasks if t["diff"]]
        show_all = request.GET.get("alle") == "1"
        ctx.update(
            hosts=hosts[:MAX_ROWS],
            same_hosts=len(states_a.keys() | states_b.keys()) - len(hosts),
            tasks=(tasks if show_all else changed)[:MAX_ROWS],
            task_total=len(tasks),
            task_diff=len(changed),
            show_all=show_all,
            no_output=no_output,
        )
    return render(request, "runs/compare.html", ctx)
