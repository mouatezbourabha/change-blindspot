"""The local API: what it returns, and whom it refuses."""

from __future__ import annotations

import json
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from change_blindspot import cli
from change_blindspot.api.server import HEADER, create_app
from change_blindspot.storage import Store


@pytest.fixture
def data(tmp_path) -> Path:
    return tmp_path / "data"


@pytest.fixture
def client(data) -> TestClient:
    return TestClient(create_app(data, dashboard=None), headers={HEADER: "1"})


@pytest.fixture
def opened(client, sample) -> TestClient:
    assert client.post("/api/repository", json={"path": sample.root}).status_code == 200
    return client


def test_a_repository_must_be_chosen_first(client):
    response = client.get("/api/overview")
    assert (response.status_code, response.json()["detail"]) == (409, "Choose a repository first.")


def test_opening_a_repository(client, sample, tmp_path):
    assert client.post("/api/repository", json={"path": str(tmp_path / "no")}).status_code == 400
    settings = client.post("/api/repository", json={"path": sample.root}).json()
    assert settings["repository"] == sample.root
    client.post("/api/repository", json={"path": str(tmp_path)})
    assert client.get("/api/settings").json()["recent"] == [str(tmp_path), sample.root]


def test_overview(opened):
    result = opened.get("/api/overview").json()
    assert result["name"] == "sample-shop"
    assert result["stats"]["files"] == 15
    assert result["hotspots"][0]["uses"] >= 1
    kinds = [f["kind"] for f in result["findings"]]
    assert kinds == ["cycle", "unresolved_import", "unresolved_import", "unresolved_calls"]
    assert result["findings"][0]["detail"] == (
        "src/domain/customer.ts -> src/domain/order.ts -> src/domain/customer.ts"
    )


def test_untested_hotspots(client, write):
    source = "export function popular() {}\nexport function checked() {}\n"
    source += "".join(f"function u{i}() {{ popular(); checked(); }}\n" for i in range(3))
    test = "import { checked } from './a';\nit('works', () => checked());\n"
    root = write({"a.ts": source, "a.test.ts": test})
    client.post("/api/repository", json={"path": str(root)})
    result = client.get("/api/overview").json()
    assert [(h["id"], h["uses"], h["tested"]) for h in result["hotspots"]] == [
        ("a.ts#checked", 3, True),
        ("a.ts#popular", 3, False),
    ]
    assert [f["symbol"] for f in result["findings"]] == ["a.ts#popular"]


def test_explorer_and_details(opened):
    files = {f["path"]: f for f in opened.get("/api/explorer").json()["files"]}
    assert files["src/pricing/tax.ts"]["symbols"] == 3
    node = opened.get("/api/node", params={"id": "computeTax"}).json()
    assert node["symbol"]["start_line"] == 3
    assert {(u["id"], u["relation"], u["lines"][0]) for u in node["used_by"]} == {
        ("src/pricing/total.ts", "imports", 3),
        ("src/pricing/total.ts#calculateTotal", "calls", 11),
    }
    file = opened.get("/api/node", params={"id": "src/pricing/tax.ts"}).json()
    assert [m["id"].split("#")[1] for m in file["members"]] == ["TAX_RATE", "computeTax", "round"]
    assert opened.get("/api/node", params={"id": "nothing"}).status_code == 404


def test_search(opened):
    def found(q: str) -> list[str]:
        return [m["id"] for m in opened.get("/api/search", params={"q": q}).json()]

    assert found("computetax") == ["src/pricing/tax.ts#computeTax"]
    assert found("save")[0].endswith("Repository.save")
    assert "src/pricing/total.ts" in found("total")
    assert found("calculTotal")[0] == "src/pricing/total.ts#calculateTotal"
    assert found("  ") == []


def test_analyses_are_kept(opened):
    impact = opened.post("/api/impact", json={"symbols": ["computeTax"]}).json()
    scenario = {"kind": "rename", "target": "computeTax", "new_name": "taxFor"}
    simulation = opened.post("/api/simulate", json=scenario).json()
    listed = opened.get("/api/analyses").json()
    assert [(a["id"], a["kind"], a["breaking"]) for a in listed] == [
        (simulation["analysis_id"], "simulation", 1),
        (impact["analysis_id"], "impact", None),
    ]
    assert listed[0]["title"] == "rename: src/pricing/tax.ts#computeTax -> taxFor"
    address = f"/api/analyses/{impact['analysis_id']}"
    stored = opened.get(address).json()
    assert (stored["impact"], stored["simulation"]) == (impact, None)
    assert opened.delete(address).status_code == 204
    assert opened.get(address).status_code == 404


def test_git_changes(client, sample, tmp_path):
    root = Path(shutil.copytree(sample.root, tmp_path / "shop"))
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false"]
    for arguments in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "x"]):
        subprocess.run(["git", *identity, *arguments], cwd=root, check=True, capture_output=True)
    tax = root / "src/pricing/tax.ts"
    tax.write_text(tax.read_text().replace("0.2", "0.3"))
    client.post("/api/repository", json={"path": str(root)})
    report = client.post("/api/impact", json={}).json()
    assert report["targets"] == ["src/pricing/tax.ts#TAX_RATE"]
    assert client.post("/api/impact", json={"base": "nope"}).status_code == 400


def test_invalid_requests(opened):
    assert opened.post("/api/simulate", json={"kind": "rename", "target": "x"}).status_code == 422
    assert opened.post("/api/impact", json={"symbols": ["x"], "base": "y"}).status_code == 400
    assert opened.post("/api/impact", json={"surprise": 1}).status_code == 422
    assert opened.get("/api/analyses/..%2F..%2Fx").status_code in (404, 422)
    assert opened.get("/api/unknown").status_code == 404


