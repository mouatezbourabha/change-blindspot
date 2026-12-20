from __future__ import annotations

import sqlite3

import pytest

from change_blindspot.cache import cache
from change_blindspot.engine import analyze_symbols, scan_repository
from change_blindspot.errors import AnalysisNotFoundError, StorageError
from change_blindspot.parser import bridge
from change_blindspot.storage import Store


@pytest.fixture
def store(tmp_path) -> Store:
    return Store(tmp_path / "data")


@pytest.fixture
def scans(monkeypatch) -> list[int]:
    """Counts the real extractions."""
    from change_blindspot import engine

    count: list[int] = []

    def counted(*args, **kwargs):
        count.append(1)
        return bridge.extract(*args, **kwargs)

    monkeypatch.setattr(engine, "extract", counted)
    cache.clear()
    return count


def test_analyses_are_kept_per_repository(store, sample):
    report = analyze_symbols(sample.root, ["computeTax"])
    id = store.save(report)
    assert store.load(id, sample.root).report == report
    with pytest.raises(AnalysisNotFoundError):
        store.load(id, "elsewhere")
    with pytest.raises(AnalysisNotFoundError):
        store.load("000000000000", sample.root)


def test_old_analyses_are_dropped(store, sample, monkeypatch):
    monkeypatch.setattr("change_blindspot.storage.store.MAX_ANALYSES", 1)
    first = store.save(analyze_symbols(sample.root, ["computeTax"]))
    second = store.save(analyze_symbols(sample.root, ["round"]))
    assert store.load(second, sample.root)
    with pytest.raises(AnalysisNotFoundError):
        store.load(first, sample.root)


def test_a_damaged_history_is_explained(tmp_path):
    (tmp_path / "history.sqlite3").write_text("not a database, but long enough to be noticed" * 50)
    with pytest.raises(StorageError, match="history"):
        Store(tmp_path)


def test_an_entry_from_another_version_is_ignored(store, sample):
    id = store.save(analyze_symbols(sample.root, ["computeTax"]))
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE analyses SET report = ?", (b"garbage",))
    db.close()
    with pytest.raises(AnalysisNotFoundError):
        store.load(id, sample.root)


def test_unchanged_repositories_are_scanned_once(write, scans, store):
    root = write({"a.ts": "function a() {}"})
    cache.store = store
    first = scan_repository(root)
    assert scan_repository(root) is first
    assert len(scans) == 1
    cache.clear()  # As if the program had restarted.
    assert scan_repository(root) == first
    assert len(scans) == 1


@pytest.mark.parametrize(
    "change",
    [
        {"a.ts": "import './b';\nfunction z() {}"},
        {"b.ts": ""},
        {"tsconfig.json": '{"compilerOptions": {"strict": true}}'},
        {"types.d.ts": "declare const x: 1;"},
        {"style.css": ""},
        {"package.json": '{"dependencies": {"x": "1"}}'},
        {"node_modules/.package-lock.json": "{}"},
        {".gitignore": "c.ts"},
    ],
)
def test_anything_that_matters_causes_a_new_scan(write, scans, change):
    files = {"a.ts": "import './b';\nimport './style.css';", "c.ts": "", "node_modules/x/y.js": ""}
    root = write(files)
    scan_repository(root)
    scan_repository(write(change))
    assert len(scans) == 2
