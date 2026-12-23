"""Navigation am linken Rand: Gruppen und Einträge an einer Stelle, dazu die angehefteten Seiten der Person"""

from django.http import HttpResponse, HttpResponseBadRequest
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext, pgettext
from django.views.decorators.http import require_POST

MAX_PINS = 8
GROUPS = ("pins", "start", "project", "resources", "project-settings", "admin", "account", "system")
OPEN = ("pins", "start", "project", "resources")  # am Anfang offen: die tägliche Arbeit


def _item(key, label, icon, active, *args, badge=0, tone="", hint="") -> dict:
    return {
        "key": key, "label": label, "icon": icon, "active": active, "url": reverse(key, args=args),
        "badge": badge, "tone": tone, "hint": hint,
    }  # fmt: skip


def _project_sections(app, url, ctx, alert_page) -> list[tuple]:
    slug, may_edit = ctx["current_project"].slug, ctx.get("nav_may_edit")
    failed, waiting, drift = (ctx.get(k) or 0 for k in ("nav_failed_jobs", "nav_approvals", "nav_drift"))
    failed_hint = ngettext("%(n)s fehlgeschlagener Job in 24 h", "%(n)s fehlgeschlagene Jobs in 24 h", failed) % {
        "n": failed
    }
    waiting_hint = ngettext("%(n)s offene Freigabe", "%(n)s offene Freigaben", waiting) % {"n": waiting}
    drift_hint = ngettext("%(n)s Job-Template mit Drift", "%(n)s Job-Templates mit Drift", drift) % {"n": drift}
    run = [
        _item("projects:detail", _("Übersicht"), "folder", app == "projects" and url in ("detail", "edit"), slug),
        _item(
            "playbooks:list", _("Job-Templates"), "doc", app == "playbooks" or (app, url) == ("runs", "launch"), slug
        ),
        _item(
            "runs:list",
            _("Jobs"),
            "play",
            app == "runs" and url not in ("adhoc", "launch"),
            slug,
            badge=failed,
            hint=failed_hint,
        ),
        _item(
            "workflows:list",
            _("Workflows"),
            "list",
            app == "workflows",
            slug,
            badge=waiting,
            tone="warn",
            hint=waiting_hint,
        ),
        _item("runs:adhoc", _("Ad-hoc"), "terminal", (app, url) == ("runs", "adhoc"), slug),
        _item("schedules:list", _("Zeitpläne"), "clock", app == "schedules" and url != "drift", slug),
        _item(
            "schedules:drift",
            _("Drift"),
            "drift",
            (app, url) == ("schedules", "drift"),
            slug,
            badge=drift,
            tone="warn",
            hint=drift_hint,
        ),
    ]
    resources = [
        _item("hosts:list", _("Hosts"), "monitor", app == "hosts" and url != "patches", slug),
        _item("hosts:patches", _("Updates"), "download", (app, url) == ("hosts", "patches"), slug),
        _item("inventories:list", _("Inventories"), "server", app == "inventories", slug),
        _item("repos:list", _("Repositories"), "git", app == "repos", slug),
        _item("credentials:list", _("Credentials"), "key", app == "credentials", slug),
        _item("environments:list", _("Environments"), "list", app == "environments", slug),
    ]
    settings = [
        _item("board:board", "Kanban", "kanban", app == "board", slug),
        _item("projects:members", _("Mitglieder"), "users", app == "projects" and url == "members", slug),
        _item("notifications:list", _("Benachrichtigungen"), "bell", app == "notifications" or alert_page, slug),
        _item("webhooks:list", _("Webhooks"), "plug", app == "webhooks", slug),
    ]
    if not may_edit:
        run = [i for i in run if i["key"] != "runs:adhoc"]
        settings = [i for i in settings if i["key"] != "webhooks:list"]
    return [
        ("project", _("Ausführen"), run),
        ("resources", _("Ressourcen"), resources),
        ("project-settings", _("Projekt"), settings),
    ]


