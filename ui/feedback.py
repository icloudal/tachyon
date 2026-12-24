"""Feedback after saving, the same everywhere

Every change is logged (audit.record). If the page redirects afterwards and has not set a message itself, the next
page shows what was done. So no page can forget the feedback"""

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
    """From audit.record: last change of this request"""
    name = str(data.get("name") or data.get("template") or ("" if str(target).isdigit() else target))
    request.last_change = (action, name[:80])


def text_for(action: str, name: str) -> str:
    if action in SAVED or not name:
        end = "update" if action in SAVED else action.rpartition(".")[2]
        return {"create": _("Created"), "update": _("Saved"), "delete": _("Deleted")}.get(end, "")
    texts = {
        "create": _("“%(name)s” created"),
        "copy": _("“%(name)s” created"),
        "update": _("“%(name)s” saved"),
        "delete": _("“%(name)s” deleted"),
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
