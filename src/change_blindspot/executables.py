"""Finds the programs the engine starts: Node.js and Git."""

from __future__ import annotations

import os
import shutil
from pathlib import Path


def find_executable(name: str, variable: str, repository: Path | None) -> str | None:
    """Return the path of a program, from ``variable`` or PATH.

    Raises ``PermissionError`` for a program stored in the repository: on Windows the current
    directory may be searched first, and a planted binary must never run.
    """
    found = os.environ.get(variable) or shutil.which(name)
    if not found:
        return None
    path = Path(found).resolve()
    if repository and path.is_relative_to(repository):
        raise PermissionError(f"Refusing to run {name} from the repository: {path}")
    return str(path)
