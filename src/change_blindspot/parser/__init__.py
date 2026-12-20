"""Turns source files into symbols, imports and exports."""

from .bridge import ExtractorInfo, Overlay, check_extractor, extract

__all__ = ["ExtractorInfo", "Overlay", "check_extractor", "extract"]
