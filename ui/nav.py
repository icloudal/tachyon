"""Navigation: a few areas on the left, the pages of an area as tabs above the content

An area is defined here in one place with all its pages. This results in the menu, the tabs, the pinned pages of the
person and the matches for pages in the search"""

from dataclasses import dataclass, field

from django.http import HttpResponse, HttpResponseBadRequest
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext, pgettext
from django.views.decorators.http import require_POST

MAX_PINS = 8


@dataclass
class Page:
    """A page, that is, a tab. `name`: label outside the area if the tab alone says nothing"""

    key: str
    label: str
    icon: str
    active: bool
    args: tuple = ()
    name: str = ""
    badge: int = 0
    tone: str = ""
    hint: str = ""
    group: str = ""

    def __post_init__(self):
        self.url = reverse(self.key, args=self.args)
        self.name = self.name or self.label


@dataclass
class Area:
    key: str
    label: str
    icon: str
    pages: list[Page] = field(default_factory=list)

    @property
    def url(self) -> str:
        return self.pages[0].url

    @property
    def active(self) -> bool:
        return any(p.active for p in self.pages)

    @property
    def badge(self) -> int:
        return sum(p.badge for p in self.pages)

    @property
    def tone(self) -> str:
        """Red as soon as one page reports an error, otherwise yellow"""
        return "warn" if all(p.tone == "warn" for p in self.pages if p.badge) else ""

    @property
    def hint(self) -> str:
        return ", ".join(p.hint for p in self.pages if p.badge)

    @property
    def groups(self) -> list[tuple[str, list[Page]]]:
        """Tabs by heading, in the order of the pages"""
        found: dict[str, list[Page]] = {}
        for p in self.pages:
            found.setdefault(p.group, []).append(p)
        return list(found.items())


def _project_areas(app, url, ctx, alert_page) -> list[Area]:
    slug = (ctx["current_project"].slug,)
    failed, waiting, drift = (ctx.get(k) or 0 for k in ("nav_failed_jobs", "nav_approvals", "nav_drift"))
    failed_hint = ngettext("%(n)s failed job in 24 h", "%(n)s failed jobs in 24 h", failed)
    waiting_hint = ngettext("%(n)s pending approval", "%(n)s pending approvals", waiting)
    drift_hint = ngettext("%(n)s job template with drift", "%(n)s job templates with drift", drift)
    launch, adhoc = (app, url) == ("runs", "launch"), (app, url) == ("runs", "adhoc")
    calendar = app == "schedules" and url in ("week", "month")
    run = [
        Page("playbooks:list", _("Job templates"), "doc", app == "playbooks" or launch, slug),
        Page(
            "workflows:list", _("Workflows"), "list", app == "workflows", slug,
            badge=waiting, tone="warn", hint=waiting_hint % {"n": waiting},
        ),
        Page("runs:adhoc", _("Ad hoc"), "terminal", adhoc, slug),
    ]  # fmt: skip
    jobs = [
        Page(
            "runs:list", _("This project"), "list", app == "runs" and not launch and not adhoc, slug,
            name=_("Jobs"), badge=failed, hint=failed_hint % {"n": failed},
        ),
        _all_jobs(app, url),
    ]  # fmt: skip
    planning = [
        Page(
            "schedules:list", _("Schedules"), "clock", app == "schedules" and url != "drift" and not calendar, slug
        ),
        Page("schedules:month", _("Calendar"), "calendar", calendar, slug),
        Page(
            "schedules:drift", _("Drift"), "drift", (app, url) == ("schedules", "drift"), slug,
            badge=drift, tone="warn", hint=drift_hint % {"n": drift},
        ),
    ]  # fmt: skip
    servers = [
        Page("hosts:list", _("Hosts"), "monitor", app == "hosts" and url != "patches", slug),
        Page("hosts:patches", _("Updates"), "download", (app, url) == ("hosts", "patches"), slug),
        Page("inventories:list", _("Inventories"), "server", app == "inventories", slug),
    ]
    sources = [
        Page("repos:list", _("Repositories"), "git", app == "repos", slug),
        Page("credentials:list", _("Credentials"), "key", app == "credentials", slug),
        Page("environments:list", _("Environments"), "sliders", app == "environments", slug),
    ]
    project = [
        Page(
            "projects:detail",
            _("Overview"),
            "folder",
            app == "projects" and url in ("detail", "edit", "home_edit"),
            slug,
        ),
        Page("board:board", "Kanban", "kanban", app == "board", slug),
        Page("projects:members", _("Members"), "users", app == "projects" and url == "members", slug),
        Page("notifications:list", _("Notifications"), "bell", app == "notifications" or alert_page, slug),
        Page("webhooks:list", _("Webhooks"), "plug", app == "webhooks", slug),
    ]
    if not ctx.get("nav_may_edit"):
        run = [p for p in run if p.key != "runs:adhoc"]
        project = [p for p in project if p.key != "webhooks:list"]
    return [
        Area("run", _("Run"), "play", run),
        Area("jobs", _("Jobs"), "list", jobs),
        Area("planning", _("Planning"), "calendar", planning),
        Area("servers", pgettext("plural", "Servers"), "server", servers),
        Area("sources", _("Sources"), "git", sources),
        Area("project", _("Project"), "kanban", project),
    ]


