"""Hypothetical changes on small sources."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from change_blindspot.engine import simulate_change
from change_blindspot.errors import SimulationError
from change_blindspot.models import Scenario, SimulationReport


@pytest.fixture
def simulate(write):
    def run(files: dict[str, str], target: str, kind: str, **argument: str) -> SimulationReport:
        scenario = Scenario.model_validate({"kind": kind, "target": target, **argument})
        return simulate_change(write(files), scenario)

    return run


def places(report: SimulationReport, *, in_target: bool = False) -> list[tuple[str, int, int]]:
    return [(e.file, e.line, int(e.code[2:])) for e in report.errors if e.in_target is in_target]


@pytest.mark.parametrize(
    "declaration",
    [
        "export function f(a: number) { return a; }",
        "export const f = (a: number) => a;",
        "export const f = function (a: number) { return a; };",
        "export const z = 1, f = (a: number) => a;",
        "export const f = (a: number) => a, z = 1;",
        "export async function f(a: number): Promise<number>;\nexport async function f(a: any) {}",
        "export class f {}",
        "export interface f { a: 1 }",
        "export type f = 1;",
        "export enum f { A }",
    ],
)
def test_deleting_every_kind_of_declaration(simulate, declaration):
    files = {
        "a.ts": f"{declaration}\nexport const other = 2;\n",
        "b.ts": "import { f } from './a';\n",
    }
    report = simulate(files, "a.ts#f", "delete")
    assert places(report) == [("b.ts", 1, 2305)]
    assert not any("invalid syntax" in text for text in report.limitations)


@pytest.mark.parametrize(
    ("source", "target"),
    [
        ("export class A { m() {} }\nnew A().m();", "A.m"),
        ("export class A { m = () => {}; }\nnew A().m();", "A.m"),
        ("export interface A { m(): void }\ndeclare const a: A;\na.m();", "A.m"),
        ("const A = { k: 1, m() {}, z: 2 };\nA.m(); A.k; A.z;", "A.m"),
        ("const A = { m: () => {} };\nA.m();", "A.m"),
    ],
)
def test_deleting_and_renaming_members(simulate, source, target):
    line = source.count("\n") + 1
    assert places(simulate({"a.ts": source}, target, "delete")) == [("a.ts", line, 2339)]
    renamed = simulate({"a.ts": source}, target, "rename", new_name="other")
    assert places(renamed) == [("a.ts", line, 2339)]


def test_renaming_follows_uses_inside_the_symbol_only(simulate):
    files = {
        "a.ts": "export function f(n: number): number { return n ? f(n - 1) : 0; }\nf(1);\n",
        "b.ts": "import { f } from './a';\nf(2);\n",
        "c.ts": "import * as a from './a';\na.f(3);\n",
    }
    report = simulate(files, "a.ts#f", "rename", new_name="g")
    assert places(report) == [("a.ts", 2, 2304), ("b.ts", 1, 2305), ("c.ts", 2, 2339)]
    assert places(report, in_target=True) == []
    # `f(2)` is not listed as accepted: the compiler only reports the import.
    assert report.unflagged_uses == ()


def test_renaming_a_default_export_breaks_nothing(simulate):
    files = {"a.ts": "export default function f() {}\n", "b.ts": "import f from './a';\nf();\n"}
    report = simulate(files, "a.ts#f", "rename", new_name="g")
    assert report.errors == ()
    assert {d.file for d in report.unflagged_uses} == {"b.ts"}


def test_signatures(simulate):
    files = {
        "a.ts": "export const f = x => x;\nexport function g(a: string, b = 1) { return a + b; }\n",
        "b.ts": "import { f, g } from './a';\nf(1);\ng('a');\ng('a', 2);\n",
    }
    report = simulate(files, "g", "signature", signature="(a: string)")
    assert places(report) == [("b.ts", 4, 2554)]
    assert places(report, in_target=True) == [("a.ts", 2, 2304)]
    assert places(simulate(files, "g", "signature", signature="a: string, b?: number")) == []
    report = simulate(files, "f", "signature", signature="(x: string): string")
    assert places(report) == [("b.ts", 2, 2345)]


def test_constructors(simulate):
    source = "class A { constructor(private n: number) {} }\nnew A(1);\n"
    report = simulate(
        {"a.ts": source}, "A.constructor", "signature", signature="(private n: string)"
    )
    assert places(report) == [("a.ts", 2, 2345)]


def test_return_types(simulate):
    files = {
        "a.ts": "export function f() { return 1; }\n",
        "b.ts": "import { f } from './a';\nexport const n: number = f();\n"
        "export const t = `${f()}`;\n",
    }
    report = simulate(files, "f", "return_type", return_type="string")
    assert places(report) == [("b.ts", 2, 2322)]
    assert places(report, in_target=True) == [("a.ts", 1, 2322)]
    assert [(d.source, d.relation.value) for d in report.unflagged_uses] == [("b.ts#t", "calls")]


def test_removing_an_import(simulate):
    files = {
        "a.ts": "export const x = 1;\n",
        "b.ts": "import { x } from './a';\nexport const f = () => x;\nexport const g = () => 1;\n",
        "c.ts": "import { f } from './b';\nexport const h = () => f();\n",
    }
    report = simulate(files, "b.ts", "remove_import", specifier="./a")
    assert places(report) == [("b.ts", 2, 2304)]
    assert report.impact.targets == ("b.ts#f",)
    assert "c.ts#h" in {a.id for a in report.impact.affected}


def test_existing_errors_are_not_attributed_to_the_change(simulate):
    files = {
        "a.ts": "const broken: string = 1;\nimport { y } from 'missing';\nfunction f() {}\ny();\n",
        "b.js": "undefinedName();\n",
    }
    report = simulate(files, "f", "delete")
    assert report.errors == ()
    assert report.baseline_errors >= 2


def test_lines_refer_to_the_current_file(simulate):
    source = "function f() {\n  //\n  //\n}\n\nfunction g() {}\nf();\n"
    assert places(simulate({"a.ts": source}, "f", "delete")) == [("a.ts", 7, 2304)]


def test_javascript(simulate):
    files = {
        "a.js": "function f(a) { return a; }\nmodule.exports = { f };\n",
        "b.js": "const { f } = require('./a');\nf(1);\n",
    }
    report = simulate(files, "a.js#f", "delete")
    assert ("a.js", 2, 18004) in places(report)
    assert any("JavaScript" in text for text in report.limitations)


def test_orphans(simulate):
    source = (
        "function only() {}\nfunction shared() {}\n"
        "function f() { only(); shared(); }\nfunction g() { shared(); }\n"
    )
    assert simulate({"a.ts": source}, "f", "delete").orphaned == ("a.ts#only",)


def test_nothing_is_written(simulate, write):
    files = {"a.ts": "export function f() {}\n"}
    simulate(files, "f", "delete")
    root = write({})
    assert [p.name for p in root.iterdir()] == ["a.ts"]
    assert (root / "a.ts").read_text() == files["a.ts"]


@pytest.mark.parametrize(
    ("target", "kind", "argument", "message"),
    [
        ("f", "rename", {"new_name": "a b"}, "valid name"),
        ("f", "rename", {"new_name": "class"}, "valid name"),
        ("f", "rename", {"new_name": "g; evil()"}, "valid name"),
        ("f", "rename", {"new_name": "f"}, "current one"),
        ("f", "signature", {"signature": "(a"}, "valid signature"),
        ("f", "signature", {"signature": "() {} evil("}, "valid signature"),
        ("f", "return_type", {"return_type": "number; evil()"}, "valid type"),
        ("f", "remove_import", {"specifier": "./x"}, "applies to a file"),
        ("a.ts", "delete", {}, "applies to a symbol"),
        ("a.ts", "remove_import", {"specifier": "./x"}, "does not import"),
        ("over", "signature", {"signature": "()"}, "Overloaded"),
        ("T", "signature", {"signature": "()"}, "no signature"),
        ("x", "delete", {}, "destructured"),
        ("A.constructor", "return_type", {"return_type": "number"}, "no return type"),
        ("A.constructor", "rename", {"new_name": "b"}, "no name"),
    ],
)
def test_impossible_requests_are_explained(simulate, target, kind, argument, message):
    source = (
        "function f() {}\nfunction over(a: 1): void;\nfunction over(a: any) {}\n"
        "type T = 1;\nconst { x, y } = { x: 1, y: 2 };\nclass A { constructor() {} }\n"
    )
    with pytest.raises(SimulationError, match=message):
        simulate({"a.ts": source}, target, kind, **argument)


def test_a_scenario_needs_its_own_argument():
    for wrong in (
        {"kind": "rename"},
        {"kind": "delete", "new_name": "x"},
        {"kind": "signature", "return_type": "x"},
    ):
        with pytest.raises(ValidationError):
            Scenario.model_validate({"target": "f", **wrong})
