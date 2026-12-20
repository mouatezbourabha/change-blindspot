"""Extracts the declarations of a Python file."""

from __future__ import annotations

import ast
import hashlib
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import cast

from ...models import Parameter, Symbol, SymbolKind, TypeSource
from .source import PythonFile

Function = ast.FunctionDef | ast.AsyncFunctionDef
Owner = Function | ast.ClassDef

# When siblings share a name, the first kind in this list keeps the plain identifier.
PRIORITY = [
    SymbolKind.CLASS, SymbolKind.FUNCTION, SymbolKind.VARIABLE, SymbolKind.METHOD,
    SymbolKind.GETTER, SymbolKind.SETTER, SymbolKind.CONSTRUCTOR, SymbolKind.TEST,
    SymbolKind.TYPE_ALIAS,
]  # fmt: skip


@dataclass(eq=False)
class Declared:
    """A symbol being built."""

    name: str
    kind: SymbolKind
    node: ast.stmt
    parent: Declared | None
    separator: str
    is_local: bool
    function: Function | ast.Lambda | None = None
    overloads: list[Function] = field(default_factory=list[Function])
    members: dict[str, list[Declared]] = field(default_factory=dict[str, "list[Declared]"])
    fixture: bool = False
    id: str = ""

    @property
    def decorators(self) -> list[str]:
        nodes = getattr(self.node, "decorator_list", [])
        return [ast.unparse(d.func if isinstance(d, ast.Call) else d) for d in nodes]


@dataclass
class Declarations:
    file: PythonFile
    symbols: list[Declared] = field(default_factory=list[Declared])
    top: dict[str, list[Declared]] = field(default_factory=dict[str, "list[Declared]"])
    nodes: dict[ast.AST, Declared] = field(default_factory=dict[ast.AST, Declared])
    positions: dict[tuple[int, int], Declared] = field(
        default_factory=dict[tuple[int, int], Declared]
    )
    """Where names are declared, as zero-based line and character."""
    attributes: dict[tuple[int, int], Declared] = field(
        default_factory=dict[tuple[int, int], Declared]
    )
    """Where fields are declared, with the class that holds them."""
    exported: set[str] | None = None
    """The content of ``__all__``."""

    def id_of(self, symbol: Declared) -> str:
        return f"{self.file.path}#{symbol.id}"


def declare(file: PythonFile) -> Declarations:
    found = Declarations(file)
    _Visitor(found).body(file.tree.body, None, local=False)
    _assign_ids(found.symbols)
    return found


