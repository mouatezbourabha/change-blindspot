"""What the tools return: compact, and explicit about what was left out.

An agent pays for every token it reads. Lists are therefore short texts, cut at a limit, and always
accompanied by the total.
"""

from __future__ import annotations

from ..models import Model


class Listed(Model):
    total: int
    items: tuple[str, ...]
    omitted: int


class ModuleSummary(Model):
    directory: str
    files: int
    symbols: int
    tests: int


class ScanOutput(Model):
    root: str
    statistics: dict[str, int | dict[str, int]]
    modules: tuple[ModuleSummary, ...]
    files: Listed
    symbols: Listed
    dependencies_by_relation: dict[str, int]
    import_cycles: tuple[tuple[str, ...], ...]
    unresolved_imports: Listed
    unresolved_calls: Listed
    warnings: tuple[str, ...]
    next_offset: int | None
    """Pass it as ``offset`` to read more files and symbols."""


class Component(Model):
    id: str
    where: str
    """File and line that prove the dependency nearest to this component."""
    depth: int
    status: str
    why: str


class Components(Model):
    total: int
    items: tuple[Component, ...]
    omitted: int


class FactorOutput(Model):
    name: str
    points: float
    maximum: float
    summary: str
    evidence: tuple[str, ...]


class RiskOutput(Model):
    score: int
    category: str
    note: str
    factors: tuple[FactorOutput, ...]


class ImpactOutput(Model):
    analysis_id: str
    """Pass it to recommend_tests and explain_risk."""
    compared: str | None
    changes: Listed | None
    targets: Listed
    statistics: dict[str, int]
    affected: Components
    tests: Components
    broken_uses: Listed
    possible_callers: Listed
    risk: RiskOutput
    traversal_truncated: bool
    warnings: tuple[str, ...]


class SimulationOutput(Model):
    analysis_id: str
    target: str
    breaking: Listed
    """Places that would no longer compile."""
    to_adapt_in_target: Listed
    accepted_uses: Listed
    """Direct uses that still compile. Their behaviour may differ."""
    orphaned: tuple[str, ...]
    affected: Components
    tests: Components
    possible_callers: Listed
    risk: RiskOutput
    limitations: tuple[str, ...]


class DirectionOutput(Model):
    direct: Components
    transitive: Components
    truncated: bool


class DependenciesOutput(Model):
    target: str
    incoming: DirectionOutput | None
    outgoing: DirectionOutput | None
    paths: tuple[tuple[str, ...], ...] | None
    possible_callers: Listed


class TestsOutput(Model):
    analysis_id: str
    analysed_at: str
    files_to_run: tuple[str, ...]
    existing: Components
    missing: Listed
    scenarios: Listed


class RiskExplanation(Model):
    analysis_id: str
    analysed_at: str
    explanation: str
    risk: RiskOutput
    uncertainty: tuple[str, ...]
    recommendations: tuple[str, ...]
