"""Tests for VBM headless REST /api/v1/* endpoints and Streamable HTTP MCP /mcp/v1 server."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from fastapi.testclient import TestClient

TESTS_DIR = Path(__file__).resolve().parent
DEMO_ROOT = TESTS_DIR.parent
sys.path.insert(0, str(DEMO_ROOT))
sys.path.insert(0, str(TESTS_DIR))

from test_backend import GAUSS_CODE, ODD_CODE, make_env  # noqa: E402


def _rpc(client: TestClient, method: str, params: dict | None = None, req_id: int | str | None = 1,
         path: str = "/mcp/v1", headers: dict[str, str] | None = None):
    payload: dict = {"jsonrpc": "2.0", "method": method}
    if req_id is not None:
        payload["id"] = req_id
    if params is not None:
        payload["params"] = params
    return client.post(path, json=payload, headers=headers or {})


def test_v1_health_and_discovery_endpoints(tmp_path: Path):
    env = make_env(tmp_path)
    with TestClient(env.app) as client:
        r = client.get("/api/v1/health")
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is True
        assert body["api_version"] == "1.2.0"
        assert body["mcp_endpoint"] == "/mcp/v1"
        assert body["well_known_mcp_url"] == "/.well-known/mcp.json"
        assert body["openapi_url"] == "/openapi.json"
        assert body["lean_ready"] is True
        assert body["mathlib_loaded"] is True
        assert body["lean_toolchain"] == "leanprover/lean4:v4.37.1"

        wk = client.get("/.well-known/mcp.json")
        assert wk.status_code == 200
        manifest = wk.json()
        assert manifest["protocolVersion"] == "2025-11-25"
        assert manifest["transports"][0]["type"] == "streamable-http"
        assert manifest["transports"][0]["url"].endswith("/mcp/v1")
        assert manifest["server"]["companionMcp"] == "https://api.gigalean.org/mcp/v1"
        assert manifest["server"]["wolframPaclet"] == "https://github.com/ricfulop/gigalean-wolfram"
        assert len(manifest["tools"]) == 10
        assert "vbm_verify_lean" in manifest["tools"]
        assert "vbm://wolfram/quickstart.wl" in manifest["resources"]
        assert "POST /api/v1/verify" in manifest["rest"]["endpoints"]

        for endpoint in ("/mcp", "/mcp/v1"):
            info = client.get(endpoint)
            assert info.status_code == 200
            assert info.headers.get("mcp-protocol-version") == "2025-11-25"
            assert info.json()["toolCount"] == 10

            sse = client.get(endpoint, headers={"Accept": "text/event-stream"})
            assert sse.status_code == 405
            assert "POST" in (sse.headers.get("allow") or "")

        schema = client.get("/openapi.json")
        assert schema.status_code == 200
        paths = schema.json()["paths"]
        for expected in (
            "/api/v1/health",
            "/api/v1/verify",
            "/api/v1/audit",
            "/api/v1/t4/screen",
            "/api/v1/sessions/{session_id}/dag",
            "/api/v1/sessions/{session_id}/withdraw",
            "/api/v1/sessions/{session_id}/restore",
            "/api/v1/sessions/{session_id}/probe-retired",
            "/api/v1/sessions/{session_id}/export-bundle",
            "/mcp/v1",
        ):
            assert expected in paths


def test_v1_verify_stateless_and_rejections(tmp_path: Path):
    env = make_env(tmp_path)
    with TestClient(env.app) as client:
        # Stateless verification (no session_id, admit=False)
        res = client.post(
            "/api/v1/verify",
            json={
                "lean_code": GAUSS_CODE,
                "summary": "Twice the n-th triangular number equals n*(n+1).",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["ok"] is True
        assert data["admitted"] is False
        assert data["trust_level"] == "T0_KERNEL"
        assert data["ident"] == "Stored.Gauss_sum"
        assert data["axioms"] == ["propext"]
        assert data["dag"] is None
        assert data["statement_alignment"] is not None

        # `sorry` is rejected by firewall
        sorry_res = client.post(
            "/api/v1/verify",
            json={"lean_code": "theorem bad_thm (n : Nat) : n = n := by sorry"},
        )
        assert sorry_res.status_code == 200
        sdata = sorry_res.json()
        assert sdata["ok"] is False
        assert sdata["stage"] == "firewall"
        assert sdata["trust_level"] == "UNVERIFIED"

        # Syntax rejection (no `:=`)
        bad_syn = client.post("/api/v1/verify", json={"lean_code": "theorem incomplete (n : Nat) : n = n"})
        assert bad_syn.status_code == 200
        assert bad_syn.json()["ok"] is False
        assert bad_syn.json()["stage"] == "syntax"

        # admit=True requires session_id
        no_sid = client.post("/api/v1/verify", json={"lean_code": GAUSS_CODE, "admit": True})
        assert no_sid.status_code == 200
        assert no_sid.json()["ok"] is False
        assert "session_id" in (no_sid.json()["error"] or "")

        # Invalid session_id fails request validation cleanly
        bad_sid = client.post("/api/v1/verify", json={"lean_code": GAUSS_CODE, "session_id": "../escape"})
        assert bad_sid.status_code == 422


def test_v1_verify_admit_cache_dag_withdraw_probe_restore_export(tmp_path: Path):
    env = make_env(tmp_path)
    sid = "wolfram_session_01"
    with TestClient(env.app) as client:
        # 1. Admit first block
        r1 = client.post(
            "/api/v1/verify",
            json={
                "lean_code": GAUSS_CODE,
                "title": "Gauss sum identity",
                "session_id": sid,
                "admit": True,
            },
        )
        assert r1.status_code == 200
        d1 = r1.json()
        assert d1["ok"] is True
        assert d1["admitted"] is True
        assert d1["trust_level"] == "T0_KERNEL"
        assert d1["ident"] == "Stored.Gauss_sum"
        assert len(d1["olean_sha256"]) == 64
        assert d1["dag"]["active_count"] == 1

        # 2. Exact repeat hits session cache
        r1_cached = client.post(
            "/api/v1/verify",
            json={"lean_code": GAUSS_CODE, "session_id": sid, "admit": True},
        )
        assert r1_cached.status_code == 200
        assert r1_cached.json()["trust_level"] == "T0_CACHED"
        assert r1_cached.json()["cache_source"] == "session"

        # 3. Admit dependent block referencing Stored.Gauss_sum
        r2 = client.post(
            "/api/v1/verify",
            json={"lean_code": ODD_CODE, "session_id": sid, "admit": True},
        )
        assert r2.status_code == 200
        d2 = r2.json()
        assert d2["ok"] is True
        assert d2["admitted"] is True
        assert d2["direct_deps"] == ["Stored.Gauss_sum"]
        assert d2["dag"]["active_count"] == 2
        assert len(d2["dag"]["edges"]) == 1

        # 4. Stateless check against session scope does NOT mutate DAG
        dry = client.post(
            "/api/v1/verify",
            json={
                "lean_code": "theorem Stored.Dry_check (n : Nat) : n + n = 2 * n := by have := Stored.Gauss_sum n; omega",
                "session_id": sid,
                "admit": False,
            },
        )
        assert dry.status_code == 200
        assert dry.json()["ok"] is True
        assert dry.json()["admitted"] is False
        assert dry.json()["dag"] is None

        dag = client.get(f"/api/v1/sessions/{sid}/dag")
        assert dag.status_code == 200
        assert dag.json()["active_count"] == 2

        # 5. Export self-contained Lake bundle
        bundle = client.get(f"/api/v1/sessions/{sid}/export-bundle", params={"title": "Wolfram Proof Bundle"})
        assert bundle.status_code == 200
        bdata = bundle.json()
        assert bdata["ok"] is True
        assert bdata["active_count"] == 2
        assert len(bdata["bundle_sha256"]) == 64
        assert "lean-toolchain" in bdata["files"]
        assert "lakefile.toml" in bdata["files"]
        assert "vbm_manifest.json" in bdata["files"]
        assert "recheck_local.sh" in bdata["files"]
        assert any(name.endswith("Blocks.lean") for name in bdata["files"])

        # 6. Cascade withdraw root block -> both retired
        wd = client.post(f"/api/v1/sessions/{sid}/withdraw", json={"const_name": "Stored.Gauss_sum"})
        assert wd.status_code == 200
        wdata = wd.json()
        assert set(wdata["retired_const_names"]) == {"Stored.Gauss_sum", "Stored.Odd_sum"}
        assert wdata["surviving_active_count"] == 0
        assert wdata["dag"]["withdrawn_count"] == 2

        # 7. Probe retired block -> firewall blocks it
        probe = client.post(f"/api/v1/sessions/{sid}/probe-retired", json={"const_name": "Stored.Gauss_sum"})
        assert probe.status_code == 200
        pdata = probe.json()
        assert pdata["blocked"] is True
        assert pdata["stage"] == "firewall"

        # 8. Restore root + dependents -> both active again
        rst = client.post(
            f"/api/v1/sessions/{sid}/restore",
            json={"const_name": "Stored.Gauss_sum", "include_dependents": True},
        )
        assert rst.status_code == 200
        assert rst.json()["dag"]["active_count"] == 2


def test_v1_audit_and_t4_screen(tmp_path: Path):
    env = make_env(tmp_path)
    with TestClient(env.app) as client:
        aud = client.post(
            "/api/v1/audit",
            json={
                "lean_code": "theorem nat_sub_trap (n : Nat) : n - 1 + 1 = n := by omega",
                "informal_statement": "For every integer n, (n - 1) + 1 = n.",
                "include_spec_card": False,
                "run_falsify": False,
                "run_quarantine": False,
            },
        )
        assert aud.status_code == 200
        adata = aud.json()
        assert adata["statement_alignment"] is not None
        assert adata["statement_alignment"]["alignment_status"] == "high_risk"
        # Nat vs integer mismatch is deterministically flagged even without turbo-lean binary
        assert adata["ok"] is False

        # Valid inequality passes T4 screen
        t4_ok = client.post(
            "/api/v1/t4/screen",
            json={
                "variables": [
                    {"name": "x", "low": -3.0, "high": 3.0},
                    {"name": "y", "low": -3.0, "high": 3.0},
                ],
                "property_expr": "x**2 + y**2 >= 2 * x * y - 1e-12",
                "num_samples": 120,
                "seed": 7,
            },
        )
        assert t4_ok.status_code == 200
        assert t4_ok.json()["passed"] is True
        assert t4_ok.json()["trust_level"] == "T4_NUMERIC"
        assert t4_ok.json()["samples_tested"] > 0

        # False conjecture is falsified with concrete counterexample
        t4_bad = client.post(
            "/api/v1/t4/screen",
            json={
                "variables": [{"name": "x", "low": 0.0, "high": 5.0}],
                "property_expr": "x**2 > 2 * x",
                "num_samples": 200,
                "seed": 3,
            },
        )
        assert t4_bad.status_code == 200
        assert t4_bad.json()["passed"] is False
        assert t4_bad.json()["trust_level"] == "T4_FALSIFIED"
        assert t4_bad.json()["counterexample"] is not None


def test_mcp_streamable_http_protocol_and_tools(tmp_path: Path):
    env = make_env(tmp_path)
    sid = "mcp_session_0001"
    with TestClient(env.app) as client:
        # 1. initialize + version negotiation
        init_res = _rpc(
            client,
            "initialize",
            {"protocolVersion": "2024-11-05", "clientInfo": {"name": "wolfram-test", "version": "1.0"}},
            req_id=1,
        )
        assert init_res.status_code == 200
        assert init_res.headers.get("mcp-protocol-version") == "2024-11-05"
        init_body = init_res.json()["result"]
        assert init_body["protocolVersion"] == "2024-11-05"
        assert init_body["serverInfo"]["name"] == "mit-cba-vbm"

        # Unknown future protocol falls back to 2025-11-25
        init_fb = _rpc(client, "initialize", {"protocolVersion": "2099-01-01"}, req_id=2)
        assert init_fb.json()["result"]["protocolVersion"] == "2025-11-25"
        assert init_fb.headers.get("mcp-protocol-version") == "2025-11-25"

        # 2. Notification returns 202
        notif = _rpc(client, "notifications/initialized", req_id=None)
        assert notif.status_code == 202

        # 3. ping
        ping = _rpc(client, "ping", req_id=3)
        assert ping.status_code == 200
        assert ping.json()["result"] == {}

        # 4. tools/list
        tools_res = _rpc(client, "tools/list", req_id=4)
        assert tools_res.status_code == 200
        tool_names = [t["name"] for t in tools_res.json()["result"]["tools"]]
        assert tool_names == [
            "vbm_health",
            "vbm_verify_lean",
            "vbm_turbo_audit",
            "vbm_t4_screen",
            "vbm_dag_get",
            "vbm_dag_withdraw",
            "vbm_dag_restore",
            "vbm_probe_retired",
            "vbm_export_bundle",
            "vbm_gigalean_search",
        ]

        # 5. resources/list & resources/read
        res_list = _rpc(client, "resources/list", req_id=5)
        uris = [r["uri"] for r in res_list.json()["result"]["resources"]]
        assert set(uris) == {
            "vbm://well-known/mcp.json",
            "vbm://api/v1/health",
            "vbm://wolfram/quickstart.wl",
        }
        wl_res = _rpc(client, "resources/read", {"uri": "vbm://wolfram/quickstart.wl"}, req_id=6)
        assert wl_res.status_code == 200
        wl_text = wl_res.json()["result"]["contents"][0]["text"]
        assert "MITCBA`GigaLean`" in wl_text
        assert "VBMVerifyLean" in wl_text

        missing_res = _rpc(client, "resources/read", {"uri": "vbm://missing"}, req_id=7)
        assert missing_res.json()["error"]["code"] == -32002

        # 6. tools/call end-to-end across all tools
        def call_tool(name: str, arguments: dict, req_id: int):
            r = _rpc(client, "tools/call", {"name": name, "arguments": arguments}, req_id=req_id)
            assert r.status_code == 200
            body = r.json()["result"]
            assert body["isError"] is False, body
            return body["structuredContent"]

        h = call_tool("vbm_health", {}, 10)
        assert h["ok"] is True and h["lean_ready"] is True

        v_stateless = call_tool("vbm_verify_lean", {"lean_code": GAUSS_CODE}, 11)
        assert v_stateless["ok"] is True and v_stateless["admitted"] is False

        v_admit = call_tool(
            "vbm_verify_lean",
            {"lean_code": GAUSS_CODE, "session_id": sid, "admit": True, "title": "MCP Gauss"},
            12,
        )
        assert v_admit["ok"] is True and v_admit["admitted"] is True

        aud = call_tool(
            "vbm_turbo_audit",
            {"lean_code": GAUSS_CODE, "include_spec_card": False},
            13,
        )
        assert aud["statement_alignment"] is not None

        t4 = call_tool(
            "vbm_t4_screen",
            {
                "variables": [{"name": "x", "low": -2.0, "high": 2.0}],
                "property_expr": "x**2 >= 0",
                "num_samples": 64,
            },
            14,
        )
        assert t4["passed"] is True
        assert t4["trust_level"] == "T4_NUMERIC"

        dag = call_tool("vbm_dag_get", {"session_id": sid}, 15)
        assert dag["active_count"] == 1

        exp = call_tool("vbm_export_bundle", {"session_id": sid, "title": "MCP Bundle"}, 16)
        assert exp["active_count"] == 1
        assert "vbm_manifest.json" in exp["files"]

        wd = call_tool("vbm_dag_withdraw", {"session_id": sid, "const_name": "Stored.Gauss_sum"}, 17)
        assert wd["surviving_active_count"] == 0

        pr = call_tool("vbm_probe_retired", {"session_id": sid, "const_name": "Stored.Gauss_sum"}, 18)
        assert pr["blocked"] is True

        rst = call_tool("vbm_dag_restore", {"session_id": sid, "const_name": "Stored.Gauss_sum"}, 19)
        assert rst["dag"]["active_count"] == 1

        gl = call_tool("vbm_gigalean_search", {"query": "Nat.Prime", "mode": "hybrid", "limit": 5}, 20)
        assert len(gl["hits"]) >= 1

        # 7. Batch support + error handling
        batch_ok = client.post(
            "/mcp/v1",
            json=[
                {"jsonrpc": "2.0", "id": "b1", "method": "ping"},
                {"jsonrpc": "2.0", "id": "b2", "method": "tools/call", "params": {"name": "vbm_health", "arguments": {}}},
            ],
        )
        assert batch_ok.status_code == 200
        replies = batch_ok.json()
        assert len(replies) == 2
        assert replies[0]["id"] == "b1" and replies[1]["id"] == "b2"

        # Invalid JSON -> -32700
        bad_json = client.post("/mcp/v1", content="{not-json", headers={"Content-Type": "application/json"})
        assert bad_json.status_code == 400
        assert bad_json.json()["error"]["code"] == -32700

        # Empty batch & oversized batch (>20) -> -32600
        assert client.post("/mcp/v1", json=[]).status_code == 400
        oversized = [{"jsonrpc": "2.0", "id": i, "method": "ping"} for i in range(21)]
        assert client.post("/mcp/v1", json=oversized).status_code == 400

        # Unknown method -> -32601; unknown tool -> -32602; bad args -> isError: True
        assert _rpc(client, "nonexistent/method", req_id=30).json()["error"]["code"] == -32601
        assert _rpc(client, "tools/call", {"name": "no_such_tool", "arguments": {}}, req_id=31).json()["error"]["code"] == -32602
        bad_args = _rpc(client, "tools/call", {"name": "vbm_dag_withdraw", "arguments": {"session_id": sid}}, req_id=32)
        assert bad_args.json()["result"]["isError"] is True


def test_vbm_api_key_rate_limit_multiplier(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("VBM_API_KEYS", "testkey_secret_123")
    env = make_env(tmp_path, rate_limit_rpm=1)
    with TestClient(env.app) as client:
        # Anonymous gets 1 RPM -> 2nd hits 429
        r1 = client.post("/api/v1/verify", json={"lean_code": GAUSS_CODE})
        assert r1.status_code == 200
        r2 = client.post("/api/v1/verify", json={"lean_code": GAUSS_CODE})
        assert r2.status_code == 429

        # Keyed caller gets 5x (5 RPM) -> 5 succeed, 6th hits 429
        hdr = {"X-VBM-Api-Key": "testkey_secret_123"}
        for _ in range(5):
            rk = client.post("/api/v1/verify", json={"lean_code": GAUSS_CODE}, headers=hdr)
            assert rk.status_code == 200
        r6 = client.post("/api/v1/verify", json={"lean_code": GAUSS_CODE}, headers=hdr)
        assert r6.status_code == 429


def test_ui_exposes_api_mcp_and_wolfram_drawer(tmp_path: Path):
    env = make_env(tmp_path)
    with TestClient(env.app) as client:
        res = client.get("/")
        assert res.status_code == 200
        html = res.text
        for needle in (
            'id="api-toggle-btn"',
            'id="api-drawer"',
            "https://vbm.gigalean.org/mcp/v1",
            "https://vbm.gigalean.org/api/v1/verify",
            "MITCBA/GigaLean",
            "VBMVerifyProofObject",
            "GigaLeanLLMTools[]",
            "/.well-known/mcp.json",
        ):
            assert needle in html
