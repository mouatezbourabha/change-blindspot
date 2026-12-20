from __future__ import annotations

import pytest

from change_blindspot import cli
from change_blindspot.errors import AmbiguousSymbolError, SymbolNotFoundError
from change_blindspot.graph import DependencyGraph
from change_blindspot.models import Direction, Relation, Status, Traversal, TraversalLimits


def found(traversal: Traversal) -> dict[str, int]:
    return {r.id: r.depth for r in traversal.reached}


@pytest.fixture
def shop(sample) -> DependencyGraph:
    return DependencyGraph(sample)


@pytest.fixture
def chain(scan) -> DependencyGraph:
    source = "export function f0() {}\n"
    source += "".join(f"export function f{i}() {{ f{i - 1}(); }}\n" for i in range(1, 6))
    return DependencyGraph(scan({"a.ts": source}))


def test_incoming_dependencies_with_their_evidence(shop):
    result = shop.traverse("computeTax")
    assert found(result) == {
        "src/pricing/total.ts": 1,
        "src/pricing/total.ts#calculateTotal": 1,
        "src/services/checkout.ts#CheckoutService.checkout": 2,
        "tests/total.test.ts#test:adds tax": 2,
        "tests/total.test.ts#test:applies the VIP discount before tax": 2,
        "tests/checkout.test.ts#test:marks the order as paid": 3,
    }
    last = result.reached[-1]
    assert [(d.source.split("#")[1], d.file, d.lines) for d in last.path] == [
        ("calculateTotal", "src/pricing/total.ts", (11,)),
        ("CheckoutService.checkout", "src/services/checkout.ts", (15,)),
        ("test:marks the order as paid", "tests/checkout.test.ts", (9,)),
    ]


def test_outgoing_dependencies(shop):
    result = shop.traverse("calculateTotal", Direction.OUTGOING)
    assert found(result)["src/pricing/tax.ts#round"] == 2
    assert all(
        a.target == b.source
        for r in result.reached
        for a, b in zip(r.path, r.path[1:], strict=False)
    )


def test_calls_through_an_interface_are_potential(shop):
    (checkout, test) = shop.traverse("MemoryRepository.save").reached
    assert checkout.id.endswith("CheckoutService.checkout")
    assert checkout.status is test.status is Status.POTENTIAL
    assert checkout.path[0].detection == "dispatch"


def test_a_confirmed_chain_wins_over_a_shorter_potential_one(scan):
    graph = DependencyGraph(
        scan(
            {
                "a.ts": "interface I { m(): void }\nclass A implements I { m() {} }\n"
                "function direct(a: A) { a.m(); }\n"
                "function both(i: I, a: A) { i.m(); direct(a); }\n"
            }
        )
    )
    both = next(r for r in graph.traverse("A.m").reached if r.id == "a.ts#both")
    assert (both.status, both.depth) == (Status.CONFIRMED, 2)


def test_uses_of_a_class_include_uses_of_its_members(shop):
    assert "src/services/checkout.ts#CheckoutService.checkout" in found(shop.traverse("order.ts"))
    result = shop.traverse("MemoryRepository")
    assert found(result)["tests/checkout.test.ts#test:marks the order as paid"] == 1


def test_limits_are_reported(chain):
    assert found(chain.traverse("f0")) == {f"a.ts#f{i}": i for i in range(1, 6)}
    assert not chain.traverse("f0").truncated
    assert not chain.traverse("f0", limits=TraversalLimits(max_depth=5)).truncated
    shallow = chain.traverse("f0", limits=TraversalLimits(max_depth=2))
    assert (list(found(shallow).values()), shallow.truncated) == ([1, 2], True)
    few = chain.traverse("f0", limits=TraversalLimits(max_results=3))
    assert (len(few.reached), few.truncated) == (3, True)


def test_recursion_terminates(scan):
    graph = DependencyGraph(
        scan({"a.ts": "function a() { b(); a(); }\nfunction b() { a(); }\nfunction c() { a(); }\n"})
    )
    assert found(graph.traverse("a")) == {"a.ts#b": 1, "a.ts#c": 1}


def test_paths(shop, chain):
    (first, *_) = shop.paths("checkout", "round")
    assert [d.target.split("#")[1] for d in first] == ["calculateTotal", "computeTax", "round"]
    assert chain.paths("f0", "f3") == []
    assert len(chain.paths("f3", "f0")) == 1


def test_import_cycles(scan, shop):
    (cycle,) = shop.cycles()
    assert cycle.files == ("src/domain/customer.ts", "src/domain/order.ts")
    assert [d.lines for d in cycle.example] == [(2,), (1,)]

    graph = DependencyGraph(
        scan({"a.ts": "import './b';", "b.ts": "import type { X } from './a';\nexport {};"})
    )
    assert graph.cycles() == []
    assert len(graph.cycles(include_type_only=True)) == 1


def test_symbol_lookup(shop):
    expected = "src/domain/order.ts#Order.markPaid"
    for query in (expected, "Order.markPaid", "markPaid", "order.ts#Order.markPaid"):
        assert shop.resolve(query) == expected
    assert shop.resolve("order.ts") == shop.resolve("src\\domain\\order.ts")
    assert shop.resolve("clamp") == "src/pricing/discount.ts#applyDiscount>clamp"
    with pytest.raises(AmbiguousSymbolError) as error:
        shop.resolve("save")
    assert len(error.value.candidates) == 2
    with pytest.raises(SymbolNotFoundError, match="calculateTotal"):
        shop.resolve("calculTotal")
    with pytest.raises(SymbolNotFoundError):
        shop.resolve("")


def test_possible_callers_are_kept_apart(scan):
    graph = DependencyGraph(
        scan({"a.ts": "class A { save() {} }\nfunction f(x: any) { x.save(); }\n"})
    )
    assert graph.traverse("A.save").reached == ()
    assert [c.source for c in graph.possible_callers("a.ts#A.save")] == ["a.ts#f"]


def test_every_edge_carries_evidence(shop, sample):
    lengths = {f.path: f.lines for f in sample.files}
    for d in shop.dependencies():
        assert d.source in shop.files or d.source in shop.symbols
        assert d.target in shop.files or d.target in shop.symbols
        assert d.lines
        assert all(1 <= line <= lengths[d.file] for line in d.lines)
    assert {d.relation for d in shop.dependencies()} >= {Relation.CONTAINS, Relation.CALLS}


def test_commands(sample, capsys):
    assert cli.main(["deps", sample.root, "computeTax", "--direction", "both"]) == 0
    shown = capsys.readouterr().out
    assert "src/pricing/total.ts:11" in shown
    assert "Uses: src/pricing/tax.ts#computeTax (2)" in shown
    assert cli.main(["cycles", sample.root]) == 0
    assert "Import cycles (1)" in capsys.readouterr().out
    assert cli.main(["deps", sample.root, "save"]) == 1


def test_a_function_depends_on_what_it_declares(scan):
    graph = DependencyGraph(
        scan(
            {
                "a.ts": "type T = 1;\nit('checks', () => { type Actual = T; });\n"
                "class A { m() {} }\nfunction f() { class L { m() { new A(); } } }\n"
            }
        )
    )
    assert found(graph.traverse("T")) == {"a.ts#test:checks>Actual": 1, "a.ts#test:checks": 2}
    # A class does not depend on its members.
    assert found(graph.traverse("a.ts#A")) == {"a.ts#f>L.m": 1}
