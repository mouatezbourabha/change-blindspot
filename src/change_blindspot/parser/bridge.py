"""Runs the Node.js extractor and validates what it returns.

Node.js runs under its permission model: it can read the repository and the extractor,
and can neither write files nor start processes.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from ..errors import ExtractorError, SimulationError
from ..executables import find_executable
from ..models import (
    Dependency,
    Export,
    Import,
    Model,
    ParseError,
    ScanWarning,
    Symbol,
    UnresolvedCall,
)

EXTRACTOR_DIR = Path(__file__).resolve().parent / "extractor"
MINIMUM_NODE = (22, 13)
NODE_VARIABLE = "BLINDSPOT_NODE"
# Enough to start Node.js. NODE_OPTIONS is left out on purpose: it can load code.
PASSED_VARIABLES = frozenset({"PATH", "SYSTEMROOT", "TEMP", "TMP", "TMPDIR"})


@dataclass(frozen=True)
class Overlay:
    """Files to analyse instead of those on disk. ``node_modules`` still comes from the disk."""

    texts: dict[str, str]
    others: list[str]
    """Files that exist and must not be read."""


class ExtractedFile(Model):
    path: str
    tsconfig: str | None
    code_hash: str
    parse_errors: tuple[ParseError, ...]
    symbols: tuple[Symbol, ...]
    exports: tuple[Export, ...]
    imports: tuple[Import, ...]
    dependencies: tuple[Dependency, ...]
    unresolved_calls: tuple[UnresolvedCall, ...]


class Extraction(Model):
    typescript: str
    files: tuple[ExtractedFile, ...]
    warnings: tuple[ScanWarning, ...]


class TypeErrorFound(Model):
    file: str
    line: int
    code: str
    message: str


class TypeCheck(Model):
    errors: tuple[TypeErrorFound, ...]
    baseline_errors: int
    files_checked: int
    valid_syntax: bool


@dataclass(frozen=True)
class ExtractorInfo:
    node: str
    node_version: str
    typescript_version: str


def find_node(repository: Path | None) -> str:
    try:
        node = find_executable("node", NODE_VARIABLE, repository)
    except PermissionError as error:
        raise ExtractorError(str(error)) from error
    if not node:
        raise ExtractorError(
            f"Node.js was not found. Install version 22.13 or later, or set {NODE_VARIABLE}."
        )
    return node


def node_environment() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k.upper() in PASSED_VARIABLES}


def check_extractor(repository: Path | None = None) -> ExtractorInfo:
    """Check that Node.js and the TypeScript compiler are usable."""
    node = find_node(repository)
    try:
        version = subprocess.run(  # noqa: S603
            [node, "--version"],
            capture_output=True,
            text=True,
            timeout=30,
            check=True,
            env=node_environment(),
            cwd=EXTRACTOR_DIR,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError) as error:
        raise ExtractorError(f"Node.js could not be started: {node}") from error
    match = re.match(r"v(\d+)\.(\d+)", version)
    if not match or (int(match[1]), int(match[2])) < MINIMUM_NODE:
        raise ExtractorError(f"Node.js 22.13 or later is required, found {version or 'nothing'}.")
    manifest = EXTRACTOR_DIR / "node_modules" / "typescript" / "package.json"
    if not manifest.is_file():
        raise ExtractorError(
            f'The TypeScript compiler is not installed. Run: npm ci --prefix "{EXTRACTOR_DIR}"'
        )
    return ExtractorInfo(node, version, json.loads(manifest.read_text("utf-8"))["version"])


def extract(
    root: Path, files: list[str], timeout: float, overlay: Overlay | None = None
) -> Extraction:
    """Extract symbols from ``files``, given as paths relative to ``root``."""
    request: dict[str, Any] = {"root": str(root), "files": files}
    if overlay:
        request["overlay"] = {"texts": overlay.texts, "others": overlay.others}
    response = _run(root, request, timeout)
    try:
        return _validate(response)
    except (ValueError, KeyError, TypeError, ValidationError) as error:
        raise ExtractorError(f"The extractor returned invalid data: {error}") from error


def type_check_change(
    root: Path,
    files: list[str],
    file: str,
    check: list[str],
    change: dict[str, Any],
    timeout: float,
    language: str = "en",
) -> TypeCheck:
    """Apply a change to ``file`` in memory and return the errors it adds in ``check``."""
    request = {
        "root": str(root),
        "files": files,
        "simulation": {"file": file, "check": check, "change": change},
        "language": language,
    }
    response = _run(root, request, timeout)
    if "unsupported" in response:
        raise SimulationError(str(response["unsupported"]))
    try:
        return TypeCheck.model_validate(response)
    except ValidationError as error:
        raise ExtractorError(f"The extractor returned invalid data: {error}") from error


def _run(root: Path, request: dict[str, Any], timeout: float) -> dict[str, Any]:
    info = check_extractor(root)
    command = [
        info.node,
        "--permission",
        f"--allow-fs-read={root}",
        f"--allow-fs-read={EXTRACTOR_DIR}",
        str(EXTRACTOR_DIR / "main.cjs"),
    ]
    try:
        process = subprocess.run(  # noqa: S603
            command,
            input=json.dumps(request).encode(),
            capture_output=True,
            timeout=timeout,
            env=node_environment(),
            cwd=EXTRACTOR_DIR,
        )
    except subprocess.TimeoutExpired as error:
        raise ExtractorError(f"The extractor exceeded {timeout:g} seconds.") from error
    except OSError as error:
        raise ExtractorError("The extractor could not be started.") from error
    if process.returncode != 0:
        detail = process.stderr.decode("utf-8", "replace").strip()[-2000:]
        raise ExtractorError(f"The extractor failed (exit {process.returncode}).\n{detail}")
    try:
        return json.loads(process.stdout)
    except ValueError as error:
        raise ExtractorError(f"The extractor returned invalid data: {error}") from error


def _validate(response: dict[str, Any]) -> Extraction:
    """Add the file path that the extractor leaves implicit, then check every field."""
    for file in response["files"]:
        path = file["path"]
        for item in (*file["dependencies"], *file["unresolved_calls"]):
            item["file"] = path
        for item in (*file["symbols"], *file["imports"], *file["exports"]):
            item["file"] = path
            for reference in ("id", "parent_id", "symbol_id"):
                if item.get(reference) is not None:
                    item[reference] = f"{path}#{item[reference]}"
    return Extraction.model_validate(response)
