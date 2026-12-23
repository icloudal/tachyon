"""Meldungen zu abgeschlossenen Jobs versenden: E-Mail (SMTP) und Microsoft Teams (Workflows-Webhook)

Teams: Workflow «Post to a channel when a webhook request is received», Nutzlast mit Adaptive Card
(https://learn.microsoft.com/microsoftteams/platform/webhooks-and-connectors/how-to/add-incoming-webhook)
"""

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from django.conf import settings
from django.core.mail import get_connection, send_mail
from django.urls import reverse
from django.utils import timezone, translation
from django.utils.translation import gettext as _
from django.utils.translation import ngettext

from notifications.models import Channel, parse_recipients
from runs.models import Run
from systemconfig import runtime

log = logging.getLogger(__name__)
TIMEOUT = 10


class SendError(Exception):
    pass


def events_for(run: Run) -> set[str]:
    if run.status in (Run.Status.FAILED, Run.Status.ERROR):
        events = {"failed"}
    elif run.status == Run.Status.SUCCESS:
        events = {"success"}
    else:
        return set()
    if run.drift_hosts():
        events.add("drift")
    return events


@dataclass
class Message:
    title: str
    facts: list[tuple[str, str]] = field(default_factory=list)
    text: str = ""
    url: str = ""
    color: str = "default"  # Adaptive Card: good, warning, attention
    event: str = "test"
    data: dict = field(default_factory=dict)  # maschinenlesbar, nur für eigene Webhooks

    def plain(self) -> str:
        lines = [self.title, ""] + [f"{k}: {v}" for k, v in self.facts]
        if self.text:
            lines += ["", self.text]
        if self.url:
            lines += ["", self.url]
        return "\n".join(lines) + "\n"


def run_url(run: Run) -> str:
    base = settings.TACHYON_BASE_URL
    return f"{base}{reverse('runs:detail', args=[run.project.slug, run.pk])}" if base else ""


def build_message(run: Run, events: set[str]) -> Message:
    hosts = run.drift_hosts()
    if "failed" in events:
        title, color = _("Job #%(n)s %(name)s fehlgeschlagen") % {"n": run.pk, "name": run.template_name}, "attention"
    elif "drift" in events:
        title = ngettext(
            "Drift: %(name)s weicht auf %(count)s Host ab",
            "Drift: %(name)s weicht auf %(count)s Hosts ab",
            len(hosts),
        ) % {"name": run.template_name, "count": len(hosts)}
        color = "warning"
    else:
        title, color = _("Job #%(n)s %(name)s erfolgreich") % {"n": run.pk, "name": run.template_name}, "good"
    s = run.host_summary()
    if run.created_by:
        starter = run.created_by.get_username()
    elif run.schedule_id:
        starter = _("Zeitplan")
    else:
        starter = "–"
    facts = [
        (_("Projekt"), run.project.name),
        (_("Job"), f"#{run.pk}"),
        (_("Modus"), str(run.get_mode_display())),
        (_("Status"), str(run.get_status_display())),
        (_("Inventory"), run.inventory_name + (f" ({run.limit})" if run.limit else "")),
        (_("Hosts"), f"ok {s['ok']} · changed {s['changed']} · failed {s['failed']} · unreachable {s['unreachable']}"),
        (_("Gestartet von"), starter),
    ]
    if hosts:
        facts.append((_("Hosts mit Abweichung"), ", ".join(hosts[:30]) + (" …" if len(hosts) > 30 else "")))
    text = run.error[:500] if run.error else ""
    event = "failed" if "failed" in events else "drift" if "drift" in events else "success"
    return Message(
        title=f"Tachyon: {title}",
        facts=facts,
        text=text,
        url=run_url(run),
        color=color,
        event=event,
        data=run_data(run),
    )


def run_data(run: Run) -> dict:
    s = run.host_summary()
    return {
        "run": {
            "id": run.pk,
            "project": run.project.slug,
            "template": run.template_name,
            "status": run.status,
            "mode": run.mode,
            "hosts": {k: s[k] for k in ("ok", "changed", "failed", "unreachable")},
        }
    }


