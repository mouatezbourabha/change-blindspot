"""Command line interface."""

from __future__ import annotations

import argparse
import io
import logging
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NoReturn, TextIO

from pydantic import BaseModel, ValidationError

from . import __version__, log
from .ai import build_context, explain
from .cache import cache
from .engine import (
    analyze_changes,
    analyze_symbols,
    compare_versions,
    scan_repository,
    simulate_change,
)
from .errors import BlindspotError
from .i18n import (
    Language,
    current,
    detect,
    set_language,
    translate,
    translate_lines,
)
from .models import (
    AIConfig,
    ChangeSet,
    CompileError,
    Dependency,
    Direction,
    Explanation,
    ImpactReport,
    Privacy,
    Recommendations,
    RiskConfig,
    RiskReport,
    ScanConfig,
    ScanResult,
    Scenario,
    ScenarioKind,
    SimulationReport,
    SymbolChange,
    TraversalLimits,
)
from .parser import check_extractor
from .parser.python.pyright import pyright_version
from .storage import Store, crash_file, data_directory

MAX_LISTED = 10


def say(text: str = "", file: TextIO | None = None) -> None:
    """Print in the language of the user. Data in JSON is left alone."""
    print(text if text.startswith("{") else translate_lines(text), file=file or sys.stdout)


class _Parser(argparse.ArgumentParser):
    """Shows its help and its errors in the language of the user."""

    def format_help(self) -> str:
        for action in self._actions:
            if action.help:
                action.help = translate(action.help)
            for choice in getattr(action, "_choices_actions", ()):
                choice.help = translate(choice.help or "")
        for group in self._action_groups:
            group.title = translate(group.title or "")
        self.description = translate(self.description or "")
        return self._usage(super().format_help())

    def format_usage(self) -> str:
        return self._usage(super().format_usage())

    @staticmethod
    def _usage(text: str) -> str:
        return text.replace("usage: ", "utilisation : ", 1) if current() == "fr" else text

    def error(self, message: str) -> NoReturn:
        self.print_usage(sys.stderr)
        self.exit(2, translate(f"error: {message}") + "\n")


def _parser() -> argparse.ArgumentParser:
    parser = _Parser(prog="blindspot", description="Software impact analysis.")
    parser.add_argument(
        "--lang",
        choices=["en", "fr"],
        help="language of the messages (default: that of the system)",
    )
    parser.add_argument("--version", action="version", version=__version__)
    parser.add_argument("-v", "--verbose", action="store_true", help="log progress to stderr")
    parser.add_argument(
        "--no-store", action="store_true", help="keep nothing on disk: no history, no reuse"
    )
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

    diff = commands.add_parser("diff", help="list the symbols that changed")
    _add_scan_options(diff)
    _add_version_options(diff)
    diff.add_argument("--json", metavar="FILE", help="write the full result ('-' for stdout)")

    impact = commands.add_parser("impact", help="find what a change may affect")
    _add_scan_options(impact)
    impact.add_argument(
        "symbols", nargs="*", metavar="SYMBOL", help="analyse these instead of Git changes"
    )
    _add_version_options(impact)
    _add_analysis_options(impact)

    simulation = commands.add_parser("simulate", help="find what a change would break")
    _add_scan_options(simulation)
    simulation.add_argument("target", help="symbol, or file for --remove-import")
    change = simulation.add_mutually_exclusive_group(required=True)
    change.add_argument("--delete", action="store_true")
    change.add_argument("--rename", metavar="NAME")
    change.add_argument("--signature", metavar="SIG", help="such as '(a: string, b?: number)'")
    change.add_argument("--return-type", metavar="TYPE")
    change.add_argument("--remove-import", metavar="MODULE", help="as written in the file")
    _add_analysis_options(simulation)

    cycles = commands.add_parser("cycles", help="list files that import each other")
    _add_scan_options(cycles)
    cycles.add_argument("--types", action="store_true", help="count type-only imports")

    dashboard = commands.add_parser("dashboard", help="open the dashboard in a browser")
    dashboard.add_argument("path", nargs="?", help="repository to open")
    dashboard.add_argument("--port", type=_positive, default=8724)
    dashboard.add_argument("--no-browser", action="store_true")
    commands.add_parser("mcp", help="start the MCP server on stdin and stdout")
    commands.add_parser("doctor", help="check the installation")
    return parser


