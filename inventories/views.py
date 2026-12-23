import subprocess

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from audit.record import record
from inventories import keyscan
from inventories.forms import InventoryForm
from inventories.models import Inventory
from inventories.parse import InventoryError, parse_saved
from inventories.repo_source import load_repo_inventory
from projects.permissions import can, get_project_or_404
from tachyon.text import in_use


@login_required
def inventory_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    return render(
        request,
        "inventories/list.html",
        {
            "project": project,
            "inventories": project.inventories.select_related("repository"),
            "may_edit": can(request.user, project, "edit"),
        },
    )


@login_required
def inventory_detail(request, slug, pk):
    project = get_project_or_404(request.user, slug, "view")
    inv = get_object_or_404(Inventory, pk=pk, project=project)
    tree, error = None, None
    if inv.kind == Inventory.Kind.STATIC:
        try:
            tree = parse_saved(inv.content, inv.fmt)
        except InventoryError as exc:
            error = str(exc)
    return render(
        request,
        "inventories/detail.html",
        {
            "project": project,
            "inv": inv,
            "tree": tree,
            "sources": list(inv.sources.order_by("name")) if inv.kind == Inventory.Kind.COMBINED else [],
            "error": error,
            "groups": sorted(tree.groups.values(), key=lambda g: (g.name != "all", g.name)) if tree else [],
            "may_edit": can(request.user, project, "edit"),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def inventory_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "edit")
    instance = get_object_or_404(Inventory, pk=pk, project=project) if pk else None
    form = InventoryForm(request.POST or None, instance=instance, project=project)
    if request.method == "POST" and form.is_valid():
        is_new = form.instance.pk is None
        obj = form.save()
        record(
            "inventory.create" if is_new else "inventory.update",
            actor=request.user,
            project=project,
            target=obj.name,
            data={"kind": obj.kind, "hosts": obj.host_count},
            request=request,
        )
        return redirect("inventories:detail", slug=slug, pk=obj.pk)
    from inventories.dynamic import EXAMPLES

    return render(request, "inventories/edit.html", {"project": project, "form": form, "plugin_examples": EXAMPLES})


@login_required
@require_GET
def inventory_files(request, slug):
    """Inventory-Dateien des gewählten Repositorys als Vorschläge für den Pfad (htmx)"""
    from repos.browse import analyze
    from repos.git import GitError
    from repos.models import Repository
    from repos.views import _snapshot

    project = get_project_or_404(request.user, slug, "edit")
    pk, files = request.GET.get("repository", ""), []
    repo = Repository.objects.filter(pk=int(pk), project=project).first() if pk.isdecimal() and len(pk) < 19 else None
    if repo:
        try:
            files = analyze(_snapshot(repo, refresh=False)).inventories
        except GitError:
            files = []  # Vorschläge sind freiwillig, den Fehler zeigt das Speichern
    return render(request, "inventories/_files.html", {"files": files})


@login_required
@require_POST
def inventory_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    obj = get_object_or_404(Inventory, pk=pk, project=project)
    name = obj.name
    try:
        obj.delete()
    except ProtectedError as exc:
        messages.error(request, in_use(name, exc))
        return redirect("inventories:list", slug=slug)
    record("inventory.delete", actor=request.user, project=project, target=name, request=request)
    return redirect("inventories:list", slug=slug)


def _keyscan_key(inv) -> str:
    return f"keyscan:{inv.pk}"


@login_required
@require_POST
def inventory_keyscan(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    inv = get_object_or_404(Inventory, pk=pk, project=project)
    if inv.kind == Inventory.Kind.COMBINED:
        messages.error(request, _("Host-Keys bitte in den einzelnen Quellen scannen"))
        return redirect("inventories:detail", slug=slug, pk=inv.pk)
    if inv.kind == Inventory.Kind.PLUGIN:
        messages.error(request, _("Bei dynamischen Inventories die Host-Keys bitte unter «Bearbeiten» eintragen"))
        return redirect("inventories:detail", slug=slug, pk=inv.pk)
    try:
        tree = parse_saved(inv.content, inv.fmt) if inv.kind == Inventory.Kind.STATIC else load_repo_inventory(inv)
        found = keyscan.strongest(keyscan.scan(tree.targets))
    except (InventoryError, keyscan.KeyscanError) as exc:
        messages.error(request, str(exc))
        return redirect("inventories:detail", slug=slug, pk=inv.pk)
    except subprocess.TimeoutExpired:
        messages.error(request, _("Timeout beim Scannen der SSH-Host-Keys"))
        return redirect("inventories:detail", slug=slug, pk=inv.pk)
    request.session[_keyscan_key(inv)] = [f.line for f in found]
    reached = {f.host for f in found}
    missing = [(h, *tree.targets.get(h, (h, 22))) for h in tree.hosts if h not in reached]
    hosts: dict[str, dict] = {}
    for f in found:
        f.status = keyscan.classify(inv.ssh_known_hosts, f)
        entry = hosts.setdefault(f.host, {"name": f.host, "address": f.line.split()[0], "keys": []})
        entry["keys"].append(f)
    for entry in hosts.values():
        states = {k.status for k in entry["keys"]}
        entry["status"] = "changed" if "changed" in states else "new" if "new" in states else "known"
        entry["extra"] = sum(keyscan.other_entries(inv.ssh_known_hosts, k) for k in entry["keys"])
    groups = list(hosts.values())
    return render(
        request,
        "inventories/keyscan.html",
        {
            "project": project,
            "inv": inv,
            "found": found,
            "hosts": groups,
            "missing": missing,
            "total": len(groups) + len(missing),
            "changed": sum(1 for g in groups if g["status"] == "changed"),
            "new": sum(1 for f in found if f.status == "new"),
        },
    )


@login_required
@require_POST
def inventory_keyscan_apply(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    inv = get_object_or_404(Inventory, pk=pk, project=project)
    lines = request.session.pop(_keyscan_key(inv), None)
    if not lines:
        messages.error(request, _("Keine gescannten Host-Keys vorhanden, bitte erneut scannen"))
        return redirect("inventories:detail", slug=slug, pk=inv.pk)
    if request.POST.get("auswahl") == "1":
        # Nur die angehakten Hosts übernehmen
        chosen = set(request.POST.getlist("host"))
        lines = [ln for ln in lines if ln.split()[0] in chosen]
        if not lines:
            messages.error(request, _("Kein Host ausgewählt, nichts übernommen. Bitte erneut scannen"))
            return redirect("inventories:detail", slug=slug, pk=inv.pk)
    inv.ssh_known_hosts = keyscan.merge(inv.ssh_known_hosts, lines)
    inv.save(update_fields=["ssh_known_hosts"])
    added = len(lines)
    record(
        "inventory.host_keys",
        actor=request.user,
        project=project,
        target=inv.name,
        data={"added": added},
        request=request,
    )
    messages.success(
        request, ngettext("%(n)s SSH-Host-Key übernommen", "%(n)s SSH-Host-Keys übernommen", added) % {"n": added}
    )
    return redirect("inventories:detail", slug=slug, pk=inv.pk)