class _Visitor:
    def __init__(self, found: Declarations) -> None:
        self.found = found
        self.file = found.file

    def add(
        self,
        name: str,
        kind: SymbolKind,
        node: ast.stmt,
        parent: Declared | None,
        separator: str,
        *,
        local: bool,
        at: tuple[int, int] | None = None,
        function: Function | ast.Lambda | None = None,
    ) -> Declared:
        symbol = Declared(name, kind, node, parent, separator, local, function)
        self.found.symbols.append(symbol)
        self.found.nodes.setdefault(node, symbol)
        if parent:
            parent.members.setdefault(name, []).append(symbol)
        elif not local:
            self.found.top.setdefault(name, []).append(symbol)
        if at:
            self.found.positions[at[0] - 1, self.file.character(*at)] = symbol
        return symbol

    def body(self, statements: Iterable[ast.stmt], parent: Declared | None, *, local: bool) -> None:
        pending: dict[str, list[Function]] = defaultdict(list)
        for s in statements:
            if isinstance(s, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if any(ast.unparse(d).endswith("overload") for d in s.decorator_list):
                    pending[s.name].append(s)
                    continue
                self.function(s, parent, pending.pop(s.name, []), local=local)
            elif isinstance(s, ast.ClassDef):
                self.klass(s, parent, local=local)
            else:
                self.other(s, parent, local=local)

    def function(
        self, node: Function, parent: Declared | None, overloads: list[Function], *, local: bool
    ) -> None:
        in_class = parent is not None and parent.kind is SymbolKind.CLASS
        decorators = [
            ast.unparse(d.func if isinstance(d, ast.Call) else d) for d in node.decorator_list
        ]
        at = self.file.name_column(node)
        name, separator, owner = (
            node.name,
            "." if in_class else ">" if parent or local else "",
            parent,
        )
        if self.is_test(node.name, parent) and not (local and not in_class):
            kind = SymbolKind.TEST
            if parent:
                name = f"{parent.name} > {node.name}"
            separator, owner = "test:", None
        elif not in_class:
            kind = SymbolKind.FUNCTION
        elif node.name == "__init__":
            kind = SymbolKind.CONSTRUCTOR
        elif any(d == "property" or d.endswith("cached_property") for d in decorators):
            kind = SymbolKind.GETTER
        elif any(d.endswith(".setter") for d in decorators):
            kind = SymbolKind.SETTER
        else:
            kind = SymbolKind.METHOD
        is_local = local or (parent is not None and not in_class) or kind is SymbolKind.TEST
        symbol = self.add(name, kind, node, owner, separator, local=is_local, at=at, function=node)
        symbol.overloads = overloads
        symbol.fixture = any(d.split(".")[-1] == "fixture" for d in decorators)
        for o in overloads:
            self.found.nodes[o] = symbol
            line, column = self.file.name_column(o)
            self.found.positions[line - 1, self.file.character(line, column)] = symbol
        if in_class and parent and node.args.args:
            self.fields(node, node.args.args[0].arg, parent)
        self.body(node.body, symbol, local=True)

    def is_test(self, name: str, parent: Declared | None) -> bool:
        if not self.file.is_test or not name.startswith("test"):
            return False
        if parent is None:
            return True
        node = parent.node
        return isinstance(node, ast.ClassDef) and (
            node.name.startswith("Test")
            or any(ast.unparse(b).split(".")[-1].endswith("TestCase") for b in node.bases)
        )

    def fields(self, method: Function, instance: str, owner: Declared) -> None:
        """``self.total = ...`` declares a field of the class."""
        for node in ast.walk(method):
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.ctx, ast.Store)
                and isinstance(node.value, ast.Name)
                and node.value.id == instance
            ):
                line = node.end_lineno or node.lineno
                column = (node.end_col_offset or 0) - len(node.attr.encode())
                self.found.attributes[line - 1, self.file.character(line, column)] = owner

    def klass(self, node: ast.ClassDef, parent: Declared | None, *, local: bool) -> None:
        separator = "" if not parent and not local else "." if self.is_class(parent) else ">"
        symbol = self.add(
            node.name, SymbolKind.CLASS, node, parent, separator,
            local=local, at=self.file.name_column(node),
        )  # fmt: skip
        for s in node.body:
            for target in _targets(s):
                place = target.lineno - 1, self.file.character(target.lineno, target.col_offset)
                self.found.attributes[place] = symbol
        self.body(node.body, symbol, local=local)

    @staticmethod
    def is_class(symbol: Declared | None) -> bool:
        return symbol is not None and symbol.kind is SymbolKind.CLASS

    def other(self, node: ast.stmt, parent: Declared | None, *, local: bool) -> None:
        if isinstance(node, ast.TypeAlias) and not local and not parent:
            at = node.name.lineno, node.name.col_offset
            self.add(node.name.id, SymbolKind.TYPE_ALIAS, node, None, "", local=False, at=at)
            return
        targets = list(_targets(node))
        if targets and not local and not parent:
            if [t.id for t in targets] == ["__all__"]:
                self.found.exported = _strings(getattr(node, "value", None))
                return
            for t in targets:
                value = getattr(node, "value", None)
                is_lambda = isinstance(value, ast.Lambda)
                # A second assignment is the same variable.
                if any(s.kind is SymbolKind.VARIABLE for s in self.found.top.get(t.id, ())):
                    self.found.nodes.setdefault(node, self.found.top[t.id][0])
                    continue
                self.add(
                    t.id,
                    SymbolKind.FUNCTION if is_lambda else SymbolKind.VARIABLE,
                    node,
                    None,
                    "",
                    local=False,
                    at=(t.lineno, t.col_offset),
                    function=value if is_lambda else None,
                )
            return
        # if, try, with, for, while, match: what they hold is declared around them.
        for block in _blocks(node):
            self.body(block, parent, local=local)


def _targets(node: ast.stmt) -> Iterator[ast.Name]:
    targets: list[ast.expr] = []
    if isinstance(node, ast.Assign):
        targets = list(node.targets)
    elif isinstance(node, ast.AnnAssign):
        targets = [node.target]
    while targets:
        t = targets.pop(0)
        if isinstance(t, ast.Name):
            yield t
        elif isinstance(t, (ast.Tuple, ast.List)):
            targets = [*t.elts, *targets]
        elif isinstance(t, ast.Starred):
            targets.insert(0, t.value)


def _blocks(node: ast.AST) -> Iterator[list[ast.stmt]]:
    for name in ("body", "orelse", "finalbody"):
        block = getattr(node, name, None)
        if isinstance(block, list) and block and isinstance(block[0], ast.stmt):
            yield block
    for holder in (*getattr(node, "handlers", ()), *getattr(node, "cases", ())):
        yield holder.body


def _strings(node: ast.expr | None) -> set[str] | None:
    if isinstance(node, (ast.List, ast.Tuple)):
        values = [e.value for e in node.elts if isinstance(e, ast.Constant)]
        return {v for v in values if isinstance(v, str)}
    return None


