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
    "critical": gettext_lazy("Critical"),
    "high": gettext_lazy("High"),
    "medium": gettext_lazy("Medium"),
    "low": gettext_lazy("Low"),
    "unknown": gettext_lazy("Unknown"),
    "none": gettext_lazy("None"),
}


@never_cache
@admin_required
@require_GET
def component_list(request):
    mark_seen(request.user)  # whoever opens the list has read the hint
    last = Scan.objects.first()
    ok = Scan.objects.filter(ok=True).first()
    report = ok.results if ok else {}
    show = request.GET.get("filter", "affected")
    components = report.get("components", [])
    affected = [c for c in components if c["vulns"]]
    outdated = [c for c in components if c.get("latest") and c["latest"] != c["version"]]
    if show == "all":
        rows = components
    elif show == "outdated":
        rows = outdated
    else:
        show, rows = "affected", affected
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
                "Check finished: %(n)s vulnerability",
                "Check finished: %(n)s vulnerabilities",
                scan.vuln_total,
            )
            % {"n": scan.vuln_total},
        )
    else:
        messages.error(request, _("Check failed: %(error)s") % {"error": scan.error})
    return redirect("components:list")


@admin_required
@require_POST
def component_seen(request):
    mark_seen(request.user)
    return redirect("home")
