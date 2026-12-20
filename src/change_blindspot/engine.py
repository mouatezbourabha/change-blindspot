"""Entry point of the engine. The CLI, the MCP server and the dashboard all call this."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections import Counter
from collections.abc import Iterable
from pathlib import Path

from .log import event
from .models import ScanConfig, ScanResult, ScanStats, ScanWarning, SourceFile
from .parser import extract
from .scanner import discover, resolve_repository


def scan_repository(path: str | Path, config: ScanConfig | None = None) -> ScanResult:
    """Scan a repository without modifying it or running any of its code."""
    config = config or ScanConfig()
    root = resolve_repository(path)
    started = time.perf_counter()
    event(logging.INFO, "scan_started", root=str(root))

    discovery = discover(root, config)
    paths = [f.path for f in discovery.files]
    extraction = extract(root, paths, config.timeout_seconds) if paths else None
    extracted = {f.path: f for f in extraction.files} if extraction else {}
    ordered = [extracted[p] for p in paths if p in extracted]

    files = tuple(
        SourceFile(
            path=f.path,
            language=f.language,
            sha256=f.sha256,
            lines=f.lines,
            is_test=f.is_test,
            tsconfig=extracted[f.path].tsconfig if f.path in extracted else None,
            parse_errors=extracted[f.path].parse_errors if f.path in extracted else (),
        )
        for f in discovery.files
    )
    symbols = tuple(s for f in ordered for s in f.symbols)
    imports = tuple(i for f in ordered for i in f.imports)
    exports = tuple(e for f in ordered for e in f.exports)
    warnings = [*(extraction.warnings if extraction else ()), *_warnings(root, bool(paths))]

    result = ScanResult(
        root=str(root),
        fingerprint="",
        files=files,
        symbols=symbols,
        imports=imports,
        exports=exports,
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


def _warnings(root: Path, has_files: bool) -> Iterable[ScanWarning]:
    if not has_files:
        yield ScanWarning(code="no_source_files", message="No source file was found.")
    elif (root / "package.json").is_file() and not (root / "node_modules").is_dir():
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
