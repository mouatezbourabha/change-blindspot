"""Language constructs, one small source at a time."""

from __future__ import annotations

from change_blindspot.models import ScanResult, SymbolKind, TypeSource


def ids(result: ScanResult) -> dict[str, str]:
    return {s.id.split("#", 1)[1]: s.kind.value for s in result.symbols}


def test_identifiers_survive_moving_code(scan):
    source = "function a() { const b = () => 1; }\nclass C { m() {} }\n"
    before = [s.id for s in scan({"a.ts": source}).symbols]
    after = [s.id for s in scan({"a.ts": "\n// moved\n\n" + source}).symbols]
    assert before == after == ["a.ts#a", "a.ts#a>b", "a.ts#C", "a.ts#C.m"]


def test_same_name_declarations_get_distinct_identifiers(scan):
    result = scan(
        {
            "a.ts": "export type User = string;\nexport const User = {};\n"
            "class A { get x() { return 1; } set x(v) {} }\n"
            "if (1) { function f() {} } else { function f() {} }\n"
        }
    )
    assert ids(result) == {
        "User:type_alias": "type_alias",
        "User": "variable",
        "A": "class",
        "A.x": "getter",
        "A.x:setter": "setter",
        ">f": "function",
        ">f~2": "function",
    }


def test_functions_hidden_in_expressions(scan):
    result = scan(
        {
            "a.ts": "const a = (() => 1) as () => number;\n"
            "const b = function named() {};\n"
            "const K = class { run() {} };\n"
            "const api = { get() {}, post: async () => {}, retries: 3 };\n"
            "run(() => { function inner() {} });\n"
        }
    )
    assert ids(result) == {
        "a": "function",
        "b": "function",
        "K": "class",
        "K.run": "method",
        "api": "variable",
        "api.get": "method",
        "api.post": "method",
        ">inner": "function",
    }


def test_members_namespaces_and_destructuring(scan):
    result = scan(
        {
            "a.ts": "class A { #p() {} static s() {} [Symbol.iterator]() {} 'quoted name'() {} }\n"
            "interface I { f(): void; g: (n: number) => string; data: number }\n"
            "namespace N { export function f() {} }\n"
            "export const { x, y: [z] } = load();\n"
        }
    )
    assert list(ids(result)) == [
        *("A", "A.#p", "A.s", "A.[Symbol.iterator]", "A.quoted name"),
        *("I", "I.f", "I.g", "N", "N.f", "x", "z"),
    ]
    assert [s.name for s in result.symbols if s.exported] == ["x", "z"]


def test_exports_under_other_names(scan):
    result = scan(
        {
            "a.ts": "function a() {}\nclass B {}\nexport { a as b, B as default };\n",
            "b.ts": "export default class {}\n",
            "c.ts": "export default () => 1;\n",
            "d.ts": "const d = 1;\nexport default d;\n",
        }
    )
    assert [(s.id, s.export_names) for s in result.symbols] == [
        ("a.ts#a", ("b",)),
        ("a.ts#B", ("default",)),
        ("b.ts#default", ("default",)),
        ("c.ts#default", ("default",)),
        ("d.ts#d", ("default",)),
    ]


def test_commonjs_modules(scan):
    result = scan(
        {
            "a.js": "const fs = require('fs');\nexports = module.exports = create;\n"
            "function create() {}\ncreate.helper = function () {};\n",
            "b.js": "function one() {}\nmodule.exports = { one, two() {}, three: () => 3 };\n",
            "c.js": "const app = module.exports = {};\napp.use = function use() {};\n",
            "d.js": "function View() {}\nView.prototype.render = function () {};\n"
            "module.exports = View;\n",
        }
    )
    assert {s.id: s.export_names for s in result.symbols} == {
        "a.js#create": ("default",),
        "a.js#create.helper": (),
        "b.js#one": ("one",),
        "b.js#two": ("two",),
        "b.js#three": ("three",),
        "c.js#app": ("default",),
        "c.js#app.use": (),
        "d.js#View": ("default",),
        "d.js#View.render": (),
    }


def test_unknown_return_types_are_not_reported_as_any(scan):
    result = scan({"a.ts": "import { x } from 'missing';\nexport const f = () => x();\n"})
    (f,) = result.symbols
    assert (f.return_type, f.return_type_source) == (None, None)


def test_literal_values_do_not_leak_through_types(scan):
    result = scan({"a.ts": "export const key = () => 'sk-very-private';\n"})
    assert result.symbols[0].return_type == "string"
    assert result.symbols[0].return_type_source is TypeSource.INFERRED


def test_tsx_components(scan):
    result = scan({"a.tsx": "export const Button = ({ label }: P) => <b>{label}</b>;\n"})
    (button,) = result.symbols
    assert button.kind is SymbolKind.FUNCTION
    assert not result.files[0].parse_errors


def test_syntax_errors_are_reported_and_do_not_stop_the_scan(scan):
    result = scan({"bad.ts": "function ok() {}\nconst = ;\n", "good.ts": "function g() {}\n"})
    assert result.files[0].parse_errors[0].line == 2
    assert {"ok", "g"} <= {s.name for s in result.symbols}


def test_class_expressions_outside_declarations(scan):
    result = scan({"a.ts": "globalThis.A = class { m() {} };\nx = class B { n() {} };\n"})
    assert list(ids(result)) == [
        *(">(anonymous class)", ">(anonymous class).m"),
        *(">B", ">B.n"),
    ]
