"""Project list as cards and start page of a project with the widgets of the dashboards, only for this project"""

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, OuterRef, Subquery
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext
from django.utils.translation import gettext_lazy as _

from credentials.models import Credential
from dashboards.catalog import TEMPLATES, template_layout
from dashboards.models import ProjectHome, visible_to
from dashboards.views import SESSION_RANGE, editor_context, pick_range
from dashboards.widgets import Builder, clean_layout, clean_widget
from inventories import known
from inventories.models import Inventory
from playbooks.models import Template
from projects.permissions import can
from repos.models import Repository
from runs.models import Run


def _counts(model, projects) -> dict[int, int]:
    rows = model.objects.filter(project__in=projects).order_by().values("project").annotate(n=Count("pk"))
    return {r["project"]: r["n"] for r in rows}


def _hosts(projects) -> dict[int, int]:
    return {project: len(names) for project, names in known.hosts(projects).items()}


def cards(projects) -> list[dict]:
    """Per project the last job and the size. More is on the start page of the project"""
    last = Run.objects.filter(project=OuterRef("pk")).order_by("-pk").values("pk")[:1]
    projects = list(projects.annotate(last_run_id=Subquery(last)).order_by("name"))
    latest = Run.objects.in_bulk([p.last_run_id for p in projects if p.last_run_id])
    hosts, templates = _hosts(projects), _counts(Template, projects)
    return [
        {
            "p": p,
            "last": latest.get(p.last_run_id),
            "hosts": hosts.get(p.pk, 0),
            "templates": templates.get(p.pk, 0),
        }
        for p in projects
    ]


def _place(x, y, w, h, kind="chart", *opts, title="", **style) -> dict:
    """Widget at a fixed place (24 columns). opts: display, metric, group"""
    item = {"type": kind, "x": x, "y": y, "w": w, "h": h, "title": title}
    if opts:
        item["opts"] = {**dict(zip(("visual", "metric", "group"), opts, strict=False)), **style}
    return clean_widget(item)


def standard() -> list[dict]:
    """The built-in start page: numbers at the top, then history and patterns, what needs to be done at the bottom"""
    return [
        _place(0, 0, 5, 7, "chart", "number", "jobs", look="1", color="8"),
        _place(5, 0, 4, 7, "chart", "gauge", "rate", look="1", warn=80, crit=50),
        _place(9, 0, 5, 7, "chart", "number", "failed", look="2", color="5"),
        _place(14, 0, 4, 7, "chart", "number", "avg", look="1", color="6"),
        _place(18, 0, 6, 7, "chart", "donut", "jobs", "mode", color="3", title=gettext("Check mode and Apply")),
        _place(
            0,
            7,
            14,
            10,
            "chart",
            "area",
            "jobs",
            "template",
            top="7",
            color="8",
            legend="right",
            title=gettext("Jobs per job template"),
        ),
        _place(14, 7, 10, 10, "chart", "heatmap", "jobs", color="6", title=gettext("Jobs by weekday and hour")),
        _place(
            0,
            17,
            10,
            11,
            "chart",
            "timeline",
            "jobs",
            "template",
            top="10",
            title=gettext("Status history per job template"),
        ),
        _place(
            10,
            17,
            6,
            11,
            "chart",
            "ranking",
            "changed",
            "host",
            top="10",
            color="2",
            look="1",
            title=gettext("Changes per host"),
        ),
        _place(
            16,
            17,
            8,
            11,
            "chart",
            "line",
            "avg",
            "template",
            top="5",
            color="3",
            title=gettext("Duration per job template over time"),
        ),
        _place(0, 28, 8, 10, "fix"),
        _place(8, 28, 8, 10, "recent"),
        _place(16, 28, 8, 10, "schedules"),
        _place(0, 38, 8, 9, "drift"),
        _place(8, 38, 8, 9, "approvals"),
        _place(16, 38, 8, 9, "cards"),
    ]


def _parts(project) -> list[dict]:
    """What the project consists of: number and way there"""
    one = [project]
    items = (
        ("playbooks:list", "doc", _("Job templates"), _counts(Template, one)),
        ("hosts:list", "monitor", _("Hosts"), _hosts(one)),
        ("inventories:list", "server", _("Inventories"), _counts(Inventory, one)),
        ("repos:list", "git", _("Repositories"), _counts(Repository, one)),
        ("credentials:list", "key", _("Credentials"), _counts(Credential, one)),
    )
    out = [
        {"url": reverse(name, args=[project.slug]), "icon": icon, "label": label, "n": found.get(project.pk, 0)}
        for name, icon, label, found in items
    ]
    members = {"icon": "users", "label": _("Members"), "n": project.memberships.count()}
    return [*out, {**members, "url": reverse("projects:members", args=[project.slug])}]


# Templates that also make sense for a single project
VIEWS = ("errors", "hosts", "time", "control")


class HomeForm(forms.ModelForm):
    class Meta:
        model = ProjectHome
        fields = ["color", "refresh"]

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["color"].widget.attrs["data-choice"] = "color"


def _home(user, project) -> ProjectHome:
    return ProjectHome.objects.filter(user=user, project=project).first() or ProjectHome(user=user, project=project)


