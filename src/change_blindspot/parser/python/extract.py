"""Finds what each Python symbol uses.

Plain names are resolved here, with the scoping rules of Python. Pyright is asked about attributes,
which need types, and only when the repository declares something of that name: otherwise the answer
could not concern it.
"""

from __future__ import annotations

import ast
import builtins
import re
from collections.abc import Iterable, Iterator
from contextlib import nullcontext
from dataclasses import dataclass, field
from pathlib import Path

from ...models import (
    Dependency,
    Detection,
    Export,
    ImportStatus,
    Relation,
    ScanWarning,
    SymbolKind,
    UnresolvedCall,
)
from ..bridge import ExtractedFile
from .modules import FileImports, Modules, find_name, read_imports
from .pyright import Pyright, is_installed
from .source import PythonFile
from .symbols import Declarations, Declared, Function, build, declare, fingerprint
from .versions import materialize

BUILTINS = frozenset(dir(builtins)) | {"__file__", "__name__", "__doc__", "__path__"}
IDENTIFIER = re.compile(r"\w+")
Target = tuple[str, Declared]
"""A file and a symbol of it."""
EdgeKey = tuple[str, str, Relation, Detection]


@dataclass
class _Question:
    """An attribute whose owner only types can tell."""

    file: str
    source: Declared | None
    node: ast.Attribute
    relation: Relation

    @property
    def line(self) -> int:
        return self.node.end_lineno or self.node.lineno


@dataclass
class _Found:
    """Everything known about the Python files of a repository."""

    files: dict[str, PythonFile]
    declarations: dict[str, Declarations]
    imports: dict[str, FileImports]
    edges: dict[str, dict[EdgeKey, set[int]]]
    unresolved: dict[str, list[UnresolvedCall]]
    bases: dict[Declared, list[Target]] = field(default_factory=dict[Declared, "list[Target]"])
    home: dict[Declared, str] = field(default_factory=dict[Declared, str])

    def id(self, file: str, symbol: Declared | None) -> str:
        return self.declarations[file].id_of(symbol) if symbol else file

    def name(self, path: str, name: str) -> Target | None:
        return find_name(path, name, self.declarations, self.imports)

    def link(
        self,
        file: str,
        source: Declared | None,
        target: Target,
        relation: Relation,
        line: int,
        detection: Detection = Detection.TYPE_CHECKER,
    ) -> None:
        home, symbol = target
        if symbol is source:
            return
        # A method that reads a field of its own class does not depend on anything else.
        if relation in (Relation.REFERENCES, Relation.USES_TYPE):
            owner = source
            while owner:
                owner = owner.parent or self.class_of_test(file, owner)
                if owner is symbol:
                    return
        key = self.id(file, source), self.id(home, symbol), relation, detection
        self.edges[file].setdefault(key, set()).add(line)

    def class_of_test(self, file: str, symbol: Declared) -> Declared | None:
        """The class of a test method, which is not its parent so that tests stand out."""
        if symbol.kind is not SymbolKind.TEST or " > " not in symbol.name:
            return None
        return next(iter(self.declarations[file].top.get(symbol.name.split(" > ")[0], [])), None)

    def use(
        self, file: str, source: Declared | None, target: Target, relation: Relation, line: int
    ) -> None:
        """Record a use, with the constructor when a class is called."""
        kind = target[1].kind
        if relation is Relation.CALLS and kind is SymbolKind.CLASS:
            self.link(file, source, target, Relation.INSTANTIATES, line)
            if constructor := self.member(target[1], "__init__"):
                self.link(file, source, constructor, Relation.CALLS, line)
            return
        if relation is Relation.CALLS and kind in (SymbolKind.VARIABLE, SymbolKind.GETTER):
            relation = Relation.REFERENCES
        self.link(file, source, target, relation, line)

    def member(self, klass: Declared, name: str) -> Target | None:
        """Find a member in a class, then in its bases, nearest first."""
        seen: set[Declared] = set()
        queue = [klass]
        while queue:
            current = queue.pop(0)
            if current in seen:
                continue
            seen.add(current)
            if own := current.members.get(name):
                return self.home[own[0]], own[0]
            queue += [symbol for _, symbol in self.bases.get(current, ())]
        return None

    def give_up(
        self, file: str, source: Declared | None, name: str, reason: str, line: int
    ) -> None:
        call = UnresolvedCall(
            source=self.id(file, source), name=name, reason=reason, file=file, line=line
        )
        self.unresolved[file].append(call)

    def module_of(self, path: str, node: ast.expr) -> str | None:
        """The file that an expression such as ``package.module`` designates."""
        if isinstance(node, ast.Name):
            binding = self.imports[path].bindings.get(node.id)
            return binding.module if binding and binding.name is None else None
        if isinstance(node, ast.Attribute):
            name = ast.unparse(node)
            for record in self.imports[path].records:
                if record.specifier == name and record.status is ImportStatus.INTERNAL:
                    return record.target
        return None

    def static_target(self, path: str, node: ast.expr) -> Target | None:
        """Resolve ``name`` or ``module.name`` at the top level of a file."""
        if isinstance(node, ast.Name):
            return self.name(path, node.id)
        if isinstance(node, ast.Attribute) and (module := self.module_of(path, node.value)):
            return self.name(module, node.attr)
        return None


