"""Welche Hosts stehen in den Inventories? Namen werden gespeichert, damit Zähler ohne Git auskommen

Statische Inventories sind beim Speichern bekannt, Dateien aus einem Repository liest ein Task alle 30 Minuten.
Dynamische und kombinierte kennt erst der Job: dort zählen die Hosts, auf denen in den letzten 30 Tagen ein Job lief."""

import logging
from datetime import timedelta

from django.core.cache import cache
from django.db.models import Q
from django.utils import timezone

from inventories.models import Inventory
from inventories.parse import InventoryError, parse_static
from repos.git import GitError

log = logging.getLogger(__name__)
FIXED = (Inventory.Kind.STATIC, Inventory.Kind.REPO)
DAYS = 30


def read(inv, snapshot) -> list[str] | None:
    """Hostnamen einer Datei, None wenn sie sich nicht lesen lässt"""
    content, fmt = inv.content, inv.fmt
    try:
        if inv.kind == Inventory.Kind.REPO:
            content = snapshot(inv.repository)["texts"].get(inv.path, "")
            fmt = "yaml" if inv.path.endswith((".yml", ".yaml")) else "ini"
        return sorted(parse_static(content, fmt).hosts)
    except (InventoryError, GitError) as exc:
        log.info("Inventory %s nicht gelesen: %s", inv.pk, exc)
        return None


def refresh() -> int:
    """Alle Inventories nachführen, die sich ohne Job lesen lassen. Nicht erreichbar: der letzte Stand bleibt"""
    from repos.views import _snapshot

    snaps, failed, n = {}, set(), 0

    def snapshot(repo):
        if repo.pk in failed:
            raise GitError("nicht erreichbar")
        if repo.pk not in snaps:
            try:
                snaps[repo.pk] = _snapshot(repo, refresh=True)
            except GitError:
                failed.add(repo.pk)
                raise
        return snaps[repo.pk]

    todo = Q(kind=Inventory.Kind.REPO) | Q(kind=Inventory.Kind.STATIC, host_names__isnull=True)
    for inv in Inventory.objects.filter(todo).select_related("repository"):
        names = read(inv, snapshot)
        if names is not None and names != inv.host_names:
            Inventory.objects.filter(pk=inv.pk).update(host_names=names)
            n += 1
    return n


def hosts(projects) -> dict[int, set[str]]:
    """Pro Projekt die Hosts, die heute in seinen Inventories stehen"""
    from hosts.models import HostResult

    found: dict[int, set[str]] = {}
    unread, open_ = False, []
    for pk, project, kind, names in Inventory.objects.filter(project__in=projects).values_list(
        "pk", "project_id", "kind", "host_names"
    ):
        found.setdefault(project, set()).update(names or [])
        if names is None:
            open_.append(pk)
            unread = unread or kind in FIXED
    if open_:
        since = timezone.now() - timedelta(days=DAYS)
        rows = HostResult.objects.filter(run__inventory__in=open_, finished_at__gte=since).order_by()
        for project, host in rows.values_list("project_id", "host").distinct():
            found.setdefault(project, set()).add(host)
    if unread and cache.add("inventories-hosts-asked", 1, 600):
        from inventories.tasks import refresh_hosts

        refresh_hosts.delay()
    return found