def _admin_items(app, alerts, backups) -> list[dict]:
    hint = ngettext("%(n)s Schwachstelle", "%(n)s Schwachstellen", alerts) % {"n": alerts}
    backup_hint = ngettext("%(n)s Problem mit Backups", "%(n)s Probleme mit Backups", backups) % {"n": backups}
    return [
        _item("accounts:user_list", pgettext("Mehrzahl", "Benutzer"), "users", app == "accounts"),
        _item("teams:list", _("Teams"), "users", app == "teams"),
        _item("backups:list", _("Backups"), "archive", app == "backups", badge=backups, hint=backup_hint),
        _item("credtypes:list", _("Credential-Typen"), "key", app == "credtypes"),
        _item("runnerprofiles:list", _("Runner-Profile"), "server", app == "runnerprofiles"),
        _item("secretstores:list", _("Secret-Stores"), "lock", app == "secretstores"),
        _item("systemconfig:settings", _("Einstellungen"), "sliders", app == "systemconfig"),
        _item("audit:list", _("Prüfprotokoll"), "doc", app == "audit"),
        _item("components:list", _("Komponenten"), "shield", app == "components", badge=alerts, hint=hint),
    ]


def build(request, ctx) -> list[dict]:
    """Gruppen in ihrer Reihenfolge; «Angeheftet» steht oben, auch leer (das JavaScript füllt sie)"""
    match = request.resolver_match
    url, app = (match.url_name or "", match.app_name or "") if match else ("", "")
    alert_page = app == "dashboards" and "alert" in url
    boards = url == "home" or (app == "dashboards" and not alert_page and url != "jobs")
    start = [
        _item("home", _("Dashboards"), "home", boards),
        _item("dashboards:jobs", _("Alle Jobs"), "play", (app, url) == ("dashboards", "jobs")),
        _item("projects:list", _("Projekte"), "folder", app == "projects" and url in ("list", "create")),
    ]
    sections = [("start", _("Start"), start)]
    if ctx.get("current_project"):
        sections += _project_sections(app, url, ctx, alert_page)
    if request.user.is_superuser:
        sections.append(
            (
                "admin",
                _("Administration"),
                _admin_items(app, ctx.get("components_alert") or 0, ctx.get("backups_alert") or 0),
            )
        )
    account = [
        _item("mfa:setup", _("Sicherheit"), "key", app == "mfa"),
        _item("api:tokens", _("API-Tokens"), "plug", app == "api"),
    ]
    system = [_item("help", _("Hilfe"), "doc", url == "help"), _item("info", _("Info"), "info", url == "info")]
    sections += [("account", _("Konto"), account), ("system", _("System"), system)]

    found = {i["key"]: i for _key, _title, items in sections for i in items}
    # Ohne offenes Projekt fehlen dessen Seiten hier, gespeichert bleiben sie trotzdem
    pins = [k for k in request.user.nav_pins if k in found]
    for key in pins:
        found[key]["pinned"] = True
    sections.insert(0, ("pins", _("Angeheftet"), [found[k] for k in pins]))

    chosen = request.user.nav_groups

    def is_open(key, items):
        """Was jemand auf- oder zuklappt, bleibt so. Sonst: die tägliche Arbeit und die Gruppe der aktuellen Seite"""
        return chosen.get(key, key in OPEN or any(i["active"] for i in items))

    return [{"key": k, "title": title, "items": items, "closed": not is_open(k, items)} for k, title, items in sections]


@require_POST
def pin(request):
    """Seite anheften oder lösen"""
    user, key = request.user, request.POST.get("key", "")
    if not user.is_authenticated:
        return HttpResponse(status=403)
    if len(key) > 60 or (":" not in key and key not in ("home", "help", "info")):
        return HttpResponseBadRequest()
    pins = [k for k in user.nav_pins if k != key]
    if request.POST.get("on") == "1":
        if len(pins) >= MAX_PINS:
            return HttpResponse(_("Höchstens %(n)s angeheftete Seiten") % {"n": MAX_PINS}, status=409)
        pins.append(key)
    user.nav_pins = pins
    user.save(update_fields=["nav_pins"])
    return HttpResponse(status=204)


@require_POST
def group(request):
    """Gruppe auf- oder zugeklappt: gilt auf jeder Seite und jedem Gerät"""
    user, key = request.user, request.POST.get("key", "")
    if not user.is_authenticated:
        return HttpResponse(status=403)
    if key not in GROUPS:
        return HttpResponseBadRequest()
    user.nav_groups = {**user.nav_groups, key: request.POST.get("open") == "1"}
    user.save(update_fields=["nav_groups"])
    return HttpResponse(status=204)
