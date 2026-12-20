"""Gives Pyright a version that is not on disk, such as a commit.

Pyright only reads directories. The Python files of the version are written to a private temporary
one, deleted afterwards. Names come from Git, hence from anyone: those that could lead elsewhere are
left out.
"""

from __future__ import annotations

import re
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

UNSAFE_PART = re.compile(
    r"^\.{0,2}$|[<>:\"|?*\\\\\x00-\x1f]|[. ]$|^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", re.IGNORECASE
)


def is_safe(path: str) -> bool:
    return not any(UNSAFE_PART.search(part) for part in path.split("/"))


@contextmanager
def materialize(texts: dict[str, str]) -> Generator[Path]:
    with tempfile.TemporaryDirectory(prefix="blindspot-", ignore_cleanup_errors=True) as name:
        root = Path(name).resolve()
        for path, text in texts.items():
            if path.endswith(".py") and is_safe(path):
                target = root / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(text, "utf-8", errors="replace", newline="\n")
        yield root
