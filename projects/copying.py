"""Copy credentials, repositories, inventories, environments and job templates to another project

plan() says what happens, run() does exactly that. What an entry needs comes along. What already has the same name
in the target is used or copied under a new name, never overwritten. Secrets are bound to project and record: the
server encrypts them anew for the copy and never shows them."""

from dataclasses import dataclass, field

from cryptography.exceptions import InvalidTag
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from credentials.crypto import CredentialKeyError
from credentials.models import Credential
from environments.models import Environment
from inventories.models import Inventory
from playbooks.models import Template
from projects.permissions import can, visible_projects
from repos.models import Repository

USE, COPY = "use", "copy"


@dataclass(frozen=True)
class Type:
    model: type
    label: object
    icon: str
    related: str  # Name of the list on the project
    url: str
    needed: tuple = ()  # without these references the copy is not usable
    optional: tuple = ()
    many: tuple = ()
    reset: tuple = ()  # State that only belongs to the original


TYPES = {
    "template": Type(
        Template,
        gettext_lazy("Job templates"),
        "doc",
        "templates",
        "playbooks:list",
        needed=("repository", "inventory"),
        optional=("environment", "ssh_credential", "vault_credential", "become_credential", "galaxy_credential"),
        many=("extra_ssh_credentials", "extra_credentials"),
        reset=("callback_uid", "callback_key_hash"),
    ),
    "inventory": Type(
        Inventory,
        gettext_lazy("Inventories"),
        "server",
        "inventories",
        "inventories:list",
        needed=("repository", "credential"),
        many=("sources",),
    ),
    "repository": Type(
        Repository,
        gettext_lazy("Repositories"),
        "git",
        "repositories",
        "repos:list",
        optional=("credential",),
        reset=("checked_at", "check_ok", "check_message", "lint_result"),
    ),
    "credential": Type(Credential, gettext_lazy("Credentials"), "key", "credentials", "credentials:list"),
    "environment": Type(Environment, gettext_lazy("Environments"), "list", "environments", "environments:list"),
}
KEYS = {t.model: name for name, t in TYPES.items()}


def key_of(obj) -> str:
    return f"{KEYS[type(obj)]}-{obj.pk}"


def targets(user, source, action: str = "edit") -> list:
    """Projects into which someone may copy from this project. Credentials only with manage_members in both"""
    if not can(user, source, action):
        return []
    return [p for p in visible_projects(user).exclude(pk=source.pk).order_by("name") if can(user, p, action)]


def free_name(taken, name: str) -> str:
    """ "Name (copy)", "Name (copy 2)" … whatever is still free"""
    base, new, n = name[: 100 - 12], "", 1
    while not new or new in taken:
        # not in an f-string, otherwise makemessages does not find the texts
        new = base + (_(" (copy)") if n == 1 else _(" (copy %(n)s)") % {"n": n})
        n += 1
    return new


@dataclass
class Item:
    key: str
    obj: object
    picked: bool  # chosen by the person, otherwise only taken along
    existing: object = None  # has the same name in the target
    usable: bool = False  # and can replace the original
    mode: str = COPY
    name: str = ""
    error: str = ""
    notes: list = field(default_factory=list)
    for_name: str = ""

    @property
    def type(self) -> Type:
        return TYPES[KEYS[type(self.obj)]]


