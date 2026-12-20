from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from audit.record import record
from playbooks.forms import TemplateForm
from playbooks.models import Template
from projects.permissions import can, get_project_or_404
from repos.git import GitError, list_role_tasks
from repos.models import Repository


@login_required
def template_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    templates = list(project.templates.select_related("repository", "inventory"))
    labels = sorted({x for t in templates for x in t.label_list()})
    label = request.GET.get("label", "")
    if label:
        templates = [t for t in templates if label in t.label_list()]
    return render(
        request,
        "playbooks/list.html",
        {
            "project": project,
            "templates": templates,
            "labels": labels,
            "label": label,
            "may_edit": can(request.user, project, "edit"),
            "may_run": can(request.user, project, "run"),
        },
    )


@login_required
@require_POST
def template_copy(request, slug, pk):
    """Kopie mit allen Einstellungen (ohne Zeitpläne und Jobs), danach direkt zum Bearbeiten"""
    project = get_project_or_404(request.user, slug, "edit")
    src = get_object_or_404(Template, pk=pk, project=project)
    names = set(project.templates.values_list("name", flat=True))
    suffix = _(" (Kopie)")
    name, n = f"{src.name[: 100 - 12]}{suffix}", 2
    while name in names:
        numbered = _(" (Kopie %(n)s)") % {"n": n}
        name, n = f"{src.name[: 100 - 12]}{numbered}", n + 1
    copy = Template.objects.get(pk=src.pk)
    copy.pk = copy.id = None
    copy._state.adding = True
    copy.name, copy.created_by = name, request.user
    copy.save()
    record(
        "template.copy",
        actor=request.user,
        project=project,
        target=copy.name,
        data={"source": src.name},
        request=request,
    )
    return redirect("playbooks:edit", slug=slug, pk=copy.pk)


@login_required
@require_http_methods(["GET", "POST"])
def template_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "edit")
    instance = get_object_or_404(Template, pk=pk, project=project) if pk else None
    form = TemplateForm(request.POST or None, instance=instance, project=project)
    if request.method == "POST" and form.is_valid():
        is_new = form.instance.pk is None
        obj = form.save(commit=False)
        if is_new:
            obj.created_by = request.user
        obj.save()
        record(
            "template.create" if is_new else "template.update",
            actor=request.user,
            project=project,
            target=obj.name,
            data={"kind": obj.kind, "target": obj.target_label},
            request=request,
        )
        return redirect("playbooks:list", slug=slug)
    return render(request, "playbooks/edit.html", {"project": project, "form": form})


@login_required
@require_POST
def template_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    obj = get_object_or_404(Template, pk=pk, project=project)
    name = obj.name
    obj.delete()
    record("template.delete", actor=request.user, project=project, target=name, request=request)
    return redirect("playbooks:list", slug=slug)


@login_required
@require_GET
def template_roles(request, slug):
    """Rollen und Task-Dateien des gewählten Repositorys als Auswahllisten (htmx)"""
    project = get_project_or_404(request.user, slug, "edit")
    try:
        repo_id = int(request.GET.get("repository", ""))
    except ValueError:
        raise Http404 from None
    repo = get_object_or_404(Repository, pk=repo_id, project=project)
    error, roles = "", {}
    try:
        roles = list_role_tasks(repo)
    except GitError as exc:
        error = str(exc)
    tasks = sorted({t for files in roles.values() for t in files})
    return render(
        request,
        "playbooks/_roles.html",
        {"repo": repo, "roles": roles, "tasks": tasks, "error": error},
    )