def extract_python(
    root: Path,
    texts: dict[str, str],
    excluded: Iterable[str],
    timeout: float,
    *,
    from_disk: bool = True,
) -> tuple[list[ExtractedFile], list[ScanWarning]]:
    """Extract ``texts``, by path. Without ``from_disk``, they differ from the files of ``root``."""
    files = {path: PythonFile.parse(path, text) for path, text in texts.items()}
    declarations = {path: declare(f) for path, f in files.items()}
    modules = Modules(files, excluded)
    imports = {path: read_imports(f, modules) for path, f in files.items()}
    found = _Found(files, declarations, imports, {p: {} for p in files}, {p: [] for p in files})
    for path, d in declarations.items():
        for s in d.symbols:
            found.home[s] = path

    for path in files:
        _link_imports(found, path)
        for symbol in declarations[path].symbols:
            if isinstance(symbol.node, ast.ClassDef):
                found.bases[symbol] = list(_bases(found, path, symbol.node))
    known = _known_names(declarations)
    questions: list[_Question] = []
    for path in files:
        _Uses(found, path, known, questions).run()
    warnings: list[ScanWarning] = []
    if questions and is_installed():
        with nullcontext(root) if from_disk else materialize(texts) as folder:
            _ask(found, folder, questions, timeout)
    elif questions:
        warnings.append(
            ScanWarning(
                code="pyright_not_installed",
                message="Pyright is not installed: Python calls on objects are unresolved.",
            )
        )
        for q in questions:
            _unknown(found, q)
    _link_hierarchy(found)
    _link_fixtures(found)
    return [_result(found, path) for path in files], warnings


def _known_names(declarations: dict[str, Declarations]) -> set[str]:
    """Every name that an attribute of this repository may have."""
    known: set[str] = set()
    for d in declarations.values():
        known.update(s.name for s in d.symbols if s.separator != ">")
        for line, character in d.attributes:
            rest = d.file.lines[line].encode("utf-16-le")[character * 2 :].decode("utf-16-le")
            if match := IDENTIFIER.match(rest):
                known.add(match[0])
    return known


def _link_imports(found: _Found, path: str) -> None:
    relation = Relation.REEXPORTS if found.files[path].is_package else Relation.IMPORTS
    for module, name, line in found.imports[path].named:
        if target := found.name(module, name):
            found.link(path, None, target, relation, line)


def _bases(found: _Found, path: str, node: ast.ClassDef) -> Iterator[Target]:
    for base in node.bases:
        expression = base.value if isinstance(base, ast.Subscript) else base
        if target := found.static_target(path, expression):
            yield target


