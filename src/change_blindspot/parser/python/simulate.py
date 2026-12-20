"""Applies a hypothetical change to a Python file in memory, and lets Pyright judge the result."""

from __future__ import annotations

import ast
import io
import keyword
import tokenize
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ...errors import SimulationError
from ...models import SymbolKind
from ..bridge import TypeCheck, TypeErrorFound
from .pyright import Pyright
from .source import PythonFile
from .symbols import Declarations, Declared, Function, declare

ERROR = 1
"""The severity of errors in the protocol."""


@dataclass(frozen=True)
class Edit:
    start: int
    end: int
    text: str


def type_check_python_change(
    root: Path,
    texts: dict[str, str],
    file: str,
    check: list[str],
    change: dict[str, Any],
    timeout: float,
    language: str = "en",
) -> TypeCheck:
    """Return the errors that exist in ``check`` with the change, and not without it."""
    source = PythonFile.parse(file, texts[file])
    if source.errors:
        raise SimulationError("The file has a syntax error. Fix it first.")
    edits = plan_edits(declare(source), change)
    changed = apply_edits(source.text, edits)
    paths = list(dict.fromkeys([file, *check]))
    with Pyright(root, timeout, language=language) as pyright:
        for path in paths:
            pyright.open(path, texts[path].replace("\r\n", "\n"))
        before = {path: _errors(pyright, path, texts[path], ()) for path in paths}
        pyright.change(file, changed)
        after = {
            path: _errors(
                pyright,
                path,
                changed if path == file else texts[path],
                edits if path == file else (),
            )
            for path in paths
        }
    found: list[TypeErrorFound] = []
    for path in paths:
        text = texts[path].replace("\r\n", "\n")
        for key in after[path] - before[path]:
            code, offset, message = key
            line = text.count("\n", 0, offset) + 1
            found.append(TypeErrorFound(file=path, line=line, code=code, message=message))
    return TypeCheck(
        errors=tuple(found),
        baseline_errors=sum(len(e) for e in before.values()),
        files_checked=len(paths),
        valid_syntax=_is_valid(changed),
    )


def _errors(
    pyright: Pyright, path: str, text: str, edits: tuple[Edit, ...] | list[Edit]
) -> set[tuple[str, int, str]]:
    """Errors of a file, placed where they are in its current text."""
    lines: list[str] = text.replace("\r\n", "\n").split("\n")
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    found: set[tuple[str, int, str]] = set()
    for d in pyright.diagnostics(path):
        if d.get("severity") != ERROR:
            continue
        at = d["range"]["start"]
        line = min(int(at["line"]), len(lines) - 1)
        prefix = lines[line].encode("utf-16-le")[: at["character"] * 2]
        offset = starts[line] + len(prefix.decode("utf-16-le", "ignore"))
        message = " ".join(str(d["message"]).split())
        found.add((str(d.get("code") or "syntax"), _original(offset, edits), message))
    return found


def _is_valid(text: str) -> bool:
    try:
        ast.parse(text)
    except (SyntaxError, ValueError):
        return False
    return True


# --- Edits ---


def apply_edits(text: str, edits: list[Edit]) -> str:
    for e in reversed(edits):
        text = text[: e.start] + e.text + text[e.end :]
    return text


def _original(offset: int, edits: tuple[Edit, ...] | list[Edit]) -> int:
    shift = 0
    for e in edits:
        start = e.start + shift
        if offset < start:
            break
        if offset < start + len(e.text):
            return e.start
        shift += len(e.text) - (e.end - e.start)
    return offset - shift


def plan_edits(declared: Declarations, change: dict[str, Any]) -> list[Edit]:
    """Turn a change into edits of the file, in order."""
    kind = change["kind"]
    if kind == "remove_import":
        return _remove_import(declared.file, change["specifier"])
    symbol = next((s for s in declared.symbols if s.id == change["symbol"]), None)
    if symbol is None:
        raise SimulationError("The symbol was not found in its file.")
    if symbol.kind is SymbolKind.TEST:
        raise SimulationError("Test cases cannot be simulated.")
    if kind == "delete":
        edits = _delete(declared, symbol)
    elif kind == "rename":
        edits = _rename(declared, symbol, change["new_name"])
    else:
        function = symbol.function
        if not isinstance(function, (ast.FunctionDef, ast.AsyncFunctionDef)):
            raise SimulationError("This symbol has no signature.")
        if symbol.overloads:
            raise SimulationError(
                "Overloaded functions are not supported: which signature would change?"
            )
        edits = (
            _signature(declared.file, symbol, function, change["signature"])
            if kind == "signature"
            else _returns(declared.file, symbol, function, change["return_type"])
        )
    return sorted(edits, key=lambda e: e.start)


def _statement_span(file: PythonFile, node: ast.stmt) -> tuple[int, int]:
    start, end = file.span(node)
    for d in getattr(node, "decorator_list", []):
        start = min(start, file.text.rindex("@", 0, file.span(d)[0]))
    return start, end


