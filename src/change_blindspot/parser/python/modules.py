"""Resolves imports the way Python does, among the files of the repository."""

from __future__ import annotations

import ast
import sys
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

from ...models import Import, ImportedName, ImportKind, ImportStatus
from .source import PythonFile
from .symbols import Declarations, Declared

MAX_HOPS = 20
DYNAMIC = ("importlib.import_module", "import_module", "__import__")
ImportNode = ast.Import | ast.ImportFrom | ast.Call


@dataclass(frozen=True)
class Binding:
    """A name introduced by an import."""

    module: str | None
    """The file it comes from, or ``None`` when that is outside the repository."""
    name: str | None
    """The name in that file, or ``None`` for the module itself."""
    status: ImportStatus


@dataclass
class FileImports:
    records: list[Import] = field(default_factory=list[Import])
    bindings: dict[str, Binding] = field(default_factory=dict[str, Binding])
    stars: list[Binding] = field(default_factory=list[Binding])
    named: list[tuple[str, str, int]] = field(default_factory=list[tuple[str, str, int]])
    """File, name and line of every ``from file import name``."""


class Modules:
    def __init__(self, files: Iterable[str], excluded: Iterable[str]) -> None:
        self.files = set(files)
        self.excluded = set(excluded)
        self.folders = {""}
        for path in self.files:
            folder = path.rpartition("/")[0]
            while folder:
                self.folders.add(folder)
                folder = folder.rpartition("/")[0]

    def locate(self, base: str, parts: list[str]) -> tuple[str | None, ImportStatus | None]:
        """Find ``parts`` below a folder: a file, a package, or a folder without ``__init__``."""
        path = _join(base, parts)
        for candidate in (f"{path}/__init__.py" if path else "__init__.py", f"{path}.py"):
            if candidate in self.files:
                return candidate, ImportStatus.INTERNAL
            if candidate in self.excluded:
                return candidate, ImportStatus.EXCLUDED
        return (None, ImportStatus.INTERNAL) if parts and path in self.folders else (None, None)

    def resolve(
        self, importer: str, module: str, level: int
    ) -> tuple[str | None, ImportStatus, str]:
        """Return the file, the status, and the folder in which submodules are searched."""
        folder = importer.rpartition("/")[0]
        parts = module.split(".") if module else []
        if level:
            for _ in range(level - 1):
                folder = folder.rpartition("/")[0]
            file, status = self.locate(folder, parts)
            if not parts:
                status = status or ImportStatus.INTERNAL
            return file, status or ImportStatus.UNRESOLVED, _join(folder, parts)
        # The root, its usual source folder, then the folder of the file, as for a script.
        bases = list(dict.fromkeys(("", "src", folder)))
        for base in bases:
            file, status = self.locate(base, parts)
            if status:
                return file, status, _join(base, parts)
        # When the repository has a package of this name, a missing part is an error.
        ours = any(self.locate(base, parts[:1])[1] is not None for base in bases)
        if parts[0] in sys.stdlib_module_names or not ours:
            return None, ImportStatus.EXTERNAL, ""
        return None, ImportStatus.UNRESOLVED, ""


def _join(base: str, parts: list[str]) -> str:
    return "/".join(p for p in (base, *parts) if p)


def read_imports(file: PythonFile, modules: Modules) -> FileImports:
    found = FileImports()
    for node, type_only in _imports(file.tree, False):
        if isinstance(node, ast.Import):
            for a in node.names:
                _read_module(file, modules, found, node, a, type_only)
        elif isinstance(node, ast.ImportFrom):
            _read_names(file, modules, found, node, type_only)
        else:
            argument = node.args[0] if node.args else None
            known = isinstance(argument, ast.Constant) and isinstance(argument.value, str)
            name = str(argument.value) if known and isinstance(argument, ast.Constant) else None
            target, status = None, ImportStatus.UNRESOLVED
            if name:
                level = len(name) - len(name.lstrip("."))
                target, status, _ = modules.resolve(file.path, name.lstrip("."), level)
            found.records.append(
                Import(
                    file=file.path,
                    line=node.lineno,
                    kind=ImportKind.DYNAMIC,
                    specifier=name,
                    status=status,
                    target=target,
                    reason=None
                    if status is not ImportStatus.UNRESOLVED
                    else "module_not_found"
                    if name
                    else "computed_specifier",
                )
            )
    return found


