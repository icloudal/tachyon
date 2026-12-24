"""Survey and "Prompt on launch": questions when starting a job

The questions are YAML in the job template, for example:

    - var: target_env
      label: Environment
      type: choice
      choices: [test, prod]
      default: test
      required: true
    - var: db_password
      type: password

Answers become variables of the job. They count as "unsafe": Ansible does not evaluate Jinja in them, so nobody can
run code in the runner through an input field"""

import re
from dataclasses import dataclass, field

import yaml
from django import forms
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy

from playbooks.models import validate_limit, validate_tags
from tachyon import safeyaml

TYPES = ("text", "textarea", "integer", "float", "choice", "multichoice", "password", "boolean")
VAR = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
MAX_QUESTIONS = 30
MAX_TEXT = 4000
KEYS = {"var", "label", "help", "type", "required", "default", "choices", "min", "max"}


def parse_survey(text: str) -> list[dict]:
    """Checks the YAML and returns the questions in normalized form. ValidationError with an understandable message"""
    if not (text or "").strip():
        return []
    try:
        data = safeyaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise ValidationError(_("Survey: invalid YAML (%(err)s)") % {"err": str(exc).splitlines()[0]}) from exc
    if not isinstance(data, list):
        raise ValidationError(_("Survey: a list of questions is expected"))
    if len(data) > MAX_QUESTIONS:
        raise ValidationError(_("Survey: at most %(n)s questions") % {"n": MAX_QUESTIONS})
    out, seen = [], set()
    for i, q in enumerate(data, 1):
        if not isinstance(q, dict):
            raise ValidationError(_("Survey: question %(i)s is not an object") % {"i": i})
        unknown = set(q) - KEYS
        if unknown:
            raise ValidationError(
                _("Survey: question %(i)s has unknown fields: %(f)s") % {"i": i, "f": ", ".join(sorted(unknown))}
            )
        var = str(q.get("var", ""))
        if not VAR.match(var) or var.lower().startswith("ansible_"):
            raise ValidationError(_("Survey: question %(i)s needs a valid variable name (not ansible_…)") % {"i": i})
        if var in seen:
            raise ValidationError(_("Survey: variable %(v)s is duplicated") % {"v": var})
        seen.add(var)
        kind = q.get("type", "text")
        if kind not in TYPES:
            raise ValidationError(_("Survey: type of %(v)s must be one of %(t)s") % {"v": var, "t": ", ".join(TYPES)})
        choices = q.get("choices") or []
        if kind in ("choice", "multichoice"):
            if (
                not isinstance(choices, list)
                or not choices
                or not all(isinstance(c, (str, int, float)) for c in choices)
            ):
                raise ValidationError(_("Survey: %(v)s needs a “choices” list") % {"v": var})
            choices = [str(c) for c in choices]
        item = {
            "var": var,
            "label": str(q.get("label") or var)[:200],
            "help": str(q.get("help") or "")[:500],
            "type": kind,
            "required": bool(q.get("required", False)),
            "choices": choices,
            "min": q.get("min"),
            "max": q.get("max"),
            "default": q.get("default"),
        }
        if kind == "password" and item["default"] not in (None, ""):
            raise ValidationError(_("Survey: password questions must not have a default (%(v)s)") % {"v": var})
        if item["default"] is not None:
            try:
                _clean_value(item, item["default"])
            except ValidationError as exc:
                raise ValidationError(
                    _("Survey: default of %(v)s: %(e)s") % {"v": var, "e": " ".join(exc.messages)}
                ) from exc
        out.append(item)
    return out


def _no_jinja(value: str) -> str:
    if any(d in value for d in ("{{", "{%", "{#")):
        # Double safety: values are "unsafe" anyway, Jinja brackets are still almost always a mistake
        raise ValidationError(_("Jinja expressions ({{ … }}) are not allowed in answers"))
    return value


