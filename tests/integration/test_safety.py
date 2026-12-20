"""The extractor must not write, execute, or read outside the repository."""

from __future__ import annotations

import json
import subprocess

import pytest

from change_blindspot import cli
from change_blindspot.engine import scan_repository
from change_blindspot.errors import ExtractorError
from change_blindspot.parser import bridge


def snapshot(root):
    return {p: (p.stat().st_mtime_ns, p.read_bytes()) for p in root.rglob("*") if p.is_file()}


def test_repository_code_is_never_executed_or_modified(write, tmp_path):
    marker = tmp_path / "executed"
    payload = f"require('fs').writeFileSync({json.dumps(str(marker))}, '');"
    root = write(
        {
            "package.json": json.dumps({"scripts": {"preinstall": "exit 1"}}),
            "tsconfig.json": '{"compilerOptions": {"plugins": [{"name": "./plugin"}], '
            '"incremental": true, "outDir": "out", "declaration": true}}',
            "plugin.js": payload,
            "index.js": payload,
            "node_modules/typescript/index.js": payload,
            "node_modules/typescript/package.json": '{"name": "typescript", "version": "0.0.0"}',
        }
    )
    before = snapshot(root)
    scan_repository(root)
    assert not marker.exists()
    assert snapshot(root) == before


def test_imports_cannot_reach_outside_the_repository(write, tmp_path):
    (tmp_path / "outside.ts").write_text("export const leak = (): LeakedType => null!;")
    (tmp_path / "outside.json").write_text('{"compilerOptions": {"strict": "LeakedValue"}}')
    root = write(
        {
            "tsconfig.json": '{"extends": "../outside.json", "include": ["../*.ts", "*.ts"]}',
            "a.ts": "import { leak } from '../outside';\nexport const f = () => leak();",
        }
    )
    result = scan_repository(root)
    assert [f.path for f in result.files] == ["a.ts"]
    assert (result.imports[0].status, result.imports[0].reason) == ("unresolved", "file_not_found")
    assert "Leaked" not in result.model_dump_json()


def test_secret_files_are_resolved_but_never_read(scan):
    result = scan(
        {
            "a.ts": "import { token } from './secrets';\nexport const f = () => token;",
            "secrets.ts": "export const token: { hunter2: 1 } = null!;",
        }
    )
    assert result.imports[0].status == "excluded"
    assert "hunter2" not in result.model_dump_json()


def test_node_permission_model_blocks_writes_and_processes(tmp_path):
    """Defence in depth: even a compromised extractor could not write or spawn."""
    node = bridge.check_extractor().node
    for code in (
        f"require('fs').writeFileSync({json.dumps(str(tmp_path / 'x'))}, '')",
        "require('child_process').execSync('echo hi')",
        f"require('fs').readFileSync({json.dumps(__file__)})",
    ):
        command = [node, "--permission", f"--allow-fs-read={bridge.EXTRACTOR_DIR}", "-e", code]
        process = subprocess.run(command, capture_output=True, text=True, cwd=tmp_path)
        assert process.returncode != 0
        assert "ERR_ACCESS_DENIED" in process.stderr


def test_a_node_binary_from_the_repository_is_refused(write, monkeypatch):
    root = write({"a.ts": "", "node.exe": ""})
    monkeypatch.setenv(bridge.NODE_VARIABLE, str(root / "node.exe"))
    with pytest.raises(ExtractorError, match="Refusing"):
        scan_repository(root)


def test_node_options_are_not_inherited(write, monkeypatch, tmp_path):
    hook = tmp_path / "hook.cjs"
    hook.write_text("process.exit(42)")
    monkeypatch.setenv("NODE_OPTIONS", f"--require {hook.as_posix()}")
    assert scan_repository(write({"a.ts": "function a() {}"})).stats.symbols == 1


def test_extractor_failures_are_clear(write, monkeypatch):
    root = write({"a.ts": ""})
    with monkeypatch.context() as patch:
        patch.setattr(bridge, "EXTRACTOR_DIR", root)
        with pytest.raises(ExtractorError, match="npm ci"):
            scan_repository(root)
    with pytest.raises(ExtractorError, match="exceeded"):
        bridge.extract(root, ["a.ts"], timeout=0.001)


def test_cli(write, capsys, tmp_path):
    root = write({"a.ts": "export function a() {}\nimport './gone';"})
    output = tmp_path / "scan.json"
    assert cli.main(["scan", str(root), "--symbols", "--json", str(output)]) == 0
    shown = capsys.readouterr().out
    assert "a.ts#a" in shown
    assert "./gone" in shown
    assert json.loads(output.read_text("utf-8"))["stats"]["symbols"] == 1
    assert cli.main(["scan", str(root / "missing")]) == 1
    assert "Repository not found" in capsys.readouterr().err


def test_an_empty_repository_is_not_an_error(write):
    result = scan_repository(write({"README.md": "hello"}))
    assert [w.code for w in result.warnings] == ["no_source_files"]
