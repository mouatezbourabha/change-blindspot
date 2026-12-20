"""Reuses a scan when nothing that could change its result has changed.

The key covers the content of source files, configuration and type declarations, the names of all
other files, the options, the installed packages and the code of the extractor itself.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path

from . import __version__
from .errors import StorageError
from .graph import DependencyGraph
from .log import event
from .models import SCHEMA_VERSION, ScanConfig, ScanResult
from .parser.bridge import EXTRACTOR_DIR
from .parser.python.pyright import is_installed
from .scanner import Discovery
from .storage import Store

IN_MEMORY = 4
# Package managers rewrite one of these when they install something.
PACKAGE_MARKERS = (".package-lock.json", ".modules.yaml", ".yarn-state.yml", ".")


def scan_key(root: Path, discovery: Discovery, config: ScanConfig) -> str:
    content = [
        __version__,
        SCHEMA_VERSION,
        _extractor_stamp(),
        str(root),
        config.model_dump(mode="json", exclude={"timeout_seconds"}),
        [(f.path, f.sha256) for f in discovery.files],
        [(s.path, s.reason) for s in discovery.skipped],
        sorted(discovery.supporting),
        _packages_stamp(root, discovery),
    ]
    return hashlib.sha256(json.dumps(content).encode("utf-8", "surrogatepass")).hexdigest()


def _extractor_stamp() -> str:
    digest = hashlib.sha256()
    python = EXTRACTOR_DIR.parent / "python"
    manifest = EXTRACTOR_DIR.parent / "pyright" / "package.json"
    for path in (*sorted(EXTRACTOR_DIR.glob("*.*")), *sorted(python.glob("*.py")), manifest):
        digest.update(path.read_bytes())
    digest.update(str(is_installed()).encode())
    return digest.hexdigest()


def _packages_stamp(root: Path, discovery: Discovery) -> list[tuple[str, int]]:
    directories = {""}
    for file in discovery.files:
        parent = file.path.rpartition("/")[0]
        while parent and parent not in directories:
            directories.add(parent)
            parent = parent.rpartition("/")[0]
    found: list[tuple[str, int]] = []
    for directory in sorted(directories):
        for marker in PACKAGE_MARKERS:
            path = root / directory / "node_modules" / marker
            try:
                found.append((f"{directory}/{marker}", path.stat().st_mtime_ns))
            except OSError:
                continue
    return found


class ScanCache:
    """Holds recent scans and graphs in memory, and scans on disk when given a store."""

    def __init__(self) -> None:
        self.store: Store | None = None
        self._scans: OrderedDict[str, ScanResult] = OrderedDict()
        self._graphs: OrderedDict[tuple[str, str], DependencyGraph] = OrderedDict()
        self._locks: dict[str, threading.Lock] = {}
        self._guard = threading.Lock()

    def clear(self) -> None:
        with self._guard:
            self._scans.clear()
            self._graphs.clear()

    def scan(self, key: str, compute: Callable[[], ScanResult]) -> ScanResult:
        with self._guard:
            lock = self._locks.setdefault(key, threading.Lock())
        with lock:  # Two simultaneous questions about one version share one scan.
            with self._guard:
                if key in self._scans:
                    self._scans.move_to_end(key)
                    return self._scans[key]
            result = self._from_disk(key)
            if result is None:
                result = compute()
                self._to_disk(key, result)
            with self._guard:
                self._scans[key] = result
                while len(self._scans) > IN_MEMORY:
                    self._scans.popitem(last=False)
                self._locks.pop(key, None)
            return result

    def graph(self, scan: ScanResult) -> DependencyGraph:
        key = (scan.root, scan.fingerprint)
        with self._guard:
            if key in self._graphs:
                self._graphs.move_to_end(key)
                return self._graphs[key]
        graph = DependencyGraph(scan)
        with self._guard:
            self._graphs[key] = graph
            while len(self._graphs) > IN_MEMORY:
                self._graphs.popitem(last=False)
        return graph

    def _from_disk(self, key: str) -> ScanResult | None:
        if not self.store:
            return None
        try:
            found = self.store.load_scan(key)
        except StorageError as error:
            event(logging.WARNING, "cache_unavailable", detail=str(error))
            return None
        if found:
            event(logging.INFO, "scan_reused", files=len(found.files))
        return found

    def _to_disk(self, key: str, scan: ScanResult) -> None:
        if self.store:
            try:
                self.store.save_scan(key, scan)
            except StorageError as error:
                event(logging.WARNING, "cache_unavailable", detail=str(error))


cache = ScanCache()
