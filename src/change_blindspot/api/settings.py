"""Dashboard settings, in a JSON file next to the history. They never hold a credential."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

from pydantic import ValidationError

from ..errors import StorageError
from ..models import AIConfig, Model, RiskConfig, ScanConfig, TraversalLimits


class Settings(Model):
    repository: str | None = None
    recent: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()
    respect_gitignore: bool = True
    limits: TraversalLimits = TraversalLimits()
    critical_paths: tuple[str, ...] = ()
    ai_enabled: bool = False
    """Explanations must be allowed here before anything can be sent."""
    ai: AIConfig = AIConfig()

    @property
    def scan(self) -> ScanConfig:
        return ScanConfig(exclude=self.exclude, respect_gitignore=self.respect_gitignore)

    @property
    def risk(self) -> RiskConfig:
        return RiskConfig(critical_paths=self.critical_paths)


class SettingsFile:
    def __init__(self, directory: Path) -> None:
        self.path = directory / "settings.json"

    def load(self) -> Settings:
        try:
            return Settings.model_validate_json(self.path.read_bytes())
        except FileNotFoundError:
            return Settings()
        except (OSError, ValidationError) as error:
            raise StorageError(
                f"The settings cannot be read. Fix or delete {self.path}."
            ) from error

    def save(self, settings: Settings) -> None:
        """Replace the file in one step, so that a crash cannot leave half of it."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            handle, name = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
            with os.fdopen(handle, "w", encoding="utf-8") as file:
                file.write(settings.model_dump_json(indent=2))
            Path(name).replace(self.path)
        except OSError as error:
            raise StorageError(f"The settings cannot be written to {self.path}.") from error
