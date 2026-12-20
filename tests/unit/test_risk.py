from __future__ import annotations

from change_blindspot.engine import analyze_symbols, simulate_change
from change_blindspot.models import RiskCategory, RiskConfig, RiskReport, Scenario


def points(risk: RiskReport | None) -> dict[str, float]:
    assert risk
    return {f.name: f.points for f in risk.factors}


def risk_of(root, *symbols: str, **config: object) -> RiskReport:
    report = analyze_symbols(root, symbols, risk=RiskConfig.model_validate(config))
    assert report.risk
    return report.risk


def test_the_score_is_the_documented_sum(sample):
    risk = risk_of(sample.root, "computeTax")
    # 1 direct consumer: 15 x 1/6. 2 files: 10 x 2/12. 3 directories: 5 x 2/5. 3 steps: 5 x 3/8.
    assert points(risk) == {
        "public_api": 4.0,
        "direct_consumers": 2.5,
        "modules": 2.0,
        "depth": 1.9,
        "reach": 1.7,
        "compatibility": 0,
        "missing_tests": 0,
        "uncertainty": 0,
    }
    # Critical modules are not configured, so that 95 points are available.
    assert risk.score == round(100 * 12.1 / 95)
    assert risk.category is RiskCategory.LOW


def test_more_consumers_mean_more_risk(scan):
    source = "export function f() {}\nexport function g() {}\n"
    source += "".join(f"function u{i}() {{ g(); }}\n" for i in range(8))
    root = scan({"a.ts": source + "function v() { f(); }\n"}).root
    assert risk_of(root, "g").score > risk_of(root, "f").score


def test_missing_tests(scan):
    files = {
        "a.ts": "export const tested = () => 1;\nexport const untested = () => 1;\n"
        "export interface T { x: 1 }\n",
        "a.test.ts": "import { tested } from './a';\nit('works', () => tested());\n",
    }
    root = scan(files).root
    assert points(risk_of(root, "tested"))["missing_tests"] == 0
    risk = risk_of(root, "untested")
    assert points(risk)["missing_tests"] == 15
    assert "Write a test for what no test reaches: a.ts#untested." in risk.recommendations
    assert points(risk_of(root, "tested", "untested"))["missing_tests"] == 7.5
    # A type cannot be tested: the factor is left out rather than counted as zero.
    assert "missing_tests" not in points(risk_of(root, "a.ts#T"))


def test_public_api(scan):
    root = scan(
        {
            "a.ts": "export const api = () => 1;\nexport const used = () => 1;\nconst own = 1;\n",
            "index.ts": "export { api } from './a';\n",
        }
    ).root
    assert points(risk_of(root, "api"))["public_api"] == 10
    assert points(risk_of(root, "used"))["public_api"] == 4
    assert points(risk_of(root, "own"))["public_api"] == 0


def test_critical_modules(sample):
    own = risk_of(sample.root, "computeTax", critical_paths=("src/pricing/",))
    assert points(own)["critical_modules"] == 5
    reached = risk_of(sample.root, "computeTax", critical_paths=("services/",))
    assert points(reached)["critical_modules"] == 3
    assert not any("critical" in text for text in own.missing_information)


def test_uncertainty(scan, sample):
    root = scan({"a.ts": "class A { save() {} }\nfunction f(x: any) { x.save(); }\n"}).root
    risk = risk_of(root, "A.save")
    assert points(risk)["uncertainty"] == 1.7
    assert any("a.ts:2" in text for text in risk.recommendations)
    assert points(risk_of(sample.root, "MemoryRepository.save"))["uncertainty"] == 1.7


def test_the_compiler_outweighs_declarations(sample):
    def compatibility(signature: str) -> float:
        scenario = Scenario.model_validate(
            {"kind": "signature", "target": "computeTax", "signature": signature}
        )
        return points(simulate_change(sample.root, scenario).impact.risk)["compatibility"]

    assert compatibility("(amount: number, rate?: number): number") == 0
    assert compatibility("(amount: number, rate: number): number") == 14.6


def test_weights_and_thresholds_are_configurable(sample):
    only_depth = {name: 0 for name in points(risk_of(sample.root, "computeTax"))} | {"depth": 10}
    risk = risk_of(sample.root, "computeTax", **only_depth, moderate_from=30)
    assert (risk.score, risk.category) == (38, RiskCategory.MODERATE)


def test_every_factor_is_explained(sample):
    risk = risk_of(sample.root, "Order", "Repository.save")
    for factor in risk.factors:
        assert factor.summary
        assert 0 <= factor.points <= factor.maximum
        if factor.points and factor.name != "missing_tests":
            assert factor.evidence, factor.name
