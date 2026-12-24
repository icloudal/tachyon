"""Which hosts are in the inventories? Names are stored, so that counters work without Git

Static inventories are known when saved, files from a repository are read by a task every 30 minutes. Dynamic and
combined ones are only known by the job: there the hosts count on which a job ran in the last 30 days."""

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
    """Host names of a file, None if it cannot be read"""
    content, fmt = inv.content, inv.fmt
    try:
        if inv.kind == Inventory.Kind.REPO:
            content = snapshot(inv.repository)["texts"].get(inv.path, "")
            fmt = "yaml" if inv.path.endswith((".yml", ".yaml")) else "ini"
        return sorted(parse_static(content, fmt).hosts)
    except (InventoryError, GitError) as exc:
        log.info("Inventory %s not read: %s", inv.pk, exc)
        return None


def refresh() -> int:
    """Update all inventories that can be read without a job. Unreachable: the last state stays"""
    from repos.views import _snapshot

    snaps, failed, n = {}, set(), 0

    def snapshot(repo):
        if repo.pk in failed:
            raise GitError("unreachable")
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
    """Per project the hosts that are in its inventories today"""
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
