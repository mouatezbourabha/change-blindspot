"""Compare symbol changes with the lines reported by ``git diff``, on real commits.

    uv run python scripts/crosscheck_changes.py PATH [COUNT]

For each of the last COUNT commits, every changed line must lie in a symbol, an import or a file
that the engine reports as changed, unless it holds no code. Conversely, every symbol reported as
modified must contain a changed line.
"""

from __future__ import annotations

import re
import subprocess
import sys
from collections import defaultdict

from change_blindspot.engine import compare_versions
from change_blindspot.models import ChangeKind, ScanResult

HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
NOT_CODE = re.compile(r"^\s*(//.*|/?\*.*|[\s{}()\[\];,]*)$")
Lines = dict[str, dict[int, str]]


def git(path: str, *arguments: str) -> str:
    command = ["git", "-C", path, "-c", "core.quotepath=off", *arguments]
    return subprocess.run(command, check=True, capture_output=True, encoding="utf-8").stdout


def changed_lines(path: str, base: str, head: str) -> tuple[Lines, Lines]:
    old: Lines = defaultdict(dict)
    new: Lines = defaultdict(dict)
    a = b = ""
    i = j = 0
    for line in git(path, "diff", "-U0", "-w", "--no-renames", "--no-ext-diff", base, head).split(
        "\n"
    ):
        if line.startswith("--- "):
            a = line[6:].rstrip("\t")
        elif line.startswith("+++ "):
            b = line[6:].rstrip("\t")
        elif match := HUNK.match(line):
            i, j = int(match[1]), int(match[3])
        elif line.startswith("-"):
            old[a][i] = line[1:]
            i += 1
        elif line.startswith("+"):
            new[b][j] = line[1:]
            j += 1
    return old, new


def uncovered(
    lines: Lines, scan: ScanResult, reported: set[str], files: set[str], imports: set[str]
) -> list[str]:
    found: list[str] = []
    spans = defaultdict(list)
    for s in scan.symbols:
        spans[s.file].append(s)
    for file in {f.path for f in scan.files} & lines.keys():
        for number, text in sorted(lines[file].items()):
            around = [s for s in spans[file] if s.start_line <= number <= s.end_line]
            if NOT_CODE.match(text) or any(s.id in reported for s in around):
                continue
            if not around and (file in files or file in imports):
                continue
            # `exports.f = f` is reported as a change of `f`.
            names = [s.name for s in spans[file] if s.id in reported]
            if "exports" in text and any(name in text for name in names):
                continue
            found.append(f"{file}:{number}  {text.strip()[:90]}")
    return found


def main() -> int:
    path = sys.argv[1]
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    commits = git(path, "rev-list", "--no-merges", f"--max-count={count}", "HEAD").split()
    totals = [0, 0, 0, 0]
    for commit in commits:
        result = compare_versions(path, f"{commit}~1", commit)
        changes = result.changes
        old, new = changed_lines(path, f"{commit}~1", commit)
        reported = {i for c in changes.symbols for i in (c.id, c.previous_id) if i}
        top = {p for f in changes.files if f.top_level_code for p in (f.path, f.previous_path) if p}
        whole = {f.path for f in changes.files if f.kind is not ChangeKind.MODIFIED}
        whole |= {f.previous_path for f in changes.files if f.previous_path}
        imports = {f.path for f in changes.files if f.added_imports or f.removed_imports}
        missed = uncovered(old, result.before, reported, top | whole, imports)
        missed += uncovered(new, result.after, reported, top | whole, imports)

        before = {s.id: s for s in result.before.symbols}
        after = {s.id: s for s in result.after.symbols}
        groundless = [
            c.id
            for c in changes.symbols
            if c.kind is ChangeKind.MODIFIED
            and not any(after[c.id].start_line <= n <= after[c.id].end_line for n in new[c.file])
            and not any(before[c.id].start_line <= n <= before[c.id].end_line for n in old[c.file])
        ]
        size = sum(len(x) for side in (old, new) for x in side.values())
        totals = [
            a + b
            for a, b in zip(
                totals, (size, len(changes.symbols), len(missed), len(groundless)), strict=True
            )
        ]
        for item in missed[:6]:
            print(f"  {commit[:7]} not covered: {item}")
        for item in groundless[:6]:
            print(f"  {commit[:7]} no changed line: {item}")
    print(
        f"{len(commits)} commits, {totals[0]} changed lines, {totals[1]} symbol changes, "
        f"{totals[2]} lines not covered, {totals[3]} changes without a changed line"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
