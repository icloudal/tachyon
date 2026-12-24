from asgiref.sync import sync_to_async
from django.contrib import messages
from django.contrib.auth import logout
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import content_disposition_header
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from accounts.admin_views import admin_required
from accounts.fresh import fresh_login, lock, recent_login
from audit.record import record
from backups import offsite, remote, service
from backups.forms import BackupTargetForm
from backups.models import BackupStatus, BackupTarget

CONFIRM_WORD = "RESTORE"


def _info_or_404(name: str) -> service.BackupInfo:
    try:
        return service.get(name)
    except service.BackupError as exc:
        raise Http404 from exc


@never_cache
@admin_required
@require_GET
def backup_list(request):
    error = ""
    try:
        backups = service.list_backups()
        directory = str(service.backup_dir())
    except service.BackupError as exc:
        backups, directory, error = [], "", str(exc)

    from systemconfig.forms import GroupForm

    targets = list(BackupTarget.objects.all())
    newest = backups[0].name if backups else ""
    for t in targets:
        t.current = bool(t.last_backup) and t.last_backup >= newest
        t.left_out = bool(newest) and t.skipped == newest
    return render(
        request,
        "backups/list.html",
        {
            "backups": backups,
            "directory": directory,
            "error": error,
            "form": GroupForm("backups", editable=recent_login(request)),
            "back": "backups",
            "targets": targets,
            "active": [t for t in targets if t.enabled],
            "failed": BackupStatus.load().last_error,
        },
    )


@admin_required
@require_POST
def backup_create(request):
    try:
        info = service.create("manual", user=request.user.get_username())
    except service.BackupError as exc:
        messages.error(request, str(exc))
        return redirect("backups:list")
    record(
        "backup.created",
        actor=request.user,
        target=info.name,
        data={"reason": "manual", "size": info.size},
        request=request,
    )
    messages.success(request, _("Backup %(name)s created") % {"name": info.name})
    only = set(request.POST.getlist("to")) if "choose" in request.POST else None
    _report(request, offsite.copy_all(info, only))
    return redirect("backups:list")


def _report(request, results) -> None:
    for t, ok in results:
        t.refresh_from_db()
        if ok:
            messages.success(request, _("Copied to “%(name)s”") % {"name": t.name})
        else:
            messages.error(request, _("Not copied to “%(name)s”: %(err)s") % {"name": t.name, "err": t.last_error})


@never_cache
@admin_required
@fresh_login("backups:list", always=True)
@require_GET
def backup_download(request, name):
    info = _info_or_404(name)
    record("backup.downloaded", actor=request.user, target=info.name, request=request)
    response = StreamingHttpResponse(FileChunks(info.path), content_type="application/octet-stream")
    response["Content-Disposition"] = content_disposition_header(True, info.name)
    response["Content-Length"] = str(info.size)
    return response


class FileChunks:
    """Read a file in chunks, sync (WSGI) and async (ASGI), so that ASGI does not buffer the whole backup"""

    CHUNK = 256 * 1024

    def __init__(self, path):
        self.path = path

    def __iter__(self):
        with open(self.path, "rb") as f:
            while chunk := f.read(self.CHUNK):
                yield chunk

    async def __aiter__(self):
        f = await sync_to_async(open)(self.path, "rb")
        try:
            while chunk := await sync_to_async(f.read)(self.CHUNK):
                yield chunk
        finally:
            await sync_to_async(f.close)()


@admin_required
@fresh_login("backups:list")
@require_POST
def backup_delete(request, name):
    info = _info_or_404(name)
    service.delete(info.name)
    record("backup.deleted", actor=request.user, target=info.name, request=request)
    messages.success(request, _("Backup %(name)s deleted") % {"name": info.name})
    return redirect("backups:list")


