"""Talks to the Pyright language server.

Like the TypeScript extractor, it runs under the permission model of Node.js: it can read the
repository and itself, and can neither write nor start a process. Without that last limit it would
run the Python interpreter it finds, possibly one stored in the repository.
"""

from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
from pathlib import Path
from types import TracebackType
from typing import Any

from ...errors import ExtractorError
from ..bridge import find_node, node_environment

PYRIGHT_DIR = Path(__file__).resolve().parents[1] / "pyright"
SERVER = PYRIGHT_DIR / "node_modules" / "pyright" / "langserver.index.js"


def is_installed() -> bool:
    return SERVER.is_file()


def pyright_version() -> str | None:
    manifest = SERVER.parent / "package.json"
    return json.loads(manifest.read_text("utf-8"))["version"] if is_installed() else None


class Pyright:
    """One server for one directory. Use it as a context manager."""

    def __init__(self, root: Path, timeout: float, *, language: str = "en") -> None:
        if not is_installed():
            raise ExtractorError(
                f'Pyright is not installed. Run: npm ci --ignore-scripts --prefix "{PYRIGHT_DIR}"'
            )
        self.root = root
        self._timeout = timeout
        self._next = 0
        self._expired = False
        libraries = [p for p in (".venv", "venv") if (root / p).is_dir()]
        self._settings: dict[str, dict[str, Any]] = {
            "python": {},
            "python.analysis": {
                "diagnosticMode": "openFilesOnly",
                "typeCheckingMode": "standard",
                "useLibraryCodeForTypes": False,
                "autoSearchPaths": True,
                "extraPaths": [
                    p.as_posix()
                    for name in libraries
                    for p in (root / name).glob("[Ll]ib*/**/site-packages")
                ],
            },
        }
        self._command = [
            find_node(root),
            "--permission",
            *(
                f"--allow-fs-read={spelling}"
                for path in (root, PYRIGHT_DIR)
                for spelling in sorted(_spellings(path))
            ),
            str(SERVER),
            "--stdio",
        ]
        self._environment = {**node_environment(), "LC_ALL": language}

    def __enter__(self) -> Pyright:
        try:
            self._process = subprocess.Popen(  # noqa: S603
                self._command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                cwd=PYRIGHT_DIR,
                env=self._environment,
            )
        except OSError as error:
            raise ExtractorError("Pyright could not be started.") from error
        self._incoming: queue.SimpleQueue[dict[str, Any] | None] = queue.SimpleQueue()
        self._reader = threading.Thread(target=self._listen, daemon=True)
        self._reader.start()
        self._timer = threading.Timer(self._timeout, self._expire)
        self._timer.daemon = True
        self._timer.start()
        folder = {"uri": self.root.as_uri(), "name": "repository"}
        self.request(
            "initialize",
            {
                "processId": os.getpid(),
                "rootUri": folder["uri"],
                "workspaceFolders": [folder],
                "capabilities": {
                    "workspace": {"configuration": True, "workspaceFolders": True},
                    "textDocument": {
                        "definition": {"linkSupport": False},
                        "diagnostic": {"dynamicRegistration": False},
                    },
                },
            },
        )
        self.notify("initialized", {})
        return self

    def __exit__(
        self, _: type[BaseException] | None, __: BaseException | None, ___: TracebackType | None
    ) -> None:
        self._timer.cancel()
        self._process.kill()
        self._process.wait()
        self._reader.join(timeout=5)
        for stream in (self._process.stdin, self._process.stdout):
            if stream:
                try:
                    stream.close()
                except OSError:
                    pass  # The pipe is already broken.

    def _expire(self) -> None:
        self._expired = True
        self._process.kill()

    # --- Documents ---

    def uri(self, path: str) -> str:
        return (self.root / path).as_uri()

    def open(self, path: str, text: str) -> None:
        document = {"uri": self.uri(path), "languageId": "python", "version": 1, "text": text}
        self.notify("textDocument/didOpen", {"textDocument": document})

    def change(self, path: str, text: str) -> None:
        self.notify(
            "textDocument/didChange",
            {
                "textDocument": {"uri": self.uri(path), "version": 2},
                "contentChanges": [{"text": text}],
            },
        )

    def close(self, path: str) -> None:
        self.notify("textDocument/didClose", {"textDocument": {"uri": self.uri(path)}})

    def definitions(self, path: str, line: int, character: int) -> list[tuple[str, int, int]]:
        """Where a name is declared: address, line and character, all zero-based."""
        result = self.request(
            "textDocument/definition",
            {
                "textDocument": {"uri": self.uri(path)},
                "position": {"line": line, "character": character},
            },
        )
        locations: list[dict[str, Any]] = [result] if isinstance(result, dict) else result or []
        return [
            (d["uri"], d["range"]["start"]["line"], d["range"]["start"]["character"])
            for d in locations
            if "uri" in d
        ]

    def diagnostics(self, path: str) -> list[dict[str, Any]]:
        result = self.request("textDocument/diagnostic", {"textDocument": {"uri": self.uri(path)}})
        items: list[dict[str, Any]] = result.get("items", []) if result else []
        return items

    # --- Protocol ---

    def notify(self, method: str, parameters: dict[str, Any]) -> None:
        self._send({"method": method, "params": parameters})

    def request(self, method: str, parameters: dict[str, Any]) -> Any:
        self._next += 1
        number = self._next
        self._send({"id": number, "method": method, "params": parameters})
        while True:
            message = self._receive()
            if "method" in message:
                if "id" in message:
                    self._send({"id": message["id"], "result": self._answer(message)})
            elif message.get("id") == number:
                return message.get("result")

    def _answer(self, message: dict[str, Any]) -> Any:
        if message["method"] != "workspace/configuration":
            return None
        items: list[dict[str, str]] = message["params"]["items"]
        return [self._settings.get(i.get("section", ""), {}) for i in items]

    def _send(self, message: dict[str, Any]) -> None:
        body = json.dumps({"jsonrpc": "2.0", **message}).encode()
        stream = self._process.stdin
        assert stream  # noqa: S101
        try:
            stream.write(b"Content-Length: %d\r\n\r\n" % len(body) + body)
            stream.flush()
        except OSError as error:
            raise self._failure() from error

    def _receive(self) -> dict[str, Any]:
        message = self._incoming.get()
        if message is None:
            raise self._failure()
        return message

    def _listen(self) -> None:
        """Read continuously: a server that cannot write stops reading, and both would wait."""
        stream = self._process.stdout
        assert stream  # noqa: S101
        length = 0
        try:
            while line := stream.readline():
                if line == b"\r\n":
                    self._incoming.put(json.loads(stream.read(length)))
                    continue
                name, _, value = line.partition(b":")
                if name.lower() == b"content-length":
                    length = int(value)
        except (OSError, ValueError):
            pass  # The server was stopped in the middle of a message.
        self._incoming.put(None)

    def _failure(self) -> ExtractorError:
        if self._expired:
            return ExtractorError(f"Pyright exceeded {self._timeout:g} seconds.")
        return ExtractorError("Pyright stopped unexpectedly.")


def _spellings(path: Path) -> set[str]:
    """Pyright writes drive letters in lower case, and permissions compare text."""
    text = str(path)
    return {text, text[0].lower() + text[1:]} if path.drive else {text}
