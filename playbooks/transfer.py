"""Job-Templates als JSON-Datei von einem Projekt oder einer Installation in eine andere übertragen

Die Datei enthält nie Geheimnisse. Repository, Inventory, Environment und Credentials stehen mit ihrem Namen darin und
werden im Zielprojekt nach diesem Namen gesucht. Beim Laden gilt dieselbe Prüfung wie im Formular
"""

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
    """Woraus im Projekt gewählt werden kann"""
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
    """Ein Job-Template aus der Datei und was beim Laden damit geschieht"""

    index: int
    name: str
    target: str = ""
    exists: bool = False
    missing: list = field(default_factory=list)  # fehlt hier, wird leer gelassen
    errors: list = field(default_factory=list)  # so nicht ladbar
    form: TemplateForm | None = None


def parse(text: str) -> list[dict]:
    if len(text.encode()) > MAX_BYTES:
        raise ValidationError(_("Die Datei ist zu gross (höchstens 1 MB)"))
    try:
        data = json.loads(text)
    except (ValueError, RecursionError) as exc:
        raise ValidationError(_("Die Datei ist kein gültiges JSON")) from exc
    rows = data.get("templates") if isinstance(data, dict) and data.get("type") == KIND else None
    if not isinstance(rows, list) or not rows or not all(isinstance(r, dict) for r in rows):
        raise ValidationError(_("Die Datei enthält keine Job-Templates von Tachyon"))
    if data.get("version") != VERSION:
        raise ValidationError(_("Die Datei stammt aus einer neueren Version von Tachyon"))
    if len(rows) > MAX_TEMPLATES:
        raise ValidationError(_("Höchstens %(n)s Job-Templates pro Datei") % {"n": MAX_TEMPLATES})
    return rows


def _post(project, row: dict, missing: list) -> QueryDict:
    """Die Angaben der Datei so, wie das Formular sie bekäme"""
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
        # Anmeldungen mit Passwort haben im Formular ein eigenes Feld
        field = form.fields.get("login_credential")
        logins = {str(pk) for pk in field.queryset.values_list("pk", flat=True)} if field else set()
        extra = post.getlist("extra_credentials")
        if login := next((pk for pk in extra if pk in logins), None):
            post["login_credential"] = login
            post.setlist("extra_credentials", [pk for pk in extra if pk not in logins])
        needed = [text for key, text in found if key in NEEDED]
        item.missing = [text for key, text in found if key not in NEEDED]
        item.errors = [_("Fehlt in diesem Projekt: %(what)s") % {"what": text} for text in needed]
        if name in seen:
            item.errors.append(_("Der Name kommt in der Datei mehrmals vor"))
        seen.add(name)
        if not item.errors and not form.is_valid():
            for key, messages in form.errors.items():
                label = form.fields[key].label if key in form.fields else ""
                item.errors += [f"{label}: {m}" if label else str(m) for m in messages]
        item.form = form
        item.target = str(row.get("playbook") or row.get("role_path") or "")[:200]
        items.append(item)
    return items
