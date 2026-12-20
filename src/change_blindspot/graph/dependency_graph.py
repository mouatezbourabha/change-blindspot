"""A directed multigraph of files and symbols, built from a scan.

An edge goes from the dependent to what it depends on, and carries one ``Dependency``.
There is at most one edge per (source, target, relation).
"""

from __future__ import annotations

import difflib
from collections import defaultdict, deque
from collections.abc import Iterable, Iterator
from itertools import islice, pairwise
from typing import Any

import networkx

from ..errors import AmbiguousSymbolError, SymbolNotFoundError
from ..models import (
    Cycle,
    Dependency,
    Detection,
    Direction,
    ImportStatus,
    Reached,
    Relation,
    ScanResult,
    SourceFile,
    Status,
    Symbol,
    SymbolKind,
    Traversal,
    TraversalLimits,
    UnresolvedCall,
)

# NetworkX is only partly typed: results are annotated where they leave it.
nx: Any = networkx

# Importing a name is a dependency of the file, not of everything in it. These relations
# are followed from the target, and end there.
FILE_RELATIONS = frozenset({Relation.IMPORTS, Relation.REEXPORTS})


class DependencyGraph:
    def __init__(self, scan: ScanResult) -> None:
        self.files: dict[str, SourceFile] = {f.path: f for f in scan.files}
        self.symbols: dict[str, Symbol] = {s.id: s for s in scan.symbols}
        self._graph: Any = nx.MultiDiGraph()
        self._children: dict[str, list[str]] = defaultdict(list)
        self._unresolved: dict[str, list[UnresolvedCall]] = defaultdict(list)
        self._in_file: dict[str, list[Symbol]] = defaultdict(list)
        self._sorted: dict[tuple[str, bool], list[Dependency]] = {}

        self._graph.add_nodes_from(self.files)
        self._graph.add_nodes_from(self.symbols)
        for symbol in scan.symbols:
            self._in_file[symbol.file].append(symbol)
            parent = symbol.parent_id or symbol.file
            self._children[parent].append(symbol.id)
            self._add(
                Dependency(
                    source=parent,
                    target=symbol.id,
                    relation=Relation.CONTAINS,
                    file=symbol.file,
                    lines=(symbol.start_line,),
                    detection=Detection.SYNTAX,
                )
            )
        for dependency in (*_file_imports(scan), *scan.dependencies):
            self._add(dependency)
        for dependency in list(self._dispatched_calls()):
            self._add(dependency)
        for call in scan.unresolved_calls:
            if call.name:
                self._unresolved[call.name].append(call)

    def _add(self, dependency: Dependency) -> None:
        self._graph.add_edge(
            dependency.source, dependency.target, key=dependency.relation, data=dependency
        )

    def _dispatched_calls(self) -> Iterator[Dependency]:
        """A call to a base member may run any member that overrides it."""
        for base in self.symbols:
            calls = [d for d in self._edges_into(base) if d.relation is Relation.CALLS]
            if not calls:
                continue
            for member in self._overriders(base):
                for call in calls:
                    known = self._graph.has_edge(call.source, member, key=Relation.CALLS)
                    if not known and call.source != member:
                        yield call.model_copy(
                            update={
                                "target": member,
                                "status": Status.POTENTIAL,
                                "detection": Detection.DISPATCH,
                            }
                        )

    def _overriders(self, base: str) -> list[str]:
        found: dict[str, None] = {}
        queue = deque([base])
        while queue:
            for d in self._edges_into(queue.popleft()):
                if d.relation is Relation.OVERRIDES and d.source not in found:
                    found[d.source] = None
                    queue.append(d.source)
        return list(found)

    def _edges_into(self, node: str) -> list[Dependency]:
        return [data for _, _, data in self._graph.in_edges(node, data="data")]

    def _edges_from(self, node: str) -> list[Dependency]:
        return [data for _, _, data in self._graph.out_edges(node, data="data")]

    # --- Lookup ---

    def dependencies(self) -> list[Dependency]:
        return [data for _, _, data in self._graph.edges(data="data")]

    def resolve(self, query: str) -> str:
        """Find a node from its identifier, a file path, or the end of a qualified name.

        ``Order.markPaid`` and ``markPaid`` both find ``src/order.ts#Order.markPaid``.
        """
        query = query.strip().replace("\\", "/")
        if query in self._graph:
            return query
        matches = [
            id
            for id in self.symbols
            if query and id.endswith(query) and id[-len(query) - 1] in "#./>:"
        ] or [p for p in self.files if query and p.endswith("/" + query)]
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise AmbiguousSymbolError(query, sorted(matches))
        names = {s.name for s in self.symbols.values()}
        close = difflib.get_close_matches(query.rsplit(".", 1)[-1], sorted(names), n=3)
        hint = f" Did you mean {', '.join(close)}?" if close else ""
        raise SymbolNotFoundError(f"No symbol or file matches {query!r}.{hint}")

    def members(self, node: str) -> list[str]:
        """The node and everything it contains."""
        found = [node]
        for current in found:
            found.extend(self._children.get(current, ()))
        return found

    def file_of(self, node: str) -> str:
        return self.symbols[node].file if node in self.symbols else node

    def symbol_at(self, file: str, line: int) -> str | None:
        """The innermost symbol around a line."""
        around = [s for s in self._in_file.get(file, ()) if s.start_line <= line <= s.end_line]
        smallest = min(around, key=lambda s: (s.end_line - s.start_line, -len(s.id)), default=None)
        return smallest.id if smallest else None

    def importers(self, file: str) -> list[str]:
        """Files that import ``file``, directly or not, nearest first."""
        found: dict[str, None] = {file: None}
        queue = deque([file])
        while queue:
            for d in self._edges_into(queue.popleft()):
                if d.relation is Relation.IMPORTS and d.source not in found:
                    found[d.source] = None
                    queue.append(d.source)
        return list(found)[1:]

    def uses_of(self, node: str) -> list[Dependency]:
        """Direct uses, strongest first."""
        edges = [d for d in self._edges_into(node) if d.relation is not Relation.CONTAINS]
        return sorted(edges, key=_edge_order)

    def uses_by(self, node: str) -> list[Dependency]:
        return [d for d in self._edges_from(node) if d.relation is not Relation.CONTAINS]

    def overrides(self, node: str) -> bool:
        """Whether it redefines a member of a base type."""
        return any(d.relation is Relation.OVERRIDES for d in self._edges_from(node))

    def tested(self) -> set[str]:
        """Everything that a test can reach, confirmed or not."""
        found = {
            id
            for id in (*self.symbols, *self.files)
            if (
                self.symbols[id].kind is SymbolKind.TEST
                if id in self.symbols
                else self.files[id].is_test
            )
        }
        queue = deque(found)
        while queue:
            for d in self._edges_from(queue.popleft()):
                follows = _is_use(d) and d.relation not in FILE_RELATIONS
                if follows and d.target not in found:
                    found.add(d.target)
                    queue.append(d.target)
        return found

    def possible_callers(self, node: str) -> list[UnresolvedCall]:
        """Unresolved calls to the same name. They may, or may not, concern this symbol."""
        symbol = self.symbols.get(node)
        return list(self._unresolved.get(symbol.name, ())) if symbol else []

    # --- Traversal ---

    def traverse(
        self,
        target: str,
        direction: Direction = Direction.INCOMING,
        limits: TraversalLimits | None = None,
        *,
        with_members: bool = True,
    ) -> Traversal:
        """Everything that depends on ``target``, or that it depends on, nearest first.

        Uses of a class include uses of its members, unless ``with_members`` is false.
        Confirmed chains are explored first, so a component is ``potential`` only when no
        confirmed chain reaches it.
        """
        limits = limits or TraversalLimits()
        start = [self.resolve(target)]
        if with_members:
            start = self.members(start[0])
        paths: dict[str, tuple[Dependency, ...]] = {node: () for node in start}
        truncated = self._spread(paths, direction, limits, confirmed_only=True)
        truncated |= self._spread(paths, direction, limits, confirmed_only=False)
        reached = [
            Reached(
                id=node,
                depth=len(path),
                status=_status(path),
                path=path,
            )
            for node, path in paths.items()
            if path
        ]
        reached.sort(key=lambda r: (r.depth, r.status is Status.POTENTIAL, r.id))
        return Traversal(
            target=start[0],
            direction=direction,
            reached=tuple(reached),
            truncated=truncated,
        )

    def _spread(
        self,
        paths: dict[str, tuple[Dependency, ...]],
        direction: Direction,
        limits: TraversalLimits,
        *,
        confirmed_only: bool,
    ) -> bool:
        """Breadth-first search extending ``paths`` in place. Returns whether a limit was hit."""
        starts = sum(not path for path in paths.values())
        # Ordered by depth, so that the second pass also finds shortest chains.
        levels: dict[int, list[str]] = defaultdict(list)
        for node, path in paths.items():
            levels[len(path)].append(node)
        truncated = False
        depth = 0
        while depth <= max(levels):
            for node in levels[depth]:
                path = paths[node]
                for d, neighbour in self._steps(node, direction, is_start=not path):
                    if neighbour in paths or (confirmed_only and d.status is Status.POTENTIAL):
                        continue
                    if depth >= limits.max_depth or len(paths) - starts >= limits.max_results:
                        truncated = True
                        continue
                    paths[neighbour] = (*path, d)
                    levels[depth + 1].append(neighbour)
            depth += 1
        return truncated

    def _steps(
        self, node: str, direction: Direction, *, is_start: bool
    ) -> Iterator[tuple[Dependency, str]]:
        incoming = direction is Direction.INCOMING
        key = (node, incoming)
        if key not in self._sorted:
            edges = self._edges_into(node) if incoming else self._edges_from(node)
            self._sorted[key] = sorted(edges, key=_edge_order)
        for d in self._sorted[key]:
            if not _is_use(d):
                continue
            if d.relation in FILE_RELATIONS and not is_start:
                continue
            yield d, d.source if incoming else d.target

    def paths(self, source: str, target: str, limit: int = 5) -> list[tuple[Dependency, ...]]:
        """Up to ``limit`` chains by which ``source`` depends on ``target``, shortest first."""
        start, end = self.resolve(source), self.resolve(target)
        simple: Any = nx.DiGraph()
        simple.add_nodes_from((start, end))
        for d in sorted(self.dependencies(), key=_edge_order, reverse=True):
            if _is_use(d):
                simple.add_edge(d.source, d.target, data=d)  # The strongest edge is added last.
        if start == end or not nx.has_path(simple, start, end):
            return []
        found: Iterable[list[str]] = islice(nx.shortest_simple_paths(simple, start, end), limit)
        return [tuple(simple.edges[a, b]["data"] for a, b in pairwise(p)) for p in found]

    # --- Cycles ---

    def cycles(self, *, include_type_only: bool = False) -> list[Cycle]:
        """Groups of files that import each other, largest first."""
        imports: Any = nx.DiGraph()
        for d in self.dependencies():
            if d.target in self.files and d.source in self.files:
                if d.source != d.target and (include_type_only or not d.type_only):
                    imports.add_edge(d.source, d.target, data=d)
        found: list[Cycle] = []
        components: Iterable[set[str]] = nx.strongly_connected_components(imports)
        for component in components:
            if len(component) > 1:
                files = tuple(sorted(component))
                group: Any = imports.subgraph(files)
                first: str = files[0]
                # The shortest way back to the first file closes a loop.
                back: list[str] = min(
                    (nx.shortest_path(group, n, first) for n in sorted(group.successors(first))),
                    key=len,
                )
                loop = [first, *back]
                example = tuple(group.edges[a, b]["data"] for a, b in pairwise(loop))
                found.append(Cycle(files=files, example=example))
        return sorted(found, key=lambda c: (-len(c.files), c.files))


