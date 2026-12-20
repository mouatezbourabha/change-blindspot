"""Command line interface."""

from __future__ import annotations

import argparse
import io
import logging
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__, log
from .engine import scan_repository
from .errors import BlindspotError
from .models import ScanConfig, ScanResult
from .parser import check_extractor

MAX_LISTED = 10


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="blindspot", description="Software impact analysis.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("-v", "--verbose", action="store_true", help="log progress to stderr")
    commands = parser.add_subparsers(dest="command", required=True)

    scan = commands.add_parser("scan", help="scan a repository (read-only)")
    scan.add_argument("path")
    scan.add_argument("--exclude", action="append", default=[], metavar="PATTERN")
    scan.add_argument("--no-gitignore", action="store_true", help="also scan ignored files")
    scan.add_argument("--symbols", action="store_true", help="list every symbol")
    scan.add_argument("--json", metavar="FILE", help="write the full result ('-' for stdout)")

    commands.add_parser("doctor", help="check the installation")
    return parser


def _counts(counts: dict[str, int]) -> str:
    return ", ".join(f"{n} {name}" for name, n in counts.items()) or "none"


def _summary(result: ScanResult, with_symbols: bool) -> str:
    stats = result.stats
    out = [
        f"Repository   {result.root}",
        f"Files        {stats.files} ({stats.test_files} tests, {stats.skipped} paths skipped)",
        f"Symbols      {stats.symbols} ({_counts(stats.symbols_by_kind)})",
        f"Imports      {stats.imports} ({_counts(stats.imports_by_status)})",
        f"Exports      {stats.exports}",
        f"Fingerprint  {result.fingerprint[:16]}",
    ]

    def section(title: str, lines: list[str], limit: int | None = MAX_LISTED) -> None:
        if lines:
            out.extend(["", f"{title} ({len(lines)})", *(f"  {line}" for line in lines[:limit])])
            if limit and len(lines) > limit:
                out.append(f"  ... {len(lines) - limit} more, use --json to see all")

    section(
        "Unresolved imports",
        [
            f"{i.file}:{i.line}  {i.specifier or '<computed>'}  {i.reason}"
            for i in result.unresolved_imports
        ],
    )
    section(
        "Parse errors",
        [f"{f.path}:{e.line}  {e.message}" for f in result.files for e in f.parse_errors],
    )
    section("Warnings", [f"{w.code}: {w.message}" for w in result.warnings])
    if with_symbols:
        section(
            "Symbols",
            [f"{s.kind:<12} {s.id}  L{s.start_line}-{s.end_line}" for s in result.symbols],
            limit=None,
        )
    return "\n".join(out)


def _scan(args: argparse.Namespace) -> None:
    config = ScanConfig(exclude=tuple(args.exclude), respect_gitignore=not args.no_gitignore)
    result = scan_repository(args.path, config)
    if args.json == "-":
        print(result.model_dump_json(indent=2))
        return
    if args.json:
        Path(args.json).write_text(result.model_dump_json(indent=2), "utf-8")
    print(_summary(result, args.symbols))


def _doctor() -> None:
    info = check_extractor()
    print(f"Node.js     {info.node_version} ({info.node})")
    print(f"TypeScript  {info.typescript_version}")
    print("Ready.")


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    args = _parser().parse_args(argv)
    log.configure(logging.INFO if args.verbose else logging.WARNING)
    try:
        if args.command == "scan":
            _scan(args)
        else:
            _doctor()
    except (BlindspotError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
