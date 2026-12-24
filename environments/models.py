"""Environments: variables and environment variables that several job templates share

Secrets do not belong here but in credentials or ansible-vault. Therefore variables with secret names and plain text
values are rejected, just like in the extra_vars of a job template"""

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
# Reasons from runner/job.py (without Django), translated for the interface
PROBLEMS = {
    "Invalid name (letters, digits, _; must not start with a digit)": _(
        "Invalid name (letters, digits, _; must not start with a digit)"
    ),
    "set by Tachyon or security-relevant": _("set by Tachyon or security-relevant"),
}


def validate_variables(text: str) -> None:
    data = parse_extra_vars(text)
    if bad := connection_var_problems(data):
        raise ValidationError(connection_error(bad))
    found = plaintext_secrets(data)
    if found:
        raise ValidationError(
            _(
                "The variables contain plaintext secrets (%(names)s). Store them as a credential or encrypted "
                "with ansible-vault and reference them with Jinja, e.g. “{{ vault_db_password }}”"
            )
            % {"names": ", ".join(found)}
        )


def parse_env_vars(text: str) -> dict:
    """One variable per line in the format NAME=value. Empty lines and lines starting with # are ignored"""
    out: dict[str, str] = {}
    errors = []
    lines = [(n, line.strip()) for n, line in enumerate((text or "").splitlines(), start=1)]
    lines = [(n, line) for n, line in lines if line and not line.startswith("#")]
    if len(lines) > ENV_MAX_LINES:
        raise ValidationError(_("At most %(n)s environment variables") % {"n": ENV_MAX_LINES})
    for n, line in lines:
        name, sep, value = line.partition("=")
        name = name.strip()
        if not sep:
            errors.append(_("Line %(n)s: format NAME=value") % {"n": n})
        elif problem := env_name_problem(name, translation.get_language()):
            errors.append(
                _("Line %(n)s: %(name)s is not allowed, %(problem)s")
                % {"n": n, "name": name, "problem": PROBLEMS.get(problem, problem)}
            )
        elif _is_secret_key(name):
            errors.append(
                _("Line %(n)s: %(name)s looks like a secret. Secrets belong in a credential") % {"n": n, "name": name}
            )
        elif name in out:
            errors.append(_("Line %(n)s: %(name)s appears twice") % {"n": n, "name": name})
        elif len(value) > ENV_VALUE_MAX:
            errors.append(_("Line %(n)s: value too long (at most %(max)s characters)") % {"n": n, "max": ENV_VALUE_MAX})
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
    description = models.TextField(_("Description"), blank=True)
    variables = models.TextField(
        _("Variables (YAML)"),
        blank=True,
        validators=[validate_variables],
        help_text=_("Passed as extra_vars. If a name exists in both, the value from the job template wins"),
    )
    env_vars = models.TextField(
        _("Environment variables"),
        blank=True,
        validators=[validate_env_vars],
        help_text=_("One per line in the format NAME=value, e.g. HTTPS_PROXY=http://proxy:3128"),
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
