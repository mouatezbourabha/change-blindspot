"""Two versions in, symbol changes out."""

from __future__ import annotations

from pathlib import Path

import pytest

from change_blindspot.analyzer import compare
from change_blindspot.engine import scan_repository
from change_blindspot.models import Aspect, ChangeKind, ChangeSet, SymbolChange, Version


@pytest.fixture
def diff(tmp_path: Path):
    def run(old: dict[str, str], new: dict[str, str]) -> ChangeSet:
        scans = []
        for name, files in (("old", old), ("new", new)):
            for path, content in files.items():
                target = tmp_path / name / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content.encode())
            scans.append(scan_repository(tmp_path / name))
        return compare(*scans, Version(label="old"), Version(label="new"))

    return run


def only(changes: ChangeSet) -> SymbolChange:
    (change,) = changes.symbols
    return change


def kinds(changes: ChangeSet) -> dict[str, str]:
    return {c.id: c.kind.value for c in changes.symbols}


def test_cosmetic_changes_are_not_changes(diff):
    old = "function f(a: number) {\n  return 'x' + a;\n}\nfunction g() {}\n"
    new = (
        "/** Docs. */\r\nfunction g() {}\r\n"
        'function f( a: number ) { // why\r\n return "x" + a }\r\n'
    )
    changes = diff({"a.ts": old}, {"a.ts": new})
    assert changes.symbols == ()
    assert changes.files[0].cosmetic


def test_line_endings_alone_are_not_a_difference(diff):
    assert diff({"a.ts": "let a = 1;\n"}, {"a.ts": "let a = 1;\r\n"}).files == ()


def test_a_change_belongs_to_the_innermost_symbol(diff):
    old = "class A { x = 1; m() { return 1; } n() {} }\nfunction f() { const g = () => 1; g(); }\n"
    new = "class A { x = 1; m() { return 2; } n() {} }\nfunction f() { const g = () => 2; g(); }\n"
    assert kinds(diff({"a.ts": old}, {"a.ts": new})) == {
        "a.ts#A.m": "modified",
        "a.ts#f>g": "modified",
    }


@pytest.mark.parametrize(
    ("old", "new", "detail", "incompatible"),
    [
        ("(a: X)", "(a: X, b: Y)", "required parameter b added", True),
        ("(a: X)", "(a: X, b?: Y)", "optional parameter b added", False),
        ("(a: X)", "(a: X, ...b: Y[])", "optional parameter b added", False),
        ("(a: X, b: Y)", "(a: X)", "parameter b removed", True),
        ("(a: X)", "(a: Y)", "parameter a: X -> Y", True),
        ("(a?: X)", "(a: X)", "parameter a became required", True),
        ("(a: X)", "(a?: X)", "parameter a became optional", False),
    ],
)
def test_signatures(diff, old, new, detail, incompatible):
    change = only(diff({"a.ts": f"function f{old} {{}}"}, {"a.ts": f"function f{new} {{}}"}))
    assert change.aspects == (Aspect.SIGNATURE,)
    assert change.details == (detail,)
    assert change.incompatible is incompatible
    assert (change.before, change.after) == (f"{old}: void", f"{new}: void")


def test_renaming_a_parameter_keeps_the_signature(diff):
    change = only(diff({"a.ts": "function f(a: X) {}"}, {"a.ts": "function f(b: X) {}"}))
    assert (change.aspects, change.incompatible) == ((Aspect.CODE,), False)


def test_return_types(diff):
    change = only(diff({"a.ts": "const f = () => 1;"}, {"a.ts": "const f = () => 'a';"}))
    assert change.aspects == (Aspect.RETURN_TYPE,)
    assert change.details == ("return type: number -> string",)


def test_an_inferred_type_changed_by_other_code_is_not_a_change(diff):
    a = "import { g } from './b';\nexport const f = () => g();\n"
    changes = diff(
        {"a.ts": a, "b.ts": "export const g = () => 1;"},
        {"a.ts": a, "b.ts": "export const g = () => 'a';"},
    )
    assert only(changes).id == "b.ts#g"


def test_exports(diff):
    change = only(diff({"a.ts": "export function f() {}"}, {"a.ts": "function f() {}"}))
    assert (change.aspects, change.incompatible) == ((Aspect.EXPORTS,), True)
    assert change.details == ("no longer exported as f",)


BODY = "(items: number[]) { let sum = 0; for (const i of items) sum += i; return sum; }"


def test_a_renamed_function(diff):
    change = only(diff({"a.ts": f"function total{BODY}"}, {"a.ts": f"function sumOf{BODY}"}))
    assert (change.kind, change.previous_id, change.id) == (
        ChangeKind.RENAMED,
        "a.ts#total",
        "a.ts#sumOf",
    )


def test_a_renamed_class_takes_its_members_along(diff):
    old = f"class Old {{ m() {{}} sum{BODY} }}"
    changes = diff({"a.ts": old}, {"a.ts": old.replace("Old", "New")})
    assert kinds(changes) == {
        "a.ts#New": "renamed",
        "a.ts#New.m": "renamed",
        "a.ts#New.sum": "renamed",
    }


def test_doubtful_renames_are_not_guessed(diff):
    small = diff({"a.ts": "function a() {}"}, {"a.ts": "function b() {}"})
    assert kinds(small) == {"a.ts#a": "removed", "a.ts#b": "added"}
    twins = diff({"a.ts": f"function a{BODY}"}, {"a.ts": f"function b{BODY}\nfunction c{BODY}"})
    assert kinds(twins) == {"a.ts#a": "removed", "a.ts#b": "added", "a.ts#c": "added"}


def test_a_moved_file(diff):
    extra = "\nfunction extra() {}"
    changes = diff({"a.ts": f"function f{BODY}"}, {"lib/b.ts": f"function f{BODY}{extra}"})
    (file,) = changes.files
    assert (file.kind, file.previous_path, file.path) == (ChangeKind.RENAMED, "a.ts", "lib/b.ts")
    assert kinds(changes) == {"lib/b.ts#f": "renamed", "lib/b.ts#extra": "added"}


def test_imports_and_top_level_code(diff):
    changes = diff(
        {"a.ts": "import { x } from 'm';\nstart();\n", "b.ts": "run(1);", "c.js": ""},
        {
            "a.ts": "import { y } from 'm';\nstart();\n",
            "b.ts": "run(2);",
            "c.js": "const fs = require('fs');\n",
        },
    )
    a, b, c = changes.files
    assert c.added_imports == ("fs: *",)
    assert not c.top_level_code
    assert (a.added_imports, a.removed_imports) == (("m: y",), ("m: x",))
    assert not a.top_level_code
    assert b.top_level_code
    assert changes.symbols == ()