def _delete(declared: Declarations, symbol: Declared) -> list[Edit]:
    if symbol.kind is SymbolKind.VARIABLE:
        shared = [s for s in declared.symbols if s.node is symbol.node]
        again = [n for n, s in declared.nodes.items() if s is symbol and n is not symbol.node]
        if len(shared) > 1:
            raise SimulationError("Variables assigned together cannot be deleted one by one.")
        if again:
            raise SimulationError("This variable is assigned in several places.")
    nodes: list[ast.stmt] = [symbol.node, *symbol.overloads]
    # A block cannot be empty, and `pass` is harmless anywhere.
    return [Edit(*_statement_span(declared.file, n), "pass") for n in nodes]


def _rename(declared: Declarations, symbol: Declared, name: str) -> list[Edit]:
    file = declared.file
    if not name.isidentifier() or keyword.iskeyword(name):
        raise SimulationError("This is not a valid name.")
    if name == symbol.name:
        raise SimulationError("The new name is the current one.")
    if symbol.kind is SymbolKind.CONSTRUCTOR:
        raise SimulationError("This symbol has no name that can be changed.")
    places: set[int] = set()
    for node in (symbol.node, *symbol.overloads):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            places.add(file.offset(*file.name_column(node)))
    # Uses inside the symbol, such as recursion, follow: they are part of the same edit.
    in_class = symbol.parent is not None and symbol.parent.kind is SymbolKind.CLASS
    for node, owner in declared.nodes.items():
        if owner is symbol and not in_class:
            for child in ast.walk(node):
                if isinstance(child, ast.Name) and child.id == symbol.name:
                    places.add(file.offset(child.lineno, child.col_offset))
    return [Edit(p, p + len(symbol.name), name) for p in places]


def _parse_signature(text: str) -> tuple[str, str | None]:
    """Split ``(a: int) -> str`` into its parameters and its return type."""
    text = text.strip()
    if not text.startswith("("):
        text = f"({text})"
    try:
        body = ast.parse(f"def _{text}: ...").body
    except (SyntaxError, ValueError):
        body = []
    function = body[0] if len(body) == 1 else None
    if not isinstance(function, ast.FunctionDef) or len(function.body) != 1:
        raise SimulationError("This is not a valid signature.")
    returns = ast.unparse(function.returns) if function.returns else None
    return ast.unparse(function.args), returns


def _header(file: PythonFile, node: Function) -> tuple[int, int]:
    """Offsets of the parentheses around the parameters."""
    line, column = file.name_column(node)
    start = file.offset(line, column)
    text = file.text[start : file.span(node)[1]]
    starts = [0]
    for t in text.split("\n"):
        starts.append(starts[-1] + len(t) + 1)
    depth = 0
    brackets = 0
    opened = -1
    try:
        for token in tokenize.generate_tokens(io.StringIO(text).readline):
            if token.type != tokenize.OP:
                continue
            at = start + starts[token.start[0] - 1] + token.start[1]
            if token.string == "[":
                brackets += 1
            elif token.string == "]":
                brackets -= 1
            elif token.string == "(" and (depth or not brackets):
                depth += 1
                if depth == 1:
                    opened = at
            elif token.string == ")" and depth:
                depth -= 1
                if depth == 0:
                    return opened, at
    except (tokenize.TokenError, IndentationError):
        pass
    raise SimulationError("This symbol has no signature.")


def _signature(file: PythonFile, symbol: Declared, node: Function, signature: str) -> list[Edit]:
    parameters, returns = _parse_signature(signature)
    opened, closed = _header(file, node)
    first = next(iter([*node.args.posonlyargs, *node.args.args]), None)
    bound = (
        symbol.parent is not None
        and symbol.parent.kind is SymbolKind.CLASS
        and "staticmethod" not in symbol.decorators
    )
    if bound and first and parameters.split(",")[0].split(":")[0].strip() != first.arg:
        # `self` is understood, as in the signatures that this tool shows.
        parameters = f"{first.arg}, {parameters}" if parameters else first.arg
    edits = [Edit(opened + 1, closed, parameters)]
    return edits + (_set_returns(file, node, closed, returns) if returns else [])


def _returns(file: PythonFile, symbol: Declared, node: Function, text: str) -> list[Edit]:
    if symbol.kind in (SymbolKind.CONSTRUCTOR, SymbolKind.SETTER):
        raise SimulationError("Constructors and setters have no return type.")
    try:
        ast.parse(text.strip(), mode="eval")
    except (SyntaxError, ValueError) as error:
        raise SimulationError("This is not a valid type.") from error
    return _set_returns(file, node, _header(file, node)[1], text.strip())


def _set_returns(file: PythonFile, node: Function, closed: int, text: str) -> list[Edit]:
    if node.returns:
        return [Edit(*file.span(node.returns), text)]
    return [Edit(closed + 1, closed + 1, f" -> {text}")]


def _remove_import(file: PythonFile, specifier: str) -> list[Edit]:
    edits: list[Edit] = []
    for node in ast.walk(file.tree):
        if isinstance(node, ast.ImportFrom):
            if "." * node.level + (node.module or "") == specifier:
                edits.append(Edit(*file.span(node), "pass"))
        elif isinstance(node, ast.Import):
            kept = [a for a in node.names if a.name != specifier]
            if len(kept) < len(node.names):
                rest = ast.unparse(ast.Import(names=kept)) if kept else "pass"
                edits.append(Edit(*file.span(node), rest))
    if not edits:
        raise SimulationError(f'This file does not import "{specifier}".')
    return sorted(edits, key=lambda e: e.start)
