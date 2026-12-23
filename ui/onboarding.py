"""Erste Schritte für neue Konten: Checkliste auf der Übersicht, erkennt erledigte Schritte selbst"""

from dataclasses import dataclass

from django.db.models import Exists, OuterRef
from django.urls import reverse
from django.utils.translation import gettext_lazy as _

from projects.permissions import can, visible_projects


@dataclass
class Step:
    key: str
    title: str
    text: str
    done: bool
    url: str = ""
    action: str = ""


def _parts() -> dict:
    from credentials.models import Credential
    from inventories.models import Inventory
    from playbooks.models import Template
    from repos.models import Repository
    from runs.models import Run

    return {"repo": Repository, "credential": Credential, "inventory": Inventory, "template": Template, "run": Run}


def _project_for(user):
    """Projekt, das die Person einrichten darf; sonst das erste sichtbare"""
    have = {f"has_{name}": Exists(model.objects.filter(project=OuterRef("pk"))) for name, model in _parts().items()}
    projects = list(visible_projects(user).annotate(**have).order_by("-created_at")[:20])
    editable = [p for p in projects if can(user, p, "edit")]
    if editable:
        # Das am weitesten eingerichtete Projekt; bei Gleichstand das neueste
        def progress(p):
            return sum(getattr(p, name) for name in have)

        return max(editable, key=progress), True
    return (projects[0], False) if projects else (None, False)


def _setup(project) -> list[Step]:
    """Was ein Projekt braucht, bis der erste Job läuft"""
    s = project.slug
    return [
        Step(
            "repo",
            _("Repository verbinden"),
            _("Git-Repository mit deinen Playbooks (GitLab, GitHub, Azure DevOps)"),
            project.repositories.exists(),
            reverse("repos:create", args=[s]),
            _("Repository verbinden"),
        ),
        Step(
            "credential",
            _("Credential anlegen"),
            _("SSH-Key oder Passwort, mit dem sich Ansible an den Hosts anmeldet; wird verschlüsselt gespeichert"),
            project.credentials.exists(),
            reverse("credentials:create", args=[s]),
            _("Credential anlegen"),
        ),
        Step(
            "inventory",
            _("Inventory anlegen"),
            _("Liste der Hosts und Gruppen, direkt eingetragen, aus dem Repository oder aus Proxmox/Azure"),
            project.inventories.exists(),
            reverse("inventories:create", args=[s]),
            _("Inventory anlegen"),
        ),
        Step(
            "template",
            _("Job-Template anlegen"),
            _("Verbindet Playbook, Inventory und Credential zu einem startbaren Job"),
            project.templates.exists(),
            reverse("playbooks:create", args=[s]),
            _("Job-Template anlegen"),
        ),
        Step(
            "run",
            _("Ersten Job starten"),
            _("Zuerst im Check-Mode: zeigt, was sich ändern würde, ohne etwas zu ändern"),
            project.runs.exists(),
            reverse("playbooks:list", args=[s]),
            _("Zu den Job-Templates"),
        ),
        Step(
            "notify",
            _("Benachrichtigung einrichten"),
            _("Bei Fehlern eine Meldung per E-Mail, Teams, Slack oder Mattermost"),
            project.channels.exists(),
            reverse("notifications:create", args=[s]),
            _("Einrichten"),
        ),
    ]


def steps(user) -> list[Step]:
    from mfa.models import SecurityKey, TotpDevice

    project, may_edit = _project_for(user)
    may_create = user.is_active and (user.is_staff or user.is_superuser)
    mfa = (
        TotpDevice.objects.filter(user=user, confirmed_at__isnull=False).exists()
        or SecurityKey.objects.filter(user=user).exists()
    )
    out = [
        Step(
            "mfa",
            _("Konto absichern"),
            _("Zweiten Faktor einrichten: Authenticator-App oder Security-Key"),
            mfa,
            reverse("mfa:setup"),
            _("Einrichten"),
        ),
        Step(
            "project",
            _("Projekt anlegen"),
            _("Ein Projekt bündelt Repositories, Inventories, Credentials und Jobs eines Teams")
            if may_create
            else _("Bitte eine Person mit Admin-Rechten, dich zu einem Projekt hinzuzufügen"),
            project is not None,
            reverse("projects:create") if may_create else "",
            _("Projekt anlegen") if may_create else "",
        ),
    ]
    if project is None or not may_edit:
        if project is not None:
            out.append(
                Step(
                    "run",
                    _("Ersten Job starten"),
                    _("Unter Job-Templates einen Job im Check-Mode starten: zeigt Änderungen, ändert nichts"),
                    project.runs.exists(),
                    reverse("playbooks:list", args=[project.slug]),
                    _("Zu den Job-Templates"),
                )
            )
        return out
    return out + _setup(project)


def _progress(items) -> dict | None:
    done = sum(1 for i in items if i.done)
    if done == len(items):
        return None
    current = next(i for i in items if not i.done)
    return {"steps": items, "done": done, "total": len(items), "current": current.key}


def for_project(project) -> dict | None:
    """Die Schritte dieses Projekts, ohne Konto und ohne Benachrichtigung"""
    return _progress([s for s in _setup(project) if s.key != "notify"])


def context(user) -> dict | None:
    """None, wenn ausgeblendet oder alles erledigt"""
    if getattr(user, "onboarding_hidden", False):
        return None
    return _progress(steps(user))
