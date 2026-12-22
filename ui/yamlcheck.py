"""Live-Prüfung von YAML-Feldern im Editor

Nutzt dieselben Validatoren wie das Speichern, damit Editor und Formular dasselbe melden. Statische Inventories im
Format yaml werden nur syntaktisch und auf Verbindungs-Variablen geprüft; ansible-inventory läuft erst beim Speichern
"""

import yaml
from django.core.exceptions import ValidationError
from django.utils.translation import gettext as _

from tachyon import safeyaml

KINDS = ("extra_vars", "variables", "survey", "inventory")


class _DuplicateKeyLoader(yaml.SafeLoader):
    """SafeLoader, der doppelte Schlüssel sammelt statt still den letzten Wert zu nehmen"""

    def __init__(self, stream):
        super().__init__(stream)
        self.duplicates: list[tuple[str, int]] = []

    def construct_mapping(self, node, deep=False):
        seen = set()
        for key_node, _value in node.value:
            if isinstance(key_node, yaml.ScalarNode):
                if key_node.value in seen:
                    self.duplicates.append((key_node.value, key_node.start_mark.line + 1))
                seen.add(key_node.value)
        return super().construct_mapping(node, deep=deep)


def _problem(message: str, line: int | None = None, column: int | None = None, level: str = "error") -> dict:
    return {"line": line, "column": column, "message": message, "level": level}


def _syntax(text: str):
    """(Daten, Probleme). Bei Syntaxfehlern sind die Daten None"""
    loader = _DuplicateKeyLoader(text)
    try:
        data = safeyaml.load_with(loader)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        reason = getattr(exc, "problem", None) or str(exc).splitlines()[0]
        if "'\\t'" in str(exc):
            reason = _("Einrückung mit Tabulator, YAML erlaubt nur Leerzeichen")
        if mark is None:
            return None, [_problem(_("YAML ungültig: %(reason)s") % {"reason": reason})]
        line, column = mark.line + 1, mark.column + 1
        return None, [
            _problem(
                _("Zeile %(line)s, Spalte %(column)s: %(reason)s") % {"line": line, "column": column, "reason": reason},
                line,
                column,
            )
        ]
    finally:
        loader.dispose()
    problems = [
        _problem(
            _("Zeile %(line)s: «%(key)s» kommt doppelt vor, es gilt nur der letzte Wert") % {"line": line, "key": key},
            line,
            level="warning",
        )
        for key, line in loader.duplicates
    ]
    return data, problems


def _messages(exc: ValidationError) -> list[dict]:
    return [_problem(m) for m in exc.messages]


def check(kind: str, text: str, fmt: str = "") -> list[dict]:
    if kind not in KINDS:
        raise ValueError(kind)
    if not (text or "").strip():
        return []
    if kind == "inventory" and fmt != "yaml":
        return []
    data, problems = _syntax(text)
    if data is None and problems:
        return problems
    try:
        if kind == "extra_vars":
            from playbooks.models import validate_extra_vars

            validate_extra_vars(text)
        elif kind == "variables":
            from environments.models import validate_variables

            validate_variables(text)
        elif kind == "survey":
            from playbooks.survey import parse_survey

            parse_survey(text)
        else:
            _check_inventory(data)
    except ValidationError as exc:
        problems = _messages(exc) + problems
    return problems


def _check_inventory(data) -> None:
    from inventories.parse import InventoryError, check_connection_vars

    if isinstance(data, dict) and "plugin" in data:
        raise ValidationError(_("Plugins sind in statischen Inventories nicht erlaubt"))
    var_sets = []

    def walk(group):
        if not isinstance(group, dict):
            return
        var_sets.append(group.get("vars"))
        for host_vars in (group.get("hosts") or {}).values() if isinstance(group.get("hosts"), dict) else []:
            var_sets.append(host_vars)
        children = group.get("children")
        if isinstance(children, dict):
            for child in children.values():
                walk(child)

    if isinstance(data, dict):
        for group in data.values():
            walk(group)
    try:
        check_connection_vars(var_sets)
    except InventoryError as exc:
        raise ValidationError(str(exc)) from exc
