"""YAML laden mit Grenzen: Grösse, Tiefe und Zahl der Knoten nach dem Auflösen von Aliasen

yaml.safe_load erlaubt Anker und Aliase. Wenige hundert Byte («Billion Laughs») ergeben sonst Milliarden Knoten
und blockieren den Server beim Prüfen oder Speichern. Anker bleiben erlaubt, nur die Gesamtgrösse ist begrenzt.
"""

import yaml
from django.utils.translation import gettext

MAX_BYTES = 1024 * 1024
MAX_NODES = 100_000
MAX_DEPTH = 64


def check_node(node, max_nodes: int = MAX_NODES, max_depth: int = MAX_DEPTH) -> None:
    """Zählt Knoten so, wie sie nach dem Auflösen von Aliasen entstehen"""
    count = 0
    stack = [(node, 1)]
    while stack:
        current, depth = stack.pop()
        count += 1
        if count > max_nodes:
            raise yaml.YAMLError(gettext("YAML zu gross: mehr als %(n)s Werte (auch über Aliase)") % {"n": max_nodes})
        if depth > max_depth:
            raise yaml.YAMLError(gettext("YAML zu tief verschachtelt: mehr als %(n)s Ebenen") % {"n": max_depth})
        if isinstance(current, yaml.MappingNode):
            for key, value in current.value:
                stack.append((key, depth + 1))
                stack.append((value, depth + 1))
        elif isinstance(current, yaml.SequenceNode):
            stack.extend((item, depth + 1) for item in current.value)


def load_with(loader):
    """Ein einzelnes Dokument mit einem vorhandenen Loader laden (z. B. mit eigener Duplikat-Erkennung)"""
    node = loader.get_single_node()
    if node is None:
        return None
    check_node(node)
    try:
        return loader.construct_document(node)
    except (ValueError, OverflowError) as exc:  # z. B. ein Datum 2026-99-99
        raise yaml.YAMLError(gettext("YAML enthält einen ungültigen Wert: %(e)s") % {"e": exc}) from exc


def safe_load(text, loader_class=yaml.SafeLoader):
    if text is None:
        return None
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    if len(text) > MAX_BYTES:
        raise yaml.YAMLError(gettext("YAML zu gross: höchstens 1 MB"))
    loader = loader_class(text)
    try:
        return load_with(loader)
    finally:
        loader.dispose()
