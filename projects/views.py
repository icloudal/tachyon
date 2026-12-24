from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy, ngettext
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from audit.record import record
from projects.forms import MemberForm, ProjectEditForm, ProjectForm
from projects.models import Membership, ProjectImage, Role
from projects.permissions import can, get_project_or_404, visible_projects

LAST_OWNER = gettext_lazy("The project needs at least one owner")


def _may_create(user) -> bool:
    return user.is_active and (user.is_staff or user.is_superuser)


@login_required
def project_list(request):
    from projects import overview

    cards = overview.cards(visible_projects(request.user))
    return render(request, "projects/list.html", {"cards": cards, "may_create": _may_create(request.user)})


@login_required
@require_http_methods(["GET", "POST"])
def project_create(request):
    if not _may_create(request.user):
        raise PermissionDenied
    form = ProjectForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            project = form.save(commit=False)
            project.created_by = request.user
            project.save()
            form.save_image(project)
            Membership.objects.create(project=project, user=request.user, role=Role.OWNER)
            record(
                "project.create",
                actor=request.user,
                project=project,
                target=project.slug,
                data={"name": project.name},
                request=request,
            )
        return redirect("projects:detail", slug=project.slug)
    return render(request, "projects/create.html", {"form": form})


@login_required
@require_http_methods(["GET", "POST"])
def project_edit(request, slug):
    project = get_project_or_404(request.user, slug, "manage_members")
    form = ProjectEditForm(request.POST or None, instance=project)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            form.save()
            form.save_image(project)
            form.save_alias(project)
        moved = {"from": form.old_slug, "to": project.slug} if project.slug != form.old_slug else {}
        record(
            "project.update",
            actor=request.user,
            project=project,
            target=project.slug,
            data=moved,
            request=request,
        )
        return redirect("projects:detail", slug=project.slug)
    if form.errors:  # otherwise unsaved names would be in the title and links
        project.refresh_from_db()
    context = {"project": project, "form": form, "may_delete": can(request.user, project, "delete")}
    return render(request, "projects/edit.html", context)


@login_required
@require_POST
def project_delete(request, slug):
    """With everything that belongs to it. The project name must be typed in"""
    from runs.models import Run

    project = get_project_or_404(request.user, slug, "delete")
    error = ""
    if request.POST.get("confirm", "").strip() != project.name.strip():
        error = _("The project name does not match")
    elif project.runs.filter(status__in=[Run.Status.QUEUED, Run.Status.RUNNING]).exists():
        error = _("Jobs are still running in this project")
    if error:
        messages.error(request, error)
        return redirect("projects:edit", slug=slug)
    name = project.name
    with transaction.atomic():
        record("project.delete", actor=request.user, project=project, target=slug, data={"name": name}, request=request)
        # Order: first what refers to something else. Repository, inventory and credential are protected otherwise
        for related in ("workflows", "templates", "inventories", "repositories", "credentials"):
            getattr(project, related).all().delete()
        project.delete()
    messages.success(request, _("Project “%(name)s” deleted") % {"name": name})
    return redirect("projects:list")


@login_required
@require_GET
def project_image(request, slug, key):
    """Own picture, for members only. The address changes with the picture"""
    project = get_project_or_404(request.user, slug, "view")
    image = get_object_or_404(ProjectImage, project=project)
    if key != project.icon:
        raise Http404
    headers = {"Cache-Control": "private, max-age=31536000, immutable"}
    return HttpResponse(bytes(image.png), content_type="image/png", headers=headers)


def _detail_context(request, project, member_form=None, error=None):
    return {
        "project": project,
        "memberships": project.memberships.select_related("user").order_by("user__username"),
        "team_grants": project.team_grants.select_related("team").prefetch_related("team__members__user"),
        "member_form": member_form or MemberForm(),
        "may_manage": can(request.user, project, "manage_members"),
        "error": error,
    }


@login_required
def project_detail(request, slug):
    from projects import overview

    return overview.page(request, get_project_or_404(request.user, slug, "view"))


@login_required
@require_http_methods(["GET", "POST"])
def home_edit(request, slug):
    from projects import overview

    return overview.edit(request, get_project_or_404(request.user, slug, "view"))


@login_required
@require_POST
def home_reset(request, slug):
    """Back to the built-in start page"""
    from dashboards.models import ProjectHome

    project = get_project_or_404(request.user, slug, "view")
    ProjectHome.objects.filter(user=request.user, project=project).delete()
    return redirect("projects:detail", slug=slug)


