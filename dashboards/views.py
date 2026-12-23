import json

from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_GET, require_POST

from dashboards import catalog, jobs, query, transfer
from dashboards.models import Dashboard, HomeDashboard, visible_to
from dashboards.widgets import MAX_WIDGETS, Builder, clean_layout, clean_widget
from projects.permissions import can, visible_projects
from runs.models import Run
from teams.models import Team
from ui import onboarding, timerange

RANGE_KEYS = ("zeitraum", "von", "bis")
SESSION_RANGE = "tachyon_range"
MAX_DASHBOARDS = 20


def pick_range(request, preset=""):
    """Zeitraum aus der Adresse, sonst der des Dashboards, sonst der zuletzt gewählte aus der Sitzung"""
    params = {k: request.GET[k] for k in RANGE_KEYS if k in request.GET}
    from_url = bool(params)
    if not params:
        params = {"zeitraum": preset} if preset else request.session.get(SESSION_RANGE) or {}
    rng, error = timerange.resolve(params)
    if from_url and not error:
        value = {k: str(v)[:16] for k, v in params.items() if k in RANGE_KEYS}
        # Nur bei einer Änderung speichern: sonst verlängert die automatische Aktualisierung die Sitzung endlos
        if request.session.get(SESSION_RANGE) != value:
            request.session[SESSION_RANGE] = value
    return rng, error


def pick_project(request):
    """Projektfilter: aus der Adresse (?projekt=kurzname oder alle), sonst die letzte Wahl der Person"""
    user, slug = request.user, request.GET.get("projekt", "")
    projects = visible_projects(user)
    if slug:
        project = projects.filter(slug=slug).first()
        # Wie beim Zeitraum: nur eine Änderung speichern
        if (project or slug == "alle") and user.dashboard_project_id != (project.pk if project else None):
            user.dashboard_project = project
            user.save(update_fields=["dashboard_project"])
        return project
    return projects.filter(pk=user.dashboard_project_id).first() if user.dashboard_project_id else None