def _clean_value(q: dict, value):
    kind = q["type"]
    if kind == "boolean":
        if isinstance(value, bool):
            return value
        if str(value).lower() in ("true", "1", "on", "yes"):
            return True
        if str(value).lower() in ("false", "0", "off", "no", ""):
            return False
        raise ValidationError(_("Yes or no expected"))
    if kind in ("integer", "float"):
        try:
            num = int(value) if kind == "integer" else float(value)
        except (TypeError, ValueError) as exc:
            raise ValidationError(_("Number expected")) from exc
        if isinstance(value, bool):
            raise ValidationError(_("Number expected"))
        if q.get("min") is not None and num < q["min"]:
            raise ValidationError(_("At least %(n)s") % {"n": q["min"]})
        if q.get("max") is not None and num > q["max"]:
            raise ValidationError(_("At most %(n)s") % {"n": q["max"]})
        return num
    if kind == "multichoice":
        values = value if isinstance(value, list) else [value]
        values = [str(v) for v in values]
        bad = [v for v in values if v not in q["choices"]]
        if bad:
            raise ValidationError(_("Invalid choice: %(v)s") % {"v": ", ".join(bad)})
        return values
    text = "" if value is None else str(value)
    if len(text) > MAX_TEXT:
        raise ValidationError(_("At most %(n)s characters") % {"n": MAX_TEXT})
    if kind == "choice" and text not in q["choices"]:
        raise ValidationError(_("Invalid choice: %(v)s") % {"v": text})
    if kind != "password":
        _no_jinja(text)
    for bound, fn, msg in (
        ("min", lambda: len(text) < q["min"], _("At least %(n)s characters")),
        ("max", lambda: len(text) > q["max"], _("At most %(n)s characters")),
    ):
        if kind in ("text", "textarea", "password") and isinstance(q.get(bound), int) and fn():
            raise ValidationError(msg % {"n": q[bound]})
    return text


def _empty(value) -> bool:
    return value is None or value == "" or value == []


@dataclass
class Launch:
    """Values for a job: overrides from the start form or the API"""

    limit: str
    tags: str
    skip_tags: str
    inventory: object
    vars: dict = field(default_factory=dict)
    secret_vars: dict = field(default_factory=dict)
    environment: object = None
    # Changed values only: verbosity, forks, diff, become, timeout_seconds, environment (ID), extra_vars
    options: dict = field(default_factory=dict)

    def audit(self) -> dict:
        data = {"vars": self.vars}
        if self.options:
            data["options"] = {k: v for k, v in self.options.items() if k != "extra_vars"}
            if self.options.get("extra_vars"):
                data["extra_vars"] = sorted(self.options["extra_vars"])
        if self.secret_vars:
            data["hidden_vars"] = sorted(self.secret_vars)  # only the names (key without "secret", otherwise masked)
        return data


OPTION_RANGES = {"verbosity": (0, 4), "forks": (1, 100), "timeout_seconds": (60, 86400)}
EXTRA_VARS_MAX = 64 * 1024


def _int_option(name, value, errors):
    lo, hi = OPTION_RANGES[name]
    try:
        number = int(value)
    except (TypeError, ValueError):
        number = None
    if number is None or isinstance(value, bool) or not lo <= number <= hi:
        errors.append(_("%(name)s: number from %(lo)s to %(hi)s") % {"name": name, "lo": lo, "hi": hi})
        return None
    return number


def _launch_var_names(data: dict) -> None:
    """Without edit permission: only ordinary variable names, no connection or Ansible variables"""
    import re

    for key in data:
        name = str(key)
        if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", name):
            raise ValidationError(_("Invalid variable name: %(n)s") % {"n": name[:64]})
        if name.lower().startswith("ansible_"):
            raise ValidationError(_("Only editors may set “ansible_…” variables at launch: %(n)s") % {"n": name})


def _resolve_options(template, answers: dict, allowed: dict, launch, errors, full: bool = False) -> None:
    """Run options, environment and free variables; only what is allowed and differs from the template"""
    import json

    from playbooks.models import check_vars, parse_extra_vars

    if allowed["options"] and isinstance(answers.get("options"), dict):
        given = answers["options"]
        for name in ("verbosity", "forks", "timeout_seconds"):
            if given.get(name) not in (None, ""):
                value = _int_option(name, given[name], errors)
                if value is not None and value != getattr(template, name):
                    launch.options[name] = value
        for name in ("diff", "become"):
            if name in given and given[name] is not None:
                value = given[name] in (True, "true", "on", "1", 1)
                if value != getattr(template, name):
                    launch.options[name] = value
    if allowed["environment"] and "environment" in answers:
        raw = answers.get("environment")
        if raw in (None, ""):
            env = None
        elif str(raw).isdigit():
            env = template.project.environments.filter(pk=int(raw)).first()
            if env is None:
                errors.append(_("Environment not found"))
        else:
            env, raw = None, "?"
            errors.append(_("Environment not found"))
        if raw != "?" and env != template.environment:
            launch.environment = env
            launch.options["environment"] = env.pk if env else None
    if allowed["variables"] and answers.get("extra_vars") not in (None, "", {}):
        raw = answers["extra_vars"]
        try:
            data = parse_extra_vars(raw) if isinstance(raw, str) else raw
            if not isinstance(data, dict):
                raise ValidationError(_("Extra variables must be a YAML mapping, e.g. “version: 2”"))
            if len(json.dumps(data, default=str)) > EXTRA_VARS_MAX:
                raise ValidationError(_("Extra variables: at most 64 KB"))
            check_vars(data)
            if not full:
                _launch_var_names(data)
        except ValidationError as exc:
            errors.extend(exc.messages)
        else:
            launch.options["extra_vars"] = json.loads(json.dumps(data, default=str))


