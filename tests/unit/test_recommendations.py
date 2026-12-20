from __future__ import annotations

from change_blindspot.engine import analyze_symbols, simulate_change
from change_blindspot.models import Recommendations, Scenario


def advice_for(root, *symbols: str) -> Recommendations:
    advice = analyze_symbols(root, symbols).tests_advice
    assert advice
    return advice


def titles(advice: Recommendations) -> list[str]:
    return [s.title for s in advice.scenarios]


def test_existing_tests_come_nearest_first_with_a_reason(sample):
    advice = advice_for(sample.root, "computeTax")
    assert [(t.id.split("#")[1], t.depth) for t in advice.existing] == [
        ("test:adds tax", 2),
        ("test:applies the VIP discount before tax", 2),
        ("test:marks the order as paid", 3),
    ]
    assert advice.files == ("tests/total.test.ts", "tests/checkout.test.ts")
    assert advice.existing[0].covers == ("src/pricing/tax.ts#computeTax",)
    assert "calls calculateTotal" in advice.existing[0].reason
    assert advice.missing == ()


def test_confirmed_tests_come_before_potential_ones(scan):
    root = scan(
        {
            "a.ts": "export interface I { m(): void }\n"
            "export class A implements I { m() {} }\nexport const use = (i: I) => i.m();\n",
            "a.test.ts": "import { A, I, use } from './a';\ndeclare const i: I;\n"
            "it('potential', () => i.m());\nit('far', () => use(i));\n"
            "it('confirmed', () => new A().m());\n",
        }
    ).root
    existing = advice_for(root, "A.m").existing
    assert [t.id.split(":")[1] for t in existing] == ["confirmed", "potential", "far"]


def test_missing_tests(scan):
    root = scan(
        {
            "a.ts": "export interface I { m(): void }\nexport class A implements I { m() {} }\n"
            "export const alone = () => 1;\nexport type T = 1;\n",
            "a.test.ts": "import { I } from './a';\ndeclare const i: I;\nit('x', () => i.m());\n",
        }
    ).root
    missing = {m.symbol: m.reason for m in advice_for(root, "alone", "A.m", "a.ts#T").missing}
    assert missing == {
        "a.ts#alone": "No test reaches it.",
        "a.ts#A.m": "Tests reach it only through a call decided at run time.",
    }


def test_scenarios_follow_the_signature(scan):
    root = scan(
        {
            "a.ts": "export async function f(ids: string[], n = 1, ...more: number[]): "
            "Promise<void> {}\nexport const g = (): string | undefined => undefined;\n"
        }
    ).root
    advice = advice_for(root, "f", "g")
    assert titles(advice) == [
        "Call f with an empty `ids`.",
        "Call f with and without `n`.",
        "Call f with zero, one and several values for `more`.",
        "Cover the case where f rejects.",
        "Cover the case where g returns undefined.",
    ]
    assert advice.scenarios[0].evidence == "a.ts:1"


def test_implementations_must_keep_the_contract(sample):
    advice = advice_for(sample.root, "Repository.save")
    assert "Run the same test against MemoryRepository.save." in titles(advice)


def test_uses_that_still_compile_deserve_a_test(sample):
    scenario = Scenario.model_validate(
        {"kind": "return_type", "target": "Repository.save", "return_type": "Promise<void>"}
    )
    advice = simulate_change(sample.root, scenario).impact.tests_advice
    assert advice
    (found,) = [s for s in advice.scenarios if s.symbol.endswith("checkout")]
    assert found.title == "Check what CheckoutService.checkout does with the new result."
    assert found.evidence == "src/services/checkout.ts:17"
