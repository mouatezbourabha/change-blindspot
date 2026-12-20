"""Entry point of the engine. The CLI, the MCP server and the dashboard all call this."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import time
from collections import Counter
from collections.abc import Iterable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

from .analyzer import analyze, compare
from .analyzer.impact import Version as AnalyzedVersion
from .cache import cache, scan_key
from .graph import DependencyGraph
from .log import event
from .models import (
    ChangeSet,
    ImpactReport,
    RiskConfig,
    ScanConfig,
    ScanResult,
    ScanStats,
    ScanWarning,
    Scenario,
    SimulationReport,
    SourceFile,
    SymbolKind,
    TraversalLimits,
    Version,
)
from .parser import Overlay, extract
from .parser.bridge import ExtractedFile
from .parser.python import extract_python
from .recommender import recommend_tests
from .risk import assess
from .scanner import (
    Discovery,
    FileTree,
    WorkingTree,
    decode,
    discover,
    is_secret_name,
    resolve_repository,
)
from .scanner.discovery import MAX_SUPPORTING_BYTES, SUPPORTING_NAME
from .simulator import simulate
from .vcs import CommitTree, GitRepository

CONFIGURATION = re.compile(
    r"(^|/)((package|[jt]sconfig[^/]*|pyrightconfig)\.json|pyproject\.toml|requirements[^/]*\.txt)$"
)


PYTHON = "python"


@dataclass(frozen=True)
class Comparison:
    before: ScanResult
    after: ScanResult
    changes: ChangeSet


def scan_repository(path: str | Path, config: ScanConfig | None = None) -> ScanResult:
    """Scan a repository without modifying it or running any of its code."""
    config = config or ScanConfig()
    root = resolve_repository(path)
    return _scan(root, discover(WorkingTree(root), config), config)


def compare_versions(
    path: str | Path,
    base: str = "HEAD",
    head: str | None = None,
    *,
    from_merge_base: bool = False,
    config: ScanConfig | None = None,
) -> Comparison:
    """Compare two commits, or a commit with the working tree when ``head`` is ``None``.

    With ``from_merge_base``, start where the two versions diverged, as a pull request does.
    """
    config = config or ScanConfig()
    root = resolve_repository(path)
    with GitRepository(root) as repository:
        old = repository.resolve(base)
        new = repository.resolve(head) if head else Version(label="working tree")
        if from_merge_base:
            old = repository.merge_base(old, new if head else repository.resolve("HEAD"))
        old_tree = repository.tree(old)
        new_tree = repository.tree(new) if head else WorkingTree(root)
        # A submodule is another repository: its files are on disk, but not in the commit.
        config = config.model_copy(
            update={"exclude": (*config.exclude, *(f"/{p}/" for p in old_tree.submodules))}
        )
        old_files, new_files = discover(old_tree, config), discover(new_tree, config)
        configuration = _changed_configuration(old_tree, new_tree)
        old_overlay = _overlay(old_tree, old_files)
        new_overlay = _overlay(new_tree, new_files) if isinstance(new_tree, CommitTree) else None

    with ThreadPoolExecutor(max_workers=2) as pool:
        after = pool.submit(_scan, root, new_files, config, new_overlay)
        if old_files.files == new_files.files and not configuration:
            before = after
        else:
            before = pool.submit(_scan, root, old_files, config, old_overlay)
        scans = before.result(), after.result()
    return Comparison(*scans, changes=compare(*scans, old, new, configuration))


def analyze_changes(
    path: str | Path,
    base: str = "HEAD",
    head: str | None = None,
    *,
    from_merge_base: bool = False,
    config: ScanConfig | None = None,
    limits: TraversalLimits | None = None,
    risk: RiskConfig | None = None,
) -> ImpactReport:
    """Find what the difference between two versions may affect."""
    found = compare_versions(path, base, head, from_merge_base=from_merge_base, config=config)
    head_graph, base_graph = cache.graph(found.after), cache.graph(found.before)
    report = analyze(
        found.after.root,
        AnalyzedVersion(head_graph, found.after.fingerprint),
        [],
        limits or TraversalLimits(),
        changes=found.changes,
        base=AnalyzedVersion(base_graph, found.before.fingerprint),
        warnings=found.after.warnings,
    )
    return _complete(report, [head_graph, base_graph], risk)


def analyze_symbols(
    path: str | Path,
    symbols: Sequence[str],
    *,
    config: ScanConfig | None = None,
    limits: TraversalLimits | None = None,
    risk: RiskConfig | None = None,
) -> ImpactReport:
    """Find what a change of these symbols or files may affect, whatever the change."""
    scan = scan_repository(path, config)
    graph = cache.graph(scan)
    report = analyze(
        scan.root,
        AnalyzedVersion(graph, scan.fingerprint),
        [graph.resolve(s) for s in symbols],
        limits or TraversalLimits(),
        warnings=scan.warnings,
    )
    return _complete(report, [graph], risk)


def simulate_change(
    path: str | Path,
    scenario: Scenario,
    *,
    config: ScanConfig | None = None,
    limits: TraversalLimits | None = None,
    risk: RiskConfig | None = None,
) -> SimulationReport:
    """Find what a change would break, without writing it or running any code."""
    config = config or ScanConfig()
    scan = scan_repository(path, config)
    graph = cache.graph(scan)
    report = simulate(scan, graph, scenario, limits or TraversalLimits(), config.timeout_seconds)
    return report.model_copy(update={"impact": _complete(report.impact, [graph], risk, report)})


def _complete(
    report: ImpactReport,
    graphs: list[DependencyGraph],
    config: RiskConfig | None,
    simulation: SimulationReport | None = None,
) -> ImpactReport:
    """Add what is derived from the impact: the risk and the tests."""
    errors = simulation.errors if simulation else None
    return report.model_copy(
        update={
            "risk": assess(report, graphs, config or RiskConfig(), errors),
            "tests_advice": recommend_tests(report, graphs, simulation),
        }
    )


def _changed_configuration(old: CommitTree, new: FileTree) -> list[str]:
    paths = set(old.paths)
    if isinstance(new, CommitTree):
        paths.update(new.paths)
    return [
        p
        for p in paths
        if CONFIGURATION.search(p) and "node_modules/" not in p and _text(old, p) != _text(new, p)
    ]


def _text(tree: FileTree, path: str) -> str | None:
    try:
        if tree.size(path) > MAX_SUPPORTING_BYTES:
            return None
        return decode(tree.read(path)).replace("\r\n", "\n")
    except (OSError, KeyError):
        return None


def _overlay(tree: CommitTree, discovery: Discovery) -> Overlay:
    """Everything the compiler may need from a commit, held in memory."""
    selected = {f.path for f in discovery.files}
    texts: dict[str, str] = {}
    others: list[str] = []
    for path in tree.paths:
        if "node_modules/" in path:
            continue
        needed = path in selected
        if (
            not needed
            and SUPPORTING_NAME.search(path)
            and not is_secret_name(path.rpartition("/")[2])
        ):
            needed = tree.size(path) <= MAX_SUPPORTING_BYTES
        if needed:
            texts[path] = decode(tree.read(path))
        else:
            others.append(path)
    return Overlay(texts, others)


def open_graph(
    path: str | Path, config: ScanConfig | None = None
) -> tuple[ScanResult, DependencyGraph]:
    scan = scan_repository(path, config)
    return scan, cache.graph(scan)


def _scan(
    root: Path, discovery: Discovery, config: ScanConfig, overlay: Overlay | None = None
) -> ScanResult:
    key = scan_key(root, discovery, config)
    return cache.scan(key, lambda: _scan_now(root, discovery, config, overlay))


def _scan_now(
    root: Path, discovery: Discovery, config: ScanConfig, overlay: Overlay | None
) -> ScanResult:
    started = time.perf_counter()
    event(logging.INFO, "scan_started", root=str(root), from_git=overlay is not None)
    paths = [f.path for f in discovery.files]
    extracted, extraction_warnings = _extract(root, discovery, config, overlay)
    ordered = [extracted[p] for p in paths if p in extracted]

    with_tests = {f.path for f in ordered if any(s.kind is SymbolKind.TEST for s in f.symbols)}
    files = tuple(
        SourceFile(
            path=f.path,
            language=f.language,
            sha256=f.sha256,
            code_hash=extracted[f.path].code_hash if f.path in extracted else None,
            lines=f.lines,
            is_test=f.is_test or f.path in with_tests,
            tsconfig=extracted[f.path].tsconfig if f.path in extracted else None,
            parse_errors=extracted[f.path].parse_errors if f.path in extracted else (),
        )
        for f in discovery.files
    )
    symbols = tuple(s for f in ordered for s in f.symbols)
    imports = tuple(i for f in ordered for i in f.imports)
    exports = tuple(e for f in ordered for e in f.exports)
    dependencies = tuple(d for f in ordered for d in f.dependencies)
    unresolved_calls = tuple(c for f in ordered for c in f.unresolved_calls)
    has_javascript = any(f.language != PYTHON for f in discovery.files)
    warnings = [*extraction_warnings, *_warnings(root, bool(paths), has_javascript)]

    result = ScanResult(
        root=str(root),
        fingerprint="",
        files=files,
        symbols=symbols,
        imports=imports,
        exports=exports,
        dependencies=dependencies,
        unresolved_calls=unresolved_calls,
        skipped=tuple(discovery.skipped),
        warnings=tuple(sorted(warnings, key=lambda w: (w.code, w.message))),
        stats=ScanStats(
            files=len(files),
            test_files=sum(f.is_test for f in files),
            files_with_parse_errors=sum(bool(f.parse_errors) for f in files),
            symbols=len(symbols),
            symbols_by_kind=_count(s.kind.value for s in symbols),
            imports=len(imports),
            imports_by_status=_count(i.status.value for i in imports),
            exports=len(exports),
            dependencies=len(dependencies),
            dependencies_by_relation=_count(d.relation.value for d in dependencies),
            unresolved_calls=len(unresolved_calls),
            skipped=len(discovery.skipped),
        ),
    )
    event(
        logging.INFO,
        "scan_finished",
        files=len(files),
        symbols=len(symbols),
        seconds=round(time.perf_counter() - started, 3),
    )
    return result.model_copy(update={"fingerprint": _fingerprint(result)})


def _extract(
    root: Path, discovery: Discovery, config: ScanConfig, overlay: Overlay | None
) -> tuple[dict[str, ExtractedFile], list[ScanWarning]]:
    """Each language has its own extractor, and all give the same kind of result."""
    files: dict[str, ExtractedFile] = {}
    warnings: list[ScanWarning] = []
    python = [f.path for f in discovery.files if f.language == PYTHON]
    others = [f.path for f in discovery.files if f.language != PYTHON]
    if others:
        extraction = extract(root, others, config.timeout_seconds, overlay)
        files.update((f.path, f) for f in extraction.files)
        warnings += extraction.warnings
    if python:
        texts = overlay.texts if overlay else None
        found, notes = extract_python(
            root,
            {p: texts[p] if texts else decode((root / p).read_bytes()) for p in python},
            [s.path for s in discovery.skipped],
            config.timeout_seconds,
            from_disk=overlay is None,
        )
        files.update((f.path, f) for f in found)
        warnings += notes
    return files, warnings


def _warnings(root: Path, has_files: bool, has_javascript: bool) -> Iterable[ScanWarning]:
    if not has_files:
        yield ScanWarning(code="no_source_files", message="No source file was found.")
    elif (
        has_javascript
        and (root / "package.json").is_file()
        and not (root / "node_modules").is_dir()
    ):
        yield ScanWarning(
            code="dependencies_not_installed",
            message="node_modules is missing: types coming from packages are unknown.",
        )


def _fingerprint(result: ScanResult) -> str:
    """Hash everything except where the repository happens to be."""
    content = result.model_dump(mode="json", exclude={"root", "fingerprint"})
    return hashlib.sha256(json.dumps(content, sort_keys=True).encode()).hexdigest()


def _count(values: Iterable[str]) -> dict[str, int]:
    return dict(sorted(Counter(values).items()))
