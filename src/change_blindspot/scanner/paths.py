"""Repository path validation."""

from __future__ import annotations

from pathlib import Path

from ..errors import RepositoryPathError


def resolve_repository(path: str | Path) -> Path:
    """Return the real, absolute repository root, or raise ``RepositoryPathError``."""
    text = str(path)
    if not text.strip() or "\0" in text:
        raise RepositoryPathError("The repository path is empty or invalid.")
    try:
        root = Path(text).expanduser().resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise RepositoryPathError(f"Repository not found: {text}") from error
    if not root.is_dir():
        raise RepositoryPathError(f"Not a directory: {root}")
    if root == Path(root.anchor) or root == Path.home().resolve():
        raise RepositoryPathError(f"Refusing to scan {root}: choose a project directory.")
    return root
