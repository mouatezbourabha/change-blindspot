"""Python: language constructs, changes and simulations, one small source at a time."""

from __future__ import annotations

import pytest

from change_blindspot.analyzer import compare
from change_blindspot.engine import analyze_symbols, simulate_change
from change_blindspot.errors import SimulationError
from change_blindspot.models import ScanResult, Scenario, SimulationReport, Version
from change_blindspot.parser.python.versions import is_safe


def edges(result: ScanResult) -> set[tuple[str, str, str]]:
    return {
        (d.source, d.relation.value, d.target)
        for d in result.dependencies
        if d.relation not in ("imports", "reexports")
    }


def ids(result: ScanResult) -> dict[str, str]:
    return {s.id.split("#", 1)[1]: s.kind.value for s in result.symbols}


def test_declarations(scan):
    result = scan(
        {
            "a.py": "from typing import overload\n"
            "A = B = 1\nA = 2\nc, (d, *e) = f()\ng = lambda x: x\ntype T = int\n"
            "try:\n    import z\nexcept ImportError:\n    def fallback(): ...\n"
            "class K:\n    field = 1\n    @property\n    def p(self): ...\n"
            "    @p.setter\n    def p(self, v): ...\n    class Inner:\n        def m(self): ...\n"
            "@overload\ndef o(x: int) -> int: ...\n@overload\ndef o(x: str) -> str: ...\n"
            "def o(x): ...\nasync def outer(*args, k=1, **kw):\n    def inner(): ...\n"
        }
    )
    assert ids(result) == {
        **{name: "variable" for name in ("A", "B", "c", "d", "e")},
        "g": "function",
        "T": "type_alias",
        "fallback": "function",
        "K": "class",
        "K.p": "getter",
        "K.p:setter": "setter",
        "K.Inner": "class",
        "K.Inner.m": "method",
        "o": "function",
        "outer": "function",
        "outer>inner": "function",
    }
    symbols = {s.name: s for s in result.symbols}
    assert symbols["o"].overloads == 2
    assert [(p.name, p.optional, p.rest) for p in symbols["outer"].parameters] == [
        ("*args", False, True),
        ("k", True, False),
        ("**kw", False, True),
    ]


def test_exports_follow_all_and_underscores(scan):
    result = scan(
        {
            "a.py": "def f(): ...\ndef _g(): ...\n",
            "b.py": "__all__ = ['_h']\ndef _h(): ...\ndef i(): ...\n",
        }
    )
    assert [s.name for s in result.symbols if s.exported] == ["f", "_h"]


@pytest.mark.parametrize(
    "call",
    [
        "from lib import f\ndef g(): f()",
        "from lib import f as h\ndef g(): h()",
        "import lib\ndef g(): lib.f()",
        "import lib as m\ndef g(): m.f()",
        "from package import f\ndef g(): f()",
        "from package import sub\ndef g(): sub.f()",
        "import package.sub\ndef g(): package.sub.f()",
        "from lib import *\ndef g(): f()",
    ],
)
def test_every_way_to_import(scan, call):
    files = {
        "lib.py": "def f(): ...\n",
        "package/__init__.py": "from lib import f\n",
        "package/sub.py": "from lib import f\n",
        "a.py": call + "\n",
    }
    assert ("a.py#g", "calls", "lib.py#f") in edges(scan(files))


def test_scopes(scan):
    result = scan(
        {
            "a.py": "def f(): ...\ndef g(f): f()\ndef h():\n    f = 1\n    f()\n"
            "def i(): return [f for f in ()]\ndef j():\n    global f\n    f()\n"
            "def k():\n    def f(): ...\n    f()\n"
        }
    )
    assert edges(result) == {
        ("a.py#j", "calls", "a.py#f"),
        ("a.py#k", "calls", "a.py#k>f"),
    }


def test_methods_need_types(scan):
    result = scan(
        {
            "a.py": "class A:\n    def save(self): ...\n    def twice(self): self.save()\n"
            "class B:\n    def save(self): ...\nclass C(A):\n    def save(self): super().save()\n"
            "def f(x: A, y):\n    x.save()\n    y.save()\n    z = B()\n    z.save()\n    print(x)\n"
        }
    )
    assert edges(result) == {
        ("a.py#A.twice", "calls", "a.py#A.save"),
        ("a.py#C", "extends", "a.py#A"),
        ("a.py#C.save", "overrides", "a.py#A.save"),
        ("a.py#C.save", "calls", "a.py#A.save"),
        ("a.py#f", "uses_type", "a.py#A"),
        ("a.py#f", "calls", "a.py#A.save"),
        ("a.py#f", "instantiates", "a.py#B"),
        ("a.py#f", "calls", "a.py#B.save"),
    }
    assert [(c.name, c.reason, c.line) for c in result.unresolved_calls] == [
        ("save", "untyped_receiver", 10)
    ]


