"""Builds the only data that may be sent: a numbered list of established facts.

Reports hold no source code, and this module narrows them further. In anonymous mode, names and
paths become placeholders, which are turned back into names on this machine.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

from ..models import (
    AIConfig,
    Dependency,
    EvidenceItem,
    ExplanationContext,
    ImpactReport,
    Privacy,
    SimulationReport,
)

MAX_TEXT = 400
PLACEHOLDER = re.compile(r"\b(?:symbol|file)_\d+\b")
SENSITIVE = (
    (re.compile(r"\b(?:sk|pk|rk|ghp|gho|ghs|xox[abp]|AKIA|AIza)[-_A-Za-z0-9]{12,}"), "[redacted]"),
    (re.compile(r"\beyJ[\w-]{10,}\.[\w-]+\.[\w-]+"), "[redacted]"),
    (re.compile(r"\b(?=[A-Za-z]*\d)(?=\d*[A-Za-z])[A-Za-z0-9+=]{32,}"), "[redacted]"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[email]"),
    (re.compile(r"\b[a-z][a-z0-9+.-]*://[^\s'\"]+"), "[url]"),
    (re.compile(r"\"(?:[^\"\\]|\\.)*\""), '"[text]"'),
)


def redact(text: str) -> str:
    """Hide what looks like a secret, an address or literal text."""
    for pattern, replacement in SENSITIVE:
        text = pattern.sub(replacement, text)
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + " [cut]"


class Namer:
    """Writes names and places, or stable placeholders for them."""

    def __init__(self, privacy: Privacy) -> None:
        self.anonymous = privacy is Privacy.ANONYMOUS
        self._names: dict[str, str] = {}

    def __call__(self, id: str) -> str:
        if not self.anonymous:
            return redact(id)
        if id not in self._names:
            kind = "symbol" if "#" in id else "file"
            self._names[id] = f"{kind}_{len(self._names) + 1}"
        return self._names[id]

    def place(self, file: str, lines: Iterable[int]) -> str:
        if self.anonymous:
            return self(file)
        return f"{redact(file)}:{','.join(map(str, lines))}"

    def restore(self, text: str) -> str:
        originals = {placeholder: id for id, placeholder in self._names.items()}
        return PLACEHOLDER.sub(lambda m: originals.get(m[0], m[0]), text)


def build_context(
    report: ImpactReport | SimulationReport, config: AIConfig
) -> tuple[ExplanationContext, Namer]:
    simulation = report if isinstance(report, SimulationReport) else None
    impact = report.impact if isinstance(report, SimulationReport) else report
    name = Namer(config.privacy)
    facts = list(_facts(impact, simulation, name))

    # Keep the most telling facts of every kind, rather than the first kinds only.
    share = max(1, config.max_evidence // max(1, len({kind for kind, _, _ in facts})))
    seen: Counter[str] = Counter()
    first: list[int] = []
    rest: list[int] = []
    for i, (kind, _, _) in enumerate(facts):
        seen[kind] += 1
        (first if seen[kind] <= share else rest).append(i)
    kept = sorted((first + rest)[: config.max_evidence])
    omitted = Counter(kind for i, (kind, _, _) in enumerate(facts) if i not in set(kept))

    stats = impact.stats
    overview: dict[str, str | int] = {
        "question": f"simulated {simulation.scenario.kind}" if simulation else "impact",
        "directly_affected": stats.direct,
        "indirectly_affected": stats.indirect,
        "only_potentially_affected": stats.potential,
        "tests_that_reach_a_target": stats.tests,
        "traversal_truncated": "yes" if impact.truncated else "no",
    }
    if impact.risk:
        overview["risk_score_heuristic"] = impact.risk.score
        overview["risk_category"] = impact.risk.category.value
    context = ExplanationContext(
        privacy=config.privacy,
        overview=overview,
        evidence=tuple(
            EvidenceItem(id=f"E{n}", kind=facts[i][0], status=facts[i][1], text=facts[i][2])
            for n, i in enumerate(kept, start=1)
        ),
        omitted=dict(sorted(omitted.items())),
    )
    return context, name


def _facts(
    impact: ImpactReport, simulation: SimulationReport | None, name: Namer
) -> Iterable[tuple[str, str, str]]:
    """Yield (kind, status, text), most important first within a kind."""
    for target in impact.targets:
        yield "target", "confirmed", name(target)
    if simulation and not name.anonymous:
        s = simulation.scenario
        argument = s.new_name or s.signature or s.return_type or s.specifier
        if argument:
            yield "change", "hypothetical", f"{s.kind}: {redact(argument)}"
    for c in impact.changes.symbols if impact.changes else ():
        text = f"{name(c.id)} {c.kind}"
        if c.previous_id:
            text += f", was {name(c.previous_id)}"
        if c.aspects:
            text += f" ({', '.join(c.aspects)})"
        if c.details and not name.anonymous:
            text += f": {redact('; '.join(c.details))}"
        yield "change", "confirmed", text + (", incompatible" if c.incompatible else "")
    for e in simulation.errors if simulation else ():
        where = name.place(e.file, [e.line])
        message = "" if name.anonymous else f" {redact(e.message)}"
        inside = " inside the changed symbol" if e.in_target else ""
        yield "compile_error", "confirmed", f"{where}{inside}: TS{e.code}{message}"
    for b in impact.broken_uses:
        text = f"{name(b.source)} {b.relation} missing {name(b.missing)}"
        yield "broken_use", "confirmed", f"{text} at {name.place(b.file, b.lines)} (old version)"
    for d in simulation.unflagged_uses if simulation else ():
        yield "use_accepted_by_compiler", d.status.value, _edge(d, name)
    for a in impact.affected:
        if not a.is_test:
            chain = " <- ".join(_edge(d, name) for d in a.path)
            yield "affected", a.status.value, f"{name(a.id)}, depth {a.depth}: {chain}"
    for c in impact.possible_callers:
        where = name.place(c.file, [c.line])
        yield "unresolved_call", "unresolved", f"{where} calls the same name ({c.reason})"
    if advice := impact.tests_advice:
        for t in advice.existing:
            covers = ", ".join(name(o) for o in t.covers)
            yield "existing_test", t.status.value, f"{name(t.id)} reaches {covers}, depth {t.depth}"
        for m in advice.missing:
            yield "missing_test", "confirmed", f"{name(m.symbol)}: {m.reason}"
    for f in impact.risk.factors if impact.risk else ():
        if f.points:
            yield "risk_factor", "heuristic", f"{f.name} {f.points}/{f.maximum:g}: {f.summary}"


def _edge(d: Dependency, name: Namer) -> str:
    return f"{name(d.source)} {d.relation} {name(d.target)} at {name.place(d.file, d.lines)}"