def _read_module(
    file: PythonFile,
    modules: Modules,
    found: FileImports,
    node: ast.Import,
    alias: ast.alias,
    type_only: bool,
) -> None:
    """``import package.module`` and ``import package.module as name``."""
    target, status, _ = modules.resolve(file.path, alias.name, 0)
    local = alias.asname or alias.name.split(".")[0]
    found.records.append(
        Import(
            file=file.path,
            line=node.lineno,
            kind=ImportKind.STATIC,
            specifier=alias.name,
            names=(ImportedName(imported="*", local=local, type_only=type_only),),
            type_only=type_only,
            status=status,
            target=target,
            reason="module_not_found" if status is ImportStatus.UNRESOLVED else None,
        )
    )
    # Without an alias, `import a.b` binds `a`, and `a.b` is looked up by its full name.
    whole = alias.asname or "." not in alias.name
    found.bindings.setdefault(local, Binding(target if whole else None, None, status))


def _read_names(
    file: PythonFile,
    modules: Modules,
    found: FileImports,
    node: ast.ImportFrom,
    type_only: bool,
) -> None:
    """``from module import name``, where a name may be a submodule."""
    target, status, folder = modules.resolve(file.path, node.module or "", node.level)
    plain: list[ImportedName] = []

    def record(names: list[ImportedName], status: ImportStatus, target: str | None) -> None:
        found.records.append(
            Import(
                file=file.path,
                line=node.lineno,
                kind=ImportKind.REEXPORT if file.is_package else ImportKind.STATIC,
                specifier="." * node.level + (node.module or ""),
                names=tuple(names),
                type_only=type_only,
                status=status,
                target=target,
                reason="module_not_found" if status is ImportStatus.UNRESOLVED else None,
            )
        )

    for a in node.names:
        name = ImportedName(imported=a.name, local=a.asname or a.name, type_only=type_only)
        if a.name == "*":
            found.stars.append(Binding(target, None, status))
            plain.append(name)
            continue
        if status is ImportStatus.INTERNAL:
            submodule, sub_status = modules.locate(folder, [a.name])
            if submodule and sub_status:
                found.bindings[name.local] = Binding(submodule, None, sub_status)
                record([name], sub_status, submodule)
                continue
            if target:
                found.named.append((target, a.name, a.lineno))
        found.bindings[name.local] = Binding(target, a.name, status)
        plain.append(name)
    if plain:
        # A folder without `__init__` holds modules, and declares nothing itself.
        missing = status is ImportStatus.INTERNAL and target is None
        record(plain, ImportStatus.UNRESOLVED if missing else status, target)


def _imports(node: ast.AST, type_only: bool) -> Iterator[tuple[ImportNode, bool]]:
    if isinstance(node, (ast.Import, ast.ImportFrom)):
        yield node, type_only
    elif isinstance(node, ast.If) and ast.unparse(node.test).endswith("TYPE_CHECKING"):
        for child in node.body:
            yield from _imports(child, True)
        for child in node.orelse:
            yield from _imports(child, type_only)
        return
    elif isinstance(node, ast.Call) and isinstance(node.func, (ast.Name, ast.Attribute)):
        if ast.unparse(node.func) in DYNAMIC:
            yield node, False
    for child in ast.iter_child_nodes(node):
        yield from _imports(child, type_only)


def find_name(
    path: str,
    name: str,
    declarations: dict[str, Declarations],
    imports: dict[str, FileImports],
    hops: int = 0,
) -> tuple[str, Declared] | None:
    """The symbol that ``name`` stands for in a file, through any number of re-exports."""
    if path not in declarations or hops > MAX_HOPS:
        return None
    if own := declarations[path].top.get(name):
        return path, own[-1]
    binding = imports[path].bindings.get(name)
    if binding and binding.module and binding.name:
        return find_name(binding.module, binding.name, declarations, imports, hops + 1)
    for star in imports[path].stars:
        if star.module and (found := find_name(star.module, name, declarations, imports, hops + 1)):
            return found
    return None
