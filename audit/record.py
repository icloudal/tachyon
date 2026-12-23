import re

from accounts.client_ip import client_ip
from audit.models import AuditEvent

_SECRET = re.compile(r"secret|password|passwd|token|key", re.IGNORECASE)


def mask(value):
    if isinstance(value, dict):
        return {k: ("***" if _SECRET.search(str(k)) and not isinstance(v, bool) else mask(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [mask(v) for v in value]
    return value


def record(
    action: str, *, actor=None, project=None, target: str = "", data: dict | None = None, request=None
) -> AuditEvent:
    ip = client_ip(request) if request is not None else None
    if request is not None:
        from ui.feedback import note

        note(request, action, target, data or {})
    return AuditEvent.objects.create(
        action=action,
        actor_id=getattr(actor, "pk", None),
        actor_name=actor.get_username() if actor is not None else "",
        ip=ip or None,
        project_id=getattr(project, "pk", None),
        target=str(target)[:255],
        data=mask(data or {}),
    )