def resolve(template, answers: dict | None = None, *, replay: bool = False, full: bool = False) -> Launch:
    """Check answers and merge them with the defaults of the template. Without answers the default values apply (e.g.
    for schedules). A missing required answer raises a ValidationError. replay: rerun with the values of an old job,
    then limit, tags and inventory also apply without "ask at start". full: editors may change everything, including
    what the template does not ask for"""
    answers = answers or {}
    errors = []
    launch = Launch(
        limit=template.limit,
        tags=template.tags,
        skip_tags=template.skip_tags,
        inventory=template.inventory,
        environment=template.environment,
    )
    replay = replay or full
    allowed = {
        "options": template.ask_options or replay,
        "environment": template.ask_environment or replay,
        "variables": template.ask_variables or replay,
    }
    _resolve_options(template, answers, allowed, launch, errors, full)
    if (template.ask_limit or replay) and "limit" in answers:
        value = str(answers.get("limit") or "").strip()
        try:
            validate_limit(value)
            launch.limit = value
        except ValidationError as exc:
            errors.append(_("Limit: %(e)s") % {"e": " ".join(exc.messages)})
    if template.ask_tags or replay:
        for key in ("tags", "skip_tags"):
            if key in answers:
                value = str(answers.get(key) or "").strip()
                try:
                    validate_tags(value)
                    setattr(launch, key, value)
                except ValidationError as exc:
                    errors.append(f"{key}: {' '.join(exc.messages)}")
    if (template.ask_inventory or replay) and answers.get("inventory") not in (None, ""):
        inv = (
            template.project.inventories.filter(pk=str(answers["inventory"])).first()
            if str(answers["inventory"]).isdigit()
            else None
        )
        if inv is None:
            errors.append(_("Inventory not found"))
        else:
            launch.inventory = inv
    given = answers.get("vars") or {}
    if not isinstance(given, dict):
        errors.append(_("vars must be an object"))
        given = {}
    for q in template.survey():
        raw = given.get(q["var"])
        if _empty(raw):
            raw = q["default"]
        if _empty(raw):
            if q["required"]:
                errors.append(_("“%(l)s” is required") % {"l": q["label"]})
            continue
        try:
            value = _clean_value(q, raw)
        except ValidationError as exc:
            errors.append(f"{q['label']}: {' '.join(exc.messages)}")
            continue
        (launch.secret_vars if q["type"] == "password" else launch.vars)[q["var"]] = value
    if errors:
        raise ValidationError(errors)
    return launch