def test_columns_after_accents(scan):
    source = "class É:\n    def m(self): ...\ndef f(x: É):\n    return 'é😀', x.m()\n"
    assert ("a.py#f", "calls", "a.py#É.m") in edges(scan({"a.py": source}))


def test_imports_are_classified(scan):
    result = scan(
        {
            "pkg/__init__.py": "",
            "pkg/a.py": "import os\nimport numpy\nfrom . import b\nfrom . import gone\n"
            "from .lost import x\nimport pkg.missing\nfrom secrets import y\n"
            "if TYPE_CHECKING:\n    from pkg.b import z\n",
            "pkg/b.py": "",
            "pkg/secrets.py": "",
        }
    )
    assert [(i.specifier, i.status.value, i.target, i.type_only) for i in result.imports] == [
        ("os", "external", None, False),
        ("numpy", "external", None, False),
        (".", "internal", "pkg/b.py", False),
        (".", "internal", "pkg/__init__.py", False),
        (".lost", "unresolved", None, False),
        ("pkg.missing", "unresolved", None, False),
        ("secrets", "excluded", "pkg/secrets.py", False),
        ("pkg.b", "internal", "pkg/b.py", True),
    ]


def test_syntax_errors_do_not_stop_the_scan(scan):
    result = scan({"bad.py": "def f(:\n", "good.py": "def g(): ...\n"})
    assert result.files[0].parse_errors[0].line == 1
    assert ids(result) == {"g": "function"}


def test_both_languages_in_one_repository(scan):
    result = scan({"a.py": "def f(): ...\n", "a.ts": "function g() {}\n"})
    assert [s.id for s in result.symbols] == ["a.py#f", "a.ts#g"]


def test_repository_code_does_not_run(scan, tmp_path):
    marker = tmp_path / "executed"
    payload = f"open({str(marker)!r}, 'w')\n"
    fake = {f".venv/Scripts/python{e}": payload for e in (".exe", ".bat", "")}
    scan(
        {
            "a.py": payload + "class A:\n    def m(self): ...\ndef f(x: A): x.m()\n",
            "conftest.py": payload,
            **fake,
        }
    )
    assert not marker.exists()


def test_without_pyright(scan, monkeypatch):
    monkeypatch.setattr("change_blindspot.parser.python.extract.is_installed", lambda: False)
    source = "class A:\n    def m(self): self.n()\n    def n(self): ...\ndef f(x: A): x.m()\n"
    result = scan({"a.py": source})
    assert ("a.py#A.m", "calls", "a.py#A.n") in edges(result)
    assert [c.name for c in result.unresolved_calls] == ["m"]
    assert "pyright_not_installed" in {w.code for w in result.warnings}


# --- Changes ---


@pytest.mark.parametrize(
    ("old", "new", "details", "incompatible"),
    [
        ("(a)", "(a, b)", ("required parameter b added",), True),
        ("(a)", "(a, b=1)", ("optional parameter b added",), False),
        ("(a, b)", "(a)", ("parameter b removed",), True),
        ("(a)", "(c)", ("parameter a renamed c",), True),
        ("(a, b)", "(b, a)", ("parameters reordered",), True),
        ("(a=1)", "(a)", ("parameter a became required",), True),
        ("(a: int)", "(a: str)", ("parameter a: int -> str",), True),
        ("() -> int", "() -> str", ("return type: int -> str",), True),
    ],
)
def test_signatures(scan, old, new, details, incompatible):
    before, after = (scan({"a.py": f"def f{s}: ...\n"}) for s in (old, new))
    (change,) = compare(before, after, Version(label="a"), Version(label="b")).symbols
    assert (change.details, change.incompatible) == (details, incompatible)