def _all_jobs(app, url) -> Page:
    active = (app, url) == ("dashboards", "jobs")
    return Page("dashboards:jobs", _("All projects"), "list", active, name=_("All jobs"))


def _admin_area(app, url, ctx) -> Area:
    alerts, backups = ctx.get("components_alert") or 0, ctx.get("backups_alert") or 0
    hint = ngettext("%(n)s vulnerability", "%(n)s vulnerabilities", alerts) % {"n": alerts}
    backup_hint = ngettext("%(n)s problem with backups", "%(n)s problems with backups", backups) % {"n": backups}
    access, operation, parts = _("Access"), _("Operations"), _("Building blocks")
    pages = [
        Page("accounts:user_list", pgettext("plural", "Users"), "users", app == "accounts", group=access),
        Page("teams:list", _("Teams"), "users", app == "teams", group=access),
        Page(
            "backups:list", _("Backups"), "archive", app == "backups", badge=backups, hint=backup_hint, group=operation
        ),
        Page("systemconfig:settings", _("Settings"), "sliders", app == "systemconfig", group=operation),
        Page("audit:list", _("Audit log"), "doc", app == "audit" and url != "project", group=operation),
        Page(
            "components:list", _("Components"), "shield", app == "components", badge=alerts, hint=hint, group=operation
        ),
        Page("credtypes:list", _("Credential types"), "key", app == "credtypes", group=parts),
        Page("runnerprofiles:list", _("Runner profiles"), "server", app == "runnerprofiles", group=parts),
        Page("secretstores:list", _("Secret stores"), "lock", app == "secretstores", group=parts),
    ]
    return Area("admin", _("Administration"), "shield", pages)


def _areas(request, ctx) -> tuple[list[tuple[str, str, list[Area]]], list[Area]]:
    """(groups in the menu, areas without an entry in the menu). Account and help are at the top right next to the
    name"""
    match = request.resolver_match
    url, app = (match.url_name or "", match.app_name or "") if match else ("", "")
    alert_page = app == "dashboards" and "alert" in url
    boards = url == "home" or (app == "dashboards" and not alert_page and url != "jobs")
    projects = app == "projects" and url in ("list", "create")
    start = [
        Area("home", _("Dashboards"), "home", [Page("home", _("Dashboards"), "home", boards)]),
        Area("projects", _("Projects"), "folder", [Page("projects:list", _("Projects"), "folder", projects)]),
    ]
    menu = [("start", "", start)]
    if ctx.get("current_project"):
        menu.append(("project", ctx["current_project"].name, _project_areas(app, url, ctx, alert_page)))
    else:
        start.append(Area("jobs", _("Jobs"), "list", [_all_jobs(app, url)]))
    if request.user.is_superuser:
        menu.append(("admin", "", [_admin_area(app, url, ctx)]))
    account = [
        Page("mfa:setup", _("Security"), "key", app == "mfa"),
        Page("api:tokens", _("API tokens"), "plug", app == "api"),
    ]
    system = [Page("help", _("Help"), "doc", url == "help"), Page("info", _("Info"), "info", url == "info")]
    return menu, [Area("account", _("Account"), "user", account), Area("system", _("Help"), "doc", system)]


def build(request, ctx) -> dict:
    """Everything for the page template: groups in the menu, pinned pages and the area of the current page with its
    tabs"""
    menu, other = _areas(request, ctx)
    areas = [a for _key, _title, group in menu for a in group] + other
    # What is an entry in the menu itself needs no pin
    found = {p.key: p for a in areas if len(a.pages) > 1 for p in a.pages}
    # Without an open project its pages are missing here, they stay saved anyway
    pins = [found[k] for k in request.user.nav_pins if k in found]
    area = next((a for a in areas if a.active and len(a.pages) > 1), None)
    page = next((p for p in area.pages if p.active), None) if area else None
    view = request.resolver_match.view_name if request.resolver_match else ""
    return {
        "menu": menu,
        "pins": pins,
        "area": area,
        "page": page,
        "pinned": page in pins,
        # The page of the tab itself, not one below it: the path above the title would be redundant
        "top": page is not None and view in (page.key, "schedules:week"),
        "other": other,
    }


def find(request, ctx, query: str) -> list[tuple[Page, str]]:
    """Pages for the search: [(page, area)]. Whoever types the area gets all its pages"""
    q = query.strip().casefold()
    menu, other = _areas(request, ctx)
    hits = []
    for area in [a for _key, _title, group in menu for a in group] + other:
        for p in area.pages:
            if q in p.name.casefold() or q in area.label.casefold() or q in p.group.casefold():
                hits.append((p, area.label if len(area.pages) > 1 else ""))
    # Matches in the name of the page first
    return sorted(hits, key=lambda h: q not in h[0].name.casefold())


@require_POST
def pin(request):
    """Pin or unpin a page"""
    user, key = request.user, request.POST.get("key", "")
    if not user.is_authenticated:
        return HttpResponse(status=403)
    if len(key) > 60 or (":" not in key and key not in ("help", "info")):
        return HttpResponseBadRequest()
    pins = [k for k in user.nav_pins if k != key]
    if request.POST.get("on") == "1":
        if len(pins) >= MAX_PINS:
            return HttpResponse(_("At most %(n)s pinned pages") % {"n": MAX_PINS}, status=409)
        pins.append(key)
    user.nav_pins = pins
    user.save(update_fields=["nav_pins"])
    return HttpResponse(status=204)
