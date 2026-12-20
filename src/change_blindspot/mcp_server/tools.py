"""The work behind each tool: call the engine, then shorten its answer."""

from __future__ import annotations

import os
from collections.abc import Iterable, Sequence
from pathlib import Path

from ..cache import cache
from ..engine import analyze_changes, analyze_symbols, open_graph, simulate_change
from ..errors import AnalysisNotFoundError, BlindspotError, RepositoryPathError
from ..graph import DependencyGraph
from ..models import (
    Affected,
    Dependency,
    Direction,
    ImpactReport,
    Reached,
    RiskReport,
    ScanResult,
    Scenario,
    SimulationReport,
    StoredAnalysis,
    SymbolChange,
    SymbolKind,
    TraversalLimits,
)
from ..scanner import resolve_repository
from . import outputs as out

ROOTS_VARIABLE = "BLINDSPOT_ALLOWED_ROOTS"
RISK_NOTE = "A heuristic to decide what to look at first. It is not the probability of a bug."
MAX_PATHS = 5


def open_repository(path: str) -> Path:
    """Validate a path, and keep to the allowed directories when some are configured."""
    root = resolve_repository(path)
    allowed = [r for r in os.environ.get(ROOTS_VARIABLE, "").split(os.pathsep) if r.strip()]
    if allowed and not any(root.is_relative_to(Path(r).expanduser().resolve()) for r in allowed):
        raise RepositoryPathError(f"{root} is outside the directories allowed by {ROOTS_VARIABLE}.")
    return root


# --- Tools ---


def scan(root: Path, path_prefix: str | None, offset: int, limit: int) -> out.ScanOutput:
    result, graph = open_graph(root)
    prefix = (path_prefix or "").replace("\\", "/").removeprefix("./")
    files = [f for f in result.files if f.path.startswith(prefix)]
    symbols = [s for s in result.symbols if s.file.startswith(prefix)]
    calls = [c for c in result.unresolved_calls if c.file.startswith(prefix)]
    imports = [i for i in result.unresolved_imports if i.file.startswith(prefix)]
    end = offset + limit
    stats = result.stats.model_dump()
    relations = stats.pop("dependencies_by_relation")
    return out.ScanOutput(
        root=result.root,
        statistics=stats,
        modules=_modules(result, prefix)[:limit],
        files=_listed((f.path for f in files), limit, offset),
        symbols=_listed(
            (f"{s.kind} {s.id} L{s.start_line}-{s.end_line}" for s in symbols), limit, offset
        ),
        dependencies_by_relation=relations,
        import_cycles=tuple(c.files for c in graph.cycles()[:limit]),
        unresolved_imports=_listed(
            (f"{i.file}:{i.line} {i.specifier or '<computed>'} ({i.reason})" for i in imports),
            limit,
        ),
        unresolved_calls=_listed(
            (f"{c.file}:{c.line} {c.name or '<computed>'} ({c.reason})" for c in calls), limit
        ),
        warnings=tuple(w.message for w in result.warnings),
        next_offset=end if end < max(len(files), len(symbols)) else None,
    )


def impact(
    root: Path,
    targets: Sequence[str],
    base: str | None,
    head: str | None,
    from_merge_base: bool,
    max_depth: int,
    limit: int,
) -> out.ImpactOutput:
    limits = TraversalLimits(max_depth=max_depth)
    if targets:
        if base or head or from_merge_base:
            raise BlindspotError(
                "Give either symbols and changed_files, or Git references, not both."
            )
        report = analyze_symbols(root, targets, limits=limits)
    else:
        report = analyze_changes(
            root, base or "HEAD", head, from_merge_base=from_merge_base, limits=limits
        )
    _save(report)
    changes = report.changes
    stats = report.stats.model_dump()
    return out.ImpactOutput(
        analysis_id=report.analysis_id,
        compared=f"{changes.base.label} -> {changes.head.label}" if changes else None,
        changes=_listed(map(_change, changes.symbols), limit) if changes else None,
        targets=_listed(report.targets, limit),
        statistics=stats,
        affected=_affected([a for a in report.affected if not a.is_test], limit),
        tests=_affected([a for a in report.affected if a.is_test], limit),
        broken_uses=_listed(
            (
                f"{b.source} {b.relation} missing {b.missing} "
                f"({b.file}:{_lines(b.lines)} in the old version)"
                for b in report.broken_uses
            ),
            limit,
        ),
        possible_callers=_callers(report, limit),
        risk=_risk(report),
        traversal_truncated=report.truncated,
        warnings=tuple(w.message for w in report.warnings),
    )