def _pick_view(request, home) -> str:
    """View from the address (?view=start, template or number of a dashboard), else the last choice"""
    key = request.GET.get("view", "")[:20]
    if key:
        view = "" if key == "start" else key
        if view == home.view or not (view == "" or view in VIEWS or _board(request.user, view)):
            return home.view
        home, _created = ProjectHome.objects.update_or_create(
            user=home.user, project=home.project, defaults={"view": view}
        )
    return home.view


def _board(user, view: str):
    return visible_to(user).filter(pk=int(view)).first() if view.isdecimal() else None


def _period(request, project) -> str:
    """As long as nobody has chosen a period: do not show a young project with 30 almost empty days"""
    if request.session.get(SESSION_RANGE):
        return ""
    first = project.runs.order_by("pk").values_list("created_at", flat=True).first()
    age = timezone.now() - first if first else None
    return "" if age is None or age.days >= 7 else "24h" if age.days < 1 else "7"


def _range_context(request, rng, error) -> dict:
    from ui import timerange

    return {
        "rng": rng,
        "range_error": error,
        "range_input": {k: request.GET.get(k, "")[:16] for k in ("from", "to")} if error else None,
        "presets": timerange.PRESETS,
        "today": timezone.localdate(),
    }


def _views(user, current: str) -> list[dict]:
    """Choice of the view: start page, templates, own and shared dashboards"""
    boards = visible_to(user).order_by("name", "pk")
    groups = [
        ("", [("start", _("Overview"), "home")]),
        (_("Templates"), [(k, TEMPLATES[k][0], "sliders") for k in VIEWS]),
        (_("Dashboards"), [(str(b.pk), b.name, "home") for b in boards]),
    ]
    return [
        {
            "title": title,
            "items": [
                {"key": k, "label": label, "icon": icon, "on": k == (current or "start")} for k, label, icon in items
            ],
        }
        for title, items in groups
        if items
    ]


def page(request, project):
    from ui import onboarding

    user, home = request.user, _home(request.user, project)
    view = _pick_view(request, home)
    board = _board(user, view)
    if not board and view not in VIEWS:
        view = ""  # dashboard that was deleted or is no longer shared
    if board:
        items, color, refresh = [clean_widget(w) for w in board.layout], board.color, board.refresh
    elif view:
        items, color, refresh = template_layout(view), home.color, home.refresh
    else:
        items = standard() if home.layout is None else [clean_widget(w) for w in home.layout]
        color, refresh = home.color, home.refresh
    rng, error = pick_range(request, (board.period if board else "") or _period(request, project))
    may_edit = can(user, project, "edit")
    has_jobs = project.runs.exists()
    if board:
        customize = reverse("dashboards:edit", args=[board.pk]) if board.may_edit(user) else ""
    else:
        customize = reverse("projects:home_edit", args=[project.slug]) + (f"?template={view}" if view else "")
    views = _views(user, view)
    return render(
        request,
        "projects/overview.html",
        {
            "project": project,
            "parts": _parts(project),
            "steps": onboarding.for_project(project) if may_edit and not has_jobs else None,
            "has_jobs": has_jobs,
            "widgets": Builder(user, rng, project).build_all(items if has_jobs else [], color),
            "color": color,
            "refresh": refresh,
            "views": views,
            "view_now": next(i for g in views for i in g["items"] if i["on"]),
            "customize": customize,
            "may_manage": can(user, project, "manage_members"),
            **_range_context(request, rng, error),
        },
    )


def _editor(request, project, home, layout, form, status=200):
    rng, error = pick_range(request, _period(request, project))
    back = reverse("projects:detail", args=[project.slug])
    return render(
        request,
        "projects/overview_edit.html",
        {
            "project": project,
            "form": form,
            "editing": True,
            "color": form["color"].value() or home.color,
            "widgets": Builder(request.user, rng, project).build_all(layout, home.color),
            "home": {
                "save": reverse("projects:home_edit", args=[project.slug]),
                "cancel": back,
                "reset": reverse("projects:home_reset", args=[project.slug]) if home.layout is not None else "",
            },
            **editor_context(one_project=True),
            **_range_context(request, rng, error),
        },
        status=status,
    )


def edit(request, project):
    """Set up your own start page of the project. It only applies to the person themselves"""
    home = _home(request.user, project)
    if request.method != "POST":
        start = request.GET.get("template", "")
        if start in VIEWS:
            layout = template_layout(start)
        else:
            layout = standard() if home.layout is None else [clean_widget(w) for w in home.layout]
        return _editor(request, project, home, layout, HomeForm(instance=home))
    before = home.layout
    form = HomeForm(request.POST, instance=home)
    layout = None
    try:
        layout = [{**w, "project": None} for w in clean_layout(request.POST.get("layout", ""))]
    except ValidationError as exc:
        form.add_error(None, exc)
    if not form.is_valid():
        shown = layout if layout is not None else standard() if before is None else [clean_widget(w) for w in before]
        return _editor(request, project, home, shown, form, status=422)
    home = form.save(commit=False)
    home.layout, home.view = layout, ""
    home.save()
    messages.success(request, gettext("Overview saved"))
    return redirect("projects:detail", slug=project.slug)