def _file_imports(scan: ScanResult) -> Iterator[Dependency]:
    """One dependency per pair of files. It is type-only if all its imports are."""
    grouped: dict[tuple[str, str], list[tuple[int, bool]]] = defaultdict(list)
    for i in scan.imports:
        if i.status is ImportStatus.INTERNAL and i.target and i.target != i.file:
            erased = i.type_only or (bool(i.names) and all(n.type_only for n in i.names))
            grouped[i.file, i.target].append((i.line, erased))
    for (source, target), uses in grouped.items():
        yield Dependency(
            source=source,
            target=target,
            relation=Relation.IMPORTS,
            file=source,
            lines=tuple(sorted({line for line, _ in uses})),
            detection=Detection.MODULE_RESOLUTION,
            type_only=all(erased for _, erased in uses),
        )


def _is_use(d: Dependency) -> bool:
    """Containing a symbol is not using it, except for what a function declares inside itself."""
    return d.relation is not Relation.CONTAINS or d.target.startswith(d.source + ">")


def _status(path: tuple[Dependency, ...]) -> Status:
    confirmed = all(d.status is Status.CONFIRMED for d in path)
    return Status.CONFIRMED if confirmed else Status.POTENTIAL


_STRENGTH = {relation: rank for rank, relation in enumerate(
    (
        Relation.CALLS,
        Relation.INSTANTIATES,
        Relation.RENDERS,
        Relation.EXTENDS,
        Relation.IMPLEMENTS,
        Relation.OVERRIDES,
        Relation.REFERENCES,
        Relation.USES_TYPE,
        Relation.REEXPORTS,
        Relation.IMPORTS,
        Relation.CONTAINS,
    )
)}  # fmt: skip


def _edge_order(d: Dependency) -> tuple[bool, int, str, str]:
    """Confirmed first, then the most telling relation, then a stable order."""
    return d.status is Status.POTENTIAL, _STRENGTH[d.relation], d.source, d.target