def test_comments_layout_and_docstrings_are_not_changes(scan):
    before = scan({"a.py": "def f(a):\n    return a+1\n"})
    after = scan({"a.py": '# why\n\ndef f( a ):\n    """Docs."""\n    return (a + 1)\n'})
    changes = compare(before, after, Version(label="a"), Version(label="b"))
    assert changes.symbols == ()
    assert changes.files[0].cosmetic


# --- Simulations ---


@pytest.fixture
def simulate(write):
    def run(files: dict[str, str], target: str, kind: str, **argument: str) -> SimulationReport:
        scenario = Scenario.model_validate({"kind": kind, "target": target, **argument})
        return simulate_change(write(files), scenario)

    return run


def places(report: SimulationReport, *, in_target: bool = False) -> list[tuple[str, int, str]]:
    return [(e.file, e.line, e.code) for e in report.errors if e.in_target is in_target]


FILES = {
    "a.py": "import json\n\n\ndef f(n, m=1):\n    return f(n - 1) if n else json\n\n\n"
    "class A:\n    def m(self, x):\n        return x\n",
    "b.py": "from a import A, f\n\nf(1)\nA().m(2)\n",
}


def test_deleting_and_renaming(simulate):
    assert places(simulate(FILES, "f", "delete")) == [("b.py", 1, "reportAttributeAccessIssue")]
    renamed = simulate(FILES, "f", "rename", new_name="g")
    assert places(renamed) == [("b.py", 1, "reportAttributeAccessIssue")]
    assert places(renamed, in_target=True) == [], "recursion follows"
    assert places(simulate(FILES, "A.m", "rename", new_name="n")) == [
        ("b.py", 4, "reportAttributeAccessIssue")
    ]


def test_signature_changes(simulate):
    assert places(simulate(FILES, "f", "signature", signature="(n, m)")) == [
        ("b.py", 3, "reportCallIssue")
    ]
    for text in ("(x, y)", "(self, x, y)"):
        assert places(simulate(FILES, "A.m", "signature", signature=text)) == [
            ("b.py", 4, "reportCallIssue")
        ]
    assert places(simulate(FILES, "f", "signature", signature="n, m=1, k=2")) == []


def test_return_types(simulate):
    files = {"a.py": "def f() -> int:\n    return 1\n\n\nx: int = f()\n"}
    report = simulate(files, "f", "return_type", return_type="str")
    assert places(report) == [("a.py", 5, "reportAssignmentType")]
    assert places(report, in_target=True) == [("a.py", 2, "reportReturnType")]


def test_removing_an_import(simulate):
    report = simulate(FILES, "a.py", "remove_import", specifier="json")
    assert places(report) == [("a.py", 5, "reportUndefinedVariable")]
    assert report.impact.targets == ("a.py#f",)


def test_nothing_is_written(simulate, write):
    simulate(FILES, "f", "delete")
    root = write({})
    assert {p.name: p.read_text() for p in root.iterdir()} == FILES


@pytest.mark.parametrize(
    ("target", "kind", "argument", "message"),
    [
        ("f", "rename", {"new_name": "class"}, "valid name"),
        ("f", "rename", {"new_name": "a b"}, "valid name"),
        ("f", "signature", {"signature": "(a): evil()\ndef g("}, "valid signature"),
        ("f", "return_type", {"return_type": "int: evil()"}, "valid type"),
        ("A.m", "remove_import", {"specifier": "json"}, "applies to a file"),
        ("a.py", "remove_import", {"specifier": "os"}, "does not import"),
    ],
)
def test_impossible_requests(simulate, target, kind, argument, message):
    with pytest.raises(SimulationError, match=message):
        simulate(FILES, target, kind, **argument)


def test_advice_for_python(scan):
    root = scan(
        {"a.py": "async def f(ids: list[int], n: int = 1) -> int | None: ...\n", "test_b.py": ""}
    ).root
    advice = analyze_symbols(root, ["f"]).tests_advice
    assert advice
    assert [s.title for s in advice.scenarios] == [
        "Call f with an empty `ids`.",
        "Call f with and without `n`.",
        "Cover the case where f returns None.",
        "Cover the case where f raises.",
    ]


@pytest.mark.parametrize(
    "path", ["../a.py", "a/../../b.py", "C:/x.py", "con.py", "a\\b.py", "x./y.py", "/etc/a.py"]
)
def test_names_from_git_cannot_escape(path):
    assert not is_safe(path)
    assert is_safe("src/pkg/__init__.py")
