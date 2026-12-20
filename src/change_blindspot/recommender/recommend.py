"""Test recommendations derived from the graph, the change and the compiler. No AI involved.

Every recommendation says why it is made. Existing tests are never invented: they are symbols that
the scanner found. Scenarios come from fixed rules, and are ideas to adapt rather than test code.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence

from ..graph import DependencyGraph
from ..models import (
    Affected,
    Aspect,
    ChangeKind,
    ExistingTest,
    ImpactReport,
    MissingTest,
    Recommendations,
    Relation,
    SimulationReport,
    Status,
    SuggestedCase,
    Symbol,
    SymbolChange,
    SymbolKind,
)

MAX_MISSING = 20
LISTS = ("list[", "sequence[")
TESTABLE = frozenset(
    {
        SymbolKind.FUNCTION,
        SymbolKind.METHOD,
        SymbolKind.CONSTRUCTOR,
        SymbolKind.GETTER,
        SymbolKind.SETTER,
        SymbolKind.CLASS,
    }
)


def recommend_tests(
    impact: ImpactReport,
    graphs: Sequence[DependencyGraph],
    simulation: SimulationReport | None = None,
) -> Recommendations:
    """``graphs`` starts with the current version, followed by the old one if there is one."""
    head = graphs[0]
    existing = [_existing(a) for a in impact.affected if a.is_test]
    existing.sort(key=lambda t: (t.status is Status.POTENTIAL, t.depth, t.id))
    changes = {c.id: c for c in impact.changes.symbols} if impact.changes else {}

    reached = {origin for a in impact.affected if a.is_test for origin in a.origins}
    confirmed = {
        origin
        for a in impact.affected
        if a.is_test and a.status is Status.CONFIRMED
        for origin in a.origins
    }
    missing: list[MissingTest] = []
    for target in impact.targets:
        symbol = head.symbols.get(target)
        if symbol is None or symbol.kind not in TESTABLE or symbol.is_local:
            continue
        if target in confirmed:
            continue
        missing.append(
            MissingTest(
                symbol=target,
                file=symbol.file,
                line=symbol.start_line,
                reason="Tests reach it only through a call decided at run time."
                if target in reached
                else "No test reaches it.",
            )
        )
    for change in changes.values():
        if change.kind is ChangeKind.ADDED and change.symbol_kind in TESTABLE:
            symbol = head.symbols[change.id]
            if not symbol.is_local and not symbol.is_abstract and not _is_tested(change.id, head):
                missing.append(
                    MissingTest(
                        symbol=change.id,
                        file=symbol.file,
                        line=symbol.start_line,
                        reason="It is new, and no test reaches it.",
                    )
                )
    scenarios = list(_scenarios(impact, head, changes, simulation))
    return Recommendations(
        files=tuple(dict.fromkeys(t.file for t in existing)),
        existing=tuple(existing),
        missing=tuple(missing[:MAX_MISSING]),
        scenarios=tuple(scenarios),
        omitted=max(0, len(missing) - MAX_MISSING),
    )


def _existing(a: Affected) -> ExistingTest:
    return ExistingTest(
        id=a.id,
        file=a.file,
        line=a.path[-1].lines[0],
        status=a.status,
        depth=a.depth,
        covers=a.origins,
        reason=a.explanation,
    )


def _is_tested(symbol: str, graph: DependencyGraph) -> bool:
    for r in graph.traverse(symbol).reached:
        found = graph.symbols.get(r.id)
        if found.kind is SymbolKind.TEST if found else graph.files[r.id].is_test:
            return True
    return False


def _scenarios(
    impact: ImpactReport,
    graph: DependencyGraph,
    changes: dict[str, SymbolChange],
    simulation: SimulationReport | None,
) -> Iterable[SuggestedCase]:
    for target in impact.targets:
        symbol = graph.symbols.get(target)
        if symbol and symbol.kind in TESTABLE and not symbol.is_local:
            yield from _from_signature(symbol)
            yield from _from_members(symbol, graph)
        if change := changes.get(target):
            yield from _from_change(change)
    if simulation:
        for use in simulation.unflagged_uses:
            if use.relation in (Relation.CALLS, Relation.INSTANTIATES, Relation.RENDERS):
                yield SuggestedCase(
                    symbol=use.source,
                    title=f"Check what {_name(use.source)} does with the new result.",
                    reason="The compiler accepts this use, so only a test can tell whether it "
                    "still behaves as intended.",
                    evidence=f"{use.file}:{use.lines[0]}",
                )


def _from_signature(s: Symbol) -> Iterable[SuggestedCase]:
    where = f"{s.file}:{s.start_line}"
    for p in s.parameters:
        if p.optional:
            how = "has a default value" if p.has_default else "is optional"
            yield SuggestedCase(
                symbol=s.id,
                title=f"Call {_name(s.id)} with and without `{p.name}`.",
                reason=f"The parameter {how}.",
                evidence=where,
            )
        elif p.rest:
            yield SuggestedCase(
                symbol=s.id,
                title=f"Call {_name(s.id)} with zero, one and several values for `{p.name}`.",
                reason="It is a rest parameter.",
                evidence=where,
            )
        elif p.type and (p.type.endswith("[]") or p.type.lower().startswith(LISTS)):
            yield SuggestedCase(
                symbol=s.id,
                title=f"Call {_name(s.id)} with an empty `{p.name}`.",
                reason="The parameter is an array.",
                evidence=where,
            )
    parts = {part.strip() for part in (s.return_type or "").split("|")}
    if (s.return_type or "").startswith(("Optional[", "typing.Optional[")):
        parts.add("None")
    if absent := sorted(parts & {"undefined", "null", "None"}):
        yield SuggestedCase(
            symbol=s.id,
            title=f"Cover the case where {_name(s.id)} returns {' or '.join(absent)}.",
            reason="Its return type allows it.",
            evidence=where,
        )
    failure = "raises" if s.file.endswith(".py") else "rejects"
    if s.is_async or (s.return_type or "").startswith("Promise<"):
        yield SuggestedCase(
            symbol=s.id,
            title=f"Cover the case where {_name(s.id)} {failure}.",
            reason="It is asynchronous.",
            evidence=where,
        )


def _from_members(s: Symbol, graph: DependencyGraph) -> Iterable[SuggestedCase]:
    implementations = [d for d in graph.uses_of(s.id) if d.relation is Relation.OVERRIDES]
    for d in implementations:
        yield SuggestedCase(
            symbol=d.source,
            title=f"Run the same test against {_name(d.source)}.",
            reason=f"It implements or redefines {_name(s.id)}, and must keep the same contract.",
            evidence=f"{d.file}:{d.lines[0]}",
        )


def _from_change(c: SymbolChange) -> Iterable[SuggestedCase]:
    where = f"{c.file}:{c.line}"
    if c.kind is ChangeKind.REMOVED:
        return
    if {Aspect.SIGNATURE, Aspect.RETURN_TYPE} & set(c.aspects):
        yield SuggestedCase(
            symbol=c.id,
            title=f"Test {_name(c.id)} through its new signature.",
            reason=f"Changed: {', '.join(c.details)}.",
            evidence=where,
        )
    elif Aspect.CODE in c.aspects and c.symbol_kind in TESTABLE:
        yield SuggestedCase(
            symbol=c.id,
            title=f"Test the behaviour that the new code of {_name(c.id)} is meant to change.",
            reason="Its code changed and its signature did not, so the compiler cannot help.",
            evidence=where,
        )


def _name(id: str) -> str:
    return id.partition("#")[2].lstrip(">") or id
