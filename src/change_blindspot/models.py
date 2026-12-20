"""Data contracts shared by every module and interface.

Lines are 1-based and inclusive. Paths are relative to the repository root and use ``/``.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

SCHEMA_VERSION = 1


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class ScanConfig(Model):
    """What to scan, and how much of it."""

    exclude: tuple[str, ...] = ()
    """Extra gitignore-style patterns, relative to the repository root."""
    respect_gitignore: bool = True
    include_declarations: bool = False
    """Whether to scan ``.d.ts`` files."""
    max_file_bytes: int = Field(default=1_000_000, gt=0)
    max_files: int = Field(default=20_000, gt=0)
    timeout_seconds: float = Field(default=300, gt=0)


class SymbolKind(StrEnum):
    FUNCTION = "function"
    CLASS = "class"
    METHOD = "method"
    CONSTRUCTOR = "constructor"
    GETTER = "getter"
    SETTER = "setter"
    INTERFACE = "interface"
    TYPE_ALIAS = "type_alias"
    ENUM = "enum"
    NAMESPACE = "namespace"
    VARIABLE = "variable"


class TypeSource(StrEnum):
    DECLARED = "declared"
    """Written in the source, as an annotation or JSDoc."""
    INFERRED = "inferred"
    """Computed by the TypeScript type checker."""


class Parameter(Model):
    name: str
    type: str | None = None
    optional: bool = False
    rest: bool = False
    has_default: bool = False


class Symbol(Model):
    id: str
    """``path#Parent.member`` or ``path#outer>local``. Never contains a line number."""
    name: str
    kind: SymbolKind
    file: str
    start_line: int
    end_line: int
    parent_id: str | None = None
    parameters: tuple[Parameter, ...] = ()
    return_type: str | None = None
    return_type_source: TypeSource | None = None
    export_names: tuple[str, ...] = ()
    """Names this symbol is exported under by its own file."""
    extends: tuple[str, ...] = ()
    """Base types as written in the source, not yet resolved."""
    implements: tuple[str, ...] = ()
    overloads: int = 0
    is_async: bool = False
    is_static: bool = False
    is_abstract: bool = False
    """True when there is no body: abstract method, interface member, ambient declaration."""
    is_local: bool = False
    """Declared inside a function or block, so invisible to other files."""

    @property
    def exported(self) -> bool:
        return bool(self.export_names)


class ImportKind(StrEnum):
    STATIC = "static"
    REEXPORT = "reexport"
    DYNAMIC = "dynamic"
    REQUIRE = "require"
    TYPE = "type"
    """An ``import("x").T`` type reference."""


class ImportStatus(StrEnum):
    INTERNAL = "internal"
    """Resolved to a scanned file."""
    EXCLUDED = "excluded"
    """Resolved to a file of the repository that was not scanned."""
    ASSET = "asset"
    """Resolved to a non-code file, such as a stylesheet or JSON."""
    EXTERNAL = "external"
    """An installed or declared package, or a Node.js built-in."""
    UNRESOLVED = "unresolved"


class ImportedName(Model):
    imported: str
    """The exported name, ``default``, or ``*`` for the whole module."""
    local: str
    type_only: bool = False


class Import(Model):
    file: str
    line: int
    kind: ImportKind
    specifier: str | None
    """``None`` when the specifier is computed at run time."""
    names: tuple[ImportedName, ...] = ()
    type_only: bool = False
    status: ImportStatus
    target: str | None = None
    """Repository path, for ``internal``, ``excluded`` and ``asset``."""
    reason: str | None = None
    """Why the import is unresolved."""


class Export(Model):
    file: str
    line: int
    name: str
    """The public name, or ``*``."""
    local_name: str | None = None
    symbol_id: str | None = None
    specifier: str | None = None
    """Set for re-exports."""
    type_only: bool = False


class ParseError(Model):
    line: int
    message: str


class SourceFile(Model):
    path: str
    language: str
    sha256: str
    lines: int
    is_test: bool
    tsconfig: str | None = None
    parse_errors: tuple[ParseError, ...] = ()


class SkipReason(StrEnum):
    DIRECTORY = "excluded_directory"
    GITIGNORE = "gitignore"
    USER_PATTERN = "user_pattern"
    SECRET = "possible_secret"  # noqa: S105
    GENERATED = "generated"
    DECLARATION = "declaration_file"
    TOO_LARGE = "too_large"
    SYMLINK = "symlink"
    UNREADABLE = "unreadable"


class SkippedPath(Model):
    path: str
    reason: SkipReason


class ScanWarning(Model):
    code: str
    message: str


class ScanStats(Model):
    files: int
    test_files: int
    files_with_parse_errors: int
    symbols: int
    symbols_by_kind: dict[str, int]
    imports: int
    imports_by_status: dict[str, int]
    exports: int
    skipped: int


class ScanResult(Model):
    schema_version: int = SCHEMA_VERSION
    root: str
    fingerprint: str
    """SHA-256 of everything below. Equal for two scans of identical content."""
    files: tuple[SourceFile, ...]
    symbols: tuple[Symbol, ...]
    imports: tuple[Import, ...]
    exports: tuple[Export, ...]
    skipped: tuple[SkippedPath, ...]
    warnings: tuple[ScanWarning, ...]
    stats: ScanStats

    @property
    def unresolved_imports(self) -> tuple[Import, ...]:
        return tuple(i for i in self.imports if i.status is ImportStatus.UNRESOLVED)
