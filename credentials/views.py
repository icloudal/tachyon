from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from audit.record import record
from credentials.forms import CredentialForm
from credentials.models import Credential
from projects.permissions import can, get_project_or_404


@login_required
def credential_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    return render(
        request,
        "credentials/list.html",
        {
            "project": project,
            "credentials": project.credentials.select_related("store"),
            "may_edit": can(request.user, project, "edit"),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def credential_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "edit")
    instance = get_object_or_404(Credential, pk=pk, project=project) if pk else None
    form = CredentialForm(request.POST or None, instance=instance, project=project)
    if request.method == "POST" and form.is_valid():
        try:
            obj = form.save(commit=False)
        except ValidationError:
            return render(request, "credentials/edit.html", {"project": project, "form": form})
        is_new = obj.pk is None
        if is_new:
            obj.created_by = request.user
        obj.save()
        record(
            "credential.create" if is_new else "credential.update",
            actor=request.user,
            project=project,
            target=obj.name,
            data={
                "kind": obj.kind,
                "secret_changed": bool(form.cleaned_data.get("secret")),
                "store": obj.store.name if obj.store_id else "",
                "ref": obj.external_ref,
            },
            request=request,
        )
        return redirect("credentials:list", slug=slug)
    return render(request, "credentials/edit.html", {"project": project, "form": form})


@login_required
@require_POST
def credential_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    obj = get_object_or_404(Credential, pk=pk, project=project)
    name = obj.name
    try:
        obj.delete()
    except ProtectedError:
        messages.error(
            request, _("Credential «%(name)s» wird noch verwendet (Job-Template oder Repository)") % {"name": name}
        )
        return redirect("credentials:list", slug=slug)
    record("credential.delete", actor=request.user, project=project, target=name, request=request)
    return redirect("credentials:list", slug=slug)
