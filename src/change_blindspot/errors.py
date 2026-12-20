"""Errors the engine raises on purpose. Anything else is a bug."""


class BlindspotError(Exception):
    """Base class. The message is safe to show to a user."""


class RepositoryPathError(BlindspotError):
    """The repository path is missing, not a directory, or too broad to scan."""


class ScanLimitError(BlindspotError):
    """The repository exceeds a configured limit."""


class ExtractorError(BlindspotError):
    """The TypeScript extractor is unavailable, crashed, timed out or returned invalid data."""