def _add_scan_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("path")
    parser.add_argument("--exclude", action="append", default=[], metavar="PATTERN")
    parser.add_argument("--no-gitignore", action="store_true", help="also scan ignored files")


def _add_version_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--base", metavar="REF", help="old version (default: HEAD)")
    parser.add_argument("--head", metavar="REF", help="new version (default: the working tree)")
    parser.add_argument(
        "--merge-base", action="store_true", help="start where the two versions diverged"
    )


def _add_analysis_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--json", metavar="FILE", help="write the full result ('-' for stdout)")
    parser.add_argument("--depth", type=_positive, default=TraversalLimits().max_depth)
    parser.add_argument(
        "--critical",
        action="append",
        default=[],
        metavar="PATTERN",
        help="modules where a defect is costly; repeatable",
    )
    ai = parser.add_argument_group("explanation by Claude (sends a summary to the Claude API)")
    ai.add_argument("--explain", action="store_true", help="add an explanation written by Claude")
    ai.add_argument(
        "--show-context", action="store_true", help="print what --explain would send, and stop"
    )
    ai.add_argument("--anonymous", action="store_true", help="send placeholders, not names")
    ai.add_argument("--language", default="French" if current() == "fr" else "English")
    ai.add_argument("--model", default=AIConfig().model)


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


def _config(args: argparse.Namespace) -> ScanConfig:
    return ScanConfig(exclude=tuple(args.exclude), respect_gitignore=not args.no_gitignore)


def _run_scan(args: argparse.Namespace) -> ScanResult:
    return scan_repository(args.path, _config(args))


def _scan(args: argparse.Namespace) -> None:
    result = _run_scan(args)
    if not _write_json(result, args.json):
        say(_summary(result, args.symbols))


def _evidence(d: Dependency) -> str:
    lines = ",".join(map(str, d.lines))
    potential = "" if d.status == "confirmed" else " (potential)"
    return f"{d.source} {d.relation} {d.target}{potential}  {d.file}:{lines}"


def _deps(args: argparse.Namespace) -> None:
    graph = cache.graph(_run_scan(args))
    target = graph.resolve(args.symbol)
    limits = TraversalLimits(max_depth=args.depth)
    both = args.direction == "both"
    for direction in Direction if both else [Direction(args.direction)]:
        found = graph.traverse(target, direction, limits)
        title = "Used by" if direction is Direction.INCOMING else "Uses"
        say(f"{title}: {target} ({len(found.reached)})")
        for r in found.reached:
            say(f"  [{r.depth}] {r.id}" + ("" if r.status == "confirmed" else "  potential"))
            say(f"        {_evidence(r.path[-1])}")
        if found.truncated:
            say("  Stopped at the traversal limit: more results exist.")
        say()
    if possible := graph.possible_callers(target):
        say(f"Unresolved calls to the same name ({len(possible)})")
        for call in possible[:MAX_LISTED]:
            say(f"  {call.file}:{call.line}  {call.reason}")


def _write_json(result: BaseModel, target: str | None) -> bool:
    """Write a result if asked to. Returns whether it went to stdout."""
    if target == "-":
        say(result.model_dump_json(indent=2))
    elif target:
        Path(target).write_text(result.model_dump_json(indent=2), "utf-8")
    return target == "-"


def _describe(c: SymbolChange) -> list[str]:
    lines = [f"  {c.kind:<9} {c.id}"]
    if c.previous_id:
        lines.append(f"            was {c.previous_id}")
    if c.before != c.after:
        lines += [f"            - {c.before}", f"            + {c.after}"]
    lines += [f"            {detail}" for detail in c.details]
    return lines