def build_start_message(run: Run) -> Message:
    starter = run.created_by.get_username() if run.created_by else (_("Zeitplan") if run.schedule_id else "–")
    facts = [
        (_("Projekt"), run.project.name),
        (_("Job"), f"#{run.pk}"),
        (_("Modus"), str(run.get_mode_display())),
        (_("Inventory"), run.inventory_name + (f" ({run.limit})" if run.limit else "")),
        (_("Gestartet von"), starter),
    ]
    title = _("Job #%(n)s %(name)s gestartet") % {"n": run.pk, "name": run.template_name}
    return Message(title=f"Tachyon: {title}", facts=facts, url=run_url(run), event="start", data=run_data(run))


def build_approval_message(step) -> Message:
    wrun = step.wrun
    base = settings.TACHYON_BASE_URL
    url = f"{base}{reverse('workflows:run', args=[wrun.project.slug, wrun.pk])}" if base else ""
    title = _("Freigabe nötig: Workflow «%(name)s», Schritt %(n)s") % {"name": wrun.workflow_name, "n": step.position}
    facts = [(_("Projekt"), wrun.project.name), (_("Workflow"), wrun.workflow_name)]
    if step.name:
        facts.append((_("Schritt"), step.name))
    if step.timeout_hours:
        facts.append((_("Frist in Stunden"), str(step.timeout_hours)))
    data = {"workflow_run": {"id": wrun.pk, "project": wrun.project.slug, "workflow": wrun.workflow_name}}
    return Message(title=f"Tachyon: {title}", facts=facts, url=url, color="warning", event="approval", data=data)


SLACK_COLORS = {"good": "#0f7b0f", "warning": "#9d5d00", "attention": "#c42b1c", "default": "#616161"}


def slack_payload(msg: Message) -> dict:
    """Format für Slack-Incoming-Webhooks; Mattermost versteht dasselbe"""
    attachment = {
        "fallback": msg.title,
        "color": SLACK_COLORS.get(msg.color, SLACK_COLORS["default"]),
        "fields": [{"title": k, "value": v, "short": len(v) <= 40} for k, v in msg.facts],
    }
    if msg.text:
        attachment["text"] = msg.text
    if msg.url:
        attachment["title"] = str(_("In Tachyon öffnen"))
        attachment["title_link"] = msg.url
    return {"text": msg.title, "attachments": [attachment]}


def webhook_payload(msg: Message) -> dict:
    return {
        "source": "tachyon",
        "event": msg.event,
        "title": msg.title,
        "text": msg.text,
        "url": msg.url,
        "facts": dict(msg.facts),
        **msg.data,
    }


