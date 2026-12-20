from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from change_blindspot.cache import cache
from change_blindspot.engine import scan_repository
from change_blindspot.i18n import set_language
from change_blindspot.models import ScanConfig, ScanResult

FIXTURES = Path(__file__).parent / "fixtures"
Write = Callable[[dict[str, str]], Path]


@pytest.fixture(autouse=True)
def private_store(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch):
    """Never touch the real history of whoever runs the tests."""
    monkeypatch.setenv("BLINDSPOT_DATA", str(tmp_path_factory.mktemp("data")))
    monkeypatch.setenv("BLINDSPOT_LANG", "en")
    set_language("en")
    yield
    cache.store = None


@pytest.fixture
def write(tmp_path: Path) -> Write:
    """Create a repository from a mapping of paths to contents."""

    def build(files: dict[str, str]) -> Path:
        root = tmp_path / "repo"
        root.mkdir(exist_ok=True)
        for path, content in files.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, "utf-8", newline="\n")
        return root

    return build


@pytest.fixture
def scan(write: Write) -> Callable[..., ScanResult]:
    def run(files: dict[str, str], **config: object) -> ScanResult:
        return scan_repository(write(files), ScanConfig.model_validate(config))

    return run


@pytest.fixture(scope="session")
def sample() -> ScanResult:
    return scan_repository(FIXTURES / "sample-shop")


@pytest.fixture
def expected() -> Callable[[str], list[str]]:
    def read(name: str) -> list[str]:
        lines = (FIXTURES / "expected" / name).read_text("utf-8").splitlines()
        return [line for line in lines if line and not line.startswith("#")]

    return read