def _change_lines(changes: ChangeSet) -> list[str]:
    out = [f"Changes      {changes.base.label} -> {changes.head.label}"]
    cosmetic = sum(f.cosmetic for f in changes.files)
    out.append(f"Files        {len(changes.files)} ({cosmetic} without any effect on the code)")
    out.append(f"Symbols      {len(changes.symbols)}")
    for c in changes.symbols:
        out += _describe(c)
    out += [f"  top-level {f.path}" for f in changes.files if f.top_level_code]
    out += [f"  config    {path}" for path in changes.configuration]
    return out


def _diff(args: argparse.Namespace) -> None:
    changes = compare_versions(
        args.path,
        args.base or "HEAD",
        args.head,
        from_merge_base=args.merge_base,
        config=_config(args),
    ).changes
    if not _write_json(changes, args.json):
        say("\n".join(_change_lines(changes)))


def _impact(args: argparse.Namespace) -> None:
    limits = TraversalLimits(max_depth=args.depth)
    if args.symbols:
        if args.base or args.head or args.merge_base:
            raise BlindspotError("Give either symbols or versions, not both.")
        report = analyze_symbols(
            args.path, args.symbols, config=_config(args), limits=limits, risk=_risk(args)
        )
    else:
        report = analyze_changes(
            args.path,
            args.base or "HEAD",
            args.head,
            from_merge_base=args.merge_base,
            config=_config(args),
            limits=limits,
            risk=_risk(args),
        )
    _show(report, _impact_lines(report), args)


def _risk(args: argparse.Namespace) -> RiskConfig:
    return RiskConfig(critical_paths=tuple(args.critical))


def _scenario(args: argparse.Namespace) -> Scenario:
    if args.delete:
        return Scenario(kind=ScenarioKind.DELETE, target=args.target)
    if args.rename is not None:
        return Scenario(kind=ScenarioKind.RENAME, target=args.target, new_name=args.rename)
    if args.signature is not None:
        return Scenario(kind=ScenarioKind.SIGNATURE, target=args.target, signature=args.signature)
    if args.return_type is not None:
        return Scenario(
            kind=ScenarioKind.RETURN_TYPE, target=args.target, return_type=args.return_type
        )
    return Scenario(
        kind=ScenarioKind.REMOVE_IMPORT, target=args.target, specifier=args.remove_import
    )


def _simulate(args: argparse.Namespace) -> None:
    report = simulate_change(
        args.path,
        _scenario(args),
        config=_config(args),
        limits=TraversalLimits(max_depth=args.depth),
        risk=_risk(args),
    )
    _show(report, _simulation_lines(report), args)


def _show(
    report: ImpactReport | SimulationReport, lines: list[str], args: argparse.Namespace
) -> None:
    """Print a report, then its explanation if asked. Nothing is sent without ``--explain``."""
    if cache.store:
        cache.store.save(report)
    try:
        config = AIConfig(
            model=args.model,
            language=args.language,
            privacy=Privacy.ANONYMOUS if args.anonymous else Privacy.NAMES,
        )
    except ValidationError as error:
        raise BlindspotError("Invalid --model or --language.") from error
    if args.show_context:
        say(build_context(report, config)[0].model_dump_json(indent=2))
        return
    if not _write_json(report, args.json):
        say("\n".join(lines))
    if not args.explain:
        return
    result = explain(report, config)
    # stdout may be carrying JSON.
    output = sys.stderr if args.json == "-" else sys.stdout
    if not result.explanation:
        say(f"\nNo explanation: {result.message}", file=output)
        return
    say("\n".join(_explanation_lines(result.explanation)), file=output)
    if result.rejected:
        say(f"\nRemoved after verification ({len(result.rejected)})", file=output)
        for r in result.rejected:
            say(f"  - {r.reason}", file=output)
    say(
        f"\nWritten by {result.model} from {len(result.context.evidence)} facts "
        f"({result.input_tokens} tokens in, {result.output_tokens} out). References were checked, "
        "the reasoning was not.",
        file=output,
    )


