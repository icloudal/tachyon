"""Texte, die beim Laden eines Moduls entstehen, müssen gettext_lazy nutzen. Sonst bleiben sie immer deutsch"""

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
EAGER = {"gettext", "ngettext", "pgettext"}


def _eager_calls(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {
        a.asname or a.name
        for n in ast.walk(tree)
        if isinstance(n, ast.ImportFrom) and n.module == "django.utils.translation"
        for a in n.names
        if a.name in EAGER
    }
    found = []

    def visit(node):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
            for part in [
                *getattr(node, "decorator_list", []),
                *node.args.defaults,
                *filter(None, node.args.kw_defaults),
            ]:
                visit(part)
            return
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in names:
            found.append(f"{path.relative_to(ROOT)}:{node.lineno}")
        for child in ast.iter_child_nodes(node):
            visit(child)

    visit(tree)
    return found


def test_no_text_is_translated_at_import_time():
    skip = {"tests", "migrations", ".venv", "node_modules"}
    files = [p for p in ROOT.glob("*/**/*.py") if not skip & set(p.relative_to(ROOT).parts)]
    assert len(files) > 100
    assert [x for p in files for x in _eager_calls(p)] == []
