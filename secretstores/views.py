from django.contrib import messages
from django.db.models import Count, ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from accounts.admin_views import admin_required
from audit.record import record
from secretstores import client
from secretstores.forms import SecretStoreForm
from secretstores.models import SecretStore


def _audit(store: SecretStore) -> dict:
    # Nie das Geheimnis selbst
    return {
        "kind": store.kind,
        "address": store.address,
        "auth": store.auth,
        "projects": sorted(store.projects.values_list("slug", flat=True)),
    }


@admin_required
def store_list(request):
    stores = SecretStore.objects.annotate(credential_count=Count("credentials")).prefetch_related("projects")
    return render(request, "secretstores/list.html", {"stores": stores})


@admin_required
@require_http_methods(["GET", "POST"])
def store_edit(request, pk=None):
    instance = get_object_or_404(SecretStore, pk=pk) if pk else None
    form = SecretStoreForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        is_new = form.instance.pk is None
        obj = form.save(commit=False)
        if is_new:
            obj.created_by = request.user
        obj.save()
        obj.projects.set(form.cleaned_data["projects"])
        record(
            "secretstore.create" if is_new else "secretstore.update",
            actor=request.user,
            target=obj.name,
            data={**_audit(obj), "secret_changed": bool(form.cleaned_data.get("secret"))},
            request=request,
        )
        return redirect("secretstores:list")
    return render(request, "secretstores/edit.html", {"form": form})


@admin_required
@require_POST
def store_delete(request, pk):
    obj = get_object_or_404(SecretStore, pk=pk)
    name = obj.name
    try:
        obj.delete()
    except ProtectedError:
        messages.error(request, _("«%(name)s» wird noch von Credentials verwendet") % {"name": name})
        return redirect("secretstores:list")
    record("secretstore.delete", actor=request.user, target=name, request=request)
    return redirect("secretstores:list")


@admin_required
@require_POST
def store_check(request, pk):
    obj = get_object_or_404(SecretStore, pk=pk)
    ok = client.check(obj)
    obj.refresh_from_db()
    record("secretstore.check", actor=request.user, target=obj.name, data={"ok": ok}, request=request)
    if ok:
        messages.success(request, _("Anmeldung bei «%(name)s» erfolgreich") % {"name": obj.name})
    else:
        messages.error(request, _("Anmeldung fehlgeschlagen: %(err)s") % {"err": obj.last_check_error})
    return redirect("secretstores:list")
