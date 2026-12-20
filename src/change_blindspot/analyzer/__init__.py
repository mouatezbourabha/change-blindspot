"""Compares versions and follows the consequences of a change."""

from .changes import compare
from .impact import analyze

__all__ = ["analyze", "compare"]
