"""Sort long lists on the server by clicking the column title (?sort=duration or ?sort=-duration).

Short, completely loaded tables are sorted by static/js/tables.js in the browser, with the same look and the same
rules."""

import re
import unicodedata
from urllib.parse import urlencode

from django.db.models import BooleanField, Case, CharField, F, Func, IntegerField, Value, When
from django.db.models.functions import Collate, LPad, NullIf

MIN_ROWS = 3
DIGITS = 20
# Problems first; the same order applies in the browser (filter status_rank)
STATUS_ORDER = (
    "failed", "error", "unreachable", "denied", "expired", "invalid", "locked", "waiting", "queued", "running",
    "pending", "changed", "canceled", "skipped", "ignored", "success", "approved", "started", "active", "ok",
)  # fmt: skip


def natural(expression):
    """Text as in the browser: web2 before web10, umlauts in the right place; empty text counts as NULL"""
    text = F(expression) if isinstance(expression, str) else expression
    pad = Func(text, Value(r"(\d+)"), Value("0" * DIGITS + r"\1"), Value("g"), function="REGEXP_REPLACE")
    cut = Func(pad, Value(rf"\d*(\d{{{DIGITS}}})"), Value(r"\1"), Value("g"), function="REGEXP_REPLACE")
    # The replacement is expensive, so only for texts with digits (the audit log can be very long)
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
    """The same as natural() for lists in Python"""
    plain = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    return tuple(int(p) if n % 2 else p for n, p in enumerate(re.split(r"(\d+)", plain)))


class Sorting:
    """Sorting of a list.

    columns: name in the address → (expression for the database or function for Python rows, descending first?)
    base: other parameters of the links; without a value all those of the address"""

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
        """NULL at the end, in a tie the newest first"""
        if not self.value:
            return qs
        by = self.columns[self.name][0]
        by = F(by) if isinstance(by, str) else by
        return qs.order_by(by.desc(nulls_last=True) if self.descending else by.asc(nulls_last=True), "-pk")

    def order_rows(self, rows: list) -> list:
        """Like order() for a list; in a tie its order stays"""
        if not self.value:
            return rows
        key = self.columns[self.name][0]
        filled = [r for r in rows if key(r) not in (None, "")]
        empty = [r for r in rows if key(r) in (None, "")]
        return sorted(filled, key=key, reverse=self.descending) + empty

    def shown(self, rows) -> "Sorting":
        """Below three rows there is nothing to sort"""
        self.enabled = len(rows) >= MIN_ROWS
        return self

    def first_descending(self, name: str) -> bool:
        return self.columns[name][1]

    def link(self, name: str) -> str:
        """Target of the next click: first direction, reversed, original order"""
        first, second = (f"-{name}", name) if self.first_descending(name) else (name, f"-{name}")
        following = {first: second, second: ""}.get(self.value, first)
        parts = [self.base, urlencode({"sort": following}) if following else ""]
        return "?" + "&".join(p for p in parts if p)


def valid(columns: dict, value: str) -> str:
    """Allowed columns only, otherwise empty"""
    return value if value.removeprefix("-") in columns else ""
