"""Where the files of a version come from: the disk, or a Git commit."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Entry:
    name: str
    is_directory: bool
    is_link: bool = False


class FileTree(Protocol):
    """A read-only tree. Paths are relative and use ``/``; ``""`` is the root."""

    def entries(self, directory: str) -> list[Entry]: ...

    def size(self, path: str) -> int: ...

    def read(self, path: str) -> bytes: ...


class WorkingTree:
    def __init__(self, root: Path) -> None:
        self.root = root

    def entries(self, directory: str) -> list[Entry]:
        with os.scandir(self.root / directory) as found:
            return [
                Entry(e.name, e.is_dir(follow_symlinks=False), e.is_symlink() or e.is_junction())
                for e in found
            ]

    def size(self, path: str) -> int:
        return (self.root / path).stat().st_size

    def read(self, path: str) -> bytes:
        return (self.root / path).read_bytes()


def decode(content: bytes) -> str:
    """Decode a source file the way compilers do: UTF-8 unless a byte order mark says otherwise."""
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16", "replace")
    return content.decode("utf-8-sig", "replace")