class Plan:
    def __init__(self, user, source, target, picks, modes):
        self.source, self.target, self.modes = source, target, modes
        # Credentials: whoever starts jobs in the target can use the key afterwards. Only owners decide that
        self.secrets = can(user, source, "manage_members") and can(user, target, "manage_members")
        self.items: dict[str, Item] = {}
        self.taken = {k: set(getattr(target, t.related).values_list("name", flat=True)) for k, t in TYPES.items()}
        for obj in picks:
            self._add(obj, picked=True)

    def _add(self, obj, picked=False, parent=None) -> Item:
        key = key_of(obj)
        if key in self.items:
            self.items[key].picked = self.items[key].picked or picked
            return self.items[key]
        item = Item(key, obj, picked, name=obj.name, for_name=parent.name if parent and not picked else "")
        kind = KEYS[type(obj)]
        item.existing = getattr(self.target, item.type.related).filter(name=obj.name).first()
        if item.existing:
            item.usable = _same_kind(obj, item.existing)
            item.mode = self.modes.get(key, USE) if item.usable else COPY
            item.name = free_name(self.taken[kind], obj.name)
        if item.mode == USE:
            if kind == "repository" and (obj.url, obj.branch) != (item.existing.url, item.existing.branch):
                item.notes.append(_("The existing entry has a different address or branch"))
            self.items[key] = item
            return item
        item.error = self._refused(obj)
        if not item.error:
            self._relations(item)
        if not item.error:
            self.taken[kind].add(item.name)
        self.items[key] = item  # after the references: that way the order for creating is right
        return item

    def _refused(self, obj) -> str:
        if not isinstance(obj, Credential):
            return ""
        if not self.secrets:
            return _("Only an Owner of both projects can copy credentials")
        if obj.store_id and not obj.store.projects.filter(pk=self.target.pk).exists():
            return _("Secret store “%(name)s” is not released for the target project") % {"name": obj.store.name}
        return ""

    def _relations(self, item) -> None:
        obj, t = item.obj, item.type
        for name in (*t.needed, *t.optional):
            other = getattr(obj, name)
            if other is None or not self._add(other, parent=obj).error:
                continue
            if name in t.needed:
                item.error = _("Missing: %(what)s") % {"what": other.name}
            else:
                item.notes.append(_("Stays empty: %(what)s") % {"what": other.name})
        for name in t.many:
            for other in getattr(obj, name).all():
                if not self._add(other, parent=obj).error:
                    continue
                if name == "sources":
                    item.error = _("Missing: %(what)s") % {"what": other.name}
                else:
                    item.notes.append(_("Stays empty: %(what)s") % {"what": other.name})

    @property
    def new(self) -> list[Item]:
        return [i for i in self.items.values() if i.mode == COPY and not i.error]

    def rows(self) -> list[Item]:
        order = list(TYPES)
        return sorted(self.items.values(), key=lambda i: (order.index(KEYS[type(i.obj)]), i.obj.name.lower()))

    def signature(self) -> str:
        """What the person has seen. If something changes before copying, they are asked again"""
        return "|".join(
            f"{i.key}:{i.existing.pk if i.existing else ''}:{i.mode}:{i.name}:{'x' if i.error else ''}"
            for i in self.rows()
        )


def _same_kind(obj, other) -> bool:
    if isinstance(obj, Credential):
        return (obj.kind, obj.credential_type_id) == (other.kind, other.credential_type_id)
    # A combined inventory cannot be a source of another one
    return not isinstance(obj, Inventory) or (obj.kind == "combined") == (other.kind == "combined")


class CopyError(Exception):
    pass


def run(plan: Plan, user) -> list[Item]:
    """All or nothing"""
    try:
        with transaction.atomic():
            done = {i.key: i.existing for i in plan.items.values() if i.mode == USE}
            for item in plan.new:
                done[item.key] = _create(item, plan.target, user, done)
    except (CredentialKeyError, InvalidTag, ValidationError) as exc:
        raise CopyError(_("A secret could not be read, nothing was copied")) from exc
    except IntegrityError as exc:
        raise CopyError(_("Something just changed in the target project, nothing was copied")) from exc
    return plan.new


def _create(item, target, user, done):
    src, t = item.obj, item.type
    model = type(src)
    skip = {"id", "project", "uid", "ciphertext", "key_id", "created_by", *t.reset, *t.needed, *t.optional}
    values = {f.name: getattr(src, f.name) for f in model._meta.concrete_fields if f.name not in skip}
    copy = model(**{**values, "project": target, "name": item.name})
    if hasattr(model, "created_by"):
        copy.created_by = user
    for name in (*t.needed, *t.optional):
        other = getattr(src, name)
        setattr(copy, name, done.get(key_of(other)) if other else None)
    if isinstance(src, Credential) and src.key_id:
        copy.set_secret(src.reveal())
    if isinstance(src, Inventory) and src.kind == "repo" and copy.repository.url != src.repository.url:
        copy.host_names = None  # different file: read again
    copy.save()
    for name in t.many:
        getattr(copy, name).set([done[key_of(o)] for o in getattr(src, name).all() if key_of(o) in done])
    return copy