class _Uses:
    """Walks one file, and records what each symbol uses."""

    def __init__(
        self, found: _Found, path: str, known: set[str], questions: list[_Question]
    ) -> None:
        self.found = found
        self.path = path
        self.known = known
        self.questions = questions
        self.own = found.declarations[path]
        self.imports = found.imports[path]

    def run(self) -> None:
        self.visit(self.own.file.tree, None, [])

    def visit(
        self,
        node: ast.AST,
        source: Declared | None,
        scopes: list[set[str]],
        relation: Relation = Relation.REFERENCES,
    ) -> None:
        source = self.own.nodes.get(node, source)
        match node:
            case ast.Import() | ast.ImportFrom():
                return
            case ast.FunctionDef() | ast.AsyncFunctionDef():
                self.function(node, source, scopes)
            case ast.Lambda():
                names = {a.arg for a in _arguments(node.args)}
                self.visit(node.body, source, [*scopes, names])
            case ast.ClassDef():
                self.klass(node, source, scopes)
            case ast.ListComp() | ast.SetComp() | ast.GeneratorExp() | ast.DictComp():
                inner = [*scopes, set(_stored(node))]
                for child in ast.iter_child_nodes(node):
                    self.visit(child, source, inner)
            case ast.Call():
                self.visit(node.func, source, scopes, Relation.CALLS)
                for child in (*node.args, *node.keywords):
                    self.visit(child, source, scopes)
            case ast.AnnAssign():
                self.annotation(node.annotation, source, scopes)
                self.visit(node.target, source, scopes)
                if node.value:
                    self.visit(node.value, source, scopes)
            case ast.Name():
                if isinstance(node.ctx, ast.Load):
                    self.name(node, source, scopes, relation)
            case ast.Attribute():
                self.attribute(node, source, scopes, relation)
            case _:
                # Inside an annotation, everything is one: `list[Order] | None`.
                kept = relation if relation is Relation.USES_TYPE else Relation.REFERENCES
                for child in ast.iter_child_nodes(node):
                    self.visit(child, source, scopes, kept)

    def klass(self, node: ast.ClassDef, source: Declared | None, scopes: list[set[str]]) -> None:
        for d in node.decorator_list:
            self.visit(d, source, scopes, Relation.CALLS)
        for base in node.bases:
            if isinstance(base, ast.Subscript):
                self.visit(base.value, source, scopes, Relation.EXTENDS)
                self.visit(base.slice, source, scopes, Relation.USES_TYPE)
            else:
                self.visit(base, source, scopes, Relation.EXTENDS)
        for child in (*node.keywords, *node.body):
            self.visit(child, source, scopes)

    def function(self, node: Function, source: Declared | None, scopes: list[set[str]]) -> None:
        for d in node.decorator_list:
            self.visit(d, source, scopes, Relation.CALLS)
        for default in (*node.args.defaults, *node.args.kw_defaults):
            if default:
                self.visit(default, source, scopes)
        for annotation in (*(a.annotation for a in _arguments(node.args)), node.returns):
            if annotation:
                self.annotation(annotation, source, scopes)
        inner = [*scopes, _locals(node)]
        for statement in node.body:
            self.visit(statement, source, inner)

    def annotation(self, node: ast.expr, source: Declared | None, scopes: list[set[str]]) -> None:
        for child in ast.walk(node):
            if isinstance(child, ast.Constant) and isinstance(child.value, str):
                # "Order", quoted because it is declared later.
                try:
                    quoted = ast.parse(child.value, mode="eval").body
                except (SyntaxError, ValueError):
                    continue
                for part in ast.walk(quoted):
                    if isinstance(part, ast.Name):
                        part.lineno = child.lineno
                        self.name(part, source, scopes, Relation.USES_TYPE)
                    elif target := (
                        isinstance(part, ast.Attribute)
                        and self.found.static_target(self.path, part)
                    ):
                        self.found.use(self.path, source, target, Relation.USES_TYPE, child.lineno)
        self.visit(node, source, scopes, Relation.USES_TYPE)

    def name(
        self, node: ast.Name, source: Declared | None, scopes: list[set[str]], relation: Relation
    ) -> None:
        name = node.id
        # Functions declared inside the current ones.
        owner = source
        while owner:
            if owner.kind is not SymbolKind.CLASS and name in owner.members:
                target = self.path, owner.members[name][0]
                self.found.use(self.path, source, target, relation, node.lineno)
                return
            owner = owner.parent
        if any(name in scope for scope in scopes):
            return
        if target := self.found.name(self.path, name):
            self.found.use(self.path, source, target, relation, node.lineno)
            return
        if relation is not Relation.CALLS:
            return
        if binding := self.imports.bindings.get(name):
            if binding.name and binding.status is not ImportStatus.EXTERNAL:
                self.found.give_up(self.path, source, name, "unresolved_import", node.lineno)
            return
        # Anything else may come from `from external import *`.
        hidden = any(s.status is not ImportStatus.INTERNAL for s in self.imports.stars)
        if name not in BUILTINS and not hidden:
            self.found.give_up(self.path, source, name, "unknown_name", node.lineno)

    def attribute(
        self,
        node: ast.Attribute,
        source: Declared | None,
        scopes: list[set[str]],
        relation: Relation,
    ) -> None:
        line = node.end_lineno or node.lineno
        root = node.value
        while isinstance(root, (ast.Attribute, ast.Call, ast.Subscript)):
            root = root.func if isinstance(root, ast.Call) else root.value
        shadowed = isinstance(root, ast.Name) and any(root.id in s for s in scopes)
        module = None if shadowed else self.found.module_of(self.path, node.value)
        klass = self.receiver(node.value, source)
        if module:
            if target := self.found.name(module, node.attr):
                self.found.use(self.path, source, target, relation, line)
            elif relation is Relation.CALLS:
                self.found.give_up(self.path, source, node.attr, "unresolved_import", line)
        elif klass and (member := self.found.member(klass, node.attr)):
            self.found.use(self.path, source, member, relation, line)
        elif node.attr in self.known and (shadowed or not self.is_external(root)):
            self.questions.append(_Question(self.path, source, node, relation))
        self.visit(node.value, source, scopes)

    def receiver(self, node: ast.expr, source: Declared | None) -> Declared | None:
        """The class of ``self`` and ``cls``, known without any type."""
        method = source
        while method and method.kind is not SymbolKind.TEST:
            if method.parent and method.parent.kind is SymbolKind.CLASS:
                break
            method = method.parent
        if not method or not isinstance(node, ast.Name) or "staticmethod" in method.decorators:
            return None
        arguments = getattr(method.function, "args", None)
        if not arguments or not arguments.args or arguments.args[0].arg != node.id:
            return None
        return method.parent or self.found.class_of_test(self.path, method)

    def is_external(self, root: ast.expr) -> bool:
        if not isinstance(root, ast.Name):
            return isinstance(root, (ast.Constant, ast.JoinedStr, ast.List, ast.Dict, ast.Set))
        binding = self.imports.bindings.get(root.id)
        return binding is not None and binding.status is ImportStatus.EXTERNAL