def simulate(root: Path, scenario: Scenario, max_depth: int, limit: int) -> out.SimulationOutput:
    report = simulate_change(root, scenario, limits=TraversalLimits(max_depth=max_depth))
    _save(report)
    errors = [
        (
            e.in_target,
            f"{e.file}:{e.line} in {e.symbol or 'top-level code'}: TS{e.code} {e.message}",
        )
        for e in report.errors
    ]
    affected = report.impact.affected
    return out.SimulationOutput(
        analysis_id=report.analysis_id,
        target=report.target,
        breaking=_listed((text for inside, text in errors if not inside), limit),
        to_adapt_in_target=_listed((text for inside, text in errors if inside), limit),
        accepted_uses=_listed(map(_edge, report.unflagged_uses), limit),
        orphaned=report.orphaned,
        affected=_affected([a for a in affected if not a.is_test], limit),
        tests=_affected([a for a in affected if a.is_test], limit),
        possible_callers=_callers(report.impact, limit),
        risk=_risk(report.impact),
        limitations=report.limitations,
    )


def dependencies(
    root: Path, symbol: str, direction: str, path_to: str | None, max_depth: int, limit: int
) -> out.DependenciesOutput:
    _, graph = open_graph(root)
    target = graph.resolve(symbol)
    limits = TraversalLimits(max_depth=max_depth)

    def explore(wanted: Direction) -> out.DirectionOutput | None:
        if direction not in (wanted.value, "both"):
            return None
        found = graph.traverse(target, wanted, limits)
        return out.DirectionOutput(
            direct=_reached([r for r in found.reached if r.depth == 1], limit),
            transitive=_reached([r for r in found.reached if r.depth > 1], limit),
            truncated=found.truncated,
        )

    calls = graph.possible_callers(target)
    return out.DependenciesOutput(
        target=target,
        incoming=explore(Direction.INCOMING),
        outgoing=explore(Direction.OUTGOING),
        paths=_paths(graph, target, path_to) if path_to else None,
        possible_callers=_listed(
            (f"{c.file}:{c.line} {c.name} ({c.reason})" for c in calls), limit
        ),
    )


def tests(root: Path, analysis_id: str, limit: int) -> out.TestsOutput:
    stored = _load(root, analysis_id)
    advice = _impact_of(stored).tests_advice
    if not advice:
        raise AnalysisNotFoundError(f"Analysis {analysis_id!r} holds no recommendation.")
    return out.TestsOutput(
        analysis_id=analysis_id,
        analysed_at=stored.created_at,
        files_to_run=advice.files[:limit],
        existing=_cut(
            [
                out.Component(
                    id=t.id,
                    where=f"{t.file}:{t.line}",
                    depth=t.depth,
                    status=t.status,
                    why=t.reason,
                )
                for t in advice.existing
            ],
            limit,
        ),
        missing=_listed(
            (f"{m.symbol} ({m.file}:{m.line}): {m.reason}" for m in advice.missing),
            limit,
            more=advice.omitted,
        ),
        scenarios=_listed(
            (f"{s.title} {s.reason} ({s.evidence})" for s in advice.scenarios), limit
        ),
    )


def risk(root: Path, analysis_id: str) -> out.RiskExplanation:
    stored = _load(root, analysis_id)
    report = _impact_of(stored)
    risk = _required_risk(report)
    uncertainty = list(risk.missing_information)
    if isinstance(stored.report, SimulationReport):
        uncertainty += stored.report.limitations
    if report.stats.potential:
        uncertainty.append(
            f"{report.stats.potential} components are reached only through calls that are decided "
            "at run time."
        )
    return out.RiskExplanation(
        analysis_id=analysis_id,
        analysed_at=stored.created_at,
        explanation=_explain(stored.report, risk),
        risk=_risk(report),
        uncertainty=tuple(dict.fromkeys(uncertainty)),
        recommendations=risk.recommendations,
    )


# --- History ---


def _save(report: ImpactReport | SimulationReport) -> None:
    if not cache.store:
        raise BlindspotError("The history is disabled, so that analyses have no identifier.")
    cache.store.save(report)


def _load(root: Path, analysis_id: str) -> StoredAnalysis:
    if not cache.store:
        raise BlindspotError("The history is disabled.")
    try:
        return cache.store.load(analysis_id, str(root))
    except AnalysisNotFoundError as error:
        raise AnalysisNotFoundError(
            f"{error} Call analyze_impact or simulate_change first, and use its analysis_id."
        ) from error


def _impact_of(stored: StoredAnalysis) -> ImpactReport:
    report = stored.report
    return report.impact if isinstance(report, SimulationReport) else report


# --- Shortening ---


