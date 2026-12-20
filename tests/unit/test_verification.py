"""What Claude writes is checked against the facts it was given."""

from __future__ import annotations

import pytest

from change_blindspot.ai.context import redact
from change_blindspot.ai.verify import verify
from change_blindspot.models import (
    EvidenceItem,
    Explanation,
    ExplanationContext,
    Privacy,
    Statement,
)

FACT = "src/a.ts#run calls src/tax.ts#computeTax at src/a.ts:11,14"


def check(text: str, *evidence: str, basis: str = "evidence", fact: str = FACT):
    context = ExplanationContext(
        privacy=Privacy.NAMES,
        overview={},
        evidence=(EvidenceItem(id="E1", kind="affected", status="confirmed", text=fact),),
        omitted={},
    )
    statement = Statement.model_validate({"text": text, "basis": basis, "evidence": evidence})
    empty = {field: () for field in Explanation.model_fields}
    checked, rejected = verify(Explanation(**{**empty, "summary": (statement,)}), context)
    return checked.summary, [r.reason for r in rejected]


@pytest.mark.parametrize(
    "text",
    [
        "`run` calls `computeTax()` in src/a.ts:14.",
        "See a.ts:11 and src/tax.ts.",
        "Make sure the tests pass before merging.",
        "Run the tests after each step.",
    ],
)
def test_supported_statements_are_kept(text):
    kept, rejected = check(text, "E1")
    assert kept[0].text == text
    assert not rejected


@pytest.mark.parametrize(
    ("text", "evidence", "reason"),
    [
        ("It breaks.", ["E9"], "evidence that does not exist: E9"),
        ("As E7 shows, it breaks.", ["E1"], "evidence that does not exist: E7"),
        ("Look at src/billing.ts.", ["E1"], "unknown place: src/billing.ts"),
        ("Look at src/a.ts:99.", ["E1"], "unknown place: src/a.ts:99"),
        ("`chargeCard` depends on it.", ["E1"], "unknown name: chargeCard"),
        ("It also affects symbol_4.", ["E1"], "unknown component: symbol_4"),
        ("I ran the code and it works.", ["E1"], "nothing was executed"),
        ("All 12 tests passed.", ["E1"], "nothing was executed"),
        ("Les tests couvrent src/faux.ts:3.", ["E1"], "unknown place"),
    ],
)
def test_inventions_are_removed(text, evidence, reason):
    kept, rejected = check(text, *evidence)
    assert kept == ()
    assert reason in rejected[0]


def test_a_statement_without_support_becomes_a_hypothesis():
    kept, _ = check("Rounding may change.")
    assert kept[0].basis == "hypothesis"


def test_a_hypothesis_may_propose_a_new_name_but_not_a_file():
    kept, _ = check("Extract a `TaxPolicy` type.", basis="hypothesis")
    assert kept
    kept, rejected = check("Create it in src/policy.ts.", basis="hypothesis")
    assert not kept
    assert rejected


@pytest.mark.parametrize(
    ("text", "hidden"),
    [
        ("token sk-ant-REDACTED here", "abcdefghij"),
        ("key AKIAIOSFODNN7EXAMPLE", "IOSFODNN"),
        ("hash 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b", "9f86d081"),
        ("mail jane.doe@example.com", "jane"),
        ("see https://intra.example.com/x?t=1", "intra"),
        ("Type '\"hunter2\"' is not assignable", "hunter2"),
    ],
)
def test_sensitive_text_is_hidden(text, hidden):
    assert hidden not in redact(text)


def test_ordinary_text_is_left_alone():
    text = "src/pricing/total.ts#calculateTotal calls applyDiscountForVeryImportantCustomersOnly"
    assert redact(text) == text