def _arguments(a: ast.arguments) -> list[ast.arg]:
    return [*a.posonlyargs, *a.args, *a.kwonlyargs, *(x for x in (a.vararg, a.kwarg) if x)]


def _stored(node: ast.AST) -> Iterator[str]:
    for child in ast.walk(node):
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
            yield child.id


def _locals(function: Function) -> set[str]:
    """Names that belong to a function. Those of nested functions belong to them."""
    names = {a.arg for a in _arguments(function.args)}
    shared: set[str] = set()
    stack: list[ast.AST] = list(function.body)
    while stack:
        node = stack.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
            continue
        if isinstance(node, (ast.Global, ast.Nonlocal)):
            shared.update(node.names)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
        elif isinstance(node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)) and node.name:
            names.add(node.name)
        stack.extend(ast.iter_child_nodes(node))
    return names - shared


# --- Types ---


def _ask(found: _Found, root: Path, questions: list[_Question], timeout: float) -> None:
    by_file: dict[str, list[_Question]] = {}
    for q in questions:
        by_file.setdefault(q.file, []).append(q)
    with Pyright(root, timeout) as pyright:
        addresses = {_normal(pyright.uri(path)): path for path in found.files}
        for path, asked in by_file.items():
            file = found.files[path]
            pyright.open(path, file.text)
            for q in asked:
                character = file.character(q.line, q.node.end_col_offset or 0) - 1
                places = pyright.definitions(path, q.line - 1, character)
                for uri, at_line, at_character in places:
                    if home := addresses.get(_normal(uri)):
                        _answer(found, q, home, (at_line, at_character))
                if not places:
                    _unknown(found, q)
            pyright.close(path)