class LaunchForm(forms.Form):
    """Start form: fields the template asks for and the survey questions"""

    # Sections of the form, so that long forms stay clear
    SECTIONS = (
        ("target", gettext_lazy("Target"), ("inventory", "limit")),
        ("tags", gettext_lazy("Tags"), ("tags", "skip_tags")),
        ("vars", gettext_lazy("Variables"), ("environment", "extra_vars")),
        ("options", gettext_lazy("Execution"), ("verbosity", "forks", "timeout_seconds", "diff", "become")),
    )

    def __init__(self, *args, template, full=False, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.template = template
        self.full = full
        ask = {
            "inventory": template.ask_inventory or full,
            "limit": template.ask_limit or full,
            "tags": template.ask_tags or full,
            "variables": template.ask_variables or full,
            "options": template.ask_options or full,
            "environment": template.ask_environment or full,
        }
        if ask["inventory"]:
            self.fields["inventory"] = forms.ModelChoiceField(
                label=gettext_lazy("Inventory"),
                queryset=template.project.inventories.order_by("name"),
                initial=template.inventory_id,
                empty_label=None,
            )
        if ask["limit"]:
            self.fields["limit"] = forms.CharField(
                label=gettext_lazy("Limit"),
                required=False,
                initial=template.limit,
                help_text=gettext_lazy("Hosts or groups, e.g. web01 or webserver:!web03"),
            )
        if ask["tags"]:
            self.fields["tags"] = forms.CharField(label=gettext_lazy("Tags"), required=False, initial=template.tags)
            self.fields["skip_tags"] = forms.CharField(
                label=gettext_lazy("Skip tags"), required=False, initial=template.skip_tags
            )
        if ask["environment"]:
            self.fields["environment"] = forms.ModelChoiceField(
                label=gettext_lazy("Environment"),
                queryset=template.project.environments.order_by("name"),
                initial=template.environment_id,
                required=False,
                empty_label=gettext_lazy("No environment"),
            )
        if ask["variables"]:
            self.fields["extra_vars"] = forms.CharField(
                label=gettext_lazy("Extra variables (YAML)"),
                required=False,
                widget=forms.Textarea(attrs={"rows": 5, "spellcheck": "false", "data-yaml": "extra_vars"}),
                help_text=gettext_lazy("Only for this job; they override template variables with the same name"),
            )
        if ask["options"]:
            self.fields["verbosity"] = forms.TypedChoiceField(
                label=gettext_lazy("Verbosity"),
                choices=[(0, "normal"), (1, "-v"), (2, "-vv"), (3, "-vvv"), (4, "-vvvv")],
                coerce=int,
                initial=template.verbosity,
            )
            self.fields["forks"] = forms.IntegerField(
                label=gettext_lazy("Forks"), min_value=1, max_value=100, initial=template.forks
            )
            self.fields["timeout_seconds"] = forms.IntegerField(
                label=gettext_lazy("Time limit in seconds"),
                min_value=60,
                max_value=86400,
                initial=template.timeout_seconds,
            )
            self.fields["diff"] = forms.BooleanField(label=gettext_lazy("Diff"), required=False, initial=template.diff)
            self.fields["become"] = forms.BooleanField(
                label=gettext_lazy("become (sudo)"), required=False, initial=template.become
            )
        for q in template.survey():
            self.fields["v_" + q["var"]] = _field(q)

    def sections(self):
        """[(key, title, [BoundField])] for the page template; the survey questions are a separate section"""
        # What the template does not ask for is only shown to editors, collapsed with "as in the template"
        t = self.template
        asked = {
            "target": t.ask_inventory or t.ask_limit,
            "tags": t.ask_tags,
            "vars": t.ask_variables or t.ask_environment,
            "options": t.ask_options,
        }
        out = []
        for key, title, names in self.SECTIONS:
            fields = [self[n] for n in names if n in self.fields]
            if not fields:
                continue
            if self.full and not asked[key]:
                collapsed = not any(f.errors for f in fields)
                out.append((key, title, "", fields, str(gettext_lazy("As in the template")), collapsed))
            else:
                out.append((key, title, "", fields, "", False))
        survey = [self[n] for n in self.fields if n.startswith("v_")]
        if survey:
            out.append(("survey", gettext_lazy("Questions"), "", survey, "", False))
        return out

    def answers(self) -> dict:
        data = self.cleaned_data
        out = {k: data[k] for k in ("limit", "tags", "skip_tags", "extra_vars") if k in data}
        if "inventory" in data:
            out["inventory"] = data["inventory"].pk
        if "environment" in self.fields:
            out["environment"] = data["environment"].pk if data.get("environment") else ""
        if "verbosity" in self.fields:
            out["options"] = {k: data.get(k) for k in ("verbosity", "forks", "timeout_seconds", "diff", "become")}
        out["vars"] = {k[2:]: v for k, v in data.items() if k.startswith("v_")}
        return out


def _field(q: dict) -> forms.Field:
    common = {"label": q["label"], "required": q["required"] and q["type"] != "boolean", "help_text": q["help"]}
    default = q["default"]
    kind = q["type"]
    if kind == "textarea":
        return forms.CharField(widget=forms.Textarea(attrs={"rows": 4}), initial=default, **common)
    if kind == "password":
        return forms.CharField(widget=forms.PasswordInput(attrs={"autocomplete": "off"}), strip=False, **common)
    if kind == "integer":
        return forms.IntegerField(initial=default, min_value=q["min"], max_value=q["max"], **common)
    if kind == "float":
        return forms.FloatField(initial=default, min_value=q["min"], max_value=q["max"], **common)
    if kind == "boolean":
        return forms.BooleanField(initial=bool(default), **common)
    if kind == "choice":
        return forms.ChoiceField(choices=[(c, c) for c in q["choices"]], initial=default, **common)
    if kind == "multichoice":
        return forms.MultipleChoiceField(
            choices=[(c, c) for c in q["choices"]], initial=default, widget=forms.CheckboxSelectMultiple, **common
        )
    return forms.CharField(initial=default, **common)
