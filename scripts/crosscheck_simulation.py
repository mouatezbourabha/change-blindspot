"""Compare simulations with changes that are really made, and compiled by ``tsc``.

    uv run python scripts/crosscheck_simulation.py PATH TSCONFIG [COUNT]

PATH is copied first, and the copy is edited with plain text operations that do not depend on the
engine. The errors that ``tsc`` reports only after the edit must be the ones that were predicted,
among the files that TSCONFIG covers. Errors inside the changed symbol are left out.
"""

from __future__ import annotations

import json
import random
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from change_blindspot.engine import scan_repository
from change_blindspot.graph import DependencyGraph
from change_blindspot.models import Scenario, SymbolKind, TraversalLimits
from change_blindspot.parser.bridge import EXTRACTOR_DIR
from change_blindspot.simulator import simulate

TSC = EXTRACTOR_DIR / "node_modules" / "typescript" / "lib" / "tsc.js"
ERROR = re.compile(r"^(.+?)\((\d+),\d+\): error TS(\d+):")
UNUSED = {6133, 6138, 6192, 6196, 6198, 6199, 6205}
KINDS = {SymbolKind.FUNCTION, SymbolKind.CLASS, SymbolKind.INTERFACE, SymbolKind.TYPE_ALIAS}
Places = set[tuple[str, int, int]]


def tsc(root: Path, tsconfig: str, *options: str) -> str:
    command = ["node", str(TSC), "-p", tsconfig, "--noEmit", "--pretty", "false", *options]
    process = subprocess.run(command, cwd=root, capture_output=True, encoding="utf-8")
    return process.stdout


def errors(root: Path, tsconfig: str) -> Places:
    output = tsc(root, tsconfig).splitlines()
    # An error in the configuration stops tsc before it checks anything.
    if general := [line for line in output if line.startswith("error TS")]:
        raise SystemExit(f"tsc did not run: {general[0]}")
    found = (ERROR.match(line) for line in output)
    return {
        (m[1].replace("\\", "/"), int(m[2]), int(m[3]))
        for m in found
        if m and int(m[3]) not in UNUSED
    }


def main() -> int:
    count = int(sys.argv[3]) if len(sys.argv) > 3 else 10
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory).resolve() / "copy"
        shutil.copytree(sys.argv[1], root, ignore=shutil.ignore_patterns(".git"))
        scan = scan_repository(root)
        # Type packages are not installed, and tsc refuses to start when one is missing.
        tsconfig = str(Path(sys.argv[2]).with_name("tsconfig.crosscheck.json"))
        options = {"types": [], "composite": False, "incremental": False}
        configuration = {"extends": f"./{Path(sys.argv[2]).name}", "compilerOptions": options}
        (root / tsconfig).write_text(json.dumps(configuration), "utf-8")
        graph = DependencyGraph(scan)
        listed = tsc(root, tsconfig, "--listFilesOnly").splitlines()
        prefix = root.as_posix().lower() + "/"
        covered = {
            p[len(prefix) :]
            for p in (q.replace("\\", "/") for q in listed)
            if p.lower().startswith(prefix) and "node_modules" not in p
        }
        before = errors(root, tsconfig)
        candidates = [
            s
            for s in scan.symbols
            if s.kind in KINDS
            and s.exported
            and not s.parent_id
            and s.name != "default"
            and s.file in covered
            and len(graph.uses_of(s.id)) > 1
        ]
        chosen = random.Random(1).sample(candidates, min(count, len(candidates)))
        totals = [0, 0, 0]
        for s in chosen:
            path = root / s.file
            original = path.read_bytes()
            lines = original.decode("utf-8").split("\n")
            first, last = s.start_line - 1, s.end_line
            own = range(s.start_line, s.end_line + 1)
            name = re.compile(rf"(?<![\w$]){re.escape(s.name)}(?![\w$])")
            block = "\n".join(lines[first:last])
            edits = {
                "delete": [""] * (last - first),
                "rename": name.sub("renamedByCheck", block).split("\n"),
            }
            for kind, replacement in edits.items():
                new_name = "renamedByCheck" if kind == "rename" else None
                scenario = Scenario.model_validate(
                    {"kind": kind, "target": s.id, "new_name": new_name}
                )
                report = simulate(scan, graph, scenario, TraversalLimits(), 300)
                predicted = {
                    (e.file, e.line, e.code)
                    for e in report.errors
                    if not e.in_target and e.file in covered
                }
                changed = "\n".join([*lines[:first], *replacement, *lines[last:]])
                path.write_bytes(changed.encode())
                after = errors(root, tsconfig)
                path.write_bytes(original)
                actual = {e for e in after - before if not (e[0] == s.file and e[1] in own)}
                totals[0] += len(actual)
                totals[1] += len(actual - predicted)
                totals[2] += len(predicted - actual)
                state = "same" if actual == predicted else "DIFFERENT"
                print(f"  {kind:<6} {s.id}: {len(actual)} errors, {state}", flush=True)
                for e in sorted(actual - predicted)[:4]:
                    print(f"         missed  {e}")
                for e in sorted(predicted - actual)[:4]:
                    print(f"         extra   {e}")
        print(
            f"{2 * len(chosen)} changes, {totals[0]} real errors, "
            f"{totals[1]} missed, {totals[2]} predicted in vain"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
