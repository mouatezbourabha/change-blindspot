"""Real Git repositories, built for each test from the sample."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from change_blindspot import cli
from change_blindspot.engine import analyze_changes, analyze_symbols, compare_versions
from change_blindspot.errors import GitHistoryError
from change_blindspot.models import ChangeKind, ImpactReport

SAMPLE = Path(__file__).parent.parent / "fixtures" / "sample-shop"


class Shop:
    def __init__(self, root: Path) -> None:
        self.root = root

    def git(self, *arguments: str) -> str:
        identity = ["-c", "user.name=test", "-c", "user.email=test@example.com"]
        options = ["-c", "commit.gpgsign=false", "-c", "core.autocrlf=false"]
        return subprocess.run(
            ["git", *identity, *options, *arguments],
            cwd=self.root,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()

    def commit(self, message: str = "change") -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def edit(self, path: str, old: str, new: str) -> None:
        file = self.root / path
        text = file.read_text("utf-8")
        assert text.count(old) >= 1
        file.write_text(text.replace(old, new), "utf-8", newline="\n")


@pytest.fixture
def shop(tmp_path: Path) -> Shop:
    root = Path(shutil.copytree(SAMPLE, tmp_path / "shop"))
    shop = Shop(root)
    shop.git("init", "-q", "-b", "main")
    shop.commit("first")
    return shop


def names(ids) -> set[str]:
    return {i.split("#")[-1] for i in ids}


def affected(report: ImpactReport) -> dict[str, int]:
    return {a.id.split("#")[-1]: a.depth for a in report.affected}


def test_nothing_changed(shop):
    report = analyze_changes(shop.root)
    assert report.changes is not None
    assert (report.changes.files, report.affected, report.targets) == ((), (), ())


def test_a_signature_change_in_the_working_tree(shop):
    shop.edit("src/pricing/tax.ts", "rate: number = TAX_RATE", "rate: number")
    report = analyze_changes(shop.root)
    (change,) = report.changes.symbols
    assert change.details == ("parameter rate became required",)
    assert change.incompatible
    assert affected(report) == {
        "src/pricing/total.ts": 1,
        "calculateTotal": 1,
        "CheckoutService.checkout": 2,
        "test:adds tax": 2,
        "test:applies the VIP discount before tax": 2,
        "test:marks the order as paid": 3,
    }
    assert names(report.tests) == {
        "test:adds tax",
        "test:applies the VIP discount before tax",
        "test:marks the order as paid",
    }
    assert report.affected[-1].explanation == (
        'test "marks the order as paid" calls CheckoutService.checkout '
        "(tests/checkout.test.ts:9), which calls calculateTotal "
        "(src/services/checkout.ts:15), which calls computeTax (src/pricing/total.ts:11)"
    )
    assert report.broken_uses == ()


def test_a_removed_function_still_in_use(shop):
    shop.edit(
        "src/legacy/format.js",
        "export function formatPrice(amount) {\n  return `${amount.toFixed(2)} EUR`;\n}\n",
        "",
    )
    report = analyze_changes(shop.root)
    removed = next(c for c in report.changes.symbols if c.kind is ChangeKind.REMOVED)
    assert removed.id == "src/legacy/format.js#formatPrice"
    assert [(b.source, b.relation.value, b.lines) for b in report.broken_uses] == [
        ("src/legacy/format.js#formatters", "references", (10,)),
        ("src/services/checkout.ts", "imports", (4,)),
        ("src/services/checkout.ts#CheckoutService.checkout", "calls", (18,)),
    ]
    checkout = next(a for a in report.affected if a.id.endswith("checkout"))
    assert checkout.from_base
    assert checkout.explanation.startswith("In the old version, ")


def test_a_complete_rename_breaks_nothing(shop):
    shop.edit("src/pricing/tax.ts", "computeTax", "taxFor")
    shop.edit("src/pricing/total.ts", "computeTax", "taxFor")
    report = analyze_changes(shop.root)
    renamed = next(c for c in report.changes.symbols if c.kind is ChangeKind.RENAMED)
    assert renamed.previous_id == "src/pricing/tax.ts#computeTax"
    assert report.broken_uses == ()
    assert "CheckoutService.checkout" in affected(report)


def test_an_implementation_behind_an_interface(shop):
    shop.edit("src/repositories/memory.ts", "this.#items.set(item.id, item);", "")
    report = analyze_changes(shop.root)
    assert report.stats.potential == len(report.affected) == 2
    assert "may call, through a base type, MemoryRepository.save" in report.affected[0].explanation


def test_comments_affect_nothing(shop):
    shop.edit("src/pricing/tax.ts", "return round", "// Cents.\n  return round")
    report = analyze_changes(shop.root)
    assert report.changes.files[0].cosmetic
    assert report.affected == ()


def test_untracked_files_are_part_of_the_working_tree(shop):
    (shop.root / "src/new.ts").write_text("export const fresh = () => 1;\n")
    (change,) = compare_versions(shop.root).changes.symbols
    assert (change.id, change.kind) == ("src/new.ts#fresh", ChangeKind.ADDED)


def test_commits_and_branches(shop):
    first = shop.git("rev-parse", "HEAD")
    shop.git("checkout", "-q", "-b", "feature")
    shop.edit("src/pricing/tax.ts", "* 100) / 100", "* 1000) / 1000")
    shop.commit()
    shop.git("checkout", "-q", "main")
    shop.edit("src/pricing/total.ts", "reduce(", "reduce<number>(")
    shop.commit()

    changes = compare_versions(shop.root, "main", "feature").changes
    assert names(c.id for c in changes.symbols) == {"round", "subtotal"}
    changes = compare_versions(shop.root, "main", "feature", from_merge_base=True).changes
    assert names(c.id for c in changes.symbols) == {"round"}
    assert changes.base.commit == first

    # Reading versions leaves the checkout alone, dirty files included.
    shop.edit("src/pricing/tax.ts", "0.2", "0.3")
    before = {p: p.read_bytes() for p in shop.root.rglob("*") if p.is_file()}
    report = analyze_changes(shop.root, first, "feature")
    assert names(report.targets) == {"round"}
    assert before == {p: p.read_bytes() for p in shop.root.rglob("*") if p.is_file()}


def test_a_commit_is_scanned_like_the_same_files_on_disk(shop):
    comparison = compare_versions(shop.root, "HEAD", None)
    assert comparison.before == comparison.after
    shop.edit("src/pricing/tax.ts", "0.2", "0.3")
    shop.commit()
    comparison = compare_versions(shop.root, "HEAD~1", "HEAD")
    from_disk = compare_versions(shop.root, "HEAD").after
    assert comparison.after == from_disk


def test_a_subdirectory_of_a_repository(shop):
    shop.edit("src/pricing/tax.ts", "0.2", "0.3")
    changes = compare_versions(shop.root / "src").changes
    assert [c.id for c in changes.symbols] == ["pricing/tax.ts#TAX_RATE"]


def test_configuration_changes_are_flagged(shop):
    shop.edit("tsconfig.json", '"strict": true', '"strict": false')
    report = analyze_changes(shop.root)
    assert report.changes.configuration == ("tsconfig.json",)
    assert "configuration_changed" in {w.code for w in report.warnings}


def test_programs_configured_by_the_repository_do_not_run(shop, tmp_path):
    marker = tmp_path / "executed"
    command = f"touch '{marker.as_posix()}'; cat"
    for key in (
        "core.fsmonitor",
        "diff.evil.textconv",
        "diff.evil.command",
        "filter.evil.clean",
        "filter.evil.smudge",
        "core.pager",
    ):
        shop.git("config", key, command)
    hook = shop.root / ".git/hooks/post-index-change"
    hook.write_text(f"#!/bin/sh\n{command}\n")
    (shop.root / ".gitattributes").write_text("*.ts diff=evil filter=evil\n")
    shop.edit("src/pricing/tax.ts", "0.2", "0.3")
    analyze_changes(shop.root)
    assert not marker.exists()
    subprocess.run(["git", "diff"], cwd=shop.root, capture_output=True, check=False)
    assert marker.exists(), "the trap itself does not work"


def test_secrets_of_a_commit_are_not_read(shop):
    (shop.root / "src/secrets.json").write_text('{"hunter2": 1}')
    (shop.root / "src/secrets.ts").write_text("export const token: { hunter2: 1 } = null!;")
    (shop.root / "src/a.ts").write_text(
        "import { token } from './secrets';\nconst a = () => token;"
    )
    shop.commit()
    shop.edit("src/a.ts", "const a", "export const a")
    comparison = compare_versions(shop.root)
    (found,) = [i for i in comparison.before.imports if i.file == "src/a.ts"]
    assert found.status == "excluded"
    assert "hunter2" not in comparison.before.model_dump_json()


@pytest.mark.parametrize("ref", ["nope", "--output=x", "-h", "", "HEAD:src", "a\nb"])
def test_invalid_versions(shop, ref):
    with pytest.raises(GitHistoryError):
        compare_versions(shop.root, ref)
    assert not (shop.root / "x").exists()


def test_not_a_repository(tmp_path):
    (tmp_path / "a.ts").write_text("")
    with pytest.raises(GitHistoryError, match="Not a Git repository"):
        compare_versions(tmp_path)


def test_symbols_without_git(sample):
    report = analyze_symbols(sample.root, ["Order"])
    assert report.changes is None
    assert report.targets == ("src/domain/order.ts#Order",)
    assert report.stats.direct >= 5
    assert analyze_symbols(sample.root, ["Order"]).analysis_id == report.analysis_id
    assert analyze_symbols(sample.root, ["Customer"]).analysis_id != report.analysis_id


def test_commands(shop, capsys):
    shop.edit("src/pricing/tax.ts", "rate: number = TAX_RATE", "rate: number")
    assert cli.main(["diff", str(shop.root)]) == 0
    assert "parameter rate became required" in capsys.readouterr().out
    assert cli.main(["impact", str(shop.root)]) == 0
    shown = capsys.readouterr().out
    assert "Tests to run (3)" in shown
    assert cli.main(["impact", str(shop.root), "round", "--json", "-"]) == 0
    assert json.loads(capsys.readouterr().out)["targets"] == ["src/pricing/tax.ts#round"]
    assert cli.main(["impact", str(shop.root), "round", "--base", "HEAD"]) == 1


@pytest.fixture
def python_shop(tmp_path: Path) -> Shop:
    root = Path(shutil.copytree(SAMPLE.parent / "sample-shop-py", tmp_path / "py"))
    shop = Shop(root)
    shop.git("init", "-q", "-b", "main")
    shop.commit("first")
    return shop


def test_python_in_the_working_tree(python_shop):
    python_shop.edit("shop/pricing/tax.py", "rate: float = RATE", "rate: float")
    report = analyze_changes(python_shop.root)
    (change,) = report.changes.symbols
    assert change.details == ("parameter rate became required",)
    assert change.after == "(amount: float, rate: float) -> float"
    assert names(report.tests) == {"test:test_total", "test:TestStatus > test_paid"}


def test_python_between_commits(python_shop):
    """Types come from the files of each commit, not from those on disk."""
    python_shop.edit("shop/checkout.py", "order.mark_paid()", "order.settle()")
    python_shop.edit("shop/orders.py", "def mark_paid", "def settle")
    python_shop.commit()
    python_shop.git("rm", "-q", "shop/checkout.py")
    python_shop.commit()
    comparison = compare_versions(python_shop.root, "HEAD~2", "HEAD~1")
    uses = {
        (d.source, d.target)
        for scan in (comparison.before, comparison.after)
        for d in scan.dependencies
        if d.relation == "calls" and d.target.startswith("shop/orders.py#Order.")
    }
    run = "shop/checkout.py#Checkout.run"
    assert uses == {(run, "shop/orders.py#Order.mark_paid"), (run, "shop/orders.py#Order.settle")}
    report = analyze_changes(python_shop.root, "HEAD~2", "HEAD~1")
    assert report.broken_uses == ()
