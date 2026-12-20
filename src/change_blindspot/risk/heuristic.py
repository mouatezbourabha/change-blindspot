"""A documented heuristic, not a statistical model.

Each factor yields a share of its maximum. The score is the sum over the factors that could be
evaluated, scaled to 100. Counts saturate: the tenth consumer matters less than the first.
See docs/methodology.md.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from pathspec import GitIgnoreSpec

from ..graph import DependencyGraph
from ..models import (
    ChangeKind,
    CompileError,
    ImpactReport,
    Relation,
    RiskCategory,
    RiskConfig,
    RiskFactor,
    RiskReport,
    Status,
    Symbol,
    SymbolKind,
)

MAX_EVIDENCE = 5
NOT_EXECUTABLE = frozenset(
    {SymbolKind.INTERFACE, SymbolKind.TYPE_ALIAS, SymbolKind.TEST, SymbolKind.NAMESPACE}
)


def assess(
    impact: ImpactReport,
    graphs: Sequence[DependencyGraph],
    config: RiskConfig,
    errors: tuple[CompileError, ...] | None = None,
) -> RiskReport:
    """Score ``impact``. ``graphs`` are the versions where its targets can be found.

    ``errors`` are the results of a simulation, or ``None`` when nothing was compiled.
    """
    targets = [s for t in impact.targets if (s := _find(t, graphs))]
    factors = [
        _compatibility(impact, errors, config.compatibility),
        _consumers(impact, config.direct_consumers),
        _tests(impact, targets, graphs, config.missing_tests),
        _reach(impact, config.reach),
        _public_api(targets, graphs, config.public_api),
        _uncertainty(impact, config.uncertainty),
        _critical(impact, graphs, config),
        _modules(impact, config.modules),
        _depth(impact, config.depth),
    ]
    evaluated = [f for f in factors if f]
    available = sum(f.maximum for f in evaluated)
    total = sum(f.points for f in evaluated) if impact.targets else 0
    score = round(100 * total / available) if available else 0
    return RiskReport(
        score=score,
        category=_category(score, config),
        factors=tuple(sorted(evaluated, key=lambda f: (-f.points, f.name))),
        missing_information=tuple(_missing(impact, config, errors)),
        recommendations=tuple(_recommendations(impact, targets, graphs, errors)),
    )


def _category(score: int, config: RiskConfig) -> RiskCategory:
    if score >= config.critical_from:
        return RiskCategory.CRITICAL
    if score >= config.high_from:
        return RiskCategory.HIGH
    return RiskCategory.MODERATE if score >= config.moderate_from else RiskCategory.LOW


def _saturate(count: float, half: float) -> float:
    """0 for nothing, 0.5 at ``half``, and never quite 1."""
    return count / (count + half)


def _factor(
    name: str, share: float, maximum: float, summary: str, evidence: Iterable[str] = ()
) -> RiskFactor:
    return RiskFactor(
        name=name,
        points=round(share * maximum, 1),
        maximum=maximum,
        summary=summary,
        evidence=tuple(evidence)[:MAX_EVIDENCE],
    )


def _find(id: str, graphs: Sequence[DependencyGraph]) -> Symbol | None:
    return next((g.symbols[id] for g in graphs if id in g.symbols), None)


# --- Factors ---


def _compatibility(
    impact: ImpactReport, errors: tuple[CompileError, ...] | None, maximum: float
) -> RiskFactor:
    name = "compatibility"
    if errors is not None:
        outside = [e for e in errors if not e.in_target]
        if not outside:
            return _factor(name, 0, maximum, "The compiler accepts every use it can check.")
        return _factor(
            name,
            0.5 + 0.5 * _saturate(len(outside), 5),
            maximum,
            f"The compiler rejects the change in {_count(len(outside), 'place')}.",
            (f"{e.file}:{e.line} TS{e.code} {e.message}" for e in outside),
        )
    if impact.broken_uses:
        return _factor(
            name,
            0.5 + 0.5 * _saturate(len(impact.broken_uses), 5),
            maximum,
            f"Unchanged code uses something missing in {_count(len(impact.broken_uses), 'place')}.",
            (f"{b.source} {b.relation} {b.missing}" for b in impact.broken_uses),
        )
    changes = impact.changes.symbols if impact.changes else ()
    # A removal or a rename that leaves no broken use was carried through.
    risky = [c for c in changes if c.incompatible and c.kind is ChangeKind.MODIFIED]
    if risky:
        return _factor(
            name,
            0.4 + 0.2 * _saturate(len(risky), 3),
            maximum,
            f"{_count(len(risky), 'declaration')} changed in an incompatible way.",
            (f"{c.id}: {', '.join(c.details)}" for c in risky),
        )
    summary = "No incompatible declaration." if impact.changes else "No change was specified."
    return _factor(name, 0, maximum, summary)


def _consumers(impact: ImpactReport, maximum: float) -> RiskFactor:
    direct = [a for a in impact.affected if a.depth == 1 and not a.is_test and "#" in a.id]
    return _factor(
        "direct_consumers",
        _saturate(len(direct), 5),
        maximum,
        f"Symbols outside tests that depend on it directly: {len(direct)}.",
        (a.explanation for a in direct),
    )


def _reach(impact: ImpactReport, maximum: float) -> RiskFactor:
    files = sorted({a.file for a in impact.affected if not a.is_test})
    return _factor(
        "reach",
        _saturate(len(files), 10),
        maximum,
        f"Files with affected code, outside tests: {len(files)}.",
        files,
    )


def _depth(impact: ImpactReport, maximum: float) -> RiskFactor:
    depth = impact.stats.max_depth
    farthest = [a.explanation for a in impact.affected if a.depth == depth]
    summary = f"Steps in the longest chain: {depth}."
    return _factor("depth", _saturate(depth, 5), maximum, summary, farthest[:1])


def _modules(impact: ImpactReport, maximum: float) -> RiskFactor:
    directories = sorted({a.file.rpartition("/")[0] or "." for a in impact.affected})
    return _factor(
        "modules",
        _saturate(max(0, len(directories) - 1), 3),
        maximum,
        f"Directories with affected code: {len(directories)}.",
        directories,
    )


def _covered(impact: ImpactReport) -> dict[str, Status]:
    """Targets that a test reaches, with the best status found."""
    covered: dict[str, Status] = {}
    for a in impact.affected:
        if a.is_test:
            for origin in a.origins:
                if covered.get(origin) is not Status.CONFIRMED:
                    covered[origin] = a.status
    return covered


def _tests(
    impact: ImpactReport,
    targets: list[Symbol],
    graphs: Sequence[DependencyGraph],
    maximum: float,
) -> RiskFactor | None:
    executable = [t for t in targets if t.kind not in NOT_EXECUTABLE]
    if not executable:
        return None
    if not any(f.is_test for g in graphs for f in g.files.values()):
        return _factor("missing_tests", 1, maximum, "The repository has no recognised test.")
    covered = _covered(impact)
    shares = {Status.CONFIRMED: 0.0, Status.POTENTIAL: 0.5}
    lacking = {t.id: shares[covered[t.id]] if t.id in covered else 1.0 for t in executable}
    without = [id for id, share in lacking.items() if share == 1]
    return _factor(
        "missing_tests",
        sum(lacking.values()) / len(lacking),
        maximum,
        f"No test reaches {len(without)} of {_count(len(lacking), 'target')}."
        if without
        else "A test reaches every target, at least potentially.",
        without,
    )


def _public_api(
    targets: list[Symbol], graphs: Sequence[DependencyGraph], maximum: float
) -> RiskFactor:
    share = 0.0
    evidence: list[str] = []
    for target in targets:
        owner = target
        while owner.parent_id and (parent := _find(owner.parent_id, graphs)):
            owner = parent
        if target.is_local or not owner.exported:
            continue
        barrels = sorted(
            {
                d.source
                for g in graphs
                for d in (g.uses_of(owner.id) if owner.id in g.symbols else ())
                if d.relation is Relation.REEXPORTS
            }
        )
        share = max(share, 1.0 if barrels else 0.4)
        how = f"re-exported by {barrels[0]}" if barrels else "exported"
        evidence.append(f"{owner.id} is {how}")
    summary = {
        0.0: "No target is visible outside its file.",
        0.4: "A target is exported from its file.",
        1.0: "A target is re-exported, probably as part of a public interface.",
    }[share]
    return _factor("public_api", share, maximum, summary, dict.fromkeys(evidence))


def _uncertainty(impact: ImpactReport, maximum: float) -> RiskFactor:
    potential = [a for a in impact.affected if a.depth == 1 and a.status is Status.POTENTIAL]
    calls = impact.possible_callers
    return _factor(
        "uncertainty",
        _saturate(len(potential) + len(calls), 5),
        maximum,
        f"{_count(len(potential), 'direct use')} decided at run time, "
        f"{_count(len(calls), 'unresolved call')} with the same name.",
        [
            *(a.explanation for a in potential),
            *(f"{c.file}:{c.line} {c.name} ({c.reason})" for c in calls),
        ],
    )


def _critical(
    impact: ImpactReport, graphs: Sequence[DependencyGraph], config: RiskConfig
) -> RiskFactor | None:
    if not config.critical_paths:
        return None
    spec = GitIgnoreSpec.from_lines(config.critical_paths)
    own = {g.file_of(t) for t in impact.targets for g in graphs if t in g.symbols or t in g.files}
    changed = sorted(f for f in own if spec.match_file(f))
    reached = sorted({a.file for a in impact.affected if spec.match_file(a.file)} - set(changed))
    if changed:
        share, summary = 1.0, "A critical module is changed."
    elif reached:
        share, summary = 0.6, "A critical module is affected."
    else:
        share, summary = 0.0, "No critical module is involved."
    return _factor("critical_modules", share, config.critical_modules, summary, changed + reached)


# --- Advice ---


def _missing(
    impact: ImpactReport, config: RiskConfig, errors: tuple[CompileError, ...] | None
) -> Iterable[str]:
    yield "Run-time coverage is unknown: a test that reaches a symbol may not check its behaviour."
    if errors is None:
        yield "Nothing was compiled: compatibility is judged from declarations only."
    if not config.critical_paths:
        yield "No critical module is configured, so that factor is left out."
    if impact.truncated:
        yield "The traversal stopped at a limit: more components may be affected."
    for w in impact.warnings:
        yield w.message


def _recommendations(
    impact: ImpactReport,
    targets: list[Symbol],
    graphs: Sequence[DependencyGraph],
    errors: tuple[CompileError, ...] | None,
) -> Iterable[str]:
    outside = [e for e in errors or () if not e.in_target]
    if outside:
        places = _listed(f"{e.file}:{e.line}" for e in outside)
        yield f"Adapt the code that no longer compiles: {places}."
    if impact.broken_uses:
        places = _listed(b.source for b in impact.broken_uses)
        yield f"Update or remove the uses of missing symbols: {places}."
    changes = impact.changes.symbols if impact.changes else ()
    risky = [c.id for c in changes if c.incompatible and c.kind is ChangeKind.MODIFIED]
    if risky:
        yield f"Compile the project and check the callers of {_listed(risky)}."
    if impact.possible_callers:
        places = _listed(f"{c.file}:{c.line}" for c in impact.possible_callers)
        yield f"Read the calls that the compiler cannot resolve: {places}."
    covered = _covered(impact)
    uncovered = [t.id for t in targets if t.kind not in NOT_EXECUTABLE and t.id not in covered]
    if uncovered:
        yield f"Write a test for what no test reaches: {_listed(uncovered)}."
    if impact.tests:
        files = sorted({a.file for a in impact.affected if a.is_test})
        yield f"Run the tests in {_listed(files)}."


def _listed(items: Iterable[str]) -> str:
    unique = list(dict.fromkeys(items))
    more = len(unique) - MAX_EVIDENCE
    return ", ".join(unique[:MAX_EVIDENCE]) + (f" and {more} more" if more > 0 else "")


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}{'' if n == 1 else 's'}"
