from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from audit.record import record
from projects.permissions import get_project_or_404

from .forms import WebhookForm
from .models import Webhook


def _show_secret(request, project, w, raw):
    """Secret und URL einmalig anzeigen (danach nur noch als Hash gespeichert)"""
    return render(
        request,
        "webhooks/secret.html",
        {"project": project, "w": w, "secret": raw, "hook_url": request.build_absolute_uri(w.url_path())},
    )


@login_required
@require_GET
def webhook_list(request, slug):
    project = get_project_or_404(request.user, slug, "edit")
    hooks = project.webhooks.select_related("template", "workflow").prefetch_related("deliveries")
    return render(
        request,
        "webhooks/list.html",
        {"project": project, "hooks": hooks, "base": request.build_absolute_uri("/")[:-1]},
    )


@login_required
@require_http_methods(["GET", "POST"])
def webhook_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "edit")
    w = get_object_or_404(Webhook, pk=pk, project=project) if pk else None
    form = WebhookForm(request.POST or None, instance=w, project=project)
    if request.method == "POST" and form.is_valid():
        obj = form.save(commit=False)
        obj.project = project
        raw = obj.new_secret() if not obj.pk else None
        obj.save()
        record(
            "webhook.create" if raw else "webhook.update",
            actor=request.user,
            project=project,
            target=obj.name,
            data={"kind": obj.kind, "target": obj.target_name(), "branch": obj.branch},
            request=request,
        )
        return _show_secret(request, project, obj, raw) if raw else redirect("webhooks:list", slug=slug)
    return render(request, "webhooks/edit.html", {"project": project, "form": form, "w": w})


@login_required
@require_POST
def webhook_rotate(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    w = get_object_or_404(Webhook, pk=pk, project=project)
    raw = w.new_secret()
    w.save(update_fields=["secret_hash"])
    record("webhook.rotate", actor=request.user, project=project, target=w.name, request=request)
    return _show_secret(request, project, w, raw)


@login_required
@require_POST
def webhook_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    w = get_object_or_404(Webhook, pk=pk, project=project)
    name = w.name
    w.delete()
    record("webhook.delete", actor=request.user, project=project, target=name, request=request)
    return redirect("webhooks:list", slug=slug)
