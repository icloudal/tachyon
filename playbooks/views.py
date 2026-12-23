from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import OuterRef, Subquery
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from audit.record import record
from playbooks.forms import TemplateForm
from playbooks.models import Template
from projects.permissions import can, get_project_or_404
from repos.git import GitError
from repos.models import Repository
from runs.models import Run


@login_required
def template_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    last = Run.objects.filter(template=OuterRef("pk")).order_by("-pk").values("pk")[:1]
    templates = list(project.templates.select_related("repository", "inventory").annotate(last_run_id=Subquery(last)))
    labels = sorted({x for t in templates for x in t.label_list()})
    label = request.GET.get("label", "")
    if label:
        templates = [t for t in templates if label in t.label_list()]
    runs = Run.objects.only("pk", "status", "mode", "created_at").in_bulk([t.last_run_id for t in templates])
    for t in templates:
        t.last_run = runs.get(t.last_run_id)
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
@require_GET
def template_export(request, slug):
    """Alle Job-Templates des Projekts (oder eines Labels) als Datei, ohne Geheimnisse"""
    from playbooks import transfer

    project = get_project_or_404(request.user, slug, "edit")
    templates = project.templates.all()
    if label := request.GET.get("label", ""):
        templates = templates.filter(pk__in=[t.pk for t in templates if label in t.label_list()])
    record("template.export", actor=request.user, project=project, data={"count": templates.count()}, request=request)
    return transfer.export(project, templates)


@login_required
@require_POST
def template_import(request, slug):
    """Zuerst zeigen, was geschieht. Gespeichert wird erst beim zweiten Absenden, und nur das Angekreuzte"""
    from playbooks import transfer

    project = get_project_or_404(request.user, slug, "edit")
    upload = request.FILES.get("file")
    try:
        if upload is not None:
            if upload.size > transfer.MAX_BYTES:
                raise ValidationError(_("Die Datei ist zu gross (höchstens 1 MB)"))
            text = upload.read().decode("utf-8-sig")
        else:
            text = request.POST.get("data", "")
        items = transfer.check(project, transfer.parse(text))
    except UnicodeDecodeError:
        messages.error(request, _("Die Datei ist kein gültiges JSON"))
        return redirect("playbooks:list", slug=slug)
    except ValidationError as exc:
        messages.error(request, " ".join(exc.messages))
        return redirect("playbooks:list", slug=slug)
    if request.POST.get("save") != "1":
        context = {"project": project, "items": items, "data": text, "ready": sum(not i.errors for i in items)}
        return render(request, "playbooks/import.html", context)
    chosen = set(request.POST.getlist("pick"))
    done = [i for i in items if str(i.index) in chosen and not i.errors]
    with transaction.atomic():
        for item in done:
            obj = item.form.save(commit=False)
            if not item.exists:
                obj.created_by = request.user
            obj.save()
            item.form.save_m2m()
            record(
                "template.import",
                actor=request.user,
                project=project,
                target=obj.name,
                data={"updated": item.exists},
                request=request,
            )
    text = ngettext("%(n)s Job-Template geladen", "%(n)s Job-Templates geladen", len(done)) % {"n": len(done)}
    (messages.success if done else messages.warning)(request, text if done else _("Nichts ausgewählt"))
    return redirect("playbooks:list", slug=slug)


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
    copy.callback_uid, copy.callback_key_hash = None, ""  # jede Kopie braucht eine eigene Adresse und Schlüssel
    copy.save()
    copy.extra_credentials.set(src.extra_credentials.all())
    copy.extra_ssh_credentials.set(src.extra_ssh_credentials.all())
    record(
        "template.copy",
        actor=request.user,
        project=project,
        target=copy.name,
        data={"source": src.name},
        request=request,
    )
    return redirect("playbooks:edit", slug=slug, pk=copy.pk)


