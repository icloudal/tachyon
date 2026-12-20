from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from audit.record import record
from environments.forms import EnvironmentForm
from environments.models import Environment
from projects.permissions import can, get_project_or_404


@login_required
def environment_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    return render(
        request,
        "environments/list.html",
        {
            "project": project,
            "environments": project.environments.annotate(template_count=Count("templates")),
            "may_edit": can(request.user, project, "edit"),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def environment_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "edit")
    instance = get_object_or_404(Environment, pk=pk, project=project) if pk else None
    form = EnvironmentForm(request.POST or None, instance=instance, project=project)
    if request.method == "POST" and form.is_valid():
        is_new = form.instance.pk is None
        obj = form.save(commit=False)
        if is_new:
            obj.created_by = request.user
        obj.save()
        record(
            "environment.create" if is_new else "environment.update",
            actor=request.user,
            project=project,
            target=obj.name,
            # Nur die Namen, nicht die Werte: das Prüfprotokoll ist unveränderlich
            data={"variables": sorted(obj.variables_dict()), "env_vars": sorted(obj.env_vars_dict())},
            request=request,
        )
        return redirect("environments:list", slug=slug)
    return render(request, "environments/edit.html", {"project": project, "form": form})


@login_required
@require_POST
def environment_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    obj = get_object_or_404(Environment, pk=pk, project=project)
    used_by = list(obj.templates.values_list("name", flat=True))
    if used_by:
        messages.error(
            request,
            _("Environment «%(name)s» wird noch von Job-Templates verwendet: %(used)s")
            % {"name": obj.name, "used": ", ".join(used_by)},
        )
        return redirect("environments:list", slug=slug)
    name = obj.name
    obj.delete()
    record("environment.delete", actor=request.user, project=project, target=name, request=request)
    return redirect("environments:list", slug=slug)
