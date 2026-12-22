from asgiref.sync import sync_to_async
from django.contrib import messages
from django.contrib.auth import logout
from django.http import Http404, StreamingHttpResponse
from django.shortcuts import redirect, render
from django.utils.http import content_disposition_header
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_POST

from accounts.admin_views import admin_required
from audit.record import record
from backups import service
from systemconfig import runtime

CONFIRM_WORD = "WIEDERHERSTELLEN"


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
    from systemconfig.views import RECENT_LOGIN, recent_login

    rt = runtime.get()
    return render(
        request,
        "backups/list.html",
        {
            "backups": backups,
            "directory": directory,
            "error": error,
            "keep": rt.backup_keep,
            "auto": rt.beat_backup,
            "time": rt.backup_time,
            "form": GroupForm("backups"),
            "back": "backups",
            "recent": recent_login(request),
            "minutes": RECENT_LOGIN // 60,
        },
    )


@admin_required
@require_POST
def backup_create(request):
    try:
        info = service.create("manuell", user=request.user.get_username())
    except service.BackupError as exc:
        messages.error(request, str(exc))
        return redirect("backups:list")
    record(
        "backup.created",
        actor=request.user,
        target=info.name,
        data={"reason": "manuell", "size": info.size},
        request=request,
    )
    messages.success(request, _("Backup %(name)s erstellt") % {"name": info.name})
    return redirect("backups:list")


@never_cache
@admin_required
@require_GET
def backup_download(request, name):
    info = _info_or_404(name)
    record("backup.downloaded", actor=request.user, target=info.name, request=request)
    response = StreamingHttpResponse(FileChunks(info.path), content_type="application/octet-stream")
    response["Content-Disposition"] = content_disposition_header(True, info.name)
    response["Content-Length"] = str(info.size)
    return response


class FileChunks:
    """Datei in Stücken lesen, synchron (WSGI) und asynchron (ASGI), damit ASGI das Backup nicht ganz puffert"""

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
@require_POST
def backup_delete(request, name):
    info = _info_or_404(name)
    service.delete(info.name)
    record("backup.deleted", actor=request.user, target=info.name, request=request)
    messages.success(request, _("Backup %(name)s gelöscht") % {"name": info.name})
    return redirect("backups:list")


@never_cache
@admin_required
def backup_restore(request, name):
    info = _info_or_404(name)
    error = ""
    if request.method == "POST":
        if not request.user.check_password(request.POST.get("password", "")):
            error = _("Passwort falsch")
        elif request.POST.get("confirm", "").strip() != CONFIRM_WORD:
            error = _("Zur Bestätigung «%(word)s» eingeben") % {"word": CONFIRM_WORD}
        else:
            user = request.user
            try:
                service.restore(info, user=user.get_username())
            except service.BackupError as exc:
                error = str(exc)
            else:
                record("backup.restored", actor=user, target=info.name, request=request)
                # Sitzungen stammen aus dem eingespielten Stand: sauber neu anmelden
                logout(request)
                messages.success(
                    request, _("Backup %(name)s wiederhergestellt. Bitte neu anmelden") % {"name": info.name}
                )
                return redirect("login")
    return render(
        request, "backups/restore.html", {"b": info, "error": error, "confirm_word": CONFIRM_WORD}, status=200
    )
