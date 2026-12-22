"""Eigene Credential-Typen: Felder und wie die Werte in den Job kommen (Umgebungsvariablen, Variablen)

Definition als YAML durch Admins. Platzhalter nur in der Form {{ feld }}; Tachyon setzt die Werte selbst ein, es wird
kein Jinja ausgewertet. Geheime Felder werden verschlüsselt gespeichert und im Output maskiert
"""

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
        raise ValidationError(_("%(what)s: kein gültiges YAML") % {"what": what}) from exc
    return data


def parse_fields(text: str) -> list[dict]:
    data = _load(text, _("Felder"))
    if not isinstance(data, list) or not data:
        raise ValidationError(_("Felder: Liste mit mindestens einem Feld, z. B. «- id: token»"))
    if len(data) > MAX_FIELDS:
        raise ValidationError(_("Felder: höchstens %(n)s") % {"n": MAX_FIELDS})
    out, seen = [], set()
    allowed = {"id", "label", "secret", "required", "help"}
    for item in data:
        if not isinstance(item, dict) or set(item) - allowed:
            raise ValidationError(_("Felder: erlaubt sind id, label, secret, required, help"))
        fid = str(item.get("id", ""))
        if not FIELD_ID.match(fid):
            raise ValidationError(_("Feld-ID «%(id)s»: Kleinbuchstaben, Ziffern und _") % {"id": fid})
        if fid in seen:
            raise ValidationError(_("Feld-ID «%(id)s» doppelt") % {"id": fid})
        seen.add(fid)
        for key in ("secret", "required"):
            if key in item and not isinstance(item[key], bool):
                raise ValidationError(_("Feld «%(id)s»: %(key)s ist true oder false") % {"id": fid, "key": key})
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

    data = _load(text, _("Injektoren")) or {}
    if not isinstance(data, dict) or set(data) - {"env", "extra_vars"} or not data:
        raise ValidationError(_("Injektoren: «env» und/oder «extra_vars» mit Namen und Vorlage"))
    ids = {f["id"] for f in fields}
    out = {}
    for section, rule in (("env", "env"), ("extra_vars", "var")):
        items = data.get(section) or {}
        if not isinstance(items, dict):
            raise ValidationError(_("Injektoren: %(s)s ist eine Zuordnung Name: Vorlage") % {"s": section})
        clean = {}
        for name, template in items.items():
            name = str(name)
            if rule == "env":
                if problem := env_name_problem(name, translation.get_language()):
                    raise ValidationError(_("Umgebungsvariable %(n)s: %(p)s") % {"n": name, "p": problem})
                if name.upper().startswith("ANSIBLE_"):
                    raise ValidationError(_("Umgebungsvariable %(n)s: ANSIBLE_* ist Tachyon vorbehalten") % {"n": name})
            elif not VAR_NAME.match(name) or name.lower() in HOST_KEY_VARS | SSH_ARG_VARS:
                raise ValidationError(_("Variable «%(n)s» ist nicht erlaubt") % {"n": name})
            if not isinstance(template, str) or len(template) > MAX_TEMPLATE:
                raise ValidationError(_("%(n)s: Vorlage als Text, höchstens 500 Zeichen") % {"n": name})
            unknown = set(PLACEHOLDER.findall(template)) - ids
            if unknown:
                raise ValidationError(_("%(n)s: unbekanntes Feld %(f)s") % {"n": name, "f": ", ".join(sorted(unknown))})
            if "{{" in PLACEHOLDER.sub("", template) or "{%" in template:
                raise ValidationError(_("%(n)s: nur Platzhalter der Form {{ feld }}") % {"n": name})
            clean[name] = template
        if clean:
            out[section] = clean
    return out


def render(template: str, values: dict) -> str:
    return PLACEHOLDER.sub(lambda m: str(values.get(m.group(1), "")), template)


def inject(ctype, values: dict) -> tuple[dict, dict, list]:
    """(Umgebungsvariablen, Variablen, Geheimnisse zum Maskieren) für einen Job"""
    inj = ctype.injectors or {}
    env = {name: render(t, values) for name, t in (inj.get("env") or {}).items()}
    extra = {name: render(t, values) for name, t in (inj.get("extra_vars") or {}).items()}
    secrets = [str(values[f["id"]]) for f in ctype.fields if f["secret"] and values.get(f["id"])]
    return env, extra, secrets
