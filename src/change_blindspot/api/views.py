"""Turns scans and graphs into what the dashboard shows."""

from __future__ import annotations

import difflib
from pathlib import Path

from ..graph import DependencyGraph
from ..models import Dependency, Relation, ScanResult, Status, SymbolKind
from ..storage import Store
from .contracts import (
    Explorer,
    ExplorerFile,
    Finding,
    Hotspot,
    Link,
    NodeDetails,
    Overview,
    SymbolMatch,
)

MAX_HOTSPOTS = 8
MAX_FINDINGS = 8
MAX_RECENT = 6
HOTSPOT_USES = 3
EXECUTABLE = frozenset(
    {
        SymbolKind.FUNCTION,
        SymbolKind.METHOD,
        SymbolKind.CONSTRUCTOR,
        SymbolKind.GETTER,
        SymbolKind.SETTER,
    }
)


def overview(scan: ScanResult, graph: DependencyGraph, store: Store) -> Overview:
    hotspots = _hotspots(scan, graph)
    return Overview(
        name=Path(scan.root).name,
        root=scan.root,
        fingerprint=scan.fingerprint,
        stats=scan.stats,
        hotspots=tuple(hotspots[:MAX_HOTSPOTS]),
        findings=tuple(_findings(scan, graph, hotspots)[:MAX_FINDINGS]),
        analyses=tuple(store.recent(scan.root, MAX_RECENT)),
        warnings=scan.warnings,
    )


def _hotspots(scan: ScanResult, graph: DependencyGraph) -> list[Hotspot]:
    """Functions by the number of symbols, outside tests, that use them."""
    tested = graph.tested()
    found: list[Hotspot] = []
    for s in scan.symbols:
        if s.kind not in EXECUTABLE or s.is_local or graph.files[s.file].is_test:
            continue
        users = {
            d.source
            for d in graph.uses_of(s.id)
            if d.source in graph.symbols
            and d.relation is not Relation.OVERRIDES
            and not graph.files[d.file].is_test
        }
        if users:
            found.append(
                Hotspot(
                    id=s.id,
                    file=s.file,
                    line=s.start_line,
                    uses=len(users),
                    tested=s.id in tested,
                )
            )
    return sorted(found, key=lambda h: (-h.uses, h.id))


def _findings(scan: ScanResult, graph: DependencyGraph, hotspots: list[Hotspot]) -> list[Finding]:
    found: list[Finding] = []
    for f in scan.files:
        for e in f.parse_errors[:1]:
            found.append(
                Finding(
                    kind="parse_error",
                    title=f"{f.path} does not parse",
                    detail=e.message,
                    file=f.path,
                    line=e.line,
                )
            )
    has_tests = any(f.is_test for f in scan.files)
    for h in [h for h in hotspots if has_tests and not h.tested and h.uses >= HOTSPOT_USES][:4]:
        found.append(
            Finding(
                kind="untested_hotspot",
                title=f"{_short(h.id)} has {h.uses} users and no test reaches it",
                detail="A change here is seen by several callers before any test.",
                symbol=h.id,
                file=h.file,
                line=h.line,
            )
        )
    for c in graph.cycles()[:3]:
        found.append(
            Finding(
                kind="cycle",
                title=f"{len(c.files)} files import each other",
                detail=" -> ".join([c.example[0].source, *(d.target for d in c.example)]),
                file=c.example[0].source,
                line=c.example[0].lines[0],
            )
        )
    for i in scan.unresolved_imports[:4]:
        computed = i.specifier is None
        found.append(
            Finding(
                kind="unresolved_import",
                title="An import is computed at run time"
                if computed
                else f"{i.specifier} cannot be resolved",
                detail="What it loads is unknown to the analysis."
                if computed
                else "Nothing that comes from it can be analysed.",
                file=i.file,
                line=i.line,
            )
        )
    calls = len(scan.unresolved_calls)
    if calls:
        found.append(
            Finding(
                kind="unresolved_calls",
                title=f"{calls} {'call has' if calls == 1 else 'calls have'} an unknown target",
                detail="The compiler cannot tell what they run. They are listed, never guessed.",
            )
        )
    return found


def explorer(scan: ScanResult, graph: DependencyGraph) -> Explorer:
    counts: dict[str, int] = {}
    for s in scan.symbols:
        counts[s.file] = counts.get(s.file, 0) + 1
    return Explorer(
        files=tuple(
            ExplorerFile(
                path=f.path,
                language=f.language,
                lines=f.lines,
                is_test=f.is_test,
                symbols=counts.get(f.path, 0),
            )
            for f in scan.files
        ),
        cycles=tuple(graph.cycles()),
    )


def details(graph: DependencyGraph, query: str) -> NodeDetails:
    id = graph.resolve(query)
    symbol = graph.symbols.get(id)
    members = [m for m in graph.members(id)[1:] if graph.symbols[m].kind is not SymbolKind.TEST]
    return NodeDetails(
        id=id,
        symbol=symbol,
        file=graph.file_of(id),
        members=tuple(_match(graph, m) for m in members)
        if symbol
        else tuple(_match(graph, m) for m in graph.members(id)[1:]),
        used_by=tuple(_link(graph, d, d.source) for d in graph.uses_of(id)),
        uses=tuple(_link(graph, d, d.target) for d in graph.uses_by(id)),
        possible_callers=tuple(graph.possible_callers(id)),
    )


def search(graph: DependencyGraph, query: str, limit: int) -> list[SymbolMatch]:
    """Names that contain the text, best first, then close spellings."""
    text = query.strip().lower()
    if not text:
        return []
    ranked: list[tuple[int, int, str]] = []
    for id, s in graph.symbols.items():
        name = s.name.lower()
        if text == name:
            rank = 0
        elif name.startswith(text):
            rank = 1
        elif text in id.partition("#")[2].lower():
            rank = 2
        elif text in id.lower():
            rank = 4
        else:
            continue
        ranked.append((rank + (3 if s.kind is SymbolKind.TEST else 0), len(id), id))
    ranked += [(3, len(p), p) for p in graph.files if text in p.lower()]
    found = [id for _, _, id in sorted(ranked)[:limit]]
    if not found:
        names = {s.name.lower(): id for id, s in graph.symbols.items()}
        found = [names[n] for n in difflib.get_close_matches(text, sorted(names), n=5)]
    return [_match(graph, id) for id in found]


def _match(graph: DependencyGraph, id: str) -> SymbolMatch:
    symbol = graph.symbols.get(id)
    return SymbolMatch(
        id=id,
        kind=symbol.kind.value if symbol else "file",
        file=graph.file_of(id),
        line=symbol.start_line if symbol else 1,
    )


def _link(graph: DependencyGraph, d: Dependency, other: str) -> Link:
    return Link(
        id=other,
        kind=graph.symbols[other].kind.value if other in graph.symbols else "file",
        relation=d.relation.value,
        status=Status(d.status),
        file=d.file,
        lines=d.lines,
    )


def _short(id: str) -> str:
    return id.partition("#")[2] or id
