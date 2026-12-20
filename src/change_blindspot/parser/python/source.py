"""A parsed Python file, and the conversions between the two ways of counting columns."""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from ...models import ParseError

TEST_FILE = re.compile(r"(^|/)(test_[^/]*|[^/]*_test|tests?|conftest)\.py$")


@dataclass
class PythonFile:
    path: str
    text: str
    tree: ast.Module
    errors: tuple[ParseError, ...]

    def __post_init__(self) -> None:
        self.lines = self.text.split("\n")
        self.is_test = TEST_FILE.search(self.path) is not None
        self.is_package = self.path.rpartition("/")[2] == "__init__.py"

    @classmethod
    def parse(cls, path: str, text: str) -> PythonFile:
        text = text.replace("\r\n", "\n")
        try:
            return cls(path, text, ast.parse(text), ())
        except (SyntaxError, ValueError, RecursionError) as error:
            line = getattr(error, "lineno", None) or 1
            message = getattr(error, "msg", None) or str(error) or type(error).__name__
            broken = ParseError(line=line, message=message)
            return cls(path, text, ast.Module([], []), (broken,))

    def character(self, line: int, column: int) -> int:
        """Turn a column of ``ast``, in UTF-8 bytes, into one of the protocol, in UTF-16 units."""
        text = self.lines[line - 1]
        if text.isascii():
            return column
        prefix = text.encode()[:column].decode("utf-8", "replace")
        return len(prefix.encode("utf-16-le")) // 2

    def offset(self, line: int, column: int) -> int:
        """The index in ``text`` of a position given by ``ast``."""
        before = sum(len(t) + 1 for t in self.lines[: line - 1])
        return before + len(self.lines[line - 1].encode()[:column].decode("utf-8", "replace"))

    def span(self, node: ast.expr | ast.stmt | ast.arg) -> tuple[int, int]:
        end_line, end_column = node.end_lineno or node.lineno, node.end_col_offset or 0
        return self.offset(node.lineno, node.col_offset), self.offset(end_line, end_column)

    def name_column(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
    ) -> tuple[int, int]:
        """Line and byte column of the name in ``def name`` or ``class name``."""
        rest = self.lines[node.lineno - 1].encode()[node.col_offset :].decode("utf-8", "replace")
        match = re.match(r"(?:async\s+def|def|class)\s+", rest)
        return node.lineno, node.col_offset + (match.end() if match else 0)
