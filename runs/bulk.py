"""Mehrere Jobs auf einmal neu starten oder stoppen, auch aus verschiedenen Projekten.

Jeder Job wird einzeln geprüft (Rolle im Projekt, Sperrzeiten, Freigabe für Apply) und einzeln protokolliert, genau wie
beim Knopf auf der Seite des Jobs. Was nicht geht, wird mit dem Grund gemeldet; der Rest läuft"""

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
    """Nummern aus dem Formular, ohne Doppelte"""
    ids = [int(v) for v in request.POST.getlist("ids") if v.isascii() and v.isdigit() and len(v) < 19]
    return list(dict.fromkeys(ids))


def back(request, default: str):
    """Zurück zur Liste mit ihren Filtern, nur innerhalb von Tachyon"""
    url = request.POST.get("next", "")
    ok = url_has_allowed_host_and_scheme(url, {request.get_host()}, require_https=request.is_secure())
    return redirect(url if ok else default)


def runnable(user, projects) -> set[int]:
    """Projekte, in denen die Person Jobs starten und stoppen darf"""
    return {p.pk for p in projects if can(user, p, "run")}


def each(request, rows, act: Callable, name: Callable[[object], str]) -> int:
    """act für jede Zeile; Fehler gesammelt melden. Ergebnis: Anzahl erfolgreiche"""
    done, failed = 0, []
    for row in rows:
        try:
            act(row)
            done += 1
        except PermissionDenied:
            failed.append(f"{name(row)}: {_('keine Berechtigung')}")
        except ValidationError as exc:
            failed.append(f"{name(row)}: {' '.join(exc.messages)}")
    if failed:
        more = len(failed) - SHOWN
        text = "; ".join(failed[:SHOWN])
        if more > 0:
            text += "; " + ngettext("%(n)s weiterer", "%(n)s weitere", more) % {"n": more}
        messages.error(request, _("Nicht möglich: %(list)s") % {"list": text})
    return done


@login_required
@require_POST
def jobs(request):
    action, ids = request.POST.get("action"), picked(request)
    if action not in ("rerun", "cancel"):
        return HttpResponseBadRequest()
    if not ids or len(ids) > MAX:
        messages.error(request, _("Bitte 1 bis %(n)s Einträge auswählen") % {"n": MAX})
        return back(request, "dashboards:jobs")
    # Jobs aus Projekten, die die Person nicht sieht, verschwinden hier ohne Meldung (wie 404)
    runs = Run.objects.filter(pk__in=ids, project__in=visible_projects(request.user))
    runs = list(runs.select_related("project", "template", "inventory").order_by("pk"))
    allowed = runnable(request.user, {r.project for r in runs})

    def act(run):
        if run.project_id not in allowed:
            raise PermissionDenied
        views.rerun(request, run) if action == "rerun" else views.cancel(request, run)

    done = each(request, runs, act, lambda r: f"#{r.pk} {r.template_name}")
    if done and action == "rerun":
        messages.success(request, ngettext("%(n)s Job gestartet", "%(n)s Jobs gestartet", done) % {"n": done})
    elif done:
        text = ngettext("%(n)s Job wird gestoppt", "%(n)s Jobs werden gestoppt", done)
        messages.success(request, text % {"n": done})
    return back(request, "dashboards:jobs")
