"""Rückmeldung nach dem Speichern, überall gleich

Jede Änderung wird protokolliert (audit.record). Leitet die Seite danach weiter und hat selbst keine Meldung gesetzt,
zeigt die nächste Seite, was gemacht wurde. So kann keine Seite die Rückmeldung vergessen
"""

from django.contrib import messages
from django.utils.translation import gettext as _

SAVED = {
    "board.limit",
    "project.member.remove",
    "project.member.update",
    "team.grant",
    "team.member_add",
    "team.member_remove",
    "team.revoke",
    "workflow.step_add",
    "workflow.step_delete",
    "workflow.step_update",
}


def note(request, action: str, target: str, data: dict) -> None:
    """Von audit.record: letzte Änderung dieser Anfrage"""
    name = str(data.get("name") or data.get("template") or ("" if str(target).isdigit() else target))
    request.last_change = (action, name[:80])


def text_for(action: str, name: str) -> str:
    if action in SAVED or not name:
        end = "update" if action in SAVED else action.rpartition(".")[2]
        return {"create": _("Angelegt"), "update": _("Gespeichert"), "delete": _("Gelöscht")}.get(end, "")
    texts = {
        "create": _("«%(name)s» angelegt"),
        "copy": _("«%(name)s» angelegt"),
        "update": _("«%(name)s» gespeichert"),
        "delete": _("«%(name)s» gelöscht"),
    }
    text = texts.get(action.rpartition(".")[2], "")
    return text % {"name": name} if text else ""


class FeedbackMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        change = getattr(request, "last_change", None)
        if change and request.method == "POST" and response.status_code == 302:
            store = messages.get_messages(request)
            text = "" if getattr(store, "_queued_messages", None) else text_for(*change)
            if text:
                messages.success(request, text)
        return response
