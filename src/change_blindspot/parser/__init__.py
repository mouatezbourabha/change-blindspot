"""Turns source files into symbols, imports and exports."""

from .bridge import ExtractorInfo, check_extractor, extract

__all__ = ["ExtractorInfo", "check_extractor", "extract"]
