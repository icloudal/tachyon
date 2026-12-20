"""Live-Ausgabe eines Jobs per WebSocket

Der Browser bekommt neue Zeilen, sobald sie in der Datenbank stehen (geprüft alle 0,5 s), statt selbst jede
Sekunde zu fragen. Fällt die Verbindung weg, nutzt die Seite wieder das bisherige Polling. Gleiche Rechte wie die
Seite: angemeldet, zweiter Faktor erledigt, Projekt sichtbar
"""

import asyncio
import time

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncJsonWebsocketConsumer
from django.conf import settings

POLL_SECONDS = 0.5
RECHECK_SECONDS = 30
MAX_SECONDS = 12 * 3600
BATCH = 500
CLOSE_FORBIDDEN = 4403


def _allowed(user, session, slug: str, pk: int):
    """Run oder None, wenn die Person ihn nicht sehen darf"""
    from mfa import service
    from projects.models import Project
    from projects.permissions import can
    from runs.models import Run

    if not getattr(user, "is_authenticated", False) or not user.is_active:
        return None
    if session.get("mfa_codes"):
        return None
    if settings.TACHYON_MFA_REQUIRED and session.get("auth_via") != "oidc" and not service.has_factor(user):
        return None
    project = Project.objects.filter(slug=slug).first()
    if project is None or not can(user, project, "view"):
        return None
    return Run.objects.filter(pk=pk, project=project).first()


def _batch(run_id: int, after: int):
    from runs.models import Run, RunLine
    from ui.templatetags.ui import line_class

    run = Run.objects.only("status", "line_count").get(pk=run_id)
    rows = list(RunLine.objects.filter(run_id=run_id, n__gt=after).values_list("n", "text")[:BATCH])
    return run, [[n, text, line_class(text)] for n, text in rows]


class RunOutputConsumer(AsyncJsonWebsocketConsumer):
    async def connect(self):
        kw = self.scope["url_route"]["kwargs"]
        self.slug, self.pk = kw["slug"], kw["pk"]
        run = await database_sync_to_async(_allowed)(
            self.scope.get("user"), self.scope.get("session") or {}, self.slug, self.pk
        )
        if run is None:
            await self.close(code=CLOSE_FORBIDDEN)
            return
        try:
            self.after = max(0, int(dict(_query(self.scope)).get("nach", "0")))
        except ValueError:
            self.after = 0
        await self.accept()
        self.task = asyncio.create_task(self.stream())

    async def disconnect(self, code):
        task = getattr(self, "task", None)
        if task:
            task.cancel()

    async def receive_json(self, content, **kwargs):
        pass  # der Browser sendet nichts

    async def stream(self):
        started = checked = time.monotonic()
        try:
            while time.monotonic() - started < MAX_SECONDS:
                if time.monotonic() - checked > RECHECK_SECONDS:
                    checked = time.monotonic()
                    ok = await database_sync_to_async(_allowed)(
                        self.scope.get("user"), self.scope.get("session") or {}, self.slug, self.pk
                    )
                    if ok is None:
                        await self.close(code=CLOSE_FORBIDDEN)
                        return
                run, lines = await database_sync_to_async(_batch)(self.pk, self.after)
                if lines:
                    self.after = lines[-1][0]
                    await self.send_json({"lines": lines})
                    if len(lines) == BATCH:
                        continue
                if run.is_final and self.after >= run.line_count:
                    await self.send_json({"done": True, "status": run.status})
                    await self.close()
                    return
                await asyncio.sleep(POLL_SECONDS)
            await self.close()
        except asyncio.CancelledError:
            pass


def _query(scope) -> list[tuple[str, str]]:
    from urllib.parse import parse_qsl

    return parse_qsl((scope.get("query_string") or b"").decode("latin-1"))
