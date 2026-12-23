"""Globale Suche über alle Projekte, die die Person sehen darf

Durchsucht nur Namen und Kennungen, nie Inhalte (Variablen, Inventories, Ausgaben) und nie Secrets
"""

from dataclasses import dataclass

from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from projects.permissions import can, visible_projects

MIN_LENGTH = 2
PER_GROUP = 8


@dataclass
class Hit:
    title: str
    detail: str
    url: str
    project: str
    start: str = ""


def _edit_or_list(user, project, edit_name: str, list_name: str, pk) -> str:
    if can(user, project, "edit"):
        return reverse(edit_name, args=[project.slug, pk])
    return reverse(list_name, args=[project.slug])


def search(user, query: str) -> list[tuple[str, str, list[Hit], bool]]:
    """[(Gruppe, Symbol, Treffer, mehr vorhanden)] in fester Reihenfolge; leere Gruppen fehlen"""
    from urllib.parse import urlencode

    from environments.models import Environment
    from hosts.models import HostResult
    from inventories.models import Inventory
    from playbooks.models import Template
    from repos.models import Repository
    from runs.models import Run
    from workflows.models import Workflow

    q = (query or "").strip()[:100]
    if len(q) < MIN_LENGTH and not q.lstrip("#").isdigit():
        return []
    projects = list(visible_projects(user))
    if not projects:
        return []
    by_pk = {p.pk: p for p in projects}
    groups = []

    def add(title, icon, rows, make):
        rows = list(rows[: PER_GROUP + 1])
        hits = [make(r) for r in rows[:PER_GROUP]]
        if hits:
            groups.append((title, icon, hits, len(rows) > PER_GROUP))

    if q.lstrip("#").isdigit():
        add(
            _("Jobs"),
            "play",
            Run.objects.filter(pk=int(q.lstrip("#")), project__in=projects),
            lambda r: Hit(
                f"#{r.pk} {r.template_name}",
                r.get_status_display(),
                reverse("runs:detail", args=[by_pk[r.project_id].slug, r.pk]),
                by_pk[r.project_id].name,
            ),
        )
    add(
        _("Projekte"),
        "folder",
        visible_projects(user).filter(name__icontains=q).order_by("name"),
        lambda p: Hit(p.name, p.slug, reverse("projects:detail", args=[p.slug]), ""),
    )
    add(
        _("Job-Templates"),
        "doc",
        Template.objects.filter(project__in=projects, name__icontains=q).order_by("name"),
        lambda t: Hit(
            t.name,
            t.playbook or t.role_path,
            _edit_or_list(user, by_pk[t.project_id], "playbooks:edit", "playbooks:list", t.pk),
            by_pk[t.project_id].name,
            reverse("runs:launch", args=[by_pk[t.project_id].slug, t.pk])
            if can(user, by_pk[t.project_id], "run")
            else "",
        ),
    )
    add(
        _("Workflows"),
        "list",
        Workflow.objects.filter(project__in=projects, name__icontains=q).order_by("name"),
        lambda w: Hit(
            w.name,
            "",
            _edit_or_list(user, by_pk[w.project_id], "workflows:edit", "workflows:list", w.pk),
            by_pk[w.project_id].name,
        ),
    )
    add(
        _("Hosts"),
        "monitor",
        HostResult.objects.filter(project__in=projects, host__icontains=q)
        .order_by("host", "project_id")
        .values_list("host", "project_id")
        .distinct(),
        lambda h: Hit(
            h[0],
            "",
            reverse("hosts:detail", args=[by_pk[h[1]].slug]) + "?" + urlencode({"name": h[0]}),
            by_pk[h[1]].name,
        ),
    )
    add(
        _("Inventories"),
        "server",
        Inventory.objects.filter(project__in=projects, name__icontains=q).order_by("name"),
        lambda i: Hit(
            i.name,
            i.get_kind_display(),
            reverse("inventories:detail", args=[by_pk[i.project_id].slug, i.pk]),
            by_pk[i.project_id].name,
        ),
    )
    add(
        _("Repositories"),
        "git",
        Repository.objects.filter(project__in=projects, name__icontains=q).order_by("name"),
        lambda r: Hit(
            r.name,
            r.branch,
            _edit_or_list(user, by_pk[r.project_id], "repos:edit", "repos:list", r.pk),
            by_pk[r.project_id].name,
        ),
    )
    add(
        _("Environments"),
        "sliders",
        Environment.objects.filter(project__in=projects, name__icontains=q).order_by("name"),
        lambda e: Hit(
            e.name,
            "",
            _edit_or_list(user, by_pk[e.project_id], "environments:edit", "environments:list", e.pk),
            by_pk[e.project_id].name,
        ),
    )
    return groups
