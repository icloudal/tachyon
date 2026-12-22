"""Environments: Variablen und Umgebungsvariablen, die mehrere Job-Templates gemeinsam nutzen

Secrets gehören nicht hierher, sondern in Credentials oder ansible-vault. Deshalb werden Variablen mit
Secret-Namen und Klartext-Wert abgelehnt, genau wie bei den extra_vars eines Job-Templates
"""

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import translation
from django.utils.translation import gettext_lazy as _

from playbooks.models import (
    _is_secret_key,
    connection_error,
    connection_var_problems,
    parse_extra_vars,
    plaintext_secrets,
)
from projects.models import Project
from runner.job import ENV_VALUE_MAX, env_name_problem

ENV_MAX_LINES = 100
# Gründe aus runner/job.py (ohne Django) für die Oberfläche übersetzt
PROBLEMS = {
    "Name ungültig (Buchstaben, Ziffern, _; nicht mit Ziffer beginnen)": _(
        "Name ungültig (Buchstaben, Ziffern, _; nicht mit Ziffer beginnen)"
    ),
    "von Tachyon festgelegt oder sicherheitsrelevant": _("von Tachyon festgelegt oder sicherheitsrelevant"),
}


def validate_variables(text: str) -> None:
    data = parse_extra_vars(text)
    if bad := connection_var_problems(data):
        raise ValidationError(connection_error(bad))
    found = plaintext_secrets(data)
    if found:
        raise ValidationError(
            _(
                "Die Variablen enthalten Secrets im Klartext (%(names)s). Lege sie als Credential oder "
                "verschlüsselt mit ansible-vault ab und referenziere sie per Jinja, z. B. «{{ vault_db_password }}»"
            )
            % {"names": ", ".join(found)}
        )


def parse_env_vars(text: str) -> dict:
    """Eine Variable pro Zeile im Format NAME=Wert. Leere Zeilen und Zeilen mit # am Anfang werden ignoriert"""
    out: dict[str, str] = {}
    errors = []
    lines = [(n, line.strip()) for n, line in enumerate((text or "").splitlines(), start=1)]
    lines = [(n, line) for n, line in lines if line and not line.startswith("#")]
    if len(lines) > ENV_MAX_LINES:
        raise ValidationError(_("Höchstens %(n)s Umgebungsvariablen") % {"n": ENV_MAX_LINES})
    for n, line in lines:
        name, sep, value = line.partition("=")
        name = name.strip()
        if not sep:
            errors.append(_("Zeile %(n)s: Format NAME=Wert") % {"n": n})
        elif problem := env_name_problem(name, translation.get_language()):
            errors.append(
                _("Zeile %(n)s: %(name)s ist nicht erlaubt, %(problem)s")
                % {"n": n, "name": name, "problem": PROBLEMS.get(problem, problem)}
            )
        elif _is_secret_key(name):
            errors.append(
                _("Zeile %(n)s: %(name)s sieht nach einem Secret aus. Secrets gehören in ein Credential")
                % {"n": n, "name": name}
            )
        elif name in out:
            errors.append(_("Zeile %(n)s: %(name)s kommt doppelt vor") % {"n": n, "name": name})
        elif len(value) > ENV_VALUE_MAX:
            errors.append(_("Zeile %(n)s: Wert zu lang (höchstens %(max)s Zeichen)") % {"n": n, "max": ENV_VALUE_MAX})
        else:
            out[name] = value.strip()
    if errors:
        raise ValidationError(errors)
    return out


def validate_env_vars(text: str) -> None:
    parse_env_vars(text)


class Environment(models.Model):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="environments")
    name = models.CharField(_("Name"), max_length=100)
    description = models.TextField(_("Beschreibung"), blank=True)
    variables = models.TextField(
        _("Variablen (YAML)"),
        blank=True,
        validators=[validate_variables],
        help_text=_("Werden als extra_vars übergeben. Bei gleichem Namen gilt der Wert aus dem Job-Template"),
    )
    env_vars = models.TextField(
        _("Umgebungsvariablen"),
        blank=True,
        validators=[validate_env_vars],
        help_text=_("Eine pro Zeile im Format NAME=Wert, z. B. HTTPS_PROXY=http://proxy:3128"),
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]
        constraints = [models.UniqueConstraint(fields=["project", "name"], name="unique_environment_name")]

    def __str__(self) -> str:
        return self.name

    def variables_dict(self) -> dict:
        return parse_extra_vars(self.variables)

    def env_vars_dict(self) -> dict:
        return parse_env_vars(self.env_vars)