@never_cache
@admin_required
def backup_restore(request, name):
    info = _info_or_404(name)
    error = ""
    if request.method == "POST":
        if not request.user.check_password(request.POST.get("password", "")):
            error = _("Wrong password")
        elif request.POST.get("confirm", "").strip() != CONFIRM_WORD:
            error = _("Type “%(word)s” to confirm") % {"word": CONFIRM_WORD}
        else:
            user = request.user
            try:
                service.restore(info, user=user.get_username())
            except service.BackupError as exc:
                error = str(exc)
            else:
                record("backup.restored", actor=user, target=info.name, request=request)
                # Sessions come from the restored state: sign in again cleanly
                logout(request)
                messages.success(request, _("Backup %(name)s restored. Please sign in again") % {"name": info.name})
                return redirect("login")
    return render(
        request, "backups/restore.html", {"b": info, "error": error, "confirm_word": CONFIRM_WORD}, status=200
    )


def _check(request, t: BackupTarget) -> None:
    try:
        note = remote.check(t)
    except remote.TargetError as exc:
        BackupTarget.objects.filter(pk=t.pk).update(last_error=str(exc)[:500])
        messages.error(request, _("Connection to “%(name)s” failed: %(err)s") % {"name": t.name, "err": exc})
        return
    BackupTarget.objects.filter(pk=t.pk).update(last_error="", last_note=note, alerted_at=None)
    messages.success(request, _("Connection to “%(name)s” works") % {"name": t.name})
    if note:
        messages.warning(request, note)


@never_cache
@admin_required
@fresh_login("backups:list")
@require_http_methods(["GET", "POST"])
def target_edit(request, pk=None):
    instance = get_object_or_404(BackupTarget, pk=pk) if pk else None
    form = BackupTargetForm(request.POST or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        t = form.save(commit=False)
        if pk is None:
            t.created_by = request.user
        t.save()
        record(
            "backuptarget.update" if pk else "backuptarget.create",
            actor=request.user,
            target=t.name,
            data={"kind": t.kind, "place": t.place, "secret_changed": bool(form.cleaned_data.get("secret"))},
            request=request,
        )
        if form.fetched_key:
            messages.warning(
                request,
                _("SSH host key saved, please compare it with the server: %(fp)s")
                % {"fp": remote.fingerprint(t.host_key)},
            )
        _check(request, t)
        return redirect("backups:list")
    lock(request, form)
    context = {"form": form, "fingerprint": remote.fingerprint(instance.host_key) if instance else ""}
    return render(request, "backups/target.html", context)


@admin_required
@fresh_login("backups:list")
@require_POST
def target_delete(request, pk):
    t = get_object_or_404(BackupTarget, pk=pk)
    t.delete()
    record("backuptarget.delete", actor=request.user, target=t.name, request=request)
    return redirect("backups:list")


@admin_required
@require_POST
def target_check(request, pk):
    _check(request, get_object_or_404(BackupTarget, pk=pk))
    return redirect("backups:list")


@admin_required
@require_POST
def target_copy(request, pk):
    """Copy the latest backup now"""
    t = get_object_or_404(BackupTarget, pk=pk)
    backups = service.list_backups()
    if backups:
        again, ok = t.last_backup == backups[0].name, offsite.copy(t, backups[0])
        if again and ok:
            messages.info(
                request,
                _("The newest backup was already on “%(name)s” and was replaced. Use “Create backup” for a new one")
                % {"name": t.name},
            )
        else:
            _report(request, [(t, ok)])
    else:
        messages.error(request, _("No backups yet"))
    return redirect("backups:list")


@never_cache
@admin_required
@require_GET
def target_files(request, pk):
    t = get_object_or_404(BackupTarget, pk=pk)
    files, error = {}, ""
    try:
        with remote.connect(t) as client:
            files = remote.backups_on(client)
    except remote.TargetError as exc:
        error = str(exc)
    here = {b.name for b in service.list_backups()}
    rows = [{"name": n, "size": s, "here": n in here} for n, s in files.items()]
    return render(request, "backups/target_files.html", {"t": t, "files": rows, "error": error})


@admin_required
@require_POST
def target_fetch(request, pk, name):
    t = get_object_or_404(BackupTarget, pk=pk)
    try:
        info = offsite.fetch(t, name)
    except service.BackupError as exc:
        messages.error(request, str(exc))
        return redirect("backups:target_files", pk=pk)
    record("backup.fetched", actor=request.user, target=info.name, data={"from": t.name}, request=request)
    messages.success(request, _("Backup %(name)s fetched") % {"name": info.name})
    return redirect("backups:restore", name=info.name)
