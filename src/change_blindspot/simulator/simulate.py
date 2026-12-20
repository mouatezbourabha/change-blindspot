"""Applies a change in memory, and asks the compiler and the graph what follows.

The compiler finds what stops compiling. The graph finds what depends on the target, including
what the compiler accepts although its behaviour may differ.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

from ..analyzer.impact import Version, analyze
from ..errors import SimulationError
from ..graph import DependencyGraph
from ..i18n import current
from ..models import (
    CompileError,
    Dependency,
    Relation,
    ScanResult,
    Scenario,
    ScenarioKind,
    SimulationReport,
    TraversalLimits,
)
from ..parser import TypeCheck, type_check_change
from ..parser.python import type_check_python_change
from ..scanner import decode

MAX_FILES_CHECKED = 500

# Uses that depend on the signature of a function, rather than on its existence.
SIGNATURE_RELATIONS = frozenset(
    {
        Relation.CALLS,
        Relation.INSTANTIATES,
        Relation.OVERRIDES,
        Relation.REFERENCES,
        Relation.RENDERS,
        Relation.USES_TYPE,
    }
)


def simulate(
    scan: ScanResult,
    graph: DependencyGraph,
    scenario: Scenario,
    limits: TraversalLimits,
    timeout: float,
) -> SimulationReport:
    target = graph.resolve(scenario.target)
    removes_import = scenario.kind is ScenarioKind.REMOVE_IMPORT
    if removes_import and target not in graph.files:
        raise SimulationError("Removing an import applies to a file, not to a symbol.")
    if not removes_import and target not in graph.symbols:
        raise SimulationError("This change applies to a symbol, not to a file.")
    file = graph.file_of(target)
    importers = graph.importers(file)
    root = Path(scan.root)
    to_check = importers[:MAX_FILES_CHECKED]
    change = {**scenario.model_dump(mode="json"), "symbol": target.partition("#")[2]}
    if graph.files[file].language == "python":
        texts = {p: decode((root / p).read_bytes()) for p in (file, *to_check)}
        check = type_check_python_change(root, texts, file, to_check, change, timeout, current())
    else:
        files = [p for p, f in graph.files.items() if f.language != "python"]
        check = type_check_change(root, files, file, to_check, change, timeout, current())
    errors = _errors(check, graph, target)

    # Without an import, what matters is the code that needed it.
    targets = [target]
    if removes_import:
        targets = sorted({e.symbol or e.file for e in errors if e.file == file}) or [file]
    impact = analyze(
        scan.root,
        Version(graph, scan.fingerprint),
        targets,
        limits,
        with_members=scenario.kind is ScenarioKind.DELETE,
        warnings=scan.warnings,
    )
    digest = hashlib.sha256(f"{impact.analysis_id}{scenario.model_dump_json()}".encode())
    return SimulationReport(
        analysis_id=digest.hexdigest()[:12],
        scenario=scenario,
        target=target,
        errors=errors,
        unflagged_uses=_unflagged(graph, scenario.kind, target, errors),
        orphaned=_orphaned(graph, target) if scenario.kind is ScenarioKind.DELETE else (),
        impact=impact,
        files_checked=check.files_checked,
        truncated=impact.truncated or len(importers) > MAX_FILES_CHECKED,
        baseline_errors=check.baseline_errors,
        limitations=tuple(_limitations(scan, graph, target, check)),
    )


def _errors(check: TypeCheck, graph: DependencyGraph, target: str) -> tuple[CompileError, ...]:
    found: list[CompileError] = []
    for e in check.errors:
        symbol = graph.symbol_at(e.file, e.line)
        # When the target is a file, every error in it is a consequence worth reading.
        inside = "#" in target and symbol is not None and _within(symbol, target)
        found.append(
            CompileError(
                file=e.file,
                line=e.line,
                code=e.code,
                message=e.message,
                symbol=symbol,
                in_target=inside,
            )
        )
    return tuple(sorted(found, key=lambda e: (e.in_target, e.file, e.line, e.code, e.message)))


def _within(symbol: str, owner: str) -> bool:
    return symbol == owner or symbol.startswith((owner + ".", owner + ">"))


def _unflagged(
    graph: DependencyGraph, kind: ScenarioKind, target: str, errors: tuple[CompileError, ...]
) -> tuple[Dependency, ...]:
    if kind is ScenarioKind.REMOVE_IMPORT:
        return ()
    vanishes = kind in (ScenarioKind.DELETE, ScenarioKind.RENAME)
    nodes = graph.members(target) if kind is ScenarioKind.DELETE else [target]
    uses = [
        d
        for node in nodes
        for d in graph.uses_of(node)
        if not _within(d.source, target) and (vanishes or d.relation in SIGNATURE_RELATIONS)
    ]
    places = {(e.file, e.line) for e in errors}
    symbols = {e.symbol for e in errors}

    def flagged(d: Dependency) -> bool:
        return d.source in symbols or any((d.file, line) in places for line in d.lines)

    if vanishes:
        # The compiler reports a missing name once, where it is imported or re-exported.
        if any(d.relation is Relation.REEXPORTS and flagged(d) for d in uses):
            return ()
        importing = {d.file for d in uses if d.relation is Relation.IMPORTS and flagged(d)}
        uses = [d for d in uses if d.file not in importing]
    return tuple(d for d in uses if not flagged(d))


def _orphaned(graph: DependencyGraph, target: str) -> tuple[str, ...]:
    """Symbols used by the target and by nothing else in the repository."""
    removed = set(graph.members(target))
    candidates = {d.target for node in removed for d in graph.uses_by(node)} - removed

    def still_used(symbol: str) -> bool:
        return any(
            d.source not in removed
            and not _within(d.source, symbol)
            and d.relation is not Relation.IMPORTS
            for node in graph.members(symbol)
            for d in graph.uses_of(node)
        )

    return tuple(sorted(c for c in candidates if c in graph.symbols and not still_used(c)))


def _limitations(
    scan: ScanResult, graph: DependencyGraph, target: str, check: TypeCheck
) -> list[str]:
    found = ["Nothing was executed: this is a type check, which says nothing about behaviour."]
    language = graph.files[graph.file_of(target)].language
    if language == "python":
        found.append(
            "The target is Python: without annotations, Pyright accepts most uses of a parameter."
        )
    if language in ("javascript", "jsx"):
        found.append(
            "The target is JavaScript: without annotations, the compiler accepts most calls."
        )
    if language != "python" and any(w.code == "dependencies_not_installed" for w in scan.warnings):
        found.append("Packages are not installed: errors that involve their types are missed.")
    if not check.valid_syntax:
        found.append("The edit leaves invalid syntax around the target: read errors with care.")
    return found
