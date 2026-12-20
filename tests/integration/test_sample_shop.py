"""The sample repository must match expectations written by hand."""

from __future__ import annotations

import shutil
from pathlib import Path

from change_blindspot import cli
from change_blindspot.cache import cache
from change_blindspot.engine import scan_repository, simulate_change
from change_blindspot.models import (
    Import,
    Parameter,
    Scenario,
    ScenarioKind,
    Symbol,
    SymbolKind,
    TypeSource,
)

FIXTURES = Path(__file__).parent.parent / "fixtures"
CALLABLE = {
    SymbolKind.FUNCTION,
    SymbolKind.METHOD,
    SymbolKind.CONSTRUCTOR,
    SymbolKind.GETTER,
    SymbolKind.SETTER,
}


def render_parameter(p: Parameter) -> str:
    name = ("..." if p.rest else "") + p.name + ("?" if p.optional else "")
    return name + (f": {p.type}" if p.type else "") + ("=" if p.has_default else "")


def render_symbol(s: Symbol) -> str:
    parts = [f"{s.kind} {s.id} {s.start_line}-{s.end_line}"]
    if s.kind in CALLABLE:
        signature = f"({', '.join(map(render_parameter, s.parameters))})"
        if s.return_type:
            arrow = "->" if s.return_type_source is TypeSource.DECLARED else "~>"
            signature += f" {arrow} {s.return_type}"
        parts.append(signature)
    if s.exported:
        parts.append(f"exported as {', '.join(s.export_names)}")
    if s.extends:
        parts.append(f"extends {', '.join(s.extends)}")
    if s.implements:
        parts.append(f"implements {', '.join(s.implements)}")
    if s.overloads:
        parts.append(f"overloads {s.overloads}")
    for flag in ("abstract", "async", "static", "local"):
        if getattr(s, f"is_{flag}"):
            parts.append(flag)
    return " | ".join(parts)


def render_import(i: Import) -> str:
    names = ", ".join(
        ("type " if n.type_only else "")
        + (n.imported if n.imported == n.local else f"{n.imported} as {n.local}")
        for n in i.names
    )
    detail = i.target or i.reason
    status = f"{i.status} {detail}" if detail else i.status
    return f"{i.file}:{i.line} {i.kind} {i.specifier or '?'} -> {status} {{{names}}}"


def test_symbols(sample, expected):
    assert [render_symbol(s) for s in sample.symbols] == expected("sample-shop.symbols.txt")


def test_imports(sample, expected):
    assert [render_import(i) for i in sample.imports] == expected("sample-shop.imports.txt")


def test_dependencies(sample, expected):
    rendered = [
        f"{d.source} {d.relation} {d.target} @ {','.join(map(str, d.lines))}"
        for d in sample.dependencies
    ]
    assert rendered == expected("sample-shop.dependencies.txt")


def test_python_shop(expected):
    """The same shop in Python: symbols, then dependencies, reviewed against the sources."""
    scan = scan_repository(FIXTURES / "sample-shop-py")
    rendered = [render_symbol(s) for s in scan.symbols]
    rendered += [
        f"{d.source} {d.relation} {d.target} @ {','.join(map(str, d.lines))}"
        for d in scan.dependencies
    ]
    assert rendered == expected("sample-shop-py.txt")
    assert [(c.source, c.name, c.reason) for c in scan.unresolved_calls] == [
        ("shop/checkout.py#plugin", "save", "untyped_receiver")
    ]
    assert [i.reason for i in scan.unresolved_imports] == ["computed_specifier"]


def test_unresolved_calls(sample):
    assert [(c.source, c.name, c.reason, c.line) for c in sample.unresolved_calls] == [
        ("src/legacy/format.js#formatters.upper", "toUpperCase", "untyped_receiver", 12),
        ("src/plugins/loader.ts#loadPlugin", "register", "untyped_receiver", 5),
    ]


def test_symbol_ids_are_unique_and_parents_exist(sample):
    ids = [s.id for s in sample.symbols]
    assert len(ids) == len(set(ids))
    assert all(s.parent_id in ids for s in sample.symbols if s.parent_id)


def test_two_scans_of_the_same_content_are_identical(sample, tmp_path):
    cache.clear()
    assert scan_repository(sample.root) == sample
    copy = shutil.copytree(sample.root, tmp_path / "copy")
    assert scan_repository(copy).fingerprint == sample.fingerprint


def test_absolute_paths_stay_out_of_the_results(sample):
    text = sample.model_copy(update={"root": ""}).model_dump_json()
    assert "change-blindspot" not in text


def test_a_return_type_change_that_the_compiler_does_not_fully_catch(sample):
    """``save`` becomes asynchronous: its implementation is rejected, its caller is not."""
    scenario = Scenario(
        kind=ScenarioKind.RETURN_TYPE, target="Repository.save", return_type="Promise<void>"
    )
    report = simulate_change(sample.root, scenario)
    assert [(e.symbol, e.line, e.code) for e in report.errors] == [
        ("src/repositories/memory.ts#MemoryRepository.save", 7, "TS2416"),
        ("tests/checkout.test.ts#test:marks the order as paid", 9, "TS2345"),
    ]
    (missed,) = report.unflagged_uses
    assert (missed.source, missed.lines) == (
        "src/services/checkout.ts#CheckoutService.checkout",
        (17,),
    )


def test_simulate_command(sample, capsys):
    assert cli.main(["simulate", sample.root, "computeTax", "--rename", "taxFor"]) == 0
    shown = capsys.readouterr().out
    assert "src/pricing/total.ts:3" in shown
    assert "heuristic, not a probability" in shown
    assert cli.main(["simulate", sample.root, "computeTax", "--rename", "not valid"]) == 1
    assert "not a valid name" in capsys.readouterr().err
