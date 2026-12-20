"""Checks what Claude wrote against what the engine established.

This catches invented files, lines, symbols, references and test runs. It cannot judge whether the
reasoning in a statement is right, which is why hypotheses are labelled.
"""

from __future__ import annotations

import re

from ..models import Explanation, ExplanationContext, RejectedStatement, Statement

PATH = re.compile(r"[\w@$./\\-]*[\w$]\.(?:[cm]?[jt]sx?|py)\b(?::\d+)?")
QUOTED = re.compile(r"`([^`]+)`")
PLACEHOLDER = re.compile(r"\b(?:symbol|file)_\d+\b")
CITED = re.compile(r"\bE\d+\b")
RAN = re.compile(
    r"\b(?:I|we)(?: have|'ve)? (?:ran|run|executed|tested|compiled|verified)\b"
    r"|\btests? (?:have |has |all )*(?:passed|failed|succeeded)\b",
    re.IGNORECASE,
)


def verify(
    explanation: Explanation, context: ExplanationContext
) -> tuple[Explanation, tuple[RejectedStatement, ...]]:
    known = {e.id for e in context.evidence}
    vocabulary = "\n".join(e.text for e in context.evidence)
    places = _places(vocabulary)
    rejected: list[RejectedStatement] = []

    def check(s: Statement) -> Statement | None:
        def reject(reason: str) -> None:
            rejected.append(RejectedStatement(text=s.text, reason=reason))

        if unknown := sorted((set(s.evidence) | set(CITED.findall(s.text))) - known):
            return reject(f"It cites evidence that does not exist: {', '.join(unknown)}.")
        if RAN.search(s.text):
            return reject("It reports an execution, and nothing was executed.")
        for match in PATH.findall(s.text):
            if match.replace("\\", "/") not in places:
                return reject(f"It mentions an unknown place: {match}.")
        for match in PLACEHOLDER.findall(s.text):
            if not re.search(rf"\b{match}\b", vocabulary):
                return reject(f"It mentions an unknown component: {match}.")
        if s.basis == "evidence":
            for match in QUOTED.findall(s.text):
                if match.strip("()") not in vocabulary:
                    return reject(f"It mentions an unknown name: {match}.")
            if not s.evidence:
                # Nothing supports it: it may still be a useful idea, under the right label.
                return s.model_copy(update={"basis": "hypothesis"})
        return s

    sections = {
        field: tuple(kept for s in getattr(explanation, field) if (kept := check(s)))
        for field in Explanation.model_fields
    }
    return Explanation(**sections), tuple(rejected)


def _places(vocabulary: str) -> set[str]:
    """Paths of the evidence with and without lines, and file names on their own."""
    places: set[str] = set()
    for match in re.finditer(
        r"([\w@$./-]*[\w$]\.(?:[cm]?[jt]sx?|py))\b(?::(\d+(?:,\d+)*))?", vocabulary
    ):
        path, lines = match[1], match[2]
        for form in (path, path.rpartition("/")[2]):
            places.add(form)
            places.update(f"{form}:{line}" for line in (lines or "").split(",") if line)
    return places
