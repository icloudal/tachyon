"""Sortieren langer Listen auf dem Server, per Klick auf die Spaltenüberschrift (?sort=dauer oder ?sort=-dauer).

Kurze, vollständig geladene Tabellen sortiert static/js/tables.js im Browser, mit gleicher Optik und gleichen Regeln."""

import re
import unicodedata
from urllib.parse import urlencode

from django.db.models import BooleanField, Case, CharField, F, Func, IntegerField, Value, When
from django.db.models.functions import Collate, LPad, NullIf

MIN_ROWS = 3
DIGITS = 20
# Probleme zuerst; dieselbe Reihenfolge gilt im Browser (Filter status_rank)
STATUS_ORDER = (
    "failed", "error", "unreachable", "denied", "expired", "invalid", "locked", "waiting", "queued", "running",
    "pending", "changed", "canceled", "skipped", "ignored", "success", "approved", "started", "active", "ok",
)  # fmt: skip


def natural(expression):
    """Text wie im Browser: web2 vor web10, Umlaute richtig eingereiht; leerer Text gilt als NULL"""
    text = F(expression) if isinstance(expression, str) else expression
    pad = Func(text, Value(r"(\d+)"), Value("0" * DIGITS + r"\1"), Value("g"), function="REGEXP_REPLACE")
    cut = Func(pad, Value(rf"\d*(\d{{{DIGITS}}})"), Value(r"\1"), Value("g"), function="REGEXP_REPLACE")
    # Die Ersetzung ist teuer, darum nur für Texte mit Ziffern (das Prüfprotokoll kann sehr lang sein)
    padded = Case(
        When(_matches(text, rf"^\d{{1,{DIGITS}}}$"), then=LPad(text, DIGITS, Value("0"))),
        When(_matches(text, r"\d"), then=cut),
        default=text,
        output_field=CharField(),
    )
    return Collate(NullIf(padded, Value("")), "und-x-icu")


def _matches(expression, pattern):
    return Func(expression, Value(pattern), template="(%(expressions)s)", arg_joiner=" ~ ", output_field=BooleanField())


def status(field: str = "status"):
    whens = [When(**{field: key}, then=Value(n)) for n, key in enumerate(STATUS_ORDER)]
    return Case(*whens, default=Value(len(STATUS_ORDER)), output_field=IntegerField())


def natural_key(text: str) -> tuple:
    """Dasselbe wie natural() für Listen in Python"""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    return tuple(int(p) if n % 2 else p for n, p in enumerate(re.split(r"(\d+)", plain)))


class Sorting:
    """Sortierung einer Liste.

    columns: Name in der Adresse → (Ausdruck für die Datenbank oder Funktion für Python-Zeilen, zuerst absteigend?)
    base: übrige Parameter der Links; ohne Angabe alle der Adresse"""

    def __init__(self, columns: dict, params, base: str | None = None):
        self.columns = columns
        self.value = valid(columns, params.get("sort", ""))
        self.enabled = True
        if base is None:
            rest = params.copy()
            for key in ("sort", "format"):
                rest.pop(key, None)
            base = rest.urlencode()
        self.base = base

    @property
    def name(self) -> str:
        return self.value.removeprefix("-")

    @property
    def descending(self) -> bool:
        return self.value.startswith("-")

    def order(self, qs):
        """NULL ans Ende, bei Gleichstand das Neueste zuerst"""
        if not self.value:
            return qs
        by = self.columns[self.name][0]
        by = F(by) if isinstance(by, str) else by
        return qs.order_by(by.desc(nulls_last=True) if self.descending else by.asc(nulls_last=True), "-pk")

    def order_rows(self, rows: list) -> list:
        """Wie order() für eine Liste; bei Gleichstand bleibt deren Reihenfolge"""
        if not self.value:
            return rows
        key = self.columns[self.name][0]
        filled = [r for r in rows if key(r) not in (None, "")]
        empty = [r for r in rows if key(r) in (None, "")]
        return sorted(filled, key=key, reverse=self.descending) + empty

    def shown(self, rows) -> "Sorting":
        """Unter drei Zeilen gibt es nichts zu sortieren"""
        self.enabled = len(rows) >= MIN_ROWS
        return self

    def first_descending(self, name: str) -> bool:
        return self.columns[name][1]

    def link(self, name: str) -> str:
        """Ziel des nächsten Klicks: erste Richtung, umgekehrt, ursprüngliche Reihenfolge"""
        first, second = (f"-{name}", name) if self.first_descending(name) else (name, f"-{name}")
        following = {first: second, second: ""}.get(self.value, first)
        parts = [self.base, urlencode({"sort": following}) if following else ""]
        return "?" + "&".join(p for p in parts if p)


def valid(columns: dict, value: str) -> str:
    """Nur erlaubte Spalten, sonst leer"""
    return value if value.removeprefix("-") in columns else ""
