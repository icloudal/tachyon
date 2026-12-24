"""Custom credential types: fields and how the values get into the job (environment variables, variables)

Defined as YAML by admins. Placeholders only in the form {{ field }}; Tachyon inserts the values itself, no Jinja is
evaluated. Secret fields are stored encrypted and masked in the output"""

import re

import yaml
from django.core.exceptions import ValidationError
from django.utils import translation
from django.utils.translation import gettext as _

from tachyon import safeyaml

FIELD_ID = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
VAR_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
PLACEHOLDER = re.compile(r"\{\{\s*([a-z][a-z0-9_]{0,39})\s*\}\}")
MAX_FIELDS = 20
MAX_TEMPLATE = 500

FIELDS_EXAMPLE = """- id: url
  label: API-URL
- id: token
  label: API-Token
  secret: true
"""
INJECTORS_EXAMPLE = """env:
  FORTI_URL: "{{ url }}"
  FORTI_TOKEN: "{{ token }}"
extra_vars:
  forti_url: "{{ url }}"
"""


def _load(text, what):
    try:
        data = safeyaml.safe_load(text or "")
    except yaml.YAMLError as exc:
        raise ValidationError(_("%(what)s: not valid YAML") % {"what": what}) from exc
    return data


def parse_fields(text: str) -> list[dict]:
    data = _load(text, _("Fields"))
    if not isinstance(data, list) or not data:
        raise ValidationError(_("Fields: a list with at least one field, e.g. “- id: token”"))
    if len(data) > MAX_FIELDS:
        raise ValidationError(_("Fields: at most %(n)s") % {"n": MAX_FIELDS})
    out, seen = [], set()
    allowed = {"id", "label", "secret", "required", "help"}
    for item in data:
        if not isinstance(item, dict) or set(item) - allowed:
            raise ValidationError(_("Fields: allowed are id, label, secret, required, help"))
        fid = str(item.get("id", ""))
        if not FIELD_ID.match(fid):
            raise ValidationError(_("Field ID “%(id)s”: lowercase letters, digits and _") % {"id": fid})
        if fid in seen:
            raise ValidationError(_("Field ID “%(id)s” appears twice") % {"id": fid})
        seen.add(fid)
        for key in ("secret", "required"):
            if key in item and not isinstance(item[key], bool):
                raise ValidationError(_("Field “%(id)s”: %(key)s is true or false") % {"id": fid, "key": key})
        out.append(
            {
                "id": fid,
                "label": str(item.get("label") or fid)[:80],
                "secret": bool(item.get("secret", False)),
                "required": bool(item.get("required", True)),
                "help": str(item.get("help") or "")[:200],
            }
        )
    return out


def parse_injectors(text: str, fields: list[dict]) -> dict:
    from playbooks.models import HOST_KEY_VARS, SSH_ARG_VARS
    from runner.job import env_name_problem

    data = _load(text, _("Injectors")) or {}
    if not isinstance(data, dict) or set(data) - {"env", "extra_vars"} or not data:
        raise ValidationError(_("Injectors: “env” and/or “extra_vars” with names and templates"))
    ids = {f["id"] for f in fields}
    out = {}
    for section, rule in (("env", "env"), ("extra_vars", "var")):
        items = data.get(section) or {}
        if not isinstance(items, dict):
            raise ValidationError(_("Injectors: %(s)s is a mapping name: template") % {"s": section})
        clean = {}
        for name, template in items.items():
            name = str(name)
            if rule == "env":
                if problem := env_name_problem(name, translation.get_language()):
                    raise ValidationError(_("Environment variable %(n)s: %(p)s") % {"n": name, "p": problem})
                if name.upper().startswith("ANSIBLE_"):
                    raise ValidationError(
                        _("Environment variable %(n)s: ANSIBLE_* is reserved for Tachyon") % {"n": name}
                    )
            elif not VAR_NAME.match(name) or name.lower() in HOST_KEY_VARS | SSH_ARG_VARS:
                raise ValidationError(_("Variable “%(n)s” is not allowed") % {"n": name})
            if not isinstance(template, str) or len(template) > MAX_TEMPLATE:
                raise ValidationError(_("%(n)s: template as text, at most 500 characters") % {"n": name})
            unknown = set(PLACEHOLDER.findall(template)) - ids
            if unknown:
                raise ValidationError(_("%(n)s: unknown field %(f)s") % {"n": name, "f": ", ".join(sorted(unknown))})
            if "{{" in PLACEHOLDER.sub("", template) or "{%" in template:
                raise ValidationError(_("%(n)s: only placeholders of the form {{ field }}") % {"n": name})
            clean[name] = template
        if clean:
            out[section] = clean
    return out


def render(template: str, values: dict) -> str:
    return PLACEHOLDER.sub(lambda m: str(values.get(m.group(1), "")), template)


def inject(ctype, values: dict) -> tuple[dict, dict, list]:
    """(environment variables, variables, secrets to mask) for a job"""
    inj = ctype.injectors or {}
    env = {name: render(t, values) for name, t in (inj.get("env") or {}).items()}
    extra = {name: render(t, values) for name, t in (inj.get("extra_vars") or {}).items()}
    secrets = [str(values[f["id"]]) for f in ctype.fields if f["secret"] and values.get(f["id"])]
    return env, extra, secrets