def _owner_count(project) -> int:
    return project.memberships.filter(role=Role.OWNER).count()


@login_required
@require_http_methods(["GET", "POST"])
def members(request, slug):
    """View members and roles; a POST sets the role of a person"""
    if request.method == "GET":
        project = get_project_or_404(request.user, slug, "view")
        return render(request, "projects/members.html", _detail_context(request, project))
    project = get_project_or_404(request.user, slug, "manage_members")
    form = MemberForm(request.POST)
    if not form.is_valid():
        return render(request, "projects/members.html", _detail_context(request, project, member_form=form))
    with transaction.atomic():
        existing = Membership.objects.select_for_update().filter(project=project, user=form.user).first()
        new_role = form.cleaned_data["role"]
        if existing and existing.role == Role.OWNER and new_role != Role.OWNER and _owner_count(project) <= 1:
            return render(request, "projects/members.html", _detail_context(request, project, error=LAST_OWNER))
        Membership.objects.update_or_create(project=project, user=form.user, defaults={"role": new_role})
        record(
            "project.member.set",
            actor=request.user,
            project=project,
            target=form.user.username,
            data={"role": new_role},
            request=request,
        )
    return redirect("projects:members", slug=slug)


@login_required
@require_POST
def member_remove(request, slug, username):
    project = get_project_or_404(request.user, slug, "manage_members")
    user = get_user_model().objects.filter(username=username).first()
    m = Membership.objects.filter(project=project, user=user).first() if user else None
    if m is None:
        return redirect("projects:members", slug=slug)
    with transaction.atomic():
        if m.role == Role.OWNER and _owner_count(project) <= 1:
            return render(request, "projects/members.html", _detail_context(request, project, error=LAST_OWNER))
        m.delete()
        record("project.member.remove", actor=request.user, project=project, target=username, request=request)
    return redirect("projects:members", slug=slug)


@login_required
@require_http_methods(["GET", "POST"])
def copy_items(request, slug):
    """Entries to another project: choose (GET), preview (GET with target), copy (POST)"""
    from projects import copying

    project = get_project_or_404(request.user, slug, "edit")
    data = request.POST if request.method == "POST" else request.GET
    targets = copying.targets(request.user, project)
    target = next((t for t in targets if t.slug == data.get("target")), None)
    art = data.get("kind") if data.get("kind") in copying.TYPES else "template"
    picked = set(data.getlist("pick"))
    groups, picks = [], []
    for key, kind in copying.TYPES.items():
        objects = list(getattr(project, kind.related).order_by("name"))
        entries = [{"key": copying.key_of(o), "obj": o, "picked": copying.key_of(o) in picked} for o in objects]
        picks += [e["obj"] for e in entries if e["picked"]]
        groups.append(
            {"key": key, "kind": kind, "entries": entries, "open": key == art or any(e["picked"] for e in entries)}
        )
    context = {"project": project, "targets": targets, "target": target, "groups": groups, "kind": art}
    if target is None or not picks or "back" in data:
        context["nothing"] = target is not None and not picks
        return render(request, "projects/copy.html", context)
    modes = {k[5:]: v for k, v in data.items() if k.startswith("mode-") and v in (copying.USE, copying.COPY)}
    plan = copying.Plan(request.user, project, target, picks, modes)
    if request.method == "POST":
        if "show" in data:
            pass  # only update the preview
        elif data.get("seen") != plan.signature():
            messages.info(request, _("The selection has changed, please check again"))
        elif plan.new:
            try:
                done = copying.run(plan, request.user)
            except copying.CopyError as exc:
                messages.error(request, str(exc))
            else:
                return _copied(request, project, target, done, copying.TYPES[art].url)
    return render(request, "projects/copy.html", {**context, "plan": plan, "rows": plan.rows()})


def _copied(request, project, target, done, url):
    names = [f"{i.type.label}: {i.name}" for i in done]
    for where, data in ((project, {"to": target.slug}), (target, {"from": project.slug})):
        record(
            "project.copy",
            actor=request.user,
            project=where,
            target=project.slug,
            data={**data, "items": names[:200]},
            request=request,
        )
    text = ngettext("%(n)s entry copied to “%(name)s”", "%(n)s entries copied to “%(name)s”", len(done))
    messages.success(request, text % {"n": len(done), "name": target.name})
    return redirect(url, slug=target.slug)
