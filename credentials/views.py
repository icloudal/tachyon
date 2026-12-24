from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, ProtectedError, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from audit.record import record
from credentials.forms import CredentialForm, CredentialTypeForm, CustomCredentialForm
from credentials.models import Credential, CredentialType, Kind
from playbooks.models import Template
from projects.permissions import can, get_project_or_404


@login_required
def credential_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    return render(
        request,
        "credentials/list.html",
        {
            "project": project,
            "credentials": project.credentials.select_related("store", "credential_type"),
            "may_edit": can(request.user, project, "edit"),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def credential_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "edit")
    instance = get_object_or_404(Credential, pk=pk, project=project) if pk else None
    type_id = request.GET.get("typ", "")
    if (instance and instance.kind == Kind.CUSTOM) or (instance is None and type_id.isdigit()):
        return _custom_edit(request, project, instance, type_id)
    start = None if instance else {"kind": type_id, **_typed(request)}
    form = CredentialForm(request.POST or None, instance=instance, initial=start, project=project)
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
    return render(
        request,
        "credentials/edit.html",
        {"project": project, "form": form},
    )


def _typed(request) -> dict:
    """Name und Beschreibung bleiben, wenn jemand beim Anlegen den Typ wechselt"""
    return {k: request.GET[k][:500] for k in ("name", "description") if request.GET.get(k)}


def _custom_edit(request, project, instance, type_id):
    ctype = instance.credential_type if instance else get_object_or_404(CredentialType, pk=int(type_id))
    start = None if instance else _typed(request)
    form = CustomCredentialForm(request.POST or None, project=project, ctype=ctype, instance=instance, initial=start)
    if request.method == "POST" and form.is_valid():
        is_new = instance is None
        obj = form.save(request.user)
        record(
            "credential.create" if is_new else "credential.update",
            actor=request.user,
            project=project,
            target=obj.name,
            data={"kind": obj.kind, "type": ctype.name, "secret_changed": bool(form.secrets)},
            request=request,
        )
        return redirect("credentials:list", slug=project.slug)
    return render(request, "credentials/edit.html", {"project": project, "form": form, "ctype": ctype})


@login_required
@require_POST
def credential_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    obj = get_object_or_404(Credential, pk=pk, project=project)
    name = obj.name
    try:
        # Mehrfachauswahl im Template (weitere SSH-Keys, eigene Typen): die Datenbank würde sie still entfernen
        used = Template.objects.filter(Q(extra_ssh_credentials=obj) | Q(extra_credentials=obj))
        if used.exists():
            raise ProtectedError("in use", set(used[:5]))
        obj.delete()
    except ProtectedError:
        messages.error(
            request, _("Credential «%(name)s» wird noch verwendet (Job-Template oder Repository)") % {"name": name}
        )
        return redirect("credentials:list", slug=slug)
    record("credential.delete", actor=request.user, project=project, target=name, request=request)
    return redirect("credentials:list", slug=slug)


def _admin(request):
    if not request.user.is_superuser:
        raise PermissionDenied


@login_required
def type_list(request):
    _admin(request)
    types = CredentialType.objects.annotate(n=Count("credentials"))
    return render(request, "credentials/type_list.html", {"types": types})


@login_required
@require_http_methods(["GET", "POST"])
def type_edit(request, pk=None):
    _admin(request)
    instance = get_object_or_404(CredentialType, pk=pk) if pk else None
    form = CredentialTypeForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        record(
            "credential_type.update" if instance else "credential_type.create",
            actor=request.user,
            target=obj.name,
            data={"fields": [f["id"] for f in obj.fields], "env": sorted(obj.injectors.get("env") or {})},
            request=request,
        )
        return redirect("credtypes:list")
    return render(request, "credentials/type_edit.html", {"form": form})


@login_required
@require_POST
def type_delete(request, pk):
    _admin(request)
    obj = get_object_or_404(CredentialType, pk=pk)
    try:
        obj.delete()
    except ProtectedError:
        messages.error(request, _("Typ «%(name)s» wird noch von Credentials verwendet") % {"name": obj.name})
        return redirect("credtypes:list")
    record("credential_type.delete", actor=request.user, target=obj.name, request=request)
    return redirect("credtypes:list")
