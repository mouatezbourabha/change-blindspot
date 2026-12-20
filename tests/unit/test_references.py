"""Who uses what, one language construct at a time."""

from __future__ import annotations

import pytest

from change_blindspot.models import Relation, ScanResult


def edges(result: ScanResult, *, imports: bool = False) -> set[tuple[str, str, str]]:
    hidden = set() if imports else {Relation.IMPORTS, Relation.REEXPORTS}
    return {
        (d.source, d.relation.value, d.target)
        for d in result.dependencies
        if d.relation not in hidden
    }


def test_calls_through_aliases_barrels_and_namespaces(scan):
    result = scan(
        {
            "lib.ts": "export function f() {}\n",
            "barrel.ts": "export { f as g } from './lib';\nexport * from './lib';\n",
            "a.ts": "import { g as h } from './barrel';\nimport * as all from './barrel';\n"
            "export const a = () => h();\nexport const b = () => all.f();\n",
        }
    )
    assert edges(result) == {("a.ts#a", "calls", "lib.ts#f"), ("a.ts#b", "calls", "lib.ts#f")}


def test_same_method_name_on_different_classes(scan):
    result = scan(
        {
            "a.ts": "class A { save() {} }\nclass B { save() {} }\n"
            "function f(a: A, b: B) { a.save(); }\n"
        }
    )
    calls = {e for e in edges(result) if e[1] == "calls"}
    assert calls == {("a.ts#f", "calls", "a.ts#A.save")}


@pytest.mark.parametrize(
    "call",
    [
        "r.save()",
        "r!.save()",
        "r?.save()",
        "(r as R).save()",
        "r['save']()",
        "{ const { save } = r; save(); }",
        "{ const { save: s } = r; s(); }",
    ],
)
def test_forms_of_a_method_call(scan, call):
    result = scan({"a.ts": f"class R {{ save() {{}} }}\nfunction f(r: R) {{ {call} }}\n"})
    assert ("a.ts#f", "calls", "a.ts#R.save") in edges(result)
    assert not result.unresolved_calls


def test_classes(scan):
    result = scan(
        {
            "a.ts": "interface I { run(): void }\n"
            "class Base implements I { constructor(n: number) {} run() {} }\n"
            "class Child extends Base { run() { super.run(); } }\n"
            "const make = () => new Child(1);\n"
        }
    )
    assert edges(result) == {
        ("a.ts#Base", "implements", "a.ts#I"),
        ("a.ts#Base.run", "overrides", "a.ts#I.run"),
        ("a.ts#Child", "extends", "a.ts#Base"),
        ("a.ts#Child.run", "overrides", "a.ts#Base.run"),
        ("a.ts#Child.run", "calls", "a.ts#Base.run"),
        ("a.ts#make", "instantiates", "a.ts#Child"),
        ("a.ts#make", "calls", "a.ts#Base.constructor"),
    }


def test_an_object_implementing_an_interface(scan):
    result = scan({"a.ts": "interface I { run(): void }\nexport const impl: I = { run() {} };\n"})
    assert ("a.ts#impl.run", "overrides", "a.ts#I.run") in edges(result)


def test_functions_used_as_values(scan):
    result = scan(
        {
            "a.ts": "function cb() {}\nconst LIMIT = 1;\n"
            "function f() { [1].map(cb); return { cb, n: LIMIT }; }\n"
        }
    )
    assert edges(result) == {
        ("a.ts#f", "references", "a.ts#cb"),
        ("a.ts#f", "references", "a.ts#LIMIT"),
    }


def test_types_enums_and_fields(scan):
    result = scan(
        {
            "a.ts": "interface P { x: number }\nenum E { A }\ntype T = P | E;\n"
            "function f(p: P) { return p.x; }\nconst g = () => E.A;\n"
            "const { x } = {} as P;\n"
        }
    )
    assert edges(result) == {
        ("a.ts#T", "uses_type", "a.ts#P"),
        ("a.ts#T", "uses_type", "a.ts#E"),
        ("a.ts#f", "uses_type", "a.ts#P"),
        ("a.ts#f", "references", "a.ts#P"),
        ("a.ts#g", "references", "a.ts#E"),
        ("a.ts#x", "uses_type", "a.ts#P"),
        ("a.ts#x", "references", "a.ts#P"),
    }