def teams_payload(msg: Message) -> dict:
    body = [
        {
            "type": "TextBlock",
            "text": msg.title,
            "weight": "Bolder",
            "size": "Medium",
            "wrap": True,
            "color": msg.color,
        },
        {"type": "FactSet", "facts": [{"title": k, "value": v} for k, v in msg.facts]},
    ]
    if msg.text:
        body.append({"type": "TextBlock", "text": msg.text, "wrap": True, "fontType": "Monospace", "size": "Small"})
    card = {
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "type": "AdaptiveCard",
        "version": "1.4",
        "body": body,
    }
    if msg.url:
        card["actions"] = [{"type": "Action.OpenUrl", "title": _("In Tachyon öffnen"), "url": msg.url}]
    return {
        "type": "message",
        "attachments": [
            {"contentType": "application/vnd.microsoft.card.adaptive", "contentUrl": None, "content": card}
        ],
    }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def post_json(url: str, payload: dict) -> int:
    from notifications.models import validate_webhook_url

    validate_webhook_url(url)  # erneut prüfen, falls TACHYON_NOTIFY_ALLOWED_HOSTS enger wurde
    data = json.dumps(payload).encode()
    req = urllib.request.Request(  # noqa: S310 (nur https, Host geprüft)
        url, data=data, method="POST", headers={"Content-Type": "application/json"}
    )
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(req, timeout=TIMEOUT) as resp:  # noqa: S310  # nosec B310
            return resp.status
    except urllib.error.HTTPError as exc:
        raise SendError(f"HTTP {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise SendError(type(exc).__name__ + ": " + str(getattr(exc, "reason", exc))[:200]) from exc


def send(channel: Channel, msg: Message) -> None:
    if channel.kind == Channel.Kind.EMAIL:
        smtp = runtime.get().smtp
        if not smtp["host"] and "locmem" not in settings.EMAIL_BACKEND:
            raise SendError(_("SMTP ist nicht eingerichtet (Administration › Einstellungen)"))
        try:
            send_mail(
                msg.title,
                msg.plain(),
                smtp["from"],
                parse_recipients(channel.recipients),
                connection=smtp_connection(smtp),
            )
        except OSError as exc:
            raise SendError(f"SMTP: {type(exc).__name__}: {exc}"[:300]) from exc
    elif channel.kind in (Channel.Kind.SLACK, Channel.Kind.MATTERMOST):
        post_json(channel.reveal_url(), slack_payload(msg))
    elif channel.kind == Channel.Kind.WEBHOOK:
        post_json(channel.reveal_url(), webhook_payload(msg))
    else:
        post_json(channel.reveal_url(), teams_payload(msg))


def deliver(channel: Channel, msg: Message) -> bool:
    try:
        send(channel, msg)
    except Exception as exc:  # noqa: BLE001 (eine kaputte Meldung darf nichts anderes stören)
        Channel.objects.filter(pk=channel.pk).update(last_error=str(exc)[:500])
        log.warning("Notification %s failed: %s", channel.pk, exc)
        return False
    Channel.objects.filter(pk=channel.pk).update(last_error="", last_sent_at=timezone.now())
    return True


def notify_run(run: Run) -> int:
    """Meldet einen abgeschlossenen Job an alle passenden Kanäle des Projekts, gibt die Zahl der Erfolge zurück"""
    events = events_for(run)
    if not events:
        return 0
    sent = 0
    for channel in Channel.objects.filter(project_id=run.project_id, enabled=True):
        if channel.wants(events):
            with translation.override(channel.language):
                msg = build_message(run, events)
            sent += deliver(channel, msg)
    return sent


def _notify(project_id: int, event: str, build) -> int:
    sent = 0
    for channel in Channel.objects.filter(project_id=project_id, enabled=True):
        if channel.wants({event}):
            with translation.override(channel.language):
                msg = build()
            sent += deliver(channel, msg)
    return sent


def notify_started(run: Run) -> int:
    return _notify(run.project_id, "start", lambda: build_start_message(run))


def notify_approval(step) -> int:
    return _notify(step.wrun.project_id, "approval", lambda: build_approval_message(step))


def notify_backup(title, text: str) -> int:
    """Fehler beim Backup, an alle Kanäle mit diesem Ereignis. title wird erst in der Sprache des Kanals übersetzt"""
    sent = 0
    base = settings.TACHYON_BASE_URL
    for channel in Channel.objects.filter(enabled=True, on_backup=True):
        with translation.override(channel.language):
            msg = Message(
                title=f"Tachyon: {title()}",
                text=text,
                url=f"{base}{reverse('backups:list')}" if base else "",
                color="attention",
                event="backup",
            )
        sent += deliver(channel, msg)
    return sent


def test_message(channel: Channel) -> Message:
    with translation.override(channel.language):
        return Message(
            title=_("Tachyon: Testnachricht"),
            facts=[(_("Projekt"), channel.project.name), (_("Kanal"), channel.name)],
            text=_("Diese Benachrichtigung ist richtig eingerichtet"),
            url=settings.TACHYON_BASE_URL,
            color="good",
        )


def smtp_connection(smtp: dict):
    """Verbindung mit den aktuell gültigen Werten (Oberfläche oder Server), nicht nur denen beim Start"""
    return get_connection(
        host=smtp["host"],
        port=smtp["port"],
        username=smtp["user"],
        password=smtp["password"],
        use_tls=smtp["use_tls"],
        use_ssl=smtp["use_ssl"],
        timeout=15,
    )
