"""Walks a repository and selects source files.

Symbolic links and junctions are never followed, so the walk cannot leave the root or loop.
Every path left out is reported with a reason, except files that are not source code.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

from pathspec import GitIgnoreSpec

from ..errors import ScanLimitError
from ..models import ScanConfig, SkippedPath, SkipReason
from .tree import Entry, FileTree

LANGUAGES = {
    ".ts": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".tsx": "tsx",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".jsx": "jsx",
    ".py": "python",
}

EXCLUDED_DIRECTORIES = frozenset(
    {
        ".cache", ".git", ".hg", ".idea", ".next", ".nuxt", ".output", ".parcel-cache",
        ".svelte-kit", ".svn", ".turbo", ".venv", ".vercel", ".vscode", ".yarn",
        "__generated__", "bower_components", "coverage", "dist", "generated",
        "node_modules", "venv", "__pycache__", ".eggs", ".ipynb_checkpoints", ".mypy_cache", ".nox",
        ".pytest_cache", ".ruff_cache", ".tox", "site-packages",
    }
)  # fmt: skip

# Usually build output, sometimes source code. When the repository has a .gitignore that
# applies and does not list them, they are versioned, hence scanned.
AMBIGUOUS_DIRECTORIES = frozenset({"build", "out"})

# Matched on the lower-cased file name. A source file can hold secrets too.
SECRET_NAME = re.compile(
    r"^\.env($|[._-])|^(secret|secrets|credential|credentials)\.|\.(secret|secrets)\."
)
MAX_SUPPORTING_BYTES = 1_000_000
SUPPORTING_NAME = re.compile(
    r"\.json$|\.d\.([^./]+\.)?[cm]?ts$|\.pyi$|^pyproject\.toml$|^setup\.cfg$"
)
"""Files that are not analysed, but that the compiler may read."""
DECLARATION_NAME = re.compile(r"\.d\.([^.]+\.)?[cm]?ts$")
GENERATED_NAME = re.compile(
    r"\.min\.[cm]?js$|[.-]bundle\.[cm]?js$|\.(generated|gen)\.[cm]?[jt]sx?$"
)
GENERATED_MARKER = re.compile(rb"^\s*(//|#|/?\*+).*(@generated\b|DO NOT EDIT)", re.MULTILINE)
TEST_PATH = re.compile(
    r"(^|/)__tests__/|\.(test|spec)\.[cm]?[jt]sx?$"
    r"|(^|/)(test_[^/]*|[^/]*_test|tests?|conftest)\.py$"
)


@dataclass(frozen=True)
class DiscoveredFile:
    path: str
    language: str
    sha256: str
    lines: int
    is_test: bool


@dataclass
class Discovery:
    files: list[DiscoveredFile] = field(default_factory=list[DiscoveredFile])
    skipped: list[SkippedPath] = field(default_factory=list[SkippedPath])
    supporting: list[str] = field(default_factory=list[str])
    """Other files, with the hash of those the compiler may read. Not part of the result."""


def is_secret_name(name: str) -> bool:
    return SECRET_NAME.search(name.lower()) is not None


def _read_gitignore(tree: FileTree, prefix: str, entries: list[Entry]) -> GitIgnoreSpec | None:
    if not any(e.name == ".gitignore" and not e.is_directory and not e.is_link for e in entries):
        return None
    try:
        text = tree.read(prefix + ".gitignore").decode("utf-8", "replace")
        return GitIgnoreSpec.from_lines(text.splitlines())
    except (OSError, ValueError):
        return None


def _is_ignored(path: str, specs: list[tuple[str, GitIgnoreSpec]]) -> bool:
    """The deepest .gitignore with an opinion wins, as in Git."""
    for prefix, spec in reversed(specs):
        verdict = spec.check_file(path[len(prefix) :]).include
        if verdict is not None:
            return verdict
    return False


def discover(tree: FileTree, config: ScanConfig) -> Discovery:
    found = Discovery()
    user_spec = GitIgnoreSpec.from_lines(config.exclude)

    def skip(path: str, reason: SkipReason) -> None:
        found.skipped.append(SkippedPath(path=path, reason=reason))

    def support(path: str) -> None:
        name = path.rpartition("/")[2].lower()
        digest = ""
        if SUPPORTING_NAME.search(name) and not is_secret_name(name):
            try:
                if tree.size(path) <= MAX_SUPPORTING_BYTES:
                    digest = hashlib.sha256(tree.read(path).replace(b"\r\n", b"\n")).hexdigest()
            except OSError:
                digest = "unreadable"
        found.supporting.append(f"{path} {digest}")

    def visit_file(path: str) -> None:
        name = path.rpartition("/")[2].lower()
        language = LANGUAGES[PurePosixPath(name).suffix]
        if is_secret_name(name):
            return skip(path, SkipReason.SECRET)
        if DECLARATION_NAME.search(name) and not config.include_declarations:
            return skip(path, SkipReason.DECLARATION)
        if GENERATED_NAME.search(name):
            return skip(path, SkipReason.GENERATED)
        try:
            if tree.size(path) > config.max_file_bytes:
                return skip(path, SkipReason.TOO_LARGE)
            content = tree.read(path)
        except OSError:
            return skip(path, SkipReason.UNREADABLE)
        if GENERATED_MARKER.search(content[:1024]):
            return skip(path, SkipReason.GENERATED)
        if len(found.files) >= config.max_files:
            raise ScanLimitError(
                f"More than {config.max_files} source files. "
                "Exclude some directories or raise max_files."
            )
        found.files.append(
            DiscoveredFile(
                path=path,
                language=language,
                sha256=hashlib.sha256(content.replace(b"\r\n", b"\n")).hexdigest(),
                lines=len(content.splitlines()),
                is_test=TEST_PATH.search(path) is not None,
            )
        )

    def visit_directory(prefix: str, specs: list[tuple[str, GitIgnoreSpec]]) -> None:
        try:
            entries = sorted(tree.entries(prefix), key=lambda e: e.name)
        except OSError:
            return skip(prefix or ".", SkipReason.UNREADABLE)
        if config.respect_gitignore and (spec := _read_gitignore(tree, prefix, entries)):
            specs = [*specs, (prefix, spec)]
        for entry in entries:
            if entry.name == ".git":
                continue  # Not part of the content, hence not worth reporting.
            path = prefix + entry.name
            if entry.is_link:
                skip(path, SkipReason.SYMLINK)
                continue
            is_directory = entry.is_directory
            if not is_directory:
                support(path)
                if PurePosixPath(entry.name.lower()).suffix not in LANGUAGES:
                    continue
            candidate = path + "/" if is_directory else path
            excluded = entry.name in EXCLUDED_DIRECTORIES or (
                entry.name in AMBIGUOUS_DIRECTORIES and not specs
            )
            if is_directory and excluded:
                skip(candidate, SkipReason.DIRECTORY)
            elif user_spec.match_file(candidate):
                skip(candidate, SkipReason.USER_PATTERN)
            elif _is_ignored(candidate, specs):
                skip(candidate, SkipReason.GITIGNORE)
            elif is_directory:
                visit_directory(candidate, specs)
            else:
                visit_file(path)

    visit_directory("", [])
    found.files.sort(key=lambda f: f.path)
    found.skipped.sort(key=lambda s: s.path)
    return found
