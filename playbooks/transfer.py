"""Transfer job templates as a JSON file from one project or installation to another

The file never contains secrets. Repository, inventory, environment and credentials are written with their name and
looked up by this name in the target project. The same checks apply for loading as in the form"""

import json
from dataclasses import dataclass, field

from django.core.exceptions import ValidationError
from django.http import HttpResponse, QueryDict
from django.utils import timezone
from django.utils.translation import gettext as _

from playbooks.forms import TemplateForm
from playbooks.models import Template

KIND, VERSION = "tachyon-job-templates", 1
MAX_BYTES, MAX_TEMPLATES = 1024 * 1024, 200
NEEDED = ("repository", "inventory")
ONE = (*NEEDED, "environment", "ssh_credential", "vault_credential", "become_credential", "galaxy_credential")
MANY = ("extra_ssh_credentials", "extra_credentials")
FIELDS = TemplateForm.Meta.fields
PLAIN = [f for f in FIELDS if f not in ONE and f not in MANY]


def _target(project, name: str):
    """What can be chosen in the project"""
    if name in ("repository", "inventory", "environment"):
        return getattr(project, {"repository": "repositories", "inventory": "inventories"}.get(name, "environments"))
    return project.credentials


def dump(templates) -> dict:
    out = []
    for t in templates:
        row = {f: getattr(t, f) for f in PLAIN}
        row |= {f: getattr(t, f).name for f in ONE if getattr(t, f"{f}_id")}
        row |= {f: sorted(c.name for c in getattr(t, f).all()) for f in MANY}
        out.append({k: v for k, v in row.items() if v not in ("", None, [])})
    return {"type": KIND, "version": VERSION, "templates": out}


def export(project, templates) -> HttpResponse:
    data = dump(templates.select_related(*ONE).prefetch_related(*MANY))
    response = HttpResponse(json.dumps(data, ensure_ascii=False, indent=2) + "\n", content_type="application/json")
    name = f"tachyon-job-templates-{project.slug}-{timezone.localdate():%Y%m%d}.json"
    response["Content-Disposition"] = f'attachment; filename="{name}"'
    return response


@dataclass
class Item:
    """A job template from the file and what happens to it when loading"""

    index: int
    name: str
    target: str = ""
    exists: bool = False
    missing: list = field(default_factory=list)  # missing here, is left empty
    errors: list = field(default_factory=list)  # cannot be loaded like this
    form: TemplateForm | None = None


def parse(text: str) -> list[dict]:
    if len(text.encode()) > MAX_BYTES:
        raise ValidationError(_("The file is too large (1 MB at most)"))
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValidationError(_("The file is not valid JSON")) from exc
    rows = data.get("templates") if isinstance(data, dict) and data.get("type") == KIND else None
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise ValidationError(_("The file does not contain job templates from Tachyon"))
    if data.get("version") != VERSION:
        raise ValidationError(_("The file comes from a newer version of Tachyon"))
    if len(rows) > MAX_TEMPLATES:
        raise ValidationError(_("At most %(n)s job templates per file") % {"n": MAX_TEMPLATES})
    return rows


def _post(project, row: dict, missing: list) -> QueryDict:
    """The details of the file the way the form would get them"""
    post = QueryDict(mutable=True)
    for name in PLAIN:
        model_field = Template._meta.get_field(name)
        value = row.get(name, model_field.get_default())
        if isinstance(value, bool):
            if value:
                post[name] = "on"
        elif isinstance(value, str | int):
            post[name] = str(value)
    for name in (*ONE, *MANY):
        wanted = row.get(name)
        for wish in wanted if isinstance(wanted, list) else [wanted] if wanted else []:
            found = _target(project, name).filter(name=str(wish)[:200]).first()
            if found is not None:
                post.appendlist(name, str(found.pk))
            else:
                missing.append((name, f"{Template._meta.get_field(name).verbose_name}: {str(wish)[:100]}"))
    return post


def check(project, rows: list[dict]) -> list[Item]:
    known = {t.name: t for t in project.templates.all()}
    items, seen = [], set()
    for index, row in enumerate(rows):
        name = str(row.get("name") or "").strip()[:100]
        item = Item(index, name or "–", exists=name in known)
        found: list = []
        post = _post(project, row, found)
        form = TemplateForm(post, instance=known.get(name), project=project)
        # Sign-ins with a password have their own field in the form
        field = form.fields.get("login_credential")
        logins = {str(pk) for pk in field.queryset.values_list("pk", flat=True)} if field else set()
        extra = post.getlist("extra_credentials")
        if login := next((pk for pk in extra if pk in logins), None):
            post["login_credential"] = login
            post.setlist("extra_credentials", [pk for pk in extra if pk not in logins])
        needed = [text for key, text in found if key in NEEDED]
        item.missing = [text for key, text in found if key not in NEEDED]
        item.errors = [_("Missing in this project: %(what)s") % {"what": text} for text in needed]
        if name in seen:
            item.errors.append(_("The name occurs more than once in the file"))
        seen.add(name)
        if not item.errors and not form.is_valid():
            for key, messages in form.errors.items():
                label = form.fields[key].label if key in form.fields else ""
                item.errors += [f"{label}: {m}" if label else str(m) for m in messages]
        item.form = form
        item.target = str(row.get("playbook") or row.get("role_path") or "")[:200]
        items.append(item)
    return items
