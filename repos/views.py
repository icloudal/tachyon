from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import ProtectedError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.utils.translation import ngettext
from django.views.decorators.http import require_http_methods, require_POST

from audit.record import record
from projects.permissions import can, get_project_or_404
from repos.forms import RepositoryForm
from repos.git import GitError, ls_remote
from repos.models import Repository
from tachyon.text import in_use


@login_required
def repo_list(request, slug):
    project = get_project_or_404(request.user, slug, "view")
    return render(
        request,
        "repos/list.html",
        {
            "project": project,
            "repos": project.repositories.select_related("credential"),
            "may_edit": can(request.user, project, "edit"),
            "may_run": can(request.user, project, "run"),
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def repo_edit(request, slug, pk=None):
    project = get_project_or_404(request.user, slug, "edit")
    instance = get_object_or_404(Repository, pk=pk, project=project) if pk else None
    form = RepositoryForm(request.POST or None, instance=instance, project=project)
    if request.method == "POST" and form.is_valid():
        is_new = form.instance.pk is None
        obj = form.save(commit=False)
        if is_new:
            obj.created_by = request.user
        obj.save()
        record(
            "repository.create" if is_new else "repository.update",
            actor=request.user,
            project=project,
            target=obj.name,
            data={"url": obj.url, "branch": obj.branch},
            request=request,
        )
        return redirect("repos:list", slug=slug)
    return render(request, "repos/edit.html", {"project": project, "form": form})


@login_required
@require_POST
def repo_delete(request, slug, pk):
    project = get_project_or_404(request.user, slug, "edit")
    obj = get_object_or_404(Repository, pk=pk, project=project)
    name = obj.name
    try:
        obj.delete()
    except ProtectedError as exc:
        messages.error(request, in_use(name, exc))
        return redirect("repos:list", slug=slug)
    record("repository.delete", actor=request.user, project=project, target=name, request=request)
    return redirect("repos:list", slug=slug)


@login_required
@require_POST
def repo_test(request, slug, pk):
    project = get_project_or_404(request.user, slug, "run")
    repo = get_object_or_404(Repository, pk=pk, project=project)
    try:
        branches = ls_remote(repo)
        ok = repo.branch in branches
        msg = (
            ngettext("Connection successful, %(n)s branch", "Connection successful, %(n)s branches", len(branches))
            % {"n": len(branches)}
            if ok
            else _("Connection successful, but branch %(branch)s not found") % {"branch": repo.branch}
        )
    except GitError as exc:
        ok, msg = False, _("Connection failed: %(error)s") % {"error": exc}
    record("repository.test", actor=request.user, project=project, target=repo.name, data={"ok": ok}, request=request)
    repo.store_check(ok, msg)
    if request.headers.get("HX-Request"):
        return render(request, "repos/_status.html", {"r": repo, "project": project, "fresh": True})
    from django.contrib import messages

    (messages.success if ok else messages.error)(request, msg)
    return redirect("repos:list", slug=slug)


SNAPSHOT_SECONDS = 300


SECTION_VISIBLE = 6


def _sections(a) -> list[dict]:
    """Areas for the overview: title, icon and rows (text, sub, path, tone, n) each. Long lists show the first entries,
    the rest unfolds; texts are shortened instead of wrapped"""
    from repos.browse import CFG_OVERRIDDEN

    files = {p for p, _s in a.files}

    def first_file(d: str) -> str:
        for name in ("tasks/main.yml", "tasks/main.yaml", "meta/main.yml", "defaults/main.yml"):
            if f"{d}/{name}" in files:
                return f"{d}/{name}"
        return ""

    def section(key, title, icon, rows, empty=""):
        for row in rows:
            # Paths: the folder may be shortened, the file name always stays readable
            text = row.get("text", "")
            if "/" in text and " " not in text:
                row["dir"], row["base"] = text.rsplit("/", 1)[0] + "/", text.rsplit("/", 1)[1]
        if key == "search":
            return {"key": key, "title": title, "icon": icon, "rows": rows, "more": [], "count": 0, "empty": empty}
        return {"key": key, "title": title, "icon": icon, "rows": rows[:SECTION_VISIBLE],
                "more": rows[SECTION_VISIBLE:], "count": len(rows), "empty": empty}  # fmt: skip

    req_rows, seen = [], set()
    for req in a.requirements:
        for kind, names in ((_("Collection"), req["collections"]), (_("Role"), req["roles"])):
            for name in names:
                if (kind, name) not in seen:
                    seen.add((kind, name))
                    req_rows.append({"text": name, "sub": kind, "path": req["path"]})
    search = [{"label": _("Roles")}]
    search += [{"text": t, "n": i + 1} for i, t in enumerate([_("next to the playbook (roles/)"), *a.roles_search])]
    search += [{"label": _("Collections")}]
    search += [{"text": t, "n": i + 1} for i, t in enumerate(a.collections_search)]
    cfg_rows = [
        {"text": f"{k} = {v}", "path": "ansible.cfg", "tone": "warn" if k in CFG_OVERRIDDEN else ""}
        for k, v in a.cfg.get("settings", [])
    ]
    return [
        section("req", _("Dependencies"), "download", req_rows, _("no requirements.yml")),
        section(
            "roles",
            _("Roles in the repository"),
            "list",
            [{"text": r, "path": first_file(r)} for r in a.roles],
            _("none"),
        ),  # fmt: skip
        section(
            "cols",
            _("Collections in the repository"),
            "server",
            [{"text": c["name"], "sub": c["path"]} for c in a.collections],
            _("none"),
        ),  # fmt: skip
        section("inv", _("Inventories"), "server", [{"text": i, "path": i} for i in a.inventories], _("none")),
        section("vars", "group_vars / host_vars", "sliders", [{"text": d} for d in a.vars_dirs], _("none")),
        section("cfg", "ansible.cfg", "sliders", cfg_rows, _("no ansible.cfg in the top folder")),
        section("search", _("Search paths during the job"), "search", search),
        section("vault", _("Vault files"), "lock", [{"text": v, "path": v} for v in a.vault_files], _("none")),
    ]


def _line(request) -> int:
    """Line that is highlighted in the file preview; 0 without"""
    value = request.GET.get("line", "")
    return int(value) if value.isascii() and value.isdigit() and len(value) < 8 else 0


def _snapshot_key(repo) -> str:
    import hashlib

    raw = f"{repo.url}|{repo.branch}|{repo.submodules}|{repo.lfs}"
    return f"repo-snapshot:{repo.pk}:{hashlib.sha256(raw.encode()).hexdigest()[:24]}"


def snapshot_cached(repo):
    """State from the cache or None, without Git access"""
    from django.core.cache import cache

    return cache.get(_snapshot_key(repo))


def _snapshot(repo, refresh: bool):
    """State of the branch, cached for 5 minutes (the button "Reload" fetches it right away)"""
    from django.core.cache import cache

    from repos.git import snapshot

    key = _snapshot_key(repo)
    snap = None if refresh else cache.get(key)
    if snap is None:
        snap = snapshot(repo)
        cache.set(key, snap, SNAPSHOT_SECONDS)
    return snap


@login_required
@require_http_methods(["GET"])
def repo_browse(request, slug, pk):
    from repos.browse import analyze
    from runs import lint

    project = get_project_or_404(request.user, slug, "run")
    repo = get_object_or_404(Repository, pk=pk, project=project)
    error, analysis = "", None
    try:
        snap = _snapshot(repo, refresh=request.GET.get("reload") == "1")
        analysis = analyze(snap)
        repo.store_check(True, _("Connection successful"))
    except GitError as exc:
        error = str(exc)
        repo.store_check(False, _("Connection failed: %(error)s") % {"error": exc})
    return render(
        request,
        "repos/browse.html",
        {
            "project": project,
            "repo": repo,
            "a": analysis,
            "error": error,
            "file": request.GET.get("file", "") or (_readme(analysis) if analysis else ""),
            "line": _line(request),
            "lint": lint.grouped(repo),
            "lint_run": project.runs.filter(pk=(repo.lint_result or {}).get("run") or 0).first(),
            "lint_active": project.runs.filter(status__in=["queued", "running"], adhoc__lint=repo.pk).first(),
            "sections": _sections(analysis) if analysis else [],
            "a_playbooks": {p["path"] for p in analysis.playbooks} if analysis else set(),
            "a_roles": set(analysis.roles) if analysis else set(),
            "a_vault": set(analysis.vault_files) if analysis else set(),
            "a_inventories": set(analysis.inventories) if analysis else set(),
            # Folders with playbooks unfolded, so that they are visible right away
            "open_dirs": {
                "/".join(pb["path"].split("/")[:i])
                for pb in (analysis.playbooks if analysis else [])
                for i in range(1, pb["path"].count("/") + 1)
            },
        },
    )


def _readme(analysis) -> str:
    """README in the main folder, so that the preview does not start empty"""
    names = [path for path, *_rest in analysis.files if "/" not in path and path.lower().startswith("readme")]
    return min(names, key=lambda n: (not n.lower().endswith(".md"), len(n), n), default="")


@login_required
@require_http_methods(["GET"])
def repo_file(request, slug, pk):
    from django.http import Http404

    project = get_project_or_404(request.user, slug, "run")
    repo = get_object_or_404(Repository, pk=pk, project=project)
    path = request.GET.get("path", "")
    try:
        snap = _snapshot(repo, refresh=False)
    except GitError as exc:
        return render(request, "repos/_file.html", {"path": path, "error": str(exc)})
    sizes = dict(snap["files"])
    if path not in sizes:
        raise Http404
    text = snap["texts"].get(path)
    vault = bool(text and text.startswith("$ANSIBLE_VAULT;"))
    playbook = None
    if path.endswith((".yml", ".yaml")) and text and not vault:
        from repos.browse import analyze

        playbook = next((pb for pb in analyze(snap).playbooks if pb["path"] == path), None)
    return render(
        request,
        "repos/_file.html",
        {
            "path": path,
            "size": sizes[path],
            "text": None if vault else text,
            "vault": vault,
            "lines": len((text or "").splitlines()),
            "hit": _line(request),
            "playbook": playbook,
        },
    )
