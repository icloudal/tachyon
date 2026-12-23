from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_http_methods, require_POST

from audit.record import record
from dashboards import alerts
from notifications import service
from notifications.forms import ChannelForm
from notifications.models import Channel
from projects.permissions import can, get_project_or_404


def _audit_data(c: Channel) -> dict:
    # Nie die Webhook-URL: sie ist ein Geheimnis
    return {
        "kind": c.kind,
        "recipients": c.recipients if c.kind == Channel.Kind.EMAIL else "",
        "events": [e for e, on in (("failed", c.on_failure), ("drift", c.on_drift), ("success", c.on_success)) if on],
        "enabled": c.enabled,
    }


def _initial_language(request) -> str:
    codes = {c for c, _name in settings.LANGUAGES}
    lang = (getattr(request, "LANGUAGE_CODE", "") or "").lower()
    return lang if lang in codes else settings.LANGUAGE_CODE


@login_required
def channel_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    return render(
        request,
        "notifications/list.html",
        {
            "project": project,
            "channels": project.channels.all(),
            "alerts": alerts.rows(project),
            "may_edit": can(request.user, project, "edit"),
            "smtp_ready": bool(settings.EMAIL_HOST),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def channel_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "edit")
    instance = get_object_or_404(Channel, pk=pk, project=project) if pk else None
    initial = None if instance else {"language": _initial_language(request)}
    form = ChannelForm(
        request.POST or None, instance=instance, project=project, initial=initial, admin=request.user.is_superuser
    )
    if request.method == "POST" and form.is_valid():
        is_new = form.instance.pk is None
        obj = form.save(commit=False)
        if is_new:
            obj.created_by = request.user
        obj.save()
        record(
            "notification.create" if is_new else "notification.update",
            actor=request.user,
            project=project,
            target=obj.name,
            data=_audit_data(obj),
            request=request,
        )
        return redirect("notifications:list", slug=slug)
    return render(request, "notifications/edit.html", {"project": project, "form": form})


@login_required
@require_POST
def channel_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    obj = get_object_or_404(Channel, pk=pk, project=project)
    name = obj.name
    obj.delete()
    record("notification.delete", actor=request.user, project=project, target=name, request=request)
    return redirect("notifications:list", slug=slug)


@login_required
@require_POST
def channel_test(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    obj = get_object_or_404(Channel, pk=pk, project=project)
    ok = service.deliver(obj, service.test_message(obj))
    obj.refresh_from_db()
    record(
        "notification.test",
        actor=request.user,
        project=project,
        target=obj.name,
        data={"ok": ok, "error": obj.last_error},
        request=request,
    )
    if ok:
        messages.success(request, _("Testnachricht an «%(name)s» gesendet") % {"name": obj.name})
    else:
        messages.error(request, _("Senden fehlgeschlagen: %(err)s") % {"err": obj.last_error})
    return redirect("notifications:list", slug=slug)