def _listed(items: Iterable[str], limit: int, offset: int = 0, more: int = 0) -> out.Listed:
    everything = list(items)
    shown = tuple(everything[offset : offset + limit])
    total = len(everything) + more
    return out.Listed(total=total, items=shown, omitted=total - len(shown))


def _cut(items: Sequence[out.Component], limit: int) -> out.Components:
    shown = tuple(items[:limit])
    return out.Components(total=len(items), items=shown, omitted=len(items) - len(shown))


def _affected(items: Sequence[Affected], limit: int) -> out.Components:
    return _cut(
        [
            out.Component(
                id=a.id,
                where=_place(a.path[-1]),
                depth=a.depth,
                status=a.status,
                why=a.explanation,
            )
            for a in items[:limit]
        ],
        limit,
    ).model_copy(update={"total": len(items), "omitted": max(0, len(items) - limit)})


def _reached(items: Sequence[Reached], limit: int) -> out.Components:
    return _cut(
        [
            out.Component(
                id=r.id,
                where=_place(r.path[-1]),
                depth=r.depth,
                status=r.status,
                why="; ".join(_edge(d) for d in r.path),
            )
            for r in items
        ],
        limit,
    )


def _paths(graph: DependencyGraph, target: str, other: str) -> tuple[tuple[str, ...], ...]:
    """Chains in whichever direction exists."""
    found = graph.paths(target, other, MAX_PATHS) or graph.paths(other, target, MAX_PATHS)
    return tuple(tuple(_edge(d) for d in path) for path in found)


def _lines(lines: Sequence[int]) -> str:
    return ",".join(map(str, lines))


def _place(d: Dependency) -> str:
    return f"{d.file}:{_lines(d.lines)}"


def _edge(d: Dependency) -> str:
    potential = "" if d.status == "confirmed" else " (potential)"
    return f"{d.source} {d.relation} {d.target} at {_place(d)}{potential}"


def _change(c: SymbolChange) -> str:
    text = f"{c.kind} {c.id}"
    if c.previous_id:
        text += f" (was {c.previous_id})"
    if c.details:
        text += f": {'; '.join(c.details)}"
    return text + (" [incompatible]" if c.incompatible else "")


def _callers(report: ImpactReport, limit: int) -> out.Listed:
    return _listed(
        (f"{c.file}:{c.line} {c.name} ({c.reason})" for c in report.possible_callers), limit
    )


def _required_risk(report: ImpactReport) -> RiskReport:
    if not report.risk:
        raise AnalysisNotFoundError(f"Analysis {report.analysis_id!r} holds no risk assessment.")
    return report.risk


def _risk(report: ImpactReport) -> out.RiskOutput:
    risk = _required_risk(report)
    return out.RiskOutput(
        score=risk.score,
        category=risk.category,
        note=RISK_NOTE,
        factors=tuple(
            out.FactorOutput(
                name=f.name,
                points=f.points,
                maximum=f.maximum,
                summary=f.summary,
                evidence=f.evidence,
            )
            for f in risk.factors
            if f.points
        ),
    )


def _modules(result: ScanResult, prefix: str) -> tuple[out.ModuleSummary, ...]:
    counts: dict[str, list[int]] = {}
    for f in result.files:
        if f.path.startswith(prefix):
            counts.setdefault(f.path.rpartition("/")[0] or ".", [0, 0, 0])[0] += 1
    for s in result.symbols:
        if s.file.startswith(prefix):
            counts[s.file.rpartition("/")[0] or "."][2 if s.kind is SymbolKind.TEST else 1] += 1
    return tuple(
        out.ModuleSummary(directory=d, files=files, symbols=symbols, tests=cases)
        for d, (files, symbols, cases) in sorted(counts.items())
    )


def _explain(report: ImpactReport | SimulationReport, risk: RiskReport) -> str:
    impact = report.impact if isinstance(report, SimulationReport) else report
    stats = impact.stats
    if isinstance(report, SimulationReport):
        what = f"The simulated change ({report.scenario.kind} of {report.target})"
    elif report.changes:
        what = f"The change from {report.changes.base.label} to {report.changes.head.label}"
    else:
        what = f"A change of {', '.join(report.targets)}"
    main = [f for f in risk.factors if f.points][:3]
    reasons = " ".join(f"{f.summary} ({f.points:g} of {f.maximum:g} points)" for f in main)
    return (
        f"{what} scores {risk.score} out of 100, which is {risk.category}. "
        f"It can reach {stats.direct} components directly and {stats.indirect} indirectly, "
        f"and {stats.tests} of them are tests. "
        + (f"What weighs most: {reasons} " if main else "")
        + RISK_NOTE
    )
