"""Compares two scans symbol by symbol, rather than line by line."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Iterable

from ..models import (
    Aspect,
    ChangeKind,
    ChangeSet,
    FileChange,
    Import,
    Parameter,
    ScanResult,
    Symbol,
    SymbolChange,
    SymbolKind,
    TypeSource,
    Version,
)

MIN_SHARED_CODE = 0.5
"""Share of identical code above which a removed and an added file are the same file."""
MIN_RENAME_TOKENS = 12
"""Smaller symbols look alike too often to be matched by their code alone."""

CALLABLE = frozenset(
    {
        SymbolKind.FUNCTION,
        SymbolKind.METHOD,
        SymbolKind.CONSTRUCTOR,
        SymbolKind.GETTER,
        SymbolKind.SETTER,
    }
)


def compare(
    before: ScanResult,
    after: ScanResult,
    base: Version,
    head: Version,
    configuration: Iterable[str] = (),
) -> ChangeSet:
    old_symbols = _by_file(before.symbols)
    new_symbols = _by_file(after.symbols)
    old_files = {f.path: f for f in before.files}
    new_files = {f.path: f for f in after.files}
    moved = _moved_files(before, after, old_symbols, new_symbols)
    old_imports = _imports(before.imports)
    new_imports = _imports(after.imports)

    files: list[FileChange] = []
    symbols: list[SymbolChange] = []
    for path in old_files.keys() - new_files.keys() - moved.keys():
        files.append(FileChange(path=path, kind=ChangeKind.REMOVED))
    previous = {new: old for old, new in moved.items()}
    for path, new in new_files.items():
        old_path = previous.get(path, path)
        old = old_files.get(old_path)
        if not old:
            files.append(FileChange(path=path, kind=ChangeKind.ADDED))
            continue
        if old.sha256 == new.sha256 and old_path == path:
            continue
        own_changes = _compare_symbols(old_symbols[old_path], new_symbols[path], old_path, path)
        symbols.extend(own_changes)
        added = new_imports[path] - old_imports[old_path]
        removed = old_imports[old_path] - new_imports[path]
        top_level = old.code_hash != new.code_hash
        files.append(
            FileChange(
                path=path,
                kind=ChangeKind.RENAMED if old_path != path else ChangeKind.MODIFIED,
                previous_path=old_path if old_path != path else None,
                top_level_code=top_level,
                added_imports=tuple(sorted(added)),
                removed_imports=tuple(sorted(removed)),
                cosmetic=old_path == path and not (own_changes or added or removed or top_level),
            )
        )
    # Symbols of files that appeared or disappeared.
    for path in old_files.keys() - new_files.keys() - moved.keys():
        symbols.extend(_compare_symbols(old_symbols[path], {}, path, path))
    for path in new_files.keys() - old_files.keys() - previous.keys():
        symbols.extend(_compare_symbols({}, new_symbols[path], path, path))

    return ChangeSet(
        base=base,
        head=head,
        files=tuple(sorted(files, key=lambda f: f.path)),
        symbols=tuple(
            sorted(_match_renames(symbols, before, after), key=lambda c: (c.file, c.line, c.id))
        ),
        configuration=tuple(sorted(configuration)),
    )


def _by_file(symbols: Iterable[Symbol]) -> defaultdict[str, dict[str, Symbol]]:
    """Symbols of each file, by the part of their identifier that does not name the file."""
    found: defaultdict[str, dict[str, Symbol]] = defaultdict(dict)
    for s in symbols:
        found[s.file][s.id[len(s.file) :]] = s
    return found


def _imports(imports: Iterable[Import]) -> defaultdict[str, set[str]]:
    found: defaultdict[str, set[str]] = defaultdict(set)
    for i in imports:
        specifier = i.specifier or "<computed>"
        names = [n.imported for n in i.names] or ["*"]
        found[i.file].update(f"{specifier}: {name}" for name in names)
    return found


def _moved_files(
    before: ScanResult,
    after: ScanResult,
    old_symbols: dict[str, dict[str, Symbol]],
    new_symbols: dict[str, dict[str, Symbol]],
) -> dict[str, str]:
    """Pairs removed and added files with the same content, then with mostly the same code."""
    old = {f.path: f.sha256 for f in before.files}
    new = {f.path: f.sha256 for f in after.files}
    removed = sorted(old.keys() - new.keys())
    added = sorted(new.keys() - old.keys())
    scores: list[tuple[float, bool, str, str]] = []
    for a in removed:
        for b in added:
            if old[a] == new[b]:
                score = 1.0
            else:
                score = _shared_code(old_symbols.get(a, {}), new_symbols.get(b, {}))
            if score >= MIN_SHARED_CODE:
                same_name = a.rsplit("/", 1)[-1] == b.rsplit("/", 1)[-1]
                scores.append((-score, not same_name, a, b))
    moved: dict[str, str] = {}
    for _, _, a, b in sorted(scores):
        if a not in moved and b not in moved.values():
            moved[a] = b
    return moved


def _shared_code(old: dict[str, Symbol], new: dict[str, Symbol]) -> float:
    a, b = _weights(old), _weights(new)
    total = max(a.total(), b.total())
    return (a & b).total() / total if total >= MIN_RENAME_TOKENS else 0.0


def _weights(symbols: dict[str, Symbol]) -> Counter[str]:
    weights: Counter[str] = Counter()
    for s in symbols.values():
        weights[s.hash] += s.tokens
    return weights


def _compare_symbols(
    old: dict[str, Symbol], new: dict[str, Symbol], old_path: str, new_path: str
) -> list[SymbolChange]:
    changes = [_change(old[key], ChangeKind.REMOVED) for key in old.keys() - new.keys()]
    changes += [_change(new[key], ChangeKind.ADDED) for key in new.keys() - old.keys()]
    for key in old.keys() & new.keys():
        change = _difference(old[key], new[key])
        if change:
            changes.append(change)
        elif old_path != new_path and not new[key].is_local:
            changes.append(
                _change(new[key], ChangeKind.RENAMED).model_copy(
                    update={"previous_id": old[key].id, "incompatible": True}
                )
            )
    return changes


def _change(symbol: Symbol, kind: ChangeKind) -> SymbolChange:
    return SymbolChange(
        id=symbol.id,
        symbol_kind=symbol.kind,
        kind=kind,
        file=symbol.file,
        line=symbol.start_line,
        incompatible=kind is ChangeKind.REMOVED,
    )


def _difference(old: Symbol, new: Symbol) -> SymbolChange | None:
    """Compare two versions of one symbol. Returns ``None`` when nothing differs."""
    aspects: list[Aspect] = []
    details: list[str] = []
    incompatible = False

    python = new.file.endswith(".py")
    if _shapes(old, python) != _shapes(new, python):
        aspects.append(Aspect.SIGNATURE)
        facts, incompatible = _parameter_changes(old.parameters, new.parameters, python)
        details += facts
    if old.return_type != new.return_type and _is_reliable(old, new):
        aspects.append(Aspect.RETURN_TYPE)
        details.append(f"return type: {old.return_type or 'none'} -> {new.return_type or 'none'}")
        incompatible = True
    if old.is_async != new.is_async and Aspect.RETURN_TYPE not in aspects:
        aspects.append(Aspect.RETURN_TYPE)
        details.append("became async" if new.is_async else "is no longer async")
        incompatible = True
    if set(old.export_names) != set(new.export_names):
        aspects.append(Aspect.EXPORTS)
        lost = sorted(set(old.export_names) - set(new.export_names))
        gained = sorted(set(new.export_names) - set(old.export_names))
        details += [f"no longer exported as {n}" for n in lost]
        details += [f"now exported as {n}" for n in gained]
        incompatible |= bool(lost)
    if (old.extends, old.implements) != (new.extends, new.implements):
        aspects.append(Aspect.HERITAGE)
        details.append("base types changed")
    if old.hash != new.hash and not aspects:
        aspects.append(Aspect.CODE)
    if not aspects:
        return None
    described = old.kind in CALLABLE and {Aspect.SIGNATURE, Aspect.RETURN_TYPE} & set(aspects)
    return SymbolChange(
        id=new.id,
        previous_id=old.id if old.id != new.id else None,
        symbol_kind=new.kind,
        kind=ChangeKind.MODIFIED if old.id == new.id else ChangeKind.RENAMED,
        file=new.file,
        line=new.start_line,
        aspects=tuple(aspects),
        before=signature(old) if described else None,
        after=signature(new) if described else None,
        details=tuple(details),
        incompatible=incompatible,
    )


def _is_reliable(old: Symbol, new: Symbol) -> bool:
    """Whether a difference in return type comes from this symbol.

    An inferred type can change, or become unknown, because of code elsewhere.
    """
    if TypeSource.DECLARED in (old.return_type_source, new.return_type_source):
        return old.return_type is not None and new.return_type is not None
    return old.hash != new.hash and bool(old.return_type and new.return_type)


def _shapes(s: Symbol, with_names: bool) -> list[tuple[str | None, bool, bool, str]]:
    """What callers can observe. In Python they may pass a parameter by its name."""
    return [(p.type, p.optional, p.rest, p.name if with_names else "") for p in s.parameters]


def _parameter_changes(
    old: tuple[Parameter, ...], new: tuple[Parameter, ...], with_names: bool
) -> tuple[list[str], bool]:
    details: list[str] = []
    incompatible = False
    if with_names:
        return _named_changes(old, new)
    for a, b in zip(old, new, strict=False):
        if a.type != b.type:
            details.append(f"parameter {b.name}: {a.type or 'untyped'} -> {b.type or 'untyped'}")
            incompatible |= b.type is not None
        if a.rest != b.rest:
            details.append(
                f"parameter {b.name} {'became' if b.rest else 'is no longer'} a rest one"
            )
            incompatible |= a.rest
        elif a.optional != b.optional:
            details.append(f"parameter {b.name} became {'optional' if b.optional else 'required'}")
            incompatible |= a.optional
    for p in old[len(new) :]:
        details.append(f"parameter {p.name} removed")
        incompatible = True
    for p in new[len(old) :]:
        required = not (p.optional or p.rest)
        details.append(f"{'required' if required else 'optional'} parameter {p.name} added")
        incompatible |= required
    return details, incompatible


def _named_changes(
    old: tuple[Parameter, ...], new: tuple[Parameter, ...]
) -> tuple[list[str], bool]:
    """Python parameters are matched by name first, and by position when one was renamed."""
    details: list[str] = []
    incompatible = False
    before = {p.name: p for p in old}
    after = {p.name: p for p in new}
    removed = [p for p in old if p.name not in after]
    added = [p for p in new if p.name not in before]
    for p in list(removed):
        position = old.index(p)
        twin = new[position] if position < len(new) else None
        if twin in added and twin and twin.rest == p.rest:
            details.append(f"parameter {p.name} renamed {twin.name}")
            incompatible |= not p.rest
            removed.remove(p)
            added.remove(twin)
    for name in before.keys() & after.keys():
        a, b = before[name], after[name]
        if a.type != b.type:
            details.append(f"parameter {name}: {a.type or 'untyped'} -> {b.type or 'untyped'}")
            incompatible |= b.type is not None
        if a.optional != b.optional:
            details.append(f"parameter {name} became {'optional' if b.optional else 'required'}")
            incompatible |= a.optional
    for p in removed:
        details.append(f"parameter {p.name} removed")
        incompatible = True
    for p in added:
        required = not (p.optional or p.rest)
        details.append(f"{'required' if required else 'optional'} parameter {p.name} added")
        incompatible |= required
    common = [p.name for p in old if p.name in after]
    if not details and common != [p.name for p in new if p.name in before]:
        details.append("parameters reordered")
        incompatible = True
    return details, incompatible


def signature(symbol: Symbol) -> str:
    if symbol.file.endswith(".py"):
        return _python_signature(symbol)

    def render(p: Parameter) -> str:
        name = ("..." if p.rest else "") + p.name + ("?" if p.optional else "")
        return f"{name}: {p.type}" if p.type else name

    result = f"({', '.join(map(render, symbol.parameters))})"
    return f"{result}: {symbol.return_type}" if symbol.return_type else result


def _python_signature(symbol: Symbol) -> str:
    def render(p: Parameter) -> str:
        text = f"{p.name}: {p.type}" if p.type else p.name
        return text + ((" = ..." if p.type else "=...") if p.has_default else "")

    result = f"({', '.join(map(render, symbol.parameters))})"
    return f"{result} -> {symbol.return_type}" if symbol.return_type else result


def _match_renames(
    changes: list[SymbolChange], before: ScanResult, after: ScanResult
) -> list[SymbolChange]:
    """Merge a removed and an added symbol that hold the same code, when there is no doubt."""
    removed = {c.id: c for c in changes if c.kind is ChangeKind.REMOVED}
    added = {c.id: c for c in changes if c.kind is ChangeKind.ADDED}
    pairs: dict[str, str] = {}
    old_groups = _identical_groups(before, removed.keys())
    new_groups = _identical_groups(after, added.keys())
    for key, old_ids in old_groups.items():
        new_ids = new_groups.get(key, [])
        if len(old_ids) == len(new_ids) == 1:
            pairs[old_ids[0]] = new_ids[0]
    # Members follow the class they belong to, however small they are.
    for old_id, new_id in list(pairs.items()):
        for member in removed:
            if member.startswith((old_id + ".", old_id + ">")):
                twin = new_id + member[len(old_id) :]
                if twin in added:
                    pairs[member] = twin

    renamed = {new: old for old, new in pairs.items()}
    result: list[SymbolChange] = []
    for c in changes:
        if c.kind is ChangeKind.REMOVED and c.id in pairs:
            continue
        if c.kind is ChangeKind.ADDED and c.id in renamed:
            c = c.model_copy(
                update={
                    "kind": ChangeKind.RENAMED,
                    "previous_id": renamed[c.id],
                    "incompatible": True,
                }
            )
        result.append(c)
    return result


def _identical_groups(scan: ScanResult, ids: Iterable[str]) -> dict[tuple[str, ...], list[str]]:
    """Group symbols whose code is the same, members included."""
    wanted = set(ids)
    members: dict[str, list[Symbol]] = defaultdict(list)
    for s in scan.symbols:
        if s.parent_id:
            members[s.parent_id].append(s)

    def content(s: Symbol) -> tuple[list[str], int]:
        parts, tokens = [s.hash], s.tokens
        for m in members.get(s.id, ()):
            inner, size = content(m)
            parts += [m.name, *inner]
            tokens += size
        return parts, tokens

    groups: dict[tuple[str, ...], list[str]] = defaultdict(list)
    for s in scan.symbols:
        if s.id in wanted:
            parts, tokens = content(s)
            if tokens >= MIN_RENAME_TOKENS:
                groups[s.kind.value, *parts].append(s.id)
    return groups
