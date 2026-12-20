"""Requests and responses that only the dashboard needs. Reports are sent unchanged."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from ..models import (
    AnalysisSummary,
    Cycle,
    ImpactReport,
    Model,
    ScanStats,
    ScanWarning,
    SimulationReport,
    Status,
    Symbol,
    UnresolvedCall,
)


class Problem(Model):
    detail: str


class Health(Model):
    version: str
    node: str | None
    typescript: str | None
    problem: str | None
    ai_client_installed: bool
    ai_key_present: bool
    """Whether ANTHROPIC_API_KEY or ANTHROPIC_AUTH_TOKEN is set. A sign-in may exist without it."""


class OpenRepository(Model):
    path: str = Field(min_length=1, max_length=1000)


class Hotspot(Model):
    """A symbol with many users."""

    id: str
    file: str
    line: int
    uses: int
    tested: bool


class Finding(Model):
    kind: Literal[
        "untested_hotspot", "cycle", "unresolved_import", "parse_error", "unresolved_calls"
    ]
    title: str
    detail: str
    symbol: str | None = None
    file: str | None = None
    line: int | None = None


class Overview(Model):
    name: str
    root: str
    fingerprint: str
    stats: ScanStats
    hotspots: tuple[Hotspot, ...]
    findings: tuple[Finding, ...]
    analyses: tuple[AnalysisSummary, ...]
    warnings: tuple[ScanWarning, ...]


class ExplorerFile(Model):
    path: str
    language: str
    lines: int
    is_test: bool
    symbols: int


class Explorer(Model):
    files: tuple[ExplorerFile, ...]
    cycles: tuple[Cycle, ...]


class SymbolMatch(Model):
    id: str
    kind: str
    """A kind of symbol, or ``file``."""
    file: str
    line: int


class Link(Model):
    """One dependency, seen from one of its ends."""

    id: str
    kind: str
    relation: str
    status: Status
    file: str
    lines: tuple[int, ...]


class NodeDetails(Model):
    id: str
    symbol: Symbol | None
    """``None`` for a file."""
    file: str
    members: tuple[SymbolMatch, ...]
    used_by: tuple[Link, ...]
    uses: tuple[Link, ...]
    possible_callers: tuple[UnresolvedCall, ...]


class ImpactRequest(Model):
    symbols: tuple[str, ...] = Field(default=(), max_length=50)
    base: str | None = Field(default=None, max_length=200)
    head: str | None = Field(default=None, max_length=200)
    from_merge_base: bool = False


class AnalysisResponse(Model):
    created_at: str
    impact: ImpactReport | None
    simulation: SimulationReport | None
