"""Compare the engine with an independent parser (Tree-sitter) on any repository.

    uv run python scripts/crosscheck.py PATH

Both tools must find the same declarations, by kind, name, file and first line. This checks
completeness on real code, where nobody has written the expected result by hand.
"""

from __future__ import annotations

import sys
from pathlib import Path

import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node, Parser

from change_blindspot.engine import scan_repository

TYPESCRIPT = Language(tree_sitter_typescript.language_typescript())
TSX = Language(tree_sitter_typescript.language_tsx())
GRAMMARS = {
    "typescript": TYPESCRIPT,
    "tsx": TSX,
    "javascript": Language(tree_sitter_javascript.language()),
    "jsx": Language(tree_sitter_javascript.language()),
}
KINDS = {
    "function_declaration": "function",
    "generator_function_declaration": "function",
    "class_declaration": "class",
    "abstract_class_declaration": "class",
    "interface_declaration": "interface",
    "type_alias_declaration": "type_alias",
    "enum_declaration": "enum",
}
Found = set[tuple[str, int, str, str]]


def member_kind(node: Node) -> str:
    if node.child_by_field_name("name").text == b"constructor":
        return "constructor"
    tokens = {c.type for c in node.children}
    return "getter" if "get" in tokens else "setter" if "set" in tokens else "method"


def independent(root: Path, path: str, language: str) -> Found:
    found: Found = set()
    tree = Parser(GRAMMARS[language]).parse((root / path).read_bytes())
    stack = [tree.root_node]
    while stack:
        node = stack.pop()
        stack.extend(node.children)
        kind = KINDS.get(node.type)
        if node.type == "method_definition" and node.parent.type == "class_body":
            kind = member_kind(node)
        name = node.child_by_field_name("name")
        if kind and name:
            # Decorators and modifiers do not change the line of the name.
            found.add((path, name.start_point[0] + 1, kind, name.text.decode()))
    return found


def main() -> int:
    result = scan_repository(sys.argv[1])
    root = Path(result.root)
    skipped = {f.path for f in result.files if f.parse_errors}
    theirs: Found = set()
    for file in result.files:
        if file.path not in skipped:
            theirs |= independent(root, file.path, file.language)

    spans: dict[tuple[str, str, str], list[tuple[int, int]]] = {}
    for s in result.symbols:
        spans.setdefault((s.file, s.kind.value, s.name), []).append((s.start_line, s.end_line))
    missing = [
        (path, line, kind, name)
        for path, line, kind, name in sorted(theirs)
        if not any(a <= line <= b for a, b in spans.get((path, kind, name), []))
    ]
    print(f"{root.name}: {result.stats.files} files, {result.stats.symbols} symbols")
    print(f"  imports: {result.stats.imports_by_status}, files with errors: {len(skipped)}")
    print(f"  independent declarations: {len(theirs)}, missed by the engine: {len(missing)}")
    for item in missing[:20]:
        print("   ", *item)
    return 1 if missing else 0


if __name__ == "__main__":
    sys.exit(main())
