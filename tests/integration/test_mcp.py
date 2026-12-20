"""The MCP server, in process for details and over STDIO for the protocol."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import anyio
import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.mcpserver.exceptions import ToolError

from change_blindspot.cache import cache
from change_blindspot.mcp_server.server import server
from change_blindspot.storage import Store, data_directory

TOOLS = {
    "scan_repository",
    "analyze_impact",
    "simulate_change",
    "get_dependencies",
    "recommend_tests",
    "explain_risk",
}


@pytest.fixture
def call(sample):
    cache.store = Store(data_directory())

    def run(tool: str, **arguments: Any) -> dict[str, Any]:
        arguments = {"repository_path": sample.root, **arguments}
        result = anyio.run(server.call_tool, tool, arguments)
        return result.structured_content

    return run


def test_six_described_read_only_tools_with_strict_inputs():
    tools = {t.name: t for t in anyio.run(server.list_tools)}
    assert tools.keys() == TOOLS
    for tool in tools.values():
        assert len(tool.description) > 60
        assert tool.annotations.read_only_hint
        assert tool.output_schema
        schema = tool.input_schema
        assert schema["additionalProperties"] is False
        assert "repository_path" in schema["required"]
        assert all("description" in p for p in schema["properties"].values()), tool.name


def test_scan_repository(call):
    result = call("scan_repository", limit=200)
    assert result["statistics"]["files"] == 15
    assert result["symbols"]["total"] == 46
    assert "function src/pricing/tax.ts#computeTax L3-5" in result["symbols"]["items"]
    assert {"directory": "src/pricing", "files": 3, "symbols": 9, "tests": 0} in result["modules"]
    assert result["import_cycles"] == [["src/domain/customer.ts", "src/domain/order.ts"]]
    assert result["unresolved_imports"]["total"] == 2
    assert result["next_offset"] is None


def test_scan_pages_and_filters(call):
    seen: list[str] = []
    offset = 0
    while offset is not None:
        page = call("scan_repository", offset=offset, limit=20)
        seen += page["symbols"]["items"]
        offset = page["next_offset"]
    assert len(seen) == len(set(seen)) == 46
    filtered = call("scan_repository", path_prefix="src/pricing")
    assert filtered["files"]["items"] == [
        "src/pricing/discount.ts",
        "src/pricing/tax.ts",
        "src/pricing/total.ts",
    ]


def test_analysis_then_tests_then_risk(call):
    impact = call("analyze_impact", symbols=["computeTax"])
    assert impact["targets"]["items"] == ["src/pricing/tax.ts#computeTax"]
    nearest = impact["affected"]["items"][1]
    assert (nearest["id"], nearest["where"]) == (
        "src/pricing/total.ts#calculateTotal",
        "src/pricing/total.ts:11",
    )
    id = impact["analysis_id"]
    tests = call("recommend_tests", analysis_id=id)
    assert tests["files_to_run"] == ["tests/total.test.ts", "tests/checkout.test.ts"]
    assert tests["existing"]["total"] == 3
    assert tests["scenarios"]["items"][0].startswith("Call computeTax with and without `rate`.")
    risk = call("explain_risk", analysis_id=id)
    assert risk["risk"] == impact["risk"]
    assert "not the probability" in risk["explanation"]
    assert risk["uncertainty"]


def test_changed_files(call):
    impact = call("analyze_impact", changed_files=["src/pricing/tax.ts"])
    assert impact["tests"]["total"] == 3


def test_simulate_change(call):
    result = call(
        "simulate_change",
        target="Repository.save",
        change_type="return_type",
        new_return_type="Promise<void>",
    )
    assert result["breaking"]["total"] == 2
    assert "MemoryRepository.save" in result["breaking"]["items"][0]
    assert "checkout.ts:17" in result["accepted_uses"]["items"][0]
    assert call("explain_risk", analysis_id=result["analysis_id"])["risk"]["score"] > 0


def test_get_dependencies(call):
    result = call("get_dependencies", symbol="computeTax", direction="both", path_to="checkout")
    assert result["incoming"]["direct"]["total"] == 2
    assert result["incoming"]["transitive"]["total"] == 4
    assert {c["id"] for c in result["outgoing"]["direct"]["items"]} == {
        "src/pricing/tax.ts#round",
        "src/pricing/tax.ts#TAX_RATE",
    }
    assert len(result["paths"][0]) == 2
    assert call("get_dependencies", symbol="computeTax")["outgoing"] is None


def test_cut_lists_say_so(call):
    result = call("analyze_impact", symbols=["Order"], limit=1)
    affected = result["affected"]
    assert len(affected["items"]) == 1
    assert affected["omitted"] == affected["total"] - 1 > 0


@pytest.mark.parametrize(
    ("tool", "arguments", "message"),
    [
        ("analyze_impact", {"symbol": "computeTax"}, "symbol"),
        ("analyze_impact", {"symbols": ["computeTax"], "base": "HEAD"}, "not both"),
        ("analyze_impact", {"symbols": ["save"]}, "matches 2 symbols"),
        ("analyze_impact", {"base": "--output=x"}, "Unknown commit|Not a Git"),
        ("get_dependencies", {"symbol": "calculTotal"}, "Did you mean calculateTotal"),
        ("get_dependencies", {"symbol": "round", "direction": "up"}, "direction"),
        ("simulate_change", {"target": "round", "change_type": "rename"}, "needs new_name"),
        (
            "simulate_change",
            {"target": "round", "change_type": "delete", "new_name": "x"},
            "takes no such argument",
        ),
        ("recommend_tests", {"analysis_id": "000000000000"}, "Call analyze_impact"),
        ("explain_risk", {"analysis_id": "../../x"}, "analysis_id"),
        ("scan_repository", {"repository_path": "/nowhere/at/all"}, "Repository not found"),
        ("scan_repository", {"repository_path": str(Path.home())}, "Refusing to scan"),
        ("scan_repository", {"limit": 100000}, "limit"),
    ],
)
def test_mistakes_are_explained_to_the_agent(call, tool, arguments, message):
    with pytest.raises(ToolError, match=message):
        call(tool, **arguments)


def test_allowed_directories(call, sample, monkeypatch, tmp_path):
    monkeypatch.setenv("BLINDSPOT_ALLOWED_ROOTS", str(tmp_path))
    with pytest.raises(ToolError, match="outside the directories allowed"):
        call("scan_repository")
    allowed = os.pathsep.join([str(tmp_path), str(Path(sample.root).parent)])
    monkeypatch.setenv("BLINDSPOT_ALLOWED_ROOTS", allowed)
    assert call("scan_repository")["statistics"]["files"] == 15


def test_over_stdio_on_a_changed_git_repository(tmp_path, sample):
    """A real client starts a real process, as Claude Code does."""
    root = Path(shutil.copytree(sample.root, tmp_path / "shop"))

    def git(*arguments: str) -> None:
        identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        command = ["git", *identity, "-c", "commit.gpgsign=false", *arguments]
        subprocess.run(command, cwd=root, check=True, capture_output=True)

    git("init", "-q")
    git("add", "-A")
    git("commit", "-q", "-m", "first")
    tax = root / "src/pricing/tax.ts"
    tax.write_text(tax.read_text().replace("rate: number = TAX_RATE", "rate: number"))

    async def session() -> tuple[set[str], str, dict[str, Any], dict[str, Any], Any]:
        parameters = StdioServerParameters(
            command=sys.executable,
            args=["-m", "change_blindspot", "mcp"],
            env={**os.environ, "BLINDSPOT_DATA": str(tmp_path / "data")},
            cwd=root,
        )
        async with stdio_client(parameters) as (read, write), ClientSession(read, write) as client:
            started = await client.initialize()
            tools = {t.name for t in (await client.list_tools()).tools}
            # Relative to the directory where the client started the server.
            impact = await client.call_tool("analyze_impact", {"repository_path": "."})
            found = impact.structured_content
            tests = await client.call_tool(
                "recommend_tests", {"repository_path": ".", "analysis_id": found["analysis_id"]}
            )
            mistake = await client.call_tool("get_dependencies", {"repository_path": "."})
            return tools, started.instructions, found, tests.structured_content, mistake

    tools, instructions, impact, tests, mistake = anyio.run(session)
    assert tools == TOOLS
    assert "analyze_impact" in instructions
    assert impact["compared"] == "HEAD -> working tree"
    assert "became required [incompatible]" in impact["changes"]["items"][0]
    assert tests["existing"]["total"] == 3
    assert mistake.is_error


def test_example_configuration():
    root = Path(__file__).parents[2]
    configuration = json.loads((root / ".mcp.json").read_text("utf-8"))
    (entry,) = configuration["mcpServers"].values()
    assert entry["type"] == "stdio"
    assert entry["args"][-3:] == ["-m", "change_blindspot", "mcp"]