def _assign_ids(symbols: list[Declared]) -> None:
    """Identifiers depend on names and kinds only, so that moving code does not change them."""
    groups: dict[Declared | None, dict[str, list[Declared]]] = {}
    for s in symbols:
        groups.setdefault(s.parent, {}).setdefault(s.separator + s.name, []).append(s)

    def assign(parent: Declared | None) -> None:
        for key, twins in groups.get(parent, {}).items():
            base = (parent.id if parent else "") + key
            primary = min(twins, key=lambda s: PRIORITY.index(s.kind)).kind
            seen: dict[SymbolKind, int] = {}
            for s in twins:
                seen[s.kind] = n = seen.get(s.kind, 0) + 1
                s.id = (
                    base + ("" if s.kind is primary else f":{s.kind}") + (f"~{n}" if n > 1 else "")
                )
                assign(s)

    assign(None)


# --- Turning declarations into the symbols of the engine ---


def build(found: Declarations) -> list[Symbol]:
    result: list[Symbol] = []
    for s in found.symbols:
        digest, size = fingerprint([*s.overloads, s.node], found, s)
        visible = not s.parent and not s.is_local and s.kind is not SymbolKind.TEST
        public = (
            s.name in found.exported if found.exported is not None else not s.name.startswith("_")
        )
        node = s.node
        arguments = s.function.args if s.function else None
        returns = getattr(s.function, "returns", None)
        first = min([node.lineno, *(d.lineno for d in getattr(node, "decorator_list", []))])
        bases = node.bases if isinstance(node, ast.ClassDef) else []
        result.append(
            Symbol(
                id=found.id_of(s),
                name=s.name,
                kind=s.kind,
                file=found.file.path,
                start_line=first,
                end_line=node.end_lineno or node.lineno,
                parent_id=found.id_of(s.parent) if s.parent else None,
                parameters=_parameters(arguments, bound=_is_bound(s)) if arguments else (),
                return_type=ast.unparse(returns) if returns else None,
                return_type_source=TypeSource.DECLARED if returns else None,
                export_names=(s.name,) if visible and public else (),
                extends=tuple(ast.unparse(b) for b in bases),
                overloads=len(s.overloads),
                is_async=isinstance(node, ast.AsyncFunctionDef),
                is_static="staticmethod" in s.decorators or "classmethod" in s.decorators,
                is_abstract=any(d.split(".")[-1] == "abstractmethod" for d in s.decorators),
                is_local=s.is_local,
                hash=digest,
                tokens=size,
            )
        )
    return result


def _is_bound(s: Declared) -> bool:
    in_class = isinstance(s.node, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
        (s.parent is not None and s.parent.kind is SymbolKind.CLASS) or " > " in s.name
    )
    return in_class and "staticmethod" not in s.decorators


def _parameters(a: ast.arguments, *, bound: bool) -> tuple[Parameter, ...]:
    def make(p: ast.arg, default: ast.expr | None = None, prefix: str = "") -> Parameter:
        return Parameter(
            name=prefix + p.arg,
            type=ast.unparse(p.annotation) if p.annotation else None,
            optional=default is not None,
            rest=bool(prefix),
            has_default=default is not None,
        )

    positional = [*a.posonlyargs, *a.args]
    defaults = [None] * (len(positional) - len(a.defaults)) + list(a.defaults)
    found = [make(p, d) for p, d in zip(positional, defaults, strict=True)]
    if bound:
        found = found[1:]
    if a.vararg:
        found.append(make(a.vararg, prefix="*"))
    found += [make(p, d) for p, d in zip(a.kwonlyargs, a.kw_defaults, strict=True)]
    if a.kwarg:
        found.append(make(a.kwarg, prefix="**"))
    return tuple(found)


def fingerprint(
    roots: Iterable[ast.AST], found: Declarations, owner: Declared | None
) -> tuple[str, int]:
    """Hash code without comments, layout, documentation, nested symbols and its own name."""
    parts: list[str] = []
    own = owner.name.rpartition(" > ")[2] if owner else None

    def visit(node: ast.AST) -> None:
        symbol = found.nodes.get(node)
        if symbol and (owner is None or symbol.node is not owner.node):
            return
        if owner is None and isinstance(node, (ast.Import, ast.ImportFrom)):
            return
        parts.append(type(node).__name__)
        for name, value in ast.iter_fields(node):
            if name in ("type_comment", "kind", "ctx"):
                continue
            for item in _without_docstring(node, name, value):
                if isinstance(item, ast.AST):
                    visit(item)
                elif item is not None:
                    parts.append("\1" if item == own else repr(item))

    for root in roots:
        visit(root)
    text = "\0".join(parts)
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16], len(parts)


def _without_docstring(node: ast.AST, name: str, value: object) -> Iterable[object]:
    if not isinstance(value, list):
        return (value,)
    items = cast("list[object]", value)
    if (
        name == "body"
        and isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
        and ast.get_docstring(node, clean=False) is not None
    ):
        return items[1:]
    return items
