"""Compare Python simulations with changes that are really made, and checked by the Pyright command.

    uv run python scripts/crosscheck_python.py PATH [COUNT]

PATH is copied first. Symbols drawn at random are deleted or renamed in the copy with plain text
operations, then the whole copy is checked. The new errors must be the ones that were predicted.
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
from change_blindspot.parser.python.pyright import PYRIGHT_DIR
from change_blindspot.simulator import simulate

COMMAND = PYRIGHT_DIR / "node_modules" / "pyright" / "index.js"
CONFIGURATION = {
    "typeCheckingMode": "standard",
    "useLibraryCodeForTypes": False,
    "exclude": ["**/node_modules", "**/__pycache__", "**/.*"],
}


def errors(root: Path) -> set[tuple[str, int, str]]:
    command = ["node", str(COMMAND), "--outputjson", "-p", str(root / "pyrightconfig.json")]
    output = subprocess.run(command, cwd=root, capture_output=True, encoding="utf-8").stdout
    report = json.loads(output)
    return {
        (
            Path(d["file"]).resolve().relative_to(root).as_posix(),
            d["range"]["start"]["line"] + 1,
            d.get("rule", "syntax"),
        )
        for d in report["generalDiagnostics"]
        if d["severity"] == "error"
    }


def main() -> int:
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 10
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as directory:
        root = Path(directory).resolve() / "copy"
        ignored = shutil.ignore_patterns(".git", ".venv", "node_modules")
        shutil.copytree(sys.argv[1], root, ignore=ignored)
        (root / "pyrightconfig.json").write_text(json.dumps(CONFIGURATION))
        scan = scan_repository(root)
        graph = DependencyGraph(scan)
        scanned = {f.path for f in scan.files}
        before = errors(root)
        kinds = {SymbolKind.FUNCTION, SymbolKind.CLASS, SymbolKind.METHOD}
        candidates = [
            s
            for s in scan.symbols
            if s.kind in kinds
            and not s.is_local
            and not s.overloads
            and len(graph.uses_of(s.id)) > 1
            and "~" not in s.id
        ]
        chosen = random.Random(1).sample(candidates, min(count, len(candidates)))
        totals = [0, 0, 0]
        for s in chosen:
            path = root / s.file
            original = path.read_bytes()
            lines = original.decode("utf-8").replace("\r\n", "\n").split("\n")
            own = range(s.start_line, s.end_line + 1)
            block = lines[s.start_line - 1 : s.end_line]
            indent = re.match(r"\s*", block[0])[0]
            name = re.compile(rf"\b(def|class)(\s+){re.escape(s.name)}\b")
            renamed = name.sub(r"\1\2renamed_by_check", "\n".join(block), count=1).split("\n")
            edits = {
                "delete": [f"{indent}pass", *[""] * (len(block) - 1)],
                "rename": renamed,
            }
            for kind, replacement in edits.items():
                new_name = "renamed_by_check" if kind == "rename" else None
                scenario = Scenario(kind=kind, target=s.id, new_name=new_name)
                report = simulate(scan, graph, scenario, TraversalLimits(), 300)
                predicted = {(e.file, e.line, e.code) for e in report.errors if not e.in_target}
                changed = [*lines[: s.start_line - 1], *replacement, *lines[s.end_line :]]
                path.write_text("\n".join(changed), "utf-8", newline="\n")
                actual = {
                    e
                    for e in errors(root) - before
                    if e[0] in scanned and not (e[0] == s.file and e[1] in own)
                }
                path.write_bytes(original)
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
