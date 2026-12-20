"""Errors the engine raises on purpose. Anything else is a bug."""


class BlindspotError(Exception):
    """Base class. The message is safe to show to a user."""


class RepositoryPathError(BlindspotError):
    """The repository path is missing, not a directory, or too broad to scan."""


class ScanLimitError(BlindspotError):
    """The repository exceeds a configured limit."""


class ExtractorError(BlindspotError):
    """The TypeScript extractor is unavailable, crashed, timed out or returned invalid data."""


class GitHistoryError(BlindspotError):
    """The directory is not a Git repository, or a version does not exist."""


class SimulationError(BlindspotError):
    """The hypothetical change makes no sense for this symbol."""


class StorageError(BlindspotError):
    """The history file cannot be read or written."""


class AnalysisNotFoundError(BlindspotError):
    """No stored analysis has this identifier."""


class SymbolNotFoundError(BlindspotError):
    """No symbol or file matches the query."""


class AmbiguousSymbolError(BlindspotError):
    """Several symbols match the query. ``candidates`` holds their identifiers."""

    def __init__(self, query: str, candidates: list[str]) -> None:
        self.candidates = candidates
        shown = "\n".join(f"  {c}" for c in candidates[:20])
        more = f"\n  ... {len(candidates) - 20} more" if len(candidates) > 20 else ""
        super().__init__(f"{query!r} matches {len(candidates)} symbols:\n{shown}{more}")
