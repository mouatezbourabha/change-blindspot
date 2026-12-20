"""Follows the consequences of a change through the dependency graph.

A component is *affected* when a chain of dependencies leads from it to a target. This means it
deserves attention, not that it will fail.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

from ..graph import DependencyGraph
from ..models import (
    Affected,
    BrokenUse,
    ChangeKind,
    ChangeSet,
    Dependency,
    ImpactReport,
    ImpactStats,
    Reached,
    Relation,
    ScanWarning,
    Status,
    SymbolKind,
    TraversalLimits,
    UnresolvedCall,
)

VERBS = {
    Relation.CALLS: "calls",
    Relation.INSTANTIATES: "creates",
    Relation.RENDERS: "renders",
    Relation.REFERENCES: "uses",
    Relation.USES_TYPE: "uses the type of",
    Relation.EXTENDS: "extends",
    Relation.IMPLEMENTS: "implements",
    Relation.OVERRIDES: "overrides",
    Relation.CONTAINS: "contains",
    Relation.IMPORTS: "imports",
    Relation.REEXPORTS: "re-exports",
}


@dataclass
class Version:
    """A graph and the fingerprint of the scan it comes from."""

    graph: DependencyGraph
    fingerprint: str


@dataclass
class _Found:
    reached: Reached
    from_base: bool
    origins: set[str] = field(default_factory=set[str])


def analyze(
    root: str,
    head: Version,
    targets: list[str],
    limits: TraversalLimits,
    *,
    changes: ChangeSet | None = None,
    base: Version | None = None,
    with_members: bool = True,
    warnings: tuple[ScanWarning, ...] = (),
) -> ImpactReport:
    """Analyse ``targets``, identifiers of ``head``, or every symbol of ``changes``.

    ``with_members`` includes the uses of the members of a target. Changes list members apart.
    """
    with_members = with_members and changes is None
    graph = head.graph
    starts: list[tuple[DependencyGraph, str]] = [(graph, t) for t in targets]
    if changes and base:
        starts = _starts(changes, base.graph, graph)
    changed = {c.id for c in changes.symbols} if changes else set(targets)

    found: dict[str, _Found] = {}
    truncated = False
    for origin_graph, target in starts:
        traversal = origin_graph.traverse(target, limits=limits, with_members=with_members)
        truncated |= traversal.truncated
        from_base = origin_graph is not graph
        for r in traversal.reached:
            if from_base and r.id not in graph.symbols and r.id not in graph.files:
                continue  # Removed as well.
            known = found.get(r.id)
            if known is None or _rank(r, from_base) < _rank(known.reached, known.from_base):
                origins = known.origins if known else set[str]()
                found[r.id] = known = _Found(r, from_base, origins)
            known.origins.add(target)

    affected = [_affected(id, f, graph, id in changed) for id, f in found.items()]
    affected.sort(key=lambda a: (a.depth, a.status is Status.POTENTIAL, a.id))
    target_ids = tuple(dict.fromkeys(target for _, target in starts))
    tests = tuple(a.id for a in affected if a.is_test)
    if changes and changes.configuration:
        warnings += (
            ScanWarning(
                code="configuration_changed",
                message=f"{', '.join(changes.configuration)}: effects are not analysed.",
            ),
        )
    return ImpactReport(
        analysis_id=_identifier(head, base, target_ids, limits, with_members),
        root=root,
        changes=changes,
        targets=target_ids,
        affected=tuple(affected),
        tests=tests,
        broken_uses=_broken_uses(changes, base.graph, graph) if changes and base else (),
        possible_callers=_possible_callers(starts),
        stats=ImpactStats(
            targets=len(target_ids),
            direct=sum(a.depth == 1 for a in affected),
            indirect=sum(a.depth > 1 for a in affected),
            confirmed=sum(a.status is Status.CONFIRMED for a in affected),
            potential=sum(a.status is Status.POTENTIAL for a in affected),
            symbols=sum(a.id in graph.symbols for a in affected),
            files=len({a.file for a in affected}),
            tests=len(tests),
            max_depth=max((a.depth for a in affected), default=0),
        ),
        limits=limits,
        truncated=truncated,
        warnings=warnings,
    )


def _starts(
    changes: ChangeSet, base: DependencyGraph, head: DependencyGraph
) -> list[tuple[DependencyGraph, str]]:
    """Where to start, and in which version: a removed symbol only has uses in the old one."""
    starts: list[tuple[DependencyGraph, str]] = []
    for c in changes.symbols:
        if c.kind is ChangeKind.REMOVED:
            starts.append((base, c.id))
            continue
        if c.kind is ChangeKind.ADDED and not head.overrides(c.id):
            continue  # Whatever uses a new symbol has changed too.
        starts.append((head, c.id))
        if c.previous_id:
            starts.append((base, c.previous_id))
    for f in changes.files:
        if f.top_level_code:
            starts.append((head, f.path))
    return starts


def _rank(r: Reached, from_base: bool) -> tuple[bool, int, bool]:
    return r.status is Status.POTENTIAL, r.depth, from_base


def _affected(id: str, found: _Found, graph: DependencyGraph, is_changed: bool) -> Affected:
    symbol = graph.symbols.get(id)
    file = graph.file_of(id)
    is_test = symbol.kind is SymbolKind.TEST if symbol else graph.files[file].is_test
    return Affected(
        id=id,
        file=file,
        depth=found.reached.depth,
        status=found.reached.status,
        origins=tuple(sorted(found.origins)),
        path=found.reached.path,
        explanation=explain(found.reached.path, past=found.from_base),
        from_base=found.from_base,
        is_test=is_test,
        is_changed=is_changed,
    )


def explain(path: tuple[Dependency, ...], *, past: bool = False) -> str:
    """Say in words why the end of a path depends on its start."""
    steps: list[str] = []
    for d in reversed(path):
        verb = VERBS.get(d.relation, d.relation.value)
        if d.status is Status.POTENTIAL:
            verb = "may call, through a base type,"
        steps.append(f"{verb} {short(d.target)} ({d.file}:{d.lines[0]})")
    text = f"{short(path[-1].source)} {', which '.join(steps)}"
    return f"In the old version, {text}" if past else text


def short(id: str) -> str:
    file, _, name = id.partition("#")
    if name.startswith("test:"):
        return f'test "{name[5:]}"'
    return name.lstrip(">") or file


def _broken_uses(
    changes: ChangeSet, base: DependencyGraph, head: DependencyGraph
) -> tuple[BrokenUse, ...]:
    """Uses of a missing symbol by code that did not change, and found no replacement."""
    changed = {c.id for c in changes.symbols if c.aspects or c.kind is ChangeKind.ADDED}
    files = {f.path: f for f in changes.files}
    found: list[BrokenUse] = []
    for c in changes.symbols:
        missing = c.id if c.kind is ChangeKind.REMOVED else c.previous_id
        if not missing or missing in head.symbols:
            continue
        name = base.symbols[missing].name
        for d in base.uses_of(missing):
            source = d.source
            if source in changed or (source not in head.symbols and source not in head.files):
                continue
            if source in head.files and source in files:
                change = files[source]
                if change.removed_imports or change.top_level_code:
                    continue
            gained = {u.target for u in head.uses_by(source)}
            gained -= {u.target for u in base.uses_by(source)}
            if any(t == c.id or _last_name(t, head) == name for t in gained):
                continue
            found.append(
                BrokenUse(
                    source=source, missing=missing, relation=d.relation, file=d.file, lines=d.lines
                )
            )
    return tuple(sorted(found, key=lambda b: (b.file, b.lines, b.missing, b.relation)))


def _last_name(id: str, graph: DependencyGraph) -> str | None:
    return graph.symbols[id].name if id in graph.symbols else None


def _possible_callers(
    starts: list[tuple[DependencyGraph, str]],
) -> tuple[UnresolvedCall, ...]:
    by_place: dict[tuple[str, int, str | None], UnresolvedCall] = {}
    for graph, target in starts:
        for call in graph.possible_callers(target):
            by_place.setdefault((call.file, call.line, call.name), call)
    return tuple(by_place[key] for key in sorted(by_place, key=lambda k: (k[0], k[1], k[2] or "")))


def _identifier(
    head: Version,
    base: Version | None,
    targets: tuple[str, ...],
    limits: TraversalLimits,
    with_members: bool,
) -> str:
    content = [
        head.fingerprint,
        base.fingerprint if base else None,
        targets,
        limits.model_dump(),
        with_members,
    ]
    return hashlib.sha256(json.dumps(content).encode()).hexdigest()[:12]