def test_settings_apply_to_the_analysis(opened):
    settings = opened.get("/api/settings").json()
    changed = {
        **settings,
        "repository": "C:/somewhere/else",
        "exclude": ["tests/"],
        "critical_paths": ["src/pricing/"],
        "limits": {"max_depth": 1, "max_results": 50},
    }
    saved = opened.put("/api/settings", json=changed).json()
    assert saved["repository"] == settings["repository"], "changed by its own request only"
    assert opened.get("/api/overview").json()["stats"]["files"] == 13
    report = opened.post("/api/impact", json={"symbols": ["computeTax"]}).json()
    assert report["stats"]["max_depth"] == 1
    assert "critical_modules" in {f["name"] for f in report["risk"]["factors"]}
    invalid = {**settings, "limits": {"max_depth": 0, "max_results": 1}}
    assert opened.put("/api/settings", json=invalid).status_code == 422


def test_explanations_must_be_allowed(opened):
    id = opened.post("/api/impact", json={"symbols": ["computeTax"]}).json()["analysis_id"]
    assert opened.get(f"/api/analyses/{id}/context").json()["evidence"]
    response = opened.post(f"/api/analyses/{id}/explanation")
    assert (response.status_code, "turned off" in response.json()["detail"]) == (400, True)


def test_other_sites_are_refused(data, sample):
    app = create_app(data, port=8724, dashboard=None)
    good = {"host": "127.0.0.1:8724"}
    with TestClient(app) as client:
        assert client.get("/api/settings", headers=good).status_code == 200
        for host in ("evil.example", "127.0.0.1:9999", "127.0.0.1.evil.example:8724"):
            assert client.get("/api/settings", headers={"host": host}).status_code == 403
        body = {"path": sample.root}
        assert client.post("/api/repository", json=body, headers=good).status_code == 403
        allowed = client.post("/api/repository", json=body, headers={**good, HEADER: "1"})
        assert allowed.status_code == 200
        assert "access-control-allow-origin" not in allowed.headers
        assert "frame-ancestors 'none'" in allowed.headers["content-security-policy"]


def test_damaged_settings_are_explained(client, data):
    (data / "settings.json").write_text("{")
    response = client.get("/api/settings")
    assert response.status_code == 400
    assert "settings.json" in response.json()["detail"]


def test_a_history_from_before_the_dashboard(tmp_path):
    with sqlite3.connect(tmp_path / "history.sqlite3") as db:
        db.execute(
            "CREATE TABLE analyses (id TEXT, root TEXT, kind TEXT, created_at TEXT, report BLOB, "
            "PRIMARY KEY (id, root))"
        )
        db.execute("INSERT INTO analyses VALUES ('a', 'r', 'impact', '2026', x'00')")
    db.close()
    assert Store(tmp_path).recent("r") == []


def test_the_contract_is_up_to_date(data):
    """The dashboard's types are generated from this file."""
    contract = Path(__file__).parents[2] / "dashboard" / "openapi.json"
    schema = create_app(data, dashboard=None).openapi()
    assert json.loads(contract.read_text("utf-8")) == schema, (
        "Run: uv run python scripts/export_openapi.py, then: npm run types --prefix dashboard"
    )


def test_an_unbuilt_dashboard_is_explained(capsys, monkeypatch, tmp_path):
    monkeypatch.setattr("change_blindspot.api.server.DASHBOARD", tmp_path)
    assert cli.main(["dashboard", "--no-browser"]) == 1
    assert "npm run build" in capsys.readouterr().err


def test_answers_in_french(opened):
    french = {"x-blindspot-language": "fr"}
    refused = opened.post("/api/repository", json={"path": "C:/rien"}, headers=french)
    assert refused.json()["detail"].startswith("Dépôt introuvable")
    report = opened.post("/api/impact", json={"symbols": ["computeTax"]}, headers=french).json()
    assert report["affected"][1]["explanation"] == (
        "calculateTotal appelle computeTax (src/pricing/total.ts:11)"
    )
    assert report["targets"] == ["src/pricing/tax.ts#computeTax"]
    # The history stays in one language, and each reader gets their own.
    stored = opened.get(f"/api/analyses/{report['analysis_id']}").json()["impact"]
    assert "calls computeTax" in stored["affected"][1]["explanation"]


def test_a_crash_of_the_server_is_explained(data, sample, monkeypatch):
    def crash(*_: object, **__: object) -> None:
        raise RuntimeError("boom")

    monkeypatch.setenv("BLINDSPOT_DATA", str(data))
    monkeypatch.setattr("change_blindspot.api.server.analyze_symbols", crash)
    headers = {HEADER: "1", "x-blindspot-language": "fr"}
    app = create_app(data, dashboard=None)
    with TestClient(app, headers=headers, raise_server_exceptions=False) as client:
        client.post("/api/repository", json={"path": sample.root})
        response = client.post("/api/impact", json={"symbols": ["computeTax"]})
    assert response.status_code == 500
    assert response.json()["detail"].startswith("Le serveur local a rencontré un problème")
    assert "boom" in (data / "crash.log").read_text("utf-8")


def test_the_example_gives_what_the_guide_says(client):
    """The page of the guide (dashboard/app/guide) shows this result."""
    assert client.post("/api/example").json()["repository"].endswith("example")
    scenario = {
        "kind": "signature",
        "target": "shop/prices.py#final_price",
        "signature": "(price: float, country: str) -> float",
    }
    report = client.post("/api/simulate", json=scenario).json()
    impact = report["impact"]
    assert {e["file"] for e in report["errors"]} == {"shop/cart.py", "shop/invoice.py"}
    affected = {a["id"] for a in impact["affected"]}
    assert "shop/checkout.py#checkout" in affected
    assert impact["tests"] == ["tests/test_cart.py#test:test_cart_total"]
