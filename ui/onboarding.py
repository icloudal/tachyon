"""First steps for new accounts: checklist on the overview, recognizes finished steps itself"""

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
    """Project that the person may set up; otherwise the first visible one"""
    have = {f"has_{name}": Exists(model.objects.filter(project=OuterRef("pk"))) for name, model in _parts().items()}
    projects = list(visible_projects(user).annotate(**have).order_by("-created_at")[:20])
    editable = [p for p in projects if can(user, p, "edit")]
    if editable:
        # The project that is set up the furthest; the newest one in a tie
        def progress(p):
            return sum(getattr(p, name) for name in have)

        return max(editable, key=progress), True
    return (projects[0], False) if projects else (None, False)


def _setup(project) -> list[Step]:
    """What a project needs until the first job runs"""
    s = project.slug
    return [
        Step(
            "repo",
            _("Connect a repository"),
            _("Git repository with your playbooks (GitLab, GitHub, Azure DevOps)"),
            project.repositories.exists(),
            reverse("repos:create", args=[s]),
            _("Connect a repository"),
        ),
        Step(
            "credential",
            _("Create a credential"),
            _("SSH key or password Ansible uses to sign in to the hosts; stored encrypted"),
            project.credentials.exists(),
            reverse("credentials:create", args=[s]),
            _("Create a credential"),
        ),
        Step(
            "inventory",
            _("Create an inventory"),
            _("List of hosts and groups, entered directly, from the repository or from Proxmox/Azure"),
            project.inventories.exists(),
            reverse("inventories:create", args=[s]),
            _("Create an inventory"),
        ),
        Step(
            "template",
            _("Create a job template"),
            _("Combines playbook, inventory and credential into a job you can launch"),
            project.templates.exists(),
            reverse("playbooks:create", args=[s]),
            _("Create a job template"),
        ),
        Step(
            "run",
            _("Start your first job"),
            _("Check mode first: shows what would change without changing anything"),
            project.runs.exists(),
            reverse("playbooks:list", args=[s]),
            _("Go to job templates"),
        ),
        Step(
            "notify",
            _("Set up a notification"),
            _("A message by e-mail, Teams, Slack or Mattermost on failures"),
            project.channels.exists(),
            reverse("notifications:create", args=[s]),
            _("Set up"),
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
            _("Secure your account"),
            _("Set up a second factor: authenticator app or security key"),
            mfa,
            reverse("mfa:setup"),
            _("Set up"),
        ),
        Step(
            "project",
            _("Create a project"),
            _("A project groups a team's repositories, inventories, credentials and jobs")
            if may_create
            else _("Ask an administrator to add you to a project"),
            project is not None,
            reverse("projects:create") if may_create else "",
            _("Create a project") if may_create else "",
        ),
    ]
    if project is None or not may_edit:
        if project is not None:
            out.append(
                Step(
                    "run",
                    _("Start your first job"),
                    _("Start a job in check mode under job templates: shows changes, changes nothing"),
                    project.runs.exists(),
                    reverse("playbooks:list", args=[project.slug]),
                    _("Go to job templates"),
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
    """The steps of this project, without account and without notification"""
    return _progress([s for s in _setup(project) if s.key != "notify"])


def context(user) -> dict | None:
    """None if hidden or everything is done"""
    if getattr(user, "onboarding_hidden", False):
        return None
    return _progress(steps(user))
