from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods, require_POST

from audit.record import record
from projects.permissions import can, get_project_or_404
from repos.forms import RepositoryForm
from repos.git import GitError, ls_remote
from repos.models import Repository


@login_required
def repo_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    return render(
        request,
        "repos/list.html",
        {
            "project": project,
            "repos": project.repositories.select_related("credential"),
            "may_edit": can(request.user, project, "edit"),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def repo_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "edit")
    instance = get_object_or_404(Repository, pk=pk, project=project) if pk else None
    form = RepositoryForm(request.POST or None, instance=instance, project=project)
    if request.method == "POST" and form.is_valid():
        is_new = form.instance.pk is None
        obj = form.save(commit=False)
        if is_new:
            obj.created_by = request.user
        obj.save()
        record(
            "repository.create" if is_new else "repository.update",
            actor=request.user,
            project=project,
            target=obj.name,
            data={"url": obj.url, "branch": obj.branch},
            request=request,
        )
        return redirect("repos:list", slug=slug)
    return render(request, "repos/edit.html", {"project": project, "form": form})


@login_required
@require_POST
def repo_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    obj = get_object_or_404(Repository, pk=pk, project=project)
    name = obj.name
    obj.delete()
    record("repository.delete", actor=request.user, project=project, target=name, request=request)
    return redirect("repos:list", slug=slug)


@login_required
@require_POST
def repo_test(request, slug, pk):
    project = get_project_or_404(request.user, slug, "run")
    repo = get_object_or_404(Repository, pk=pk, project=project)
    try:
        branches = ls_remote(repo)
        ok = repo.branch in branches
        msg = (
            ngettext("Verbindung erfolgreich, %(n)s Branch", "Verbindung erfolgreich, %(n)s Branches", len(branches))
            % {"n": len(branches)}
            if ok
            else _("Verbindung erfolgreich, aber Branch %(branch)s nicht gefunden") % {"branch": repo.branch}
        )
    except GitError as exc:
        ok, msg = False, _("Verbindung fehlgeschlagen: %(error)s") % {"error": exc}
    record("repository.test", actor=request.user, project=project, target=repo.name, data={"ok": ok}, request=request)
    if request.headers.get("HX-Request"):
        return render(request, "repos/_test_result.html", {"ok": ok, "msg": msg})
    from django.contrib import messages

    (messages.success if ok else messages.error)(request, msg)
    return redirect("repos:list", slug=slug)
