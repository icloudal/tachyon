"""Endpunkt für eingehende Webhooks. Ohne Anmeldung, geschützt durch das Secret des Webhooks:
GitLab schickt es im Header X-Gitlab-Token, Azure DevOps als Passwort der Basic-Authentifizierung oder im Header
X-Tachyon-Token. Jeder Aufruf wird als Delivery gespeichert (die letzten 50 pro Webhook)."""

import base64
import binascii

from django.core.exceptions import ValidationError
from django.http import Http404, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts import throttle
from accounts.client_ip import client_ip
from audit.record import record
from runs import service
from tachyon.text import json_body

from . import parse
from .models import Delivery, Webhook

MAX_BODY = 1_000_000
KEEP = 50


def _token(request, kind: str) -> str:
    if kind == Webhook.Kind.GITLAB:
        return request.headers.get("X-Gitlab-Token", "")
    header = request.headers.get("X-Tachyon-Token", "")
    if header:
        return header
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Basic "):
        try:
            return base64.b64decode(auth[6:], validate=True).decode().partition(":")[2]
        except (binascii.Error, UnicodeDecodeError):
            return ""
    return ""


def _log(w, request, result, event=None, detail="", run=None, wrun=None):
    Delivery.objects.create(
        webhook=w,
        event=(event.kind if event else "")[:60],
        ref=(event.ref if event else "")[:200],
        sender=(event.sender if event else "")[:200],
        result=result,
        detail=detail[:300],
        run=run,
        workflow_run=wrun,
        ip=client_ip(request),
    )
    old = Delivery.objects.filter(webhook=w).values_list("pk", flat=True)[KEEP:]
    Delivery.objects.filter(pk__in=list(old)).delete()


def _sender_user(sender: str):
    """Tachyon-Konto zum Absender (Benutzername oder E-Mail), nur bei eindeutigem Treffer"""
    from django.contrib.auth import get_user_model
    from django.db.models import Q

    sender = (sender or "").strip()
    if not sender:
        return None
    users = list(get_user_model().objects.filter(Q(username__iexact=sender) | Q(email__iexact=sender))[:2])
    return users[0] if len(users) == 1 else None


@csrf_exempt
@require_POST
def receive(request, uid):
    w = Webhook.objects.select_related("project", "template", "workflow").filter(uid=uid, enabled=True).first()
    if w is None:
        raise Http404
    if int(request.headers.get("Content-Length") or 0) > MAX_BODY or len(request.body) > MAX_BODY:
        _log(w, request, Delivery.Result.INVALID, detail="zu gross")
        return JsonResponse({"error": "too large"}, status=413)
    ip = client_ip(request)
    if throttle.key_blocked("webhook", ip):
        return JsonResponse({"error": "too many failed attempts"}, status=429)
    if not w.check_secret(_token(request, w.kind)):
        throttle.key_failure("webhook", ip)
        _log(w, request, Delivery.Result.DENIED, detail="falsches oder fehlendes Secret")
        return JsonResponse({"error": "unauthorized"}, status=401)
    try:
        body = json_body(request)
        if not isinstance(body, dict):
            raise ValueError
    except ValueError:
        _log(w, request, Delivery.Result.INVALID, detail="kein JSON-Objekt")
        return JsonResponse({"error": "invalid json"}, status=400)
    event = (
        parse.gitlab(request.headers.get("X-Gitlab-Event", ""), body)
        if w.kind == Webhook.Kind.GITLAB
        else parse.azure(body)
    )
    wanted = (event.kind == "push" and w.on_push) or (event.kind == "merge" and w.on_merge)
    if not wanted or (w.branch and event.ref != w.branch):
        _log(w, request, Delivery.Result.IGNORED, event, detail="Ereignis oder Branch passt nicht")
        return JsonResponse({"ignored": True})
    try:
        if w.workflow_id:
            from workflows import engine

            wrun = engine.start(w.workflow, None, request=request)
            if sender := _sender_user(event.sender):
                # Vier-Augen-Prinzip: wer den Push ausgelöst hat, darf die Freigaben nicht selbst erteilen
                type(wrun).objects.filter(pk=wrun.pk).update(created_by=sender)
                wrun.created_by = sender
            run = None
        else:
            run = service.start_run(
                w.template, w.mode, None, request=request, audit={"webhook": w.name, "sender": event.sender}
            )
            wrun = None
    except ValidationError as exc:
        msg = " ".join(exc.messages)
        _log(w, request, Delivery.Result.FAILED, event, detail=msg)
        return JsonResponse({"error": msg}, status=409)
    record(
        "webhook.trigger",
        project=w.project,
        target=w.name,
        data={"webhook": w.name, "event": event.kind, "ref": event.ref, "sender": event.sender},
        request=request,
    )
    _log(w, request, Delivery.Result.STARTED, event, run=run, wrun=wrun)
    return JsonResponse({"run": run.pk if run else None, "workflow_run": wrun.pk if wrun else None}, status=202)
