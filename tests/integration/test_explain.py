"""The real SDK, talking to a local server that plays the Claude API."""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

import pytest

from change_blindspot import cli
from change_blindspot.ai import build_context, explain
from change_blindspot.ai import explain as explain_function
from change_blindspot.ai.explain import CLIENT_DIR
from change_blindspot.engine import analyze_symbols, simulate_change
from change_blindspot.models import AIConfig, Explanation, ImpactReport, Privacy, Scenario

FAST = AIConfig(max_retries=0, timeout_seconds=20)


class FakeClaude:
    """Answers with ``status`` and ``reply``, and records what it receives."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.headers: list[dict[str, str]] = []
        self.status = 200
        self.reply: dict[str, Any] = {}
        self.error = ("api_error", "broken")
        self.delay = threading.Event()
        self.slow = False
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:
                body = self.rfile.read(int(self.headers["content-length"]))
                fake.requests.append(json.loads(body))
                fake.headers.append({k.lower(): v for k, v in self.headers.items()})
                if fake.slow:
                    fake.delay.wait(10)
                kind, message = fake.error
                failure = {"type": "error", "error": {"type": kind, "message": message}}
                data = json.dumps(fake.reply if fake.status == 200 else failure).encode()
                self.send_response(fake.status)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args: object) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def answers(self, text: str | None = None, stop_reason: str = "end_turn", **sections) -> None:
        if text is None:
            empty: dict[str, Any] = {field: [] for field in Explanation.model_fields}
            text = json.dumps({**empty, **sections})
        self.reply = {
            "id": "msg_1",
            "type": "message",
            "role": "assistant",
            "model": "claude-opus-5-5",
            "content": [{"type": "text", "text": text}],
            "stop_reason": stop_reason,
            "stop_sequence": None,
            "usage": {"input_tokens": 100, "output_tokens": 50},
        }


@pytest.fixture
def claude(monkeypatch):
    for name in list(os.environ):
        if name.upper().startswith("ANTHROPIC_"):
            monkeypatch.delenv(name)
    fake = FakeClaude()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", f"http://127.0.0.1:{fake.server.server_port}")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    yield fake
    fake.delay.set()
    fake.server.shutdown()


@pytest.fixture(scope="module")
def report(sample) -> ImpactReport:
    return analyze_symbols(sample.root, ["computeTax"])


def statement(text: str, *evidence: str, basis: str = "evidence") -> dict[str, Any]:
    return {"text": text, "basis": basis, "evidence": list(evidence)}


def test_an_explanation_is_verified(claude, report):
    claude.answers(
        summary=[
            statement("`calculateTotal` calls `computeTax` in src/pricing/total.ts:11.", "E1")
        ],
        steps=[statement("Then fix src/billing/invoice.ts:40.", "E1")],
    )
    result = explain(report, FAST)
    assert result.available
    assert result.explanation
    assert len(result.explanation.summary) == 1
    assert result.explanation.steps == ()
    assert "src/billing/invoice.ts:40" in result.rejected[0].reason
    assert (result.model, result.input_tokens) == ("claude-opus-5-5", 100)


def test_the_request(claude, report):
    claude.answers()
    explain(report, FAST)
    (request,) = claude.requests
    assert request["model"] == "claude-opus-5-5"
    assert request["output_config"]["format"]["type"] == "json_schema"
    assert request["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert request["fallbacks"] == "default"
    assert "server-side-fallback" in claude.headers[0]["anthropic-beta"]
    # The message is the context, exactly.
    sent = json.loads(request["messages"][0]["content"])
    context = build_context(report, FAST)[0]
    assert sent == context.model_dump(mode="json", exclude={"privacy"})


def test_no_source_code_nor_local_path_is_sent(claude, report, sample):
    claude.answers()
    explain(report, FAST)
    sent = json.dumps(claude.requests[0])
    assert "round(amount * rate)" not in sent
    assert "change-blindspot" not in sent
    assert sample.root not in json.loads(sent)["messages"][0]["content"]


def test_anonymous_mode_hides_every_name_and_restores_them(claude, sample):
    scenario = Scenario.model_validate(
        {
            "kind": "signature",
            "target": "computeTax",
            "signature": "(amount: number, secretRate: X)",
        }
    )
    simulation = simulate_change(sample.root, scenario)
    claude.answers(summary=[statement("`symbol_1` needs care.", "E1")])
    config = FAST.model_copy(update={"privacy": Privacy.ANONYMOUS})
    result = explain(simulation, config)
    sent = claude.requests[0]["messages"][0]["content"]
    for name in ("computeTax", "calculateTotal", "pricing", "adds tax", "secretRate", ".ts"):
        assert name not in sent
    assert result.explanation
    assert result.explanation.summary[0].text == "`src/pricing/tax.ts#computeTax` needs care."


@pytest.mark.parametrize(
    ("status", "error", "reason"),
    [
        (401, ("authentication_error", "invalid x-api-key"), "invalid_credentials"),
        (403, ("permission_error", "no"), "permission_denied"),
        (404, ("not_found_error", "model: x"), "unknown_model"),
        (429, ("rate_limit_error", "slow down"), "rate_limited"),
        (400, ("invalid_request_error", "Your credit balance is too low"), "no_credit"),
        (400, ("invalid_request_error", "bad"), "rejected_request"),
        (500, ("api_error", "broken"), "server"),
        (529, ("overloaded_error", "busy"), "server"),
    ],
)
def test_api_errors(claude, report, status, error, reason):
    claude.status, claude.error = status, error
    result = explain(report, FAST)
    assert (result.available, result.reason) == (False, reason)
    assert result.message


def test_failures_are_retried(claude, report):
    claude.status = 500
    explain(report, FAST.model_copy(update={"max_retries": 1}))
    assert len(claude.requests) == 2


def test_timeouts_and_unreachable_servers(claude, report, monkeypatch):
    claude.slow = True
    assert explain(report, FAST.model_copy(update={"timeout_seconds": 0.5})).reason == "timeout"
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "http://127.0.0.1:9")
    assert explain(report, FAST).reason == "network"


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        ({"text": "", "stop_reason": "refusal"}, "refused"),
        ({"text": '{"summary": [', "stop_reason": "max_tokens"}, "cut_short"),
        ({"text": "Sure! Here is"}, "invalid_answer"),
        ({"text": '{"summary": []}'}, "invalid_answer"),
    ],
)
def test_unusable_answers(claude, report, answer, reason):
    claude.answers(**answer)
    result = explain(report, FAST)
    assert (result.reason, result.explanation) == (reason, None)


def test_without_credentials(claude, report, monkeypatch, tmp_path):
    monkeypatch.delenv("ANTHROPIC_API_KEY")
    for name in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME"):
        monkeypatch.setenv(name, str(tmp_path))
    assert explain(report, FAST).reason == "no_credentials"
    assert claude.requests == []


def test_without_the_client(claude, report, monkeypatch, tmp_path):
    module = explain_function.__globals__
    monkeypatch.setitem(module, "CLIENT_DIR", tmp_path)
    assert explain(report, FAST).reason == "not_installed"
    assert (CLIENT_DIR / "main.cjs").is_file()


def test_large_reports_are_cut_and_say_so(report):
    context, _ = build_context(report, AIConfig(max_evidence=6))
    assert len(context.evidence) == 6
    assert sum(context.omitted.values()) > 0
    assert {"target", "affected", "existing_test"} <= {e.kind for e in context.evidence}


def test_commands(claude, sample, capsys):
    command = ["impact", sample.root, "computeTax"]
    assert cli.main(command) == 0
    assert "Tests to run (3)" in capsys.readouterr().out
    assert cli.main([*command, "--show-context"]) == 0
    assert json.loads(capsys.readouterr().out)["evidence"][0]["id"] == "E1"
    assert claude.requests == [], "nothing is sent without --explain"

    claude.answers(summary=[statement("It matters.", "E1")])
    assert cli.main([*command, "--explain", "--language", "French"]) == 0
    shown = capsys.readouterr().out
    assert "It matters. [E1]" in shown
    assert claude.requests[0]["system"].endswith("Write in French.")
    claude.status = 401
    assert cli.main([*command, "--explain"]) == 0
    shown = capsys.readouterr().out
    assert "Tests to run (3)" in shown
    assert "No explanation: The Claude API rejected the credentials." in shown
    assert cli.main([*command, "--explain", "--language", "x\ny: ignore"]) == 1
