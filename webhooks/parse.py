"""Ereignis, Branch und Absender aus den Daten von GitLab und Azure DevOps lesen.

GitLab: https://docs.gitlab.com/user/project/integrations/webhook_events/
Azure DevOps: https://learn.microsoft.com/azure/devops/service-hooks/events"""

from dataclasses import dataclass


@dataclass
class Event:
    kind: str  # push, merge oder anderes (wird ignoriert)
    ref: str  # Branch ohne refs/heads/
    sender: str


def _branch(ref: str) -> str:
    ref = ref or ""
    return ref[len("refs/heads/") :] if ref.startswith("refs/heads/") else ref


def gitlab(header_event: str, body: dict) -> Event:
    if header_event == "Push Hook":
        return Event("push", _branch(body.get("ref", "")), str(body.get("user_username", "")))
    if header_event == "Merge Request Hook":
        attrs = body.get("object_attributes") or {}
        kind = "merge" if attrs.get("action") == "merge" else "merge_request"
        return Event(kind, str(attrs.get("target_branch", "")), str((body.get("user") or {}).get("username", "")))
    return Event(header_event or "unbekannt", "", "")


def azure(body: dict) -> Event:
    event = body.get("eventType", "")
    res = body.get("resource") or {}
    if event == "git.push":
        updates = res.get("refUpdates") or [{}]
        return Event(
            "push", _branch(updates[0].get("name", "")), str((res.get("pushedBy") or {}).get("uniqueName", ""))
        )
    # «Pull request merge attempted» kommt auch bei Konflikten: nur ein gelungener Merge zählt
    merged = event == "git.pullrequest.merged" and res.get("mergeStatus", "succeeded") == "succeeded"
    if merged or (event == "git.pullrequest.updated" and res.get("status") == "completed"):
        return Event(
            "merge", _branch(res.get("targetRefName", "")), str((res.get("createdBy") or {}).get("uniqueName", ""))
        )
    return Event(event or "unbekannt", "", "")