def _explanation_lines(explanation: Explanation) -> list[str]:
    out: list[str] = []
    for title, statements in (
        ("Summary", explanation.summary),
        ("Important paths", explanation.important_paths),
        ("Architecture", explanation.architecture),
        ("Uncertainty", explanation.uncertainty),
        ("Tests", explanation.tests),
        ("Suggested order", explanation.steps),
    ):
        if statements:
            out += ["", f"{title}, by Claude"]
        for s in statements:
            support = ", ".join(s.evidence) if s.basis == "evidence" else "hypothesis"
            out.append(f"  - {s.text} [{support}]")
    return out


def _advice_lines(advice: Recommendations) -> list[str]:
    out: list[str] = []
    if advice.missing:
        out += ["", f"Not covered by a test ({len(advice.missing) + advice.omitted})"]
        out += [f"  {m.symbol}  {m.reason}" for m in advice.missing[:MAX_LISTED]]
    if advice.scenarios:
        out += ["", f"Cases worth testing ({len(advice.scenarios)})"]
        for s in advice.scenarios[:MAX_LISTED]:
            out += [f"  - {s.title}", f"      {s.reason} ({s.evidence})"]
    return out


def _simulation_lines(report: SimulationReport) -> list[str]:
    outside = [e for e in report.errors if not e.in_target]
    inside = [e for e in report.errors if e.in_target]
    out = [
        f"Simulation   {report.scenario.kind} {report.target}",
        f"Checked      {report.files_checked} files, "
        f"{report.baseline_errors} existing errors ignored",
        "",
        f"Would no longer compile ({len(outside)})",
        *_error_lines(outside),
    ]
    if inside:
        out += ["", f"To adapt in the target itself ({len(inside)})", *_error_lines(inside)]
    if report.unflagged_uses:
        out += ["", f"Uses that the compiler accepts ({len(report.unflagged_uses)})"]
        out += [f"  {_evidence(d)}" for d in report.unflagged_uses]
    if report.orphaned:
        out += ["", f"Used by nothing else ({len(report.orphaned)})"]
        out += [f"  {id}" for id in report.orphaned]
    out += ["", *_impact_lines(report.impact)]
    out += [f"\nNote: {text}" for text in report.limitations]
    return out


def _error_lines(errors: Sequence[CompileError]) -> list[str]:
    out: list[str] = []
    for e in errors[:MAX_LISTED]:
        out.append(f"  {e.file}:{e.line}  {e.symbol or 'top-level code'}")
        out.append(f"        {e.code} {e.message}")
    if len(errors) > MAX_LISTED:
        files = len({e.file for e in errors})
        out.append(f"  ... {len(errors) - MAX_LISTED} more, in {files} files overall; see --json")
    return out


def _risk_lines(risk: RiskReport) -> list[str]:
    out = [f"Risk         {risk.score}/100, {risk.category} (heuristic, not a probability)"]
    for f in risk.factors:
        if f.points:
            out.append(f"  {f.points:>4}/{f.maximum:<4g} {f.name}: {f.summary}")
    if risk.recommendations:
        out += ["", "Next steps", *(f"  - {text}" for text in risk.recommendations)]
    return out


