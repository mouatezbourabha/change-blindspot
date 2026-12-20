"""Finds the source files worth analysing, without reading anything it should not."""

from .discovery import Discovery, discover, is_secret_name
from .paths import resolve_repository
from .tree import FileTree, WorkingTree

__all__ = [
    "Discovery",
    "FileTree",
    "WorkingTree",
    "discover",
    "is_secret_name",
    "resolve_repository",
]
