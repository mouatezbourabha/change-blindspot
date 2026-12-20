"""Finds, in the source of this package, the sentences that a user may read.

Used by a test, so that no message can be added without its translation.
"""

from __future__ import annotations

import ast
from collections.abc import Iterator
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1]
# Where sentences are built, and how: the calls whose text is shown, or every sentence of the file.
CALLS = ("Error", "ScanWarning", "ScanLimitError", "Unsupported")
WHOLE_FILES = (
    "risk/heuristic.py",
    "recommender/recommend.py",
    "api/views.py",
    "simulator/simulate.py",
    "analyzer/changes.py",
    "ai/explain.py",
    "ai/verify.py",
)


def template(node: ast.expr) -> str | None:
    """``"Not a directory: {}"`` for ``f"Not a directory: {root}"``."""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts = [template(v) if isinstance(v, ast.Constant) else "{}" for v in node.values]
        return "".join(p or "" for p in parts)
    return None


def is_sentence(text: str) -> bool:
    words = text.replace("{}", "").split()
    return len(words) >= 2 and any(w.isalpha() and w.islower() for w in words) and "\n" not in text


def _docstrings(tree: ast.AST) -> set[int]:
    return {id(node.value) for node in ast.walk(tree) if isinstance(node, ast.Expr)}


def shown_messages() -> Iterator[tuple[str, str]]:
    """Yield (file, template)."""
    for path in sorted(PACKAGE.rglob("*.py")):
        name = path.relative_to(PACKAGE).as_posix()
        if "node_modules" in name or name.startswith("i18n/"):
            continue
        tree = ast.parse(path.read_text("utf-8"))
        skipped = _docstrings(tree)
        inside = {id(v) for n in ast.walk(tree) if isinstance(n, ast.JoinedStr) for v in n.values}
        wanted: list[ast.AST] = []
        if name in WHOLE_FILES:
            wanted = [tree]
        else:
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    called = ast.unparse(node.func).split(".")[-1]
                    if called.endswith(CALLS):
                        wanted += node.args
                        wanted += [k.value for k in node.keywords if k.arg == "message"]
        for root in wanted:
            for node in ast.walk(root):
                if id(node) in skipped or id(node) in inside or not isinstance(node, ast.expr):
                    continue
                text = template(node)
                if text and is_sentence(text):
                    yield name, text