def _repo_values(project, repo, inv_id: str, refresh: bool = False) -> dict:
    """Werte für templates/playbooks/_roles.html"""
    from inventories.models import Inventory
    from repos.options import inventory_patterns, template_options
    from repos.views import _snapshot

    error, opts = (
        "",
        {"playbooks": [], "systems": {}, "roles": {}, "tags": [], "targets": [], "missing": 0, "commit": ""},
    )
    try:
        opts = template_options(_snapshot(repo, refresh=refresh))
    except GitError as exc:
        error = str(exc)
    inv = None
    if inv_id.isdigit():
        inv = Inventory.objects.filter(pk=int(inv_id), project=project).first()
    patterns = inventory_patterns(inv, lambda r: _snapshot(r, refresh=False)) if inv else []
    tasks = sorted({t for files in opts["roles"].values() for t in files})
    return {
        "repo": repo,
        "systems": opts["systems"],
        "roles": opts["roles"],
        "tasks": tasks,
        "playbooks": opts["playbooks"],
        "tags": opts["tags"],
        "targets": opts["targets"],
        "missing": opts["missing"],
        "commit": opts["commit"],
        "inv": inv,
        "patterns": patterns,
        "error": error,
    }


def _known_values(project, instance) -> dict | None:
    """Werte gleich mitliefern, wenn das Repository schon gelesen ist. So springt das Formular beim Laden nicht"""
    from repos.views import snapshot_cached

    if instance is None or not instance.repository_id or snapshot_cached(instance.repository) is None:
        return None
    inv = instance.inventory
    # Inventory aus einem Repository, das noch nicht gelesen ist: nicht hier auf Git warten
    if inv and inv.repository_id and snapshot_cached(inv.repository) is None:
        return None
    return _repo_values(project, instance.repository, str(inv.pk) if inv else "")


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
        form.save_m2m()  # Mehrfachauswahl: weitere SSH-Keys und Credentials eigener Typen
        record(
            "template.create" if is_new else "template.update",
            actor=request.user,
            project=project,
            target=obj.name,
            data={"kind": obj.kind, "target": obj.target_label},
            request=request,
        )
        return redirect("playbooks:list", slug=slug)
    known = _known_values(project, instance) if request.method == "GET" else None
    return render(request, "playbooks/edit.html", {"project": project, "form": form, "known": known})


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
    """Auswahlwerte aus dem gewählten Repository (Playbooks, Rollen, Task-Dateien, Tags) und Gruppen/Hosts
    des gewählten Inventories (htmx). Lädt automatisch, sobald Repository oder Inventory wechseln"""
    project = get_project_or_404(request.user, slug, "edit")
    if not request.GET.get("repository"):
        return render(request, "playbooks/_roles.html", {"project": project})
    try:
        repo_id = int(request.GET.get("repository", ""))
    except ValueError:
        raise Http404 from None
    repo = get_object_or_404(Repository, pk=repo_id, project=project)
    values = _repo_values(project, repo, request.GET.get("inventory", ""), refresh=request.GET.get("neu") == "1")
    return render(request, "playbooks/_roles.html", {"project": project, **values})


@login_required
@require_POST
def template_callback(request, slug, pk):
    """Provisioning-Callback einschalten, neuen Schlüssel erzeugen oder ausschalten"""
    project = get_project_or_404(request.user, slug, "edit")
    t = get_object_or_404(Template, pk=pk, project=project)
    action = request.POST.get("action")
    if action == "disable":
        t.callback_key_hash = ""
        t.save(update_fields=["callback_key_hash"])
        record("template.callback_disable", actor=request.user, project=project, target=t.name, request=request)
        return redirect("playbooks:edit", slug=slug, pk=pk)
    if action not in ("enable", "rotate"):
        raise Http404
    raw = t.new_callback_key()
    t.save(update_fields=["callback_uid", "callback_key_hash"])
    record("template.callback_key", actor=request.user, project=project, target=t.name, request=request)
    url = request.build_absolute_uri(reverse("callback", args=[t.callback_uid]))
    return render(request, "playbooks/callback.html", {"project": project, "t": t, "key": raw, "callback_url": url})
