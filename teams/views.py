from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from audit.record import record

from .forms import GrantForm, MemberForm, TeamForm
from .models import Team, TeamGrant, TeamMember


def _admin(request):
    if not request.user.is_superuser:
        raise PermissionDenied


@login_required
@require_GET
def team_list(request):
    _admin(request)
    teams = Team.objects.prefetch_related("members", "grants__project")
    return render(request, "teams/list.html", {"teams": teams})


@login_required
@require_http_methods(["GET", "POST"])
def team_edit(request, pk=None):
    _admin(request)
    team = get_object_or_404(Team, pk=pk) if pk else None
    form = TeamForm(request.POST or None, instance=team)
    if request.method == "POST" and form.is_valid():
        is_new = team is None
        team = form.save()
        record(
            "team.create" if is_new else "team.update",
            actor=request.user,
            target=team.name,
            data={"sso_group": team.sso_group},
            request=request,
        )
        return redirect("teams:edit", pk=team.pk)
    ctx = {"form": form, "team": team, "member_form": MemberForm(), "grant_form": GrantForm()}
    if team:
        ctx["members"] = team.members.select_related("user").order_by("user__username")
        ctx["grants"] = team.grants.select_related("project").order_by("project__name")
    return render(request, "teams/edit.html", ctx)


@login_required
@require_POST
def team_delete(request, pk):
    _admin(request)
    team = get_object_or_404(Team, pk=pk)
    name = team.name
    team.delete()
    record("team.delete", actor=request.user, target=name, request=request)
    return redirect("teams:list")


@login_required
@require_POST
def member_add(request, pk):
    _admin(request)
    team = get_object_or_404(Team, pk=pk)
    form = MemberForm(request.POST)
    if form.is_valid():
        TeamMember.objects.update_or_create(
            team=team, user=form.cleaned_data["user"], defaults={"source": TeamMember.Source.MANUAL}
        )
        record(
            "team.member_add",
            actor=request.user,
            target=team.name,
            data={"user": form.cleaned_data["user"].get_username()},
            request=request,
        )
    return redirect("teams:edit", pk=team.pk)


@login_required
@require_POST
def member_remove(request, pk, member_pk):
    _admin(request)
    m = get_object_or_404(TeamMember, pk=member_pk, team_id=pk)
    record(
        "team.member_remove",
        actor=request.user,
        target=m.team.name,
        data={"user": m.user.get_username()},
        request=request,
    )
    m.delete()
    return redirect("teams:edit", pk=pk)


@login_required
@require_POST
def grant_set(request, pk):
    _admin(request)
    team = get_object_or_404(Team, pk=pk)
    form = GrantForm(request.POST)
    if form.is_valid():
        g, _ = TeamGrant.objects.update_or_create(
            team=team, project=form.cleaned_data["project"], defaults={"role": form.cleaned_data["role"]}
        )
        record(
            "team.grant",
            actor=request.user,
            project=g.project,
            target=team.name,
            data={"role": g.role},
            request=request,
        )
    return redirect("teams:edit", pk=team.pk)


@login_required
@require_POST
def grant_remove(request, pk, grant_pk):
    _admin(request)
    g = get_object_or_404(TeamGrant, pk=grant_pk, team_id=pk)
    record("team.revoke", actor=request.user, project=g.project, target=g.team.name, request=request)
    g.delete()
    return redirect("teams:edit", pk=pk)
