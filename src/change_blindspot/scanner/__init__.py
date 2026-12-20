"""Finds the source files worth analysing, without reading anything it should not."""

from .discovery import Discovery, discover
from .paths import resolve_repository

__all__ = ["Discovery", "discover", "resolve_repository"]
