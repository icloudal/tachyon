"""Restart or stop several jobs at once, also from different projects.

Every job is checked (role in the project, blocked periods, release for Apply) and logged individually, just like
with the button on the page of the job. What does not work is reported with the reason; the rest runs"""

from collections.abc import Callable

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_POST

from projects.permissions import can, visible_projects
from runs import views
from runs.models import Run

MAX = 50
SHOWN = 5


def picked(request) -> list[int]:
    """Numbers from the form, without duplicates"""
    ids = [int(v) for v in request.POST.getlist("ids") if v.isascii() and v.isdigit() and len(v) < 19]
    return list(dict.fromkeys(ids))


def back(request, default: str):
    """Back to the list with its filters, only within Tachyon"""
    url = request.POST.get("next", "")
    ok = url_has_allowed_host_and_scheme(url, {request.get_host()}, require_https=request.is_secure())
    return redirect(url if ok else default)


def runnable(user, projects) -> set[int]:
    """Projects in which the person may start and stop jobs"""
    return {p.pk for p in projects if can(user, p, "run")}


def each(request, rows, act: Callable, name: Callable[[object], str]) -> int:
    """act for every row; report errors together. Result: number of successes"""
    done, failed = 0, []
    for row in rows:
        try:
            act(row)
            done += 1
        except PermissionDenied:
            failed.append(f"{name(row)}: {_('no permission')}")
        except ValidationError as exc:
            failed.append(f"{name(row)}: {' '.join(exc.messages)}")
    if failed:
        more = len(failed) - SHOWN
        text = "; ".join(failed[:SHOWN])
        if more > 0:
            text += "; " + ngettext("%(n)s more", "%(n)s more", more) % {"n": more}
        messages.error(request, _("Not possible: %(list)s") % {"list": text})
    return done


@login_required
@require_POST
def jobs(request):
    action, ids = request.POST.get("action"), picked(request)
    if action not in ("rerun", "cancel"):
        return HttpResponseBadRequest()
    if not ids or len(ids) > MAX:
        messages.error(request, _("Please select 1 to %(n)s entries") % {"n": MAX})
        return back(request, "dashboards:jobs")
    # Jobs from projects that the person does not see disappear here without a message (like 404)
    runs = Run.objects.filter(pk__in=ids, project__in=visible_projects(request.user))
    runs = list(runs.select_related("project", "template", "inventory").order_by("pk"))
    allowed = runnable(request.user, {r.project for r in runs})

    def act(run):
        if run.project_id not in allowed:
            raise PermissionDenied
        views.rerun(request, run) if action == "rerun" else views.cancel(request, run)

    done = each(request, runs, act, lambda r: f"#{r.pk} {r.template_name}")
    if done and action == "rerun":
        messages.success(request, ngettext("%(n)s job started", "%(n)s jobs started", done) % {"n": done})
    elif done:
        text = ngettext("%(n)s job is being stopped", "%(n)s jobs are being stopped", done)
        messages.success(request, text % {"n": done})
    return back(request, "dashboards:jobs")
