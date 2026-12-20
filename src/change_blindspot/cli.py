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
from .graph import DependencyGraph
from .models import Dependency, Direction, ScanConfig, ScanResult, TraversalLimits
from .parser import check_extractor

MAX_LISTED = 10


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="blindspot", description="Software impact analysis.")
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("-v", "--verbose", action="store_true", help="log progress to stderr")
    commands = parser.add_subparsers(dest="command", required=True)

    scan = commands.add_parser("scan", help="scan a repository (read-only)")
    _add_scan_options(scan)
    scan.add_argument("--symbols", action="store_true", help="list every symbol")
    scan.add_argument("--json", metavar="FILE", help="write the full result ('-' for stdout)")

    deps = commands.add_parser("deps", help="show what uses a symbol, or what it uses")
    _add_scan_options(deps)
    deps.add_argument("symbol", help="identifier, file, or end of a qualified name")
    deps.add_argument("--direction", choices=["incoming", "outgoing", "both"], default="incoming")
    deps.add_argument("--depth", type=_positive, default=TraversalLimits().max_depth)

    cycles = commands.add_parser("cycles", help="list files that import each other")
    _add_scan_options(cycles)
    cycles.add_argument("--types", action="store_true", help="count type-only imports")

    commands.add_parser("doctor", help="check the installation")
    return parser


def _add_scan_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path")
    parser.add_argument("--exclude", action="append", default=[], metavar="PATTERN")
    parser.add_argument("--no-gitignore", action="store_true", help="also scan ignored files")


def _positive(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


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
        f"Relations    {stats.dependencies} ({_counts(stats.dependencies_by_relation)})",
        f"Unresolved   {stats.unresolved_calls} calls",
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


def _run_scan(args: argparse.Namespace) -> ScanResult:
    config = ScanConfig(exclude=tuple(args.exclude), respect_gitignore=not args.no_gitignore)
    return scan_repository(args.path, config)


def _scan(args: argparse.Namespace) -> None:
    result = _run_scan(args)
    if args.json == "-":
        print(result.model_dump_json(indent=2))
        return
    if args.json:
        Path(args.json).write_text(result.model_dump_json(indent=2), "utf-8")
    print(_summary(result, args.symbols))


def _evidence(d: Dependency) -> str:
    lines = ",".join(map(str, d.lines))
    potential = "" if d.status == "confirmed" else " (potential)"
    return f"{d.source} {d.relation} {d.target}{potential}  {d.file}:{lines}"


def _deps(args: argparse.Namespace) -> None:
    graph = DependencyGraph(_run_scan(args))
    target = graph.resolve(args.symbol)
    limits = TraversalLimits(max_depth=args.depth)
    both = args.direction == "both"
    for direction in Direction if both else [Direction(args.direction)]:
        found = graph.traverse(target, direction, limits)
        title = "Used by" if direction is Direction.INCOMING else "Uses"
        print(f"{title}: {target} ({len(found.reached)})")
        for r in found.reached:
            print(f"  [{r.depth}] {r.id}" + ("" if r.status == "confirmed" else "  potential"))
            print(f"        {_evidence(r.path[-1])}")
        if found.truncated:
            print("  Stopped at the traversal limit: more results exist.")
        print()
    if possible := graph.possible_callers(target):
        print(f"Unresolved calls to the same name ({len(possible)})")
        for call in possible[:MAX_LISTED]:
            print(f"  {call.file}:{call.line}  {call.reason}")


def _cycles(args: argparse.Namespace) -> None:
    found = DependencyGraph(_run_scan(args)).cycles(include_type_only=args.types)
    print(f"Import cycles ({len(found)})")
    for cycle in found:
        print(f"\n  {len(cycle.files)} files")
        for d in cycle.example:
            print(f"    {d.source}:{d.lines[0]} -> {d.target}")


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
        match args.command:
            case "scan":
                _scan(args)
            case "deps":
                _deps(args)
            case "cycles":
                _cycles(args)
            case _:
                _doctor()
    except (BlindspotError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
