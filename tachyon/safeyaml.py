"""Load YAML with limits: size, depth and number of nodes after resolving aliases

yaml.safe_load allows anchors and aliases. A few hundred bytes ("billion laughs") would otherwise result in billions
of nodes and block the server while checking or saving. Anchors stay allowed, only the total size is limited."""

import yaml
from django.utils.translation import gettext

MAX_BYTES = 1024 * 1024
MAX_NODES = 100_000
MAX_DEPTH = 64


def check_node(node, max_nodes: int = MAX_NODES, max_depth: int = MAX_DEPTH) -> None:
    """Counts nodes the way they result from resolving aliases"""
    count = 0
    stack = [(node, 1)]
    while stack:
        current, depth = stack.pop()
        count += 1
        if count > max_nodes:
            raise yaml.YAMLError(
                gettext("YAML too large: more than %(n)s values (including aliases)") % {"n": max_nodes}
            )
        if depth > max_depth:
            raise yaml.YAMLError(gettext("YAML nested too deeply: more than %(n)s levels") % {"n": max_depth})
        if isinstance(current, yaml.MappingNode):
            for key, value in current.value:
                stack.append((key, depth + 1))
                stack.append((value, depth + 1))
        elif isinstance(current, yaml.SequenceNode):
            stack.extend((item, depth + 1) for item in current.value)


def load_with(loader):
    """Load a single document with an existing loader (e.g. with own detection of duplicates)"""
    node = loader.get_single_node()
    if node is None:
        return None
    check_node(node)
    try:
        return loader.construct_document(node)
    except (ValueError, OverflowError) as exc:  # e.g. a date 2026-99-99
        raise yaml.YAMLError(gettext("YAML contains an invalid value: %(e)s") % {"e": exc}) from exc


def safe_load(text, loader_class=yaml.SafeLoader):
    if text is None:
        return None
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    if len(text) > MAX_BYTES:
        raise yaml.YAMLError(gettext("YAML too large: at most 1 MB"))
    loader = loader_class(text)
    try:
        return load_with(loader)
    finally:
        loader.dispose()