def test_jsx(scan):
    result = scan(
        {
            "button.tsx": "export function Button() { return <b/>; }\n",
            "a.tsx": "import { Button } from './button';\nimport * as ui from './button';\n"
            "export const A = () => <Button></Button>;\nexport const B = () => <ui.Button/>;\n",
        }
    )
    assert edges(result) == {
        ("a.tsx#A", "renders", "button.tsx#Button"),
        ("a.tsx#B", "renders", "button.tsx#Button"),
    }


def test_commonjs(scan):
    result = scan(
        {
            "lib.js": "function f() {}\nexports.f = f;\nexports.g = function () {};\n",
            "view.js": "function View() {}\nView.prototype.draw = function () {};\n"
            "module.exports = View;\n",
            "a.js": "const lib = require('./lib');\nconst { f } = require('./lib');\n"
            "const View = require('./view');\n"
            "function a() { lib.g(); f(); new View().draw(); }\n",
        }
    )
    assert edges(result) == {
        ("a.js#a", "calls", "lib.js#g"),
        ("a.js#a", "calls", "lib.js#f"),
        ("a.js#a", "instantiates", "view.js#View"),
        ("a.js#a", "calls", "view.js#View.draw"),
    }


def test_links_between_packages_with_different_tsconfigs(scan):
    result = scan(
        {
            "lib/tsconfig.json": "{}",
            "lib/a.ts": "export function f(): void;\nexport function f(x?: number) {}\n",
            "app/tsconfig.json": "{}",
            "app/b.ts": "import { f } from '../lib/a';\nexport const g = () => f();\n",
        }
    )
    assert edges(result) == {("app/b.ts#g", "calls", "lib/a.ts#f")}


def test_unresolved_calls_are_reported_with_a_reason(scan):
    result = scan(
        {
            "package.json": '{"dependencies": {"express": "1"}}',
            "a.ts": "import { gone } from './gone';\nimport express from 'express';\n"
            "const app = express();\n"
            "function f(x: any) { x.save(); gone(); nowhere(); x[y()](); }\n"
            "app.use(f);\nexpress.json();\nexpect(1).toBe(1);\n",
        }
    )
    assert {(c.name, c.reason) for c in result.unresolved_calls} == {
        ("save", "untyped_receiver"),
        ("gone", "unresolved_import"),
        ("nowhere", "unknown_name"),
        ("y", "unknown_name"),
        (None, "computed_member"),
    }


def test_test_cases_are_symbols(scan):
    result = scan(
        {
            "a.ts": "export function f() {}\n",
            "test/a.ts": "import { f } from '../a';\n"
            "describe('math', () => {\n  beforeEach(() => f());\n"
            "  it('adds', () => { f(); });\n  it.each([1])('case %s', () => f());\n});\n",
            "own.ts": "function test(name: string, cb: () => void) {}\ntest('x', () => {});\n",
        }
    )
    assert edges(result) == {
        ("test/a.ts", "calls", "a.ts#f"),
        ("test/a.ts#test:math > adds", "calls", "a.ts#f"),
        ("test/a.ts#test:math > case %s", "calls", "a.ts#f"),
        ("own.ts", "calls", "own.ts#test"),
    }
    assert [f.path for f in result.files if f.is_test] == ["test/a.ts"]


def test_a_function_whose_type_is_declared_apart(scan):
    result = scan(
        {
            "lib.ts": "type F = (n: number) => void;\nexport const f: F = (n) => {};\n"
            "export const g = (() => 1) as F;\n",
            "a.ts": "import { f, g } from './lib';\nconst a = () => { f(1); g(1); };\n",
        }
    )
    calls = {e for e in edges(result) if e[1] == "calls"}
    assert calls == {("a.ts#a", "calls", "lib.ts#f"), ("a.ts#a", "calls", "lib.ts#g")}


def test_requiring_a_module_that_exports_one_value(scan):
    result = scan(
        {"v.js": "function V() {}\nmodule.exports = V;\n", "a.js": "const V = require('./v');\n"}
    )
    assert ("a.js", "imports", "v.js#V") in edges(result, imports=True)