def _normal(uri: str) -> str:
    return uri.lower().replace("%3a", ":")


def _answer(found: _Found, q: _Question, home: str, place: tuple[int, int]) -> None:
    declared = found.declarations[home]
    if symbol := declared.positions.get(place):
        found.use(q.file, q.source, (home, symbol), q.relation, q.line)
    elif owner := declared.attributes.get(place):
        in_type = q.relation is Relation.USES_TYPE
        relation = Relation.USES_TYPE if in_type else Relation.REFERENCES
        found.link(q.file, q.source, (home, owner), relation, q.line)


def _unknown(found: _Found, q: _Question) -> None:
    if q.relation is Relation.CALLS:
        found.give_up(q.file, q.source, q.node.attr, "untyped_receiver", q.line)


# --- What Python and pytest imply ---


def _link_hierarchy(found: _Found) -> None:
    """Link methods to those of the base classes that they redefine."""
    for klass, bases in found.bases.items():
        for name, members in klass.members.items():
            if name.startswith("__") or not members[0].function:
                continue
            for _, base in bases:
                if inherited := found.member(base, name):
                    line = members[0].node.lineno
                    found.link(found.home[klass], members[0], inherited, Relation.OVERRIDES, line)
                    break


def _link_fixtures(found: _Found) -> None:
    """A test that takes ``client`` uses the fixture ``client``, from its file or a conftest."""
    fixtures = {
        path: {s.name: s for s in d.symbols if s.fixture and not s.parent}
        for path, d in found.declarations.items()
    }
    for path, d in found.declarations.items():
        places = [path]
        folder = path.rpartition("/")[0]
        while folder:
            places.append(f"{folder}/conftest.py")
            folder = folder.rpartition("/")[0]
        places.append("conftest.py")
        for s in d.symbols:
            if not s.function or not (s.kind is SymbolKind.TEST or s.fixture):
                continue
            for a in _arguments(s.function.args):
                candidates = ((p, fixtures.get(p, {}).get(a.arg)) for p in places)
                for place, fixture in candidates:
                    if fixture and fixture is not s:
                        found.link(
                            path, s, (place, fixture), Relation.CALLS, a.lineno, Detection.FIXTURE
                        )
                        break


def _result(found: _Found, path: str) -> ExtractedFile:
    declared = found.declarations[path]
    symbols = build(declared)
    edges = [
        Dependency(
            source=source,
            target=target,
            relation=relation,
            detection=detection,
            file=path,
            lines=tuple(sorted(lines)),
        )
        for (source, target, relation, detection), lines in found.edges[path].items()
    ]
    return ExtractedFile(
        path=path,
        tsconfig=None,
        code_hash=fingerprint([declared.file.tree], declared, None)[0],
        parse_errors=declared.file.errors,
        symbols=tuple(symbols),
        exports=tuple(
            Export(file=path, line=s.start_line, name=s.name, local_name=s.name, symbol_id=s.id)
            for s in symbols
            if s.export_names
        ),
        imports=tuple(found.imports[path].records),
        dependencies=tuple(
            sorted(edges, key=lambda e: (e.lines[0], e.source, e.target, e.relation))
        ),
        unresolved_calls=tuple(
            sorted(found.unresolved[path], key=lambda c: (c.line, c.name or ""))
        ),
    )
