"""Data contracts shared by every module and interface.

Lines are 1-based and inclusive. Paths are relative to the repository root and use ``/``.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

SCHEMA_VERSION = 6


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
    TEST = "test"
    """A test case, named after its suites and title."""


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
    hash: str
    """Fingerprint of its code, without comments, layout, nested symbols and its own name."""
    tokens: int
    """Size of that code."""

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


class Relation(StrEnum):
    CONTAINS = "contains"
    """A file contains a symbol, a class contains a method."""
    IMPORTS = "imports"
    REEXPORTS = "reexports"
    CALLS = "calls"
    INSTANTIATES = "instantiates"
    RENDERS = "renders"
    """Used as a JSX component."""
    REFERENCES = "references"
    """Used as a value without being called, such as a callback or a constant."""
    USES_TYPE = "uses_type"
    EXTENDS = "extends"
    IMPLEMENTS = "implements"
    OVERRIDES = "overrides"
    """A member redefines or implements the same member of a base type."""


class Status(StrEnum):
    CONFIRMED = "confirmed"
    """Established by the compiler."""
    POTENTIAL = "potential"
    """Possible according to types, decided at run time."""


class Detection(StrEnum):
    SYNTAX = "syntax"
    MODULE_RESOLUTION = "module_resolution"
    TYPE_CHECKER = "type_checker"
    DISPATCH = "dispatch"
    """A call to a base member may run any member that overrides it."""
    FIXTURE = "fixture"
    """pytest passes a fixture to the parameter of the same name."""


class Dependency(Model):
    """``source`` depends on ``target``. Either may be a symbol identifier or a file path."""

    source: str
    target: str
    relation: Relation
    file: str
    """Where the dependency is written: always the file of ``source``."""
    lines: tuple[int, ...]
    status: Status = Status.CONFIRMED
    detection: Detection = Detection.TYPE_CHECKER
    type_only: bool = False
    """Erased at compilation. Only set on imports between files."""


class UnresolvedCall(Model):
    source: str
    name: str | None
    """The called name, when it is written in the source."""
    reason: str
    file: str
    line: int


class ParseError(Model):
    line: int
    message: str


class SourceFile(Model):
    path: str
    language: str
    sha256: str
    """Of the content with Unix line endings."""
    code_hash: str | None = None
    """Fingerprint of the code outside symbols, imports and exports."""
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
    dependencies: int
    dependencies_by_relation: dict[str, int]
    unresolved_calls: int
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
    dependencies: tuple[Dependency, ...]
    unresolved_calls: tuple[UnresolvedCall, ...]
    skipped: tuple[SkippedPath, ...]
    warnings: tuple[ScanWarning, ...]
    stats: ScanStats

    @property
    def unresolved_imports(self) -> tuple[Import, ...]:
        return tuple(i for i in self.imports if i.status is ImportStatus.UNRESOLVED)


class Direction(StrEnum):
    INCOMING = "incoming"
    """What depends on the target."""
    OUTGOING = "outgoing"
    """What the target depends on."""


class TraversalLimits(Model):
    max_depth: int = Field(default=10, ge=1)
    max_results: int = Field(default=1_000, ge=1)


class Reached(Model):
    """A component reached from the target, with the evidence that links them."""

    id: str
    depth: int
    status: Status
    """``confirmed`` when every step of ``path`` is."""
    path: tuple[Dependency, ...]
    """One shortest chain of dependencies, starting at the target."""


class Traversal(Model):
    target: str
    direction: Direction
    reached: tuple[Reached, ...]
    truncated: bool
    """True when a limit stopped the traversal, so that results are missing."""


class Cycle(Model):
    files: tuple[str, ...]
    """Every file that can reach every other one."""
    example: tuple[Dependency, ...]
    """One closed chain of imports among them."""


# --- Changes ---


class Version(Model):
    label: str
    """What was asked for: a branch, ``HEAD~1``, or ``working tree``."""
    commit: str | None = None
    """``None`` for the working tree."""


class ChangeKind(StrEnum):
    ADDED = "added"
    REMOVED = "removed"
    MODIFIED = "modified"
    RENAMED = "renamed"
    """Same code under another name or in another file. It may also be modified."""


class Aspect(StrEnum):
    """What differs in a symbol."""

    SIGNATURE = "signature"
    RETURN_TYPE = "return_type"
    EXPORTS = "exports"
    HERITAGE = "heritage"
    CODE = "code"


class FileChange(Model):
    path: str
    kind: ChangeKind
    previous_path: str | None = None
    top_level_code: bool = False
    """Code outside symbols changed. It runs when the file is loaded."""
    added_imports: tuple[str, ...] = ()
    removed_imports: tuple[str, ...] = ()
    cosmetic: bool = False
    """Only comments, layout or the order of declarations changed."""


class SymbolChange(Model):
    id: str
    """In the new version, or in the old one when the symbol was removed."""
    previous_id: str | None = None
    """Set when the identifier changed."""
    symbol_kind: SymbolKind
    kind: ChangeKind
    file: str
    line: int
    aspects: tuple[Aspect, ...] = ()
    before: str | None = None
    after: str | None = None
    """Signatures, when they differ."""
    details: tuple[str, ...] = ()
    """Facts about the change, such as a parameter that became required."""
    incompatible: bool = False
    """Existing uses may not compile any more, judging from the signature and exports alone."""


class ChangeSet(Model):
    base: Version
    head: Version
    files: tuple[FileChange, ...]
    symbols: tuple[SymbolChange, ...]
    configuration: tuple[str, ...] = ()
    """Changed package.json and tsconfig files, which can affect everything."""


# --- Impact ---


class Affected(Model):
    id: str
    file: str
    depth: int
    status: Status
    origins: tuple[str, ...]
    """The targets that reach it."""
    path: tuple[Dependency, ...]
    """One chain of dependencies, from the nearest target."""
    explanation: str
    from_base: bool = False
    """The path was read in the old version, because its target no longer exists."""
    is_test: bool = False
    is_changed: bool = False
    """Also modified by the same change."""


class BrokenUse(Model):
    """Unchanged code that used a symbol which no longer exists."""

    source: str
    missing: str
    relation: Relation
    file: str
    lines: tuple[int, ...]
    """In the old version."""


class RiskCategory(StrEnum):
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class RiskFactor(Model):
    name: str
    points: float
    maximum: float
    summary: str
    evidence: tuple[str, ...] = ()


class RiskReport(Model):
    score: int = Field(ge=0, le=100)
    """A heuristic to decide what to look at first. Not the probability of a bug."""
    category: RiskCategory
    factors: tuple[RiskFactor, ...]
    """Largest contribution first."""
    missing_information: tuple[str, ...]
    recommendations: tuple[str, ...]


class RiskConfig(Model):
    """Maximum points of each factor, and where categories start."""

    compatibility: float = Field(default=25, ge=0)
    direct_consumers: float = Field(default=15, ge=0)
    missing_tests: float = Field(default=15, ge=0)
    reach: float = Field(default=10, ge=0)
    public_api: float = Field(default=10, ge=0)
    uncertainty: float = Field(default=10, ge=0)
    critical_modules: float = Field(default=5, ge=0)
    modules: float = Field(default=5, ge=0)
    depth: float = Field(default=5, ge=0)
    critical_paths: tuple[str, ...] = ()
    """Gitignore-style patterns of modules where a defect is costly."""
    moderate_from: int = 25
    high_from: int = 50
    critical_from: int = 75


class ExistingTest(Model):
    id: str
    """A test case, or a test file when its set-up code is what reaches the target."""
    file: str
    line: int
    """Where the test uses what leads to the target."""
    status: Status
    depth: int
    covers: tuple[str, ...]
    reason: str


class MissingTest(Model):
    symbol: str
    file: str
    line: int
    reason: str


class SuggestedCase(Model):
    """An idea for a test, derived from a declaration by a fixed rule."""

    symbol: str
    title: str
    reason: str
    evidence: str


class Recommendations(Model):
    files: tuple[str, ...]
    """Test files to run, most relevant first."""
    existing: tuple[ExistingTest, ...]
    missing: tuple[MissingTest, ...]
    scenarios: tuple[SuggestedCase, ...]
    omitted: int = 0
    """Missing tests left out of the list."""


class ImpactStats(Model):
    targets: int
    direct: int
    indirect: int
    confirmed: int
    potential: int
    symbols: int
    files: int
    tests: int
    max_depth: int


class ScenarioKind(StrEnum):
    DELETE = "delete"
    RENAME = "rename"
    SIGNATURE = "signature"
    RETURN_TYPE = "return_type"
    REMOVE_IMPORT = "remove_import"


class Scenario(Model):
    kind: ScenarioKind
    target: str
    """A symbol, or a file for ``remove_import``."""
    new_name: str | None = None
    signature: str | None = None
    """Such as ``(amount: number, rate: number): number``. The return type is optional."""
    return_type: str | None = None
    specifier: str | None = None
    """The module to stop importing, as written in the file."""

    @model_validator(mode="after")
    def _has_its_argument(self) -> Scenario:
        needed = {
            ScenarioKind.RENAME: "new_name",
            ScenarioKind.SIGNATURE: "signature",
            ScenarioKind.RETURN_TYPE: "return_type",
            ScenarioKind.REMOVE_IMPORT: "specifier",
        }.get(self.kind)
        for name in ("new_name", "signature", "return_type", "specifier"):
            if (getattr(self, name) is not None) != (name == needed):
                expected = f"needs {needed} and nothing else" if needed else "takes no argument"
                raise ValueError(f"{self.kind} {expected}")
        return self


class CompileError(Model):
    """An error that TypeScript reports with the change and not without it."""

    file: str
    line: int
    """In the current file."""
    code: str
    """Such as ``TS2554`` for TypeScript, or ``reportCallIssue`` for Python."""
    message: str
    symbol: str | None
    """The innermost symbol around the error."""
    in_target: bool
    """Inside the changed symbol, whose body would be adapted anyway."""


class ImpactReport(Model):
    analysis_id: str
    """Derived from the content analysed and the question, hence stable."""
    root: str
    changes: ChangeSet | None
    """``None`` when the question was about symbols rather than Git."""
    targets: tuple[str, ...]
    affected: tuple[Affected, ...]
    """Nearest first. Excludes the targets themselves, unless another one reaches them."""
    tests: tuple[str, ...]
    broken_uses: tuple[BrokenUse, ...]
    possible_callers: tuple[UnresolvedCall, ...]
    """Unresolved calls that have the name of a target. Not counted as affected."""
    stats: ImpactStats
    limits: TraversalLimits
    truncated: bool
    warnings: tuple[ScanWarning, ...]
    risk: RiskReport | None = None
    tests_advice: Recommendations | None = None


class SimulationReport(Model):
    """Consequences of a change that was never written, nor executed."""

    analysis_id: str
    scenario: Scenario
    target: str
    errors: tuple[CompileError, ...]
    unflagged_uses: tuple[Dependency, ...]
    """Direct uses where the compiler finds no error: compatible, or beyond its reach."""
    orphaned: tuple[str, ...]
    """After a deletion, symbols that nothing uses any more."""
    impact: ImpactReport
    files_checked: int
    truncated: bool
    """True when some files that may be concerned were not type-checked."""
    baseline_errors: int
    """Errors that exist without the change. Packages that are not installed cause many."""
    limitations: tuple[str, ...]


# --- Explanation ---


class Privacy(StrEnum):
    NAMES = "names"
    """Names, paths, signatures and compiler messages. Never source code."""
    ANONYMOUS = "anonymous"
    """Placeholders instead of names and paths, without signatures or messages."""


class AIConfig(Model):
    model: str = Field(default="claude-opus-5-5", pattern=r"^[A-Za-z0-9._@:-]{1,100}$")
    effort: Literal["low", "medium", "high"] = "medium"
    privacy: Privacy = Privacy.NAMES
    language: str = Field(default="English", pattern=r"^[^\W\d_][\w -]{1,30}$")
    max_evidence: int = Field(default=60, ge=1, le=300)
    max_output_tokens: int = Field(default=16_000, ge=1_000, le=20_000)
    timeout_seconds: float = Field(default=180, gt=0)
    max_retries: int = Field(default=2, ge=0, le=5)


class EvidenceItem(Model):
    """One fact established by the engine. The only things Claude is told."""

    id: str
    kind: str
    status: str
    text: str


class ExplanationContext(Model):
    """Everything that is sent, apart from fixed instructions."""

    privacy: Privacy
    overview: dict[str, str | int]
    evidence: tuple[EvidenceItem, ...]
    omitted: dict[str, int]
    """Facts left out to keep the request small, by kind."""


class Statement(Model):
    text: str
    basis: Literal["evidence", "hypothesis"]
    evidence: tuple[str, ...]
    """Identifiers of the facts that support it."""


class Explanation(Model):
    summary: tuple[Statement, ...]
    important_paths: tuple[Statement, ...]
    architecture: tuple[Statement, ...]
    uncertainty: tuple[Statement, ...]
    tests: tuple[Statement, ...]
    steps: tuple[Statement, ...]
    """A safe order in which to make the change."""


class RejectedStatement(Model):
    text: str
    reason: str


class ExplanationResult(Model):
    available: bool
    reason: str | None = None
    """Why there is no explanation, as a stable code."""
    message: str | None = None
    explanation: Explanation | None = None
    rejected: tuple[RejectedStatement, ...] = ()
    """Statements removed because they mention something the engine did not establish."""
    context: ExplanationContext
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0


class StoredAnalysis(Model):
    created_at: str
    report: ImpactReport | SimulationReport


class AnalysisSummary(Model):
    """What a list of past analyses shows."""

    id: str
    kind: Literal["impact", "simulation"]
    created_at: str
    title: str
    score: int
    category: RiskCategory
    affected: int
    tests: int
    breaking: int | None = None
    """Places that would no longer compile. Only for simulations."""