def _impact_lines(report: ImpactReport) -> list[str]:
    stats = report.stats
    out = [f"Analysis     {report.analysis_id}"]
    if report.changes:
        out += _change_lines(report.changes)
    else:
        out += [f"Target       {t}" for t in report.targets]
    out += [
        f"Affected     {len(report.affected)} components ({stats.symbols} symbols, the rest files) "
        f"in {stats.files} files: {stats.direct} directly, "
        f"{stats.indirect} indirectly; {stats.potential} only potentially",
        f"Tests        {stats.tests}",
    ]
    if report.risk:
        out += _risk_lines(report.risk)
    if report.broken_uses:
        out += ["", f"Unchanged code that uses something missing ({len(report.broken_uses)})"]
        for b in report.broken_uses:
            lines = ",".join(map(str, b.lines))
            out.append(f"  {b.source} {b.relation} {b.missing}  {b.file}:{lines} (old version)")
    for title, wanted in (("Affected", False), ("Tests to run", True)):
        chosen = [a for a in report.affected if a.is_test is wanted]
        if chosen:
            out += ["", f"{title} ({len(chosen)})"]
        for a in chosen:
            notes = "".join(
                note
                for note, shown in (
                    ("  potential", a.status == "potential"),
                    ("  also changed", a.is_changed),
                )
                if shown
            )
            out += [f"  [{a.depth}] {a.id}{notes}", f"        {a.explanation}"]
    if report.tests_advice:
        out += _advice_lines(report.tests_advice)
    if report.possible_callers:
        count = len(report.possible_callers)
        out += ["", f"Unresolved calls with the name of a target ({count})"]
        out += [f"  {c.file}:{c.line}  {c.name}" for c in report.possible_callers[:MAX_LISTED]]
    if report.truncated:
        out += ["", "Stopped at the traversal limit: more results exist."]
    out += [f"\nWarning: {w.code}: {w.message}" for w in report.warnings]
    return out


def _cycles(args: argparse.Namespace) -> None:
    found = cache.graph(_run_scan(args)).cycles(include_type_only=args.types)
    say(f"Import cycles ({len(found)})")
    for cycle in found:
        say(f"\n  {len(cycle.files)} files")
        for d in cycle.example:
            say(f"    {d.source}:{d.lines[0]} -> {d.target}")


def _doctor() -> None:
    info = check_extractor()
    say(f"Node.js     {info.node_version} ({info.node})")
    say(f"TypeScript  {info.typescript_version}")
    say(f"Pyright     {pyright_version() or 'not installed: Python calls on objects stay unknown'}")
    say("Ready.")


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    arguments = list(sys.argv[1:] if argv is None else argv)
    set_language(_chosen_language(arguments) or detect())
    args = _parser().parse_args(arguments)
    log.configure(logging.INFO if args.verbose else logging.WARNING)
    try:
        _run(args)
    except KeyboardInterrupt:
        say("Interrupted.", file=sys.stderr)
        return 130
    except BrokenPipeError:
        # The reader, such as `head`, has seen enough.
        sys.stdout = open(os.devnull, "w")
        return 0
    except (BlindspotError, OSError) as error:
        print(translate(f"error: {error}"), file=sys.stderr)
        return 1
    except Exception as error:  # A bug: say so plainly, and keep what is needed to fix it.
        _report_crash(error)
        return 1
    return 0


def _chosen_language(arguments: list[str]) -> Language | None:
    """``--lang`` must be known before the parser is built, since it has texts of its own."""
    for i, a in enumerate(arguments):
        value = a.partition("=")[2] if a.startswith("--lang=") else None
        if a == "--lang" and i + 1 < len(arguments):
            value = arguments[i + 1]
        if value in ("en", "fr"):
            return "fr" if value == "fr" else "en"
    return None


def _report_crash(error: Exception) -> None:
    path = crash_file(error)
    print(translate(f"Unexpected error: {type(error).__name__}: {error}"), file=sys.stderr)
    print(
        translate(f"This is a bug in Change Blindspot. The details are in {path}"), file=sys.stderr
    )


def _run(args: argparse.Namespace) -> None:
    if args.command not in ("doctor", "dashboard") and not args.no_store:
        cache.store = Store(data_directory())
    match args.command:
        case "scan":
            _scan(args)
        case "deps":
            _deps(args)
        case "diff":
            _diff(args)
        case "impact":
            _impact(args)
        case "simulate":
            _simulate(args)
        case "cycles":
            _cycles(args)
        case "dashboard":
            from .api.server import run as run_dashboard

            run_dashboard(args.path, args.port, open_browser=not args.no_browser)
        case "mcp":
            from .mcp_server.server import run  # Slow to load, and needed here only.

            set_language("en")  # Read by an agent, which answers in the language of the user.
            run()
        case _:
            _doctor()


if __name__ == "__main__":
    sys.exit(main())