class DashboardForm(forms.ModelForm):
    is_default = forms.BooleanField(label=gettext_lazy("Als Startseite verwenden"), required=False)

    class Meta:
        model = Dashboard
        fields = ["name", "period", "refresh", "color", "slide", "share_project", "share_team", "share_edit"]

    def __init__(self, *args, user, owner=True, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.order_fields(["name", "period", "refresh", "color", "slide", "is_default"])
        if owner:
            # Teilen nur mit Projekten, in denen die Person selbst etwas bearbeiten darf, und mit eigenen Teams
            allowed = [p.pk for p in visible_projects(user) if can(user, p, "edit")]
            self.fields["share_project"].queryset = visible_projects(user).filter(pk__in=allowed).order_by("name")
            self.fields["share_team"].queryset = Team.objects.filter(members__user=user)
            for name in ("share_project", "share_team"):
                self.fields[name].empty_label = _("Nicht geteilt")
            if not self.fields["share_team"].queryset.exists() and not self.instance.share_team_id:
                del self.fields["share_team"]
        else:
            for name in ("share_project", "share_team", "share_edit"):
                del self.fields[name]
        for name in ("color", "slide"):
            self.fields[name].required = False
        self.fields["color"].widget.attrs["data-choice"] = "color"
        self.fields["name"].widget.attrs.update(maxlength=60, autocomplete="off")

    def clean_color(self):
        return self.cleaned_data["color"] or Dashboard._meta.get_field("color").default

    def clean_slide(self):
        value = self.cleaned_data["slide"]
        return Dashboard._meta.get_field("slide").default if value in (None, "") else value


def _overview(user) -> Dashboard | None:
    return user.dashboards.filter(is_overview=True).first()


def _page(request, board, *, layout=None, editing=False, form=None, status=200, overview=False):
    user = request.user
    rng, range_error = pick_range(request, board.period if board else "")
    focus = None if editing else pick_project(request)
    builder = Builder(user, rng, focus)
    # Die eigene Übersicht zuerst, an der Stelle der mitgelieferten
    boards = sorted(
        visible_to(user).select_related("user").order_by("name", "pk"),
        key=lambda b: not (b.is_overview and b.user_id == user.pk),
    )
    # Die mitgelieferte Übersicht läuft in der Diashow nur mit, solange es keine zwei anderen Dashboards dafür gibt
    slides = sum(1 for b in boards if b.slide)
    items = layout if layout is not None else board.layout if board else catalog.standard()
    color = board.color if board else (form.initial.get("color") if form is not None else None) or "1"
    return render(
        request,
        "ui/home.html",
        {
            "board": board,
            "boards": boards,
            "own_overview": bool(boards) and boards[0].is_overview and boards[0].user_id == user.pk,
            "overview": overview or (board is not None and board.is_overview and board.user_id == user.pk),
            "standard_slide": 30 if slides < 2 else 0,
            "has_slides": slides > 0,
            "slide_seconds": (5, 10, 15, 20, 30, 45, 60, 120, 300),
            "home_id": HomeDashboard.objects.filter(user=user).values_list("board_id", flat=True).first(),
            "may_edit_board": board is None or board.may_edit(user),
            "is_owner": board is None or board.user_id == user.pk,
            "editing": editing,
            "form": form,
            "color": color,
            "widgets": builder.build_all([clean_widget(i) for i in items], color),
            "auto_colors": " ".join(query.AUTO_COLORS),
            "catalog": catalog.groups() if editing else [],
            "choices": {
                "visual": query.VISUALS.items(),
                "metric": [(k, m[0]) for k, m in query.METRICS.items()],
                "group": query.GROUPS.items(),
                "status": Run.Status.choices,
                "mode": Run.Mode.choices,
                "top": query.TOPS,
                **{k: v.items() for k, v in query.STYLES.items()},
            },
            "all_projects": builder.projects if editing else [],
            "project_count": len(builder.projects),
            "filter_projects": builder.projects if not editing and len(builder.projects) > 1 else [],
            "focus": focus,
            "may_create": user.is_active and (user.is_staff or user.is_superuser),
            "rng": rng,
            "range_error": range_error,
            # bei Fehlern die Eingabe stehen lassen, damit sie korrigiert werden kann (Template escapt)
            "range_input": {k: request.GET.get(k, "")[:16] for k in ("von", "bis")} if range_error else None,
            "presets": timerange.PRESETS,
            "today": timezone.localdate(),
            "onboarding": None if editing else onboarding.context(user),
        },
        status=status,
    )


def _own(request, pk) -> Dashboard:
    return get_object_or_404(Dashboard, pk=pk, user=request.user)


def _visible(request, pk) -> Dashboard:
    return get_object_or_404(visible_to(request.user), pk=pk)


def _set_home(user, board, on: bool) -> None:
    if on:
        HomeDashboard.objects.update_or_create(user=user, defaults={"board": board})
    else:
        HomeDashboard.objects.filter(user=user, board=board).delete()


@login_required
def home(request):
    """Startseite: das gewählte Dashboard, sonst die mitgelieferte Übersicht (auch wenn es nicht mehr geteilt ist)"""
    chosen = HomeDashboard.objects.filter(user=request.user).values("board")
    return _page(request, visible_to(request.user).filter(pk__in=chosen).first() or _overview(request.user))


@login_required
@require_GET
def show(request, pk):
    return _page(request, _visible(request, pk))


@login_required
@require_POST
def set_home(request, pk):
    _set_home(request.user, _visible(request, pk), request.POST.get("on") == "1")
    return redirect("dashboards:show", pk=pk)


@login_required
@require_GET
def standard(request):
    return _page(request, _overview(request.user))


@login_required
@require_GET
def edit(request, pk=None):
    """Bearbeiten; ohne pk ein neues Dashboard: zuerst die Vorlage wählen, dann anpassen"""
    layout, start = None, {}
    overview = pk is None and request.GET.get("uebersicht") == "1"
    if overview:
        if own := _overview(request.user):
            return redirect("dashboards:edit", pk=own.pk)
        layout, start = catalog.standard(), {"name": _free_name(request.user, _("Übersicht"))}
    elif pk is None:
        key = request.GET.get("vorlage", "")
        if key not in catalog.TEMPLATES:
            return render(request, "dashboards/choose.html", {"templates": catalog.template_cards()})
        layout = catalog.template_layout(key)
        if key not in ("overview", "empty"):
            start = {"name": _free_name(request.user, str(catalog.TEMPLATES[key][0]))}
    board = _visible(request, pk) if pk else None
    if board is not None and not board.may_edit(request.user):
        raise PermissionDenied
    user = request.user
    is_home = board is not None and HomeDashboard.objects.filter(user=user, board=board).exists()
    form = DashboardForm(
        instance=board,
        user=user,
        owner=board is None or board.user_id == user.pk,
        initial={"is_default": is_home, **start},
    )
    return _page(request, board, layout=layout, editing=True, form=form, overview=overview)


@login_required
@require_POST
def rename(request, pk):
    """Name direkt im Tab ändern"""
    board = _visible(request, pk)
    if not board.may_edit(request.user):
        raise PermissionDenied
    name = request.POST.get("name", "").strip()[:60]
    if not name:
        return HttpResponseBadRequest(_("Bitte einen Namen eingeben"))
    if Dashboard.objects.filter(user_id=board.user_id, name=name).exclude(pk=pk).exists():
        return HttpResponse(_("Ein Dashboard mit diesem Namen gibt es schon"), status=409)
    board.name = name
    board.save(update_fields=["name", "updated_at"])
    return HttpResponse(status=204)


@login_required
@require_GET
def export(request, pk):
    """Wer ein Dashboard sieht, darf seinen Aufbau auch als Datei mitnehmen"""
    return transfer.export(_visible(request, pk), request.user)


@login_required
@require_POST
def load(request):
    """Datei prüfen und im Editor zeigen; gespeichert wird erst dort"""
    user = request.user
    try:
        start, layout, missing = transfer.load(request.FILES.get("file"), user)
    except ValidationError as exc:
        context = {"templates": catalog.template_cards(), "error": " ".join(exc.messages)}
        return render(request, "dashboards/choose.html", context, status=422)
    if missing:
        text = _("Widgets mit einem hier unbekannten Projekt: %(n)s. Sie zeigen jetzt alle deine Projekte")
        messages.warning(request, text % {"n": missing})
    start["name"] = _free_name(user, start["name"]) if start["name"] else ""
    return _page(request, None, layout=layout, editing=True, form=DashboardForm(user=user, initial=start))


def _free_name(user, name: str) -> str:
    """«Betrieb» → «Betrieb 2», wenn es den Namen schon gibt"""
    taken = set(user.dashboards.values_list("name", flat=True))
    base, n, out = name.strip()[:56], 1, name.strip()
    while out in taken:
        n += 1
        out = f"{base} {n}"
    return out


@login_required
@require_POST
def save(request, pk=None):
    user = request.user
    overview = pk is None and request.POST.get("overview") == "1"
    # Zweimal geöffnet und zweimal gespeichert: es bleibt bei einer eigenen Übersicht
    current = _visible(request, pk) if pk else _overview(user) if overview else None
    is_copy = current is not None and request.POST.get("copy") == "1"
    # Kopieren darf, wer es sieht; ändern nur, wer es bearbeiten darf
    if current is not None and not is_copy and not current.may_edit(user):
        raise PermissionDenied
    target = Dashboard(user=user) if current is None or is_copy else current
    owner = target.user_id == user.pk
    layout = None
    data = request.POST.copy()
    if is_copy:
        data["name"] = _free_name(user, data.get("name", ""))
        # Die Kopie ist privat und übernimmt die Startseite nicht still vom Original
        for key in ("is_default", "share_project", "share_team", "share_edit"):
            data.pop(key, None)
    form = DashboardForm(data, instance=target, user=user, owner=owner)
    try:
        layout = clean_layout(request.POST.get("layout", ""))
    except ValidationError as exc:
        form.add_error(None, exc)
    if target.pk is None and user.dashboards.count() >= MAX_DASHBOARDS:
        form.add_error(None, _("Höchstens %(n)s Dashboards pro Person") % {"n": MAX_DASHBOARDS})
    name = data.get("name", "").strip()
    if name and Dashboard.objects.filter(user_id=target.user_id, name=name).exclude(pk=target.pk).exists():
        form.add_error("name", _("Ein Dashboard mit diesem Namen gibt es schon"))
    if not form.is_valid():
        # Eingaben behalten: die Seite zeigt wieder den Bearbeiten-Modus mit der gesendeten Anordnung
        return _page(request, current, layout=layout, editing=True, form=form, status=422, overview=overview)
    with transaction.atomic():
        obj = form.save(commit=False)
        obj.layout = layout
        obj.is_overview = obj.is_overview or overview
        obj.save()
        _set_home(user, obj, form.cleaned_data["is_default"])
    messages.success(request, _("Dashboard «%(name)s» gespeichert") % {"name": obj.name})
    return redirect("dashboards:show", pk=obj.pk)


@login_required
@require_POST
def delete(request, pk):
    _own(request, pk).delete()
    return redirect("home")


def _json(text):
    try:
        return json.loads(text or "{}")
    except ValueError:
        return {}


@login_required
@require_POST
def widget(request):
    """Ein einzelnes Widget für den Bearbeiten-Modus (hinzugefügt oder geändert)"""
    try:
        raw = {k: request.POST.get(k, "") for k in ("type", "w", "h", "x", "y", "title", "project", "text", "period")}
        item = clean_widget({**raw, "opts": _json(request.POST.get("opts"))})
    except ValidationError as exc:
        return HttpResponseBadRequest(" ".join(exc.messages))
    rng, _error = pick_range(request)
    turn = request.POST.get("turn", "")
    data = Builder(request.user, rng).build(item, turn=min(int(turn), MAX_WIDGETS) if turn.isdecimal() else 0)
    return render(request, "dashboards/_widget.html", {"w": data, "rng": rng, "editing": True})


@login_required
@require_GET
def data_csv(request, pk=None):
    """Alle Diagramme eines Dashboards in einer Datei, mit dem gewählten Zeitraum: Titel, Spalten, Werte, Leerzeile"""
    board = _visible(request, pk) if pk else _overview(request.user)
    rng, _error = pick_range(request, board.period if board else "")
    items = [clean_widget(i) for i in (board.layout if board else catalog.standard())]
    rows = []
    focus = pick_project(request)
    for w in Builder(request.user, rng, focus).build_all([i for i in items if i["type"] == "chart"]):
        data = w["x"].get("c", {}).get("data")
        if data:
            title = " · ".join(
                str(t)
                for t in (w["heading"], w["project_name"] or (focus.name if focus else ""), w["period_label"])
                if t
            )
            rows += [[title], data["head"], *data["rows"], []]
    return jobs.csv_response(rows, slugify(board.name) if board else "dashboard")
