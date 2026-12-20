"""A small SQLite file: the history of analyses, and scans that can be reused."""

from __future__ import annotations

import os
import sqlite3
import traceback
import zlib
from collections.abc import Generator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from ..errors import AnalysisNotFoundError, StorageError
from ..models import (
    AnalysisSummary,
    ImpactReport,
    RiskCategory,
    ScanResult,
    SimulationReport,
    StoredAnalysis,
)

DATA_VARIABLE = "BLINDSPOT_DATA"
MAX_ANALYSES = 200
MAX_SCANS = 12

SCHEMA = """
CREATE TABLE IF NOT EXISTS analyses (
    id TEXT NOT NULL, root TEXT NOT NULL, kind TEXT NOT NULL, created_at TEXT NOT NULL,
    report BLOB NOT NULL, summary TEXT, PRIMARY KEY (id, root)
);
CREATE TABLE IF NOT EXISTS scans (
    key TEXT PRIMARY KEY, used_at TEXT NOT NULL, scan BLOB NOT NULL
);
"""


def data_directory() -> Path:
    """``~/.change-blindspot``, or the directory named by ``BLINDSPOT_DATA``."""
    chosen = os.environ.get(DATA_VARIABLE)
    return Path(chosen).expanduser() if chosen else Path.home() / ".change-blindspot"


def crash_file(error: Exception) -> Path:
    """Write the trace of an unexpected error, and return where. Only the last one is kept."""
    path = data_directory() / "crash.log"
    trace = "".join(traceback.format_exception(error))
    with suppress(OSError):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{_now()}\n{trace}", "utf-8")
    return path


class Store:
    def __init__(self, directory: Path) -> None:
        self.path = directory / "history.sqlite3"
        try:
            directory.mkdir(parents=True, exist_ok=True)
            with self._open() as db:
                db.executescript(SCHEMA)
                columns = {row[1] for row in db.execute("PRAGMA table_info(analyses)")}
                if "summary" not in columns:  # Created before the dashboard existed.
                    db.execute("ALTER TABLE analyses ADD COLUMN summary TEXT")
        except OSError as error:
            raise StorageError(f"Cannot write to {directory}.") from error

    @contextmanager
    def _open(self) -> Generator[sqlite3.Connection]:
        """One connection per operation, so that any thread may use the store."""
        db: sqlite3.Connection | None = None
        try:
            db = sqlite3.connect(self.path, timeout=10)
            with db:
                yield db
        except sqlite3.Error as error:
            raise StorageError(f"The history file cannot be used: {self.path}") from error
        finally:
            if db:
                db.close()

    # --- Analyses ---

    def save(self, report: ImpactReport | SimulationReport) -> str:
        root = report.impact.root if isinstance(report, SimulationReport) else report.root
        summary = summarize(report, _now())
        row = (
            summary.id,
            root,
            summary.kind,
            summary.created_at,
            _pack(report.model_dump_json()),
            summary.model_dump_json(),
        )
        with self._open() as db:
            db.execute("INSERT OR REPLACE INTO analyses VALUES (?, ?, ?, ?, ?, ?)", row)
            db.execute(
                "DELETE FROM analyses WHERE rowid NOT IN "
                "(SELECT rowid FROM analyses ORDER BY created_at DESC LIMIT ?)",
                (MAX_ANALYSES,),
            )
        return report.analysis_id

    def load(self, analysis_id: str, root: str) -> StoredAnalysis:
        with self._open() as db:
            row = db.execute(
                "SELECT kind, created_at, report FROM analyses WHERE id = ? AND root = ?",
                (analysis_id, root),
            ).fetchone()
        if row:
            kind, created_at, blob = row
            model = SimulationReport if kind == "simulation" else ImpactReport
            try:
                report = model.model_validate_json(_unpack(blob))
                return StoredAnalysis(created_at=created_at, report=report)
            except (ValidationError, zlib.error):
                pass  # Written by another version of this tool.
        raise AnalysisNotFoundError(f"No analysis {analysis_id!r} is stored for {root}.")

    def recent(self, root: str, limit: int = MAX_ANALYSES) -> list[AnalysisSummary]:
        """Past analyses of a repository, latest first."""
        with self._open() as db:
            rows = db.execute(
                "SELECT summary FROM analyses WHERE root = ? AND summary IS NOT NULL "
                "ORDER BY created_at DESC LIMIT ?",
                (root, limit),
            ).fetchall()
        found: list[AnalysisSummary] = []
        for (summary,) in rows:
            with suppress(ValidationError):  # Written by another version of this tool.
                found.append(AnalysisSummary.model_validate_json(summary))
        return found

    def delete(self, analysis_id: str, root: str) -> None:
        with self._open() as db:
            db.execute("DELETE FROM analyses WHERE id = ? AND root = ?", (analysis_id, root))

    # --- Scans ---

    def save_scan(self, key: str, scan: ScanResult) -> None:
        with self._open() as db:
            db.execute(
                "INSERT OR REPLACE INTO scans VALUES (?, ?, ?)",
                (key, _now(), _pack(scan.model_dump_json())),
            )
            db.execute(
                "DELETE FROM scans WHERE key NOT IN "
                "(SELECT key FROM scans ORDER BY used_at DESC LIMIT ?)",
                (MAX_SCANS,),
            )

    def load_scan(self, key: str) -> ScanResult | None:
        with self._open() as db:
            row = db.execute("SELECT scan FROM scans WHERE key = ?", (key,)).fetchone()
            if not row:
                return None
            db.execute("UPDATE scans SET used_at = ? WHERE key = ?", (_now(), key))
        try:
            return ScanResult.model_validate_json(_unpack(row[0]))
        except (ValidationError, zlib.error):
            return None


def summarize(report: ImpactReport | SimulationReport, created_at: str) -> AnalysisSummary:
    if isinstance(report, SimulationReport):
        impact = report.impact
        s = report.scenario
        detail = s.new_name or s.signature or s.return_type or s.specifier
        action = s.kind.value.replace("_", " ")
        title = f"{action}: {report.target}" + (f" -> {detail}" if detail else "")
    else:
        impact = report
        if report.changes:
            title = f"{report.changes.base.label} -> {report.changes.head.label}"
        else:
            title = ", ".join(report.targets)
    return AnalysisSummary(
        id=report.analysis_id,
        kind="simulation" if isinstance(report, SimulationReport) else "impact",
        created_at=created_at,
        title=title[:300],
        score=impact.risk.score if impact.risk else 0,
        category=impact.risk.category if impact.risk else RiskCategory.LOW,
        affected=len(impact.affected),
        tests=len(impact.tests),
        breaking=sum(not e.in_target for e in report.errors)
        if isinstance(report, SimulationReport)
        else None,
    )


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


def _pack(text: str) -> bytes:
    return zlib.compress(text.encode(), level=3)


def _unpack(blob: bytes) -> bytes:
    return zlib.decompress(blob)
