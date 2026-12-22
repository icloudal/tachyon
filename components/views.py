from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from accounts.admin_views import admin_required
from audit.record import record
from components.models import Scan, mark_seen
from components.service import run_scan

LEVEL_LABELS = {
    "critical": gettext_lazy("Kritisch"),
    "high": gettext_lazy("Hoch"),
    "medium": gettext_lazy("Mittel"),
    "low": gettext_lazy("Niedrig"),
    "unknown": gettext_lazy("Unbekannt"),
    "none": gettext_lazy("Keine"),
}


@never_cache
@admin_required
@require_GET
def component_list(request):
    mark_seen(request.user)  # wer die Liste öffnet, hat den Hinweis gelesen
    last = Scan.objects.first()
    ok = Scan.objects.filter(ok=True).first()
    report = ok.results if ok else {}
    show = request.GET.get("filter", "betroffen")
    components = report.get("components", [])
    affected = [c for c in components if c["vulns"]]
    outdated = [c for c in components if c.get("latest") and c["latest"] != c["version"]]
    if show == "alle":
        rows = components
    elif show == "veraltet":
        rows = outdated
    else:
        show, rows = "betroffen", affected
    return render(
        request,
        "components/list.html",
        {
            "last": last,
            "ok": ok,
            "report": report,
            "rows": rows,
            "show": show,
            "n_all": len(components),
            "n_affected": len(affected),
            "n_outdated": len(outdated),
            "levels": [(k, LEVEL_LABELS[k]) for k in ("critical", "high", "medium", "low", "unknown")],
            "labels": LEVEL_LABELS,
        },
    )


@admin_required
@require_POST
def component_check(request):
    scan = run_scan()
    record("components.checked", actor=request.user, data={"ok": scan.ok, "vulns": scan.vuln_total}, request=request)
    if scan.ok:
        messages.success(
            request,
            ngettext(
                "Prüfung abgeschlossen: %(n)s Schwachstelle",
                "Prüfung abgeschlossen: %(n)s Schwachstellen",
                scan.vuln_total,
            )
            % {"n": scan.vuln_total},
        )
    else:
        messages.error(request, _("Prüfung fehlgeschlagen: %(error)s") % {"error": scan.error})
    return redirect("components:list")


@admin_required
@require_POST
def component_seen(request):
    mark_seen(request.user)
    return redirect("home")
