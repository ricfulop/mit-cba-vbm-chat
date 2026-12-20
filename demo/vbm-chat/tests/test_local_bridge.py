"""Tests for the zero-dependency loopback Local CLI Subscription Bridge."""

from __future__ import annotations

import json
from pathlib import Path
import stat
import sys
import threading
import urllib.error
import urllib.request

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import vbm_local_bridge as bridge


def _make_mock_cli(path: Path, body: str) -> str:
    path.write_text("#!/usr/bin/env python3\n" + body, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IRUSR)
    return str(path)


@pytest.fixture()
def running_bridge(tmp_path: Path):
    agy = _make_mock_cli(
        tmp_path / "mock_agy",
        """import json, sys
print(json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": "Neon "}}), flush=True)
print(json.dumps({"event": "step_update", "step_update": {"step_type": "agent_response", "text_delta": "OK"}}), flush=True)
print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "usage": {"input_tokens": 11, "output_tokens": 2}}}), flush=True)
""",
    )
    claude = _make_mock_cli(
        tmp_path / "mock_claude",
        """import json, sys
_ = sys.stdin.read()
if "FAIL_TEST" in _:
    print(json.dumps({"type": "result", "is_error": True, "result": "boom"}), flush=True)
    sys.exit(1)
print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Fable "}}}), flush=True)
print(json.dumps({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "OK"}}}), flush=True)
print(json.dumps({"type": "result", "usage": {"input_tokens": 10, "cache_creation_input_tokens": 2, "cache_read_input_tokens": 3, "output_tokens": 4}}), flush=True)
""",
    )
    codex = _make_mock_cli(
        tmp_path / "mock_codex",
        """import json, sys
_ = sys.stdin.read()
print(json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "Astra OK"}}), flush=True)
print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 7, "output_tokens": 5}}), flush=True)
""",
    )
    server = bridge.create_server(
        "127.0.0.1",
        0,
        allowed_origins=("https://demo.example.org",),
        token="vbm_bridge_test_token_123",
        clis={"neon": agy, "fable": claude, "astra": codex},
        timeout_s=10.0,
    )
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{port}", "vbm_bridge_test_token_123", "https://demo.example.org"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


def _req(url: str, *, method: str = "GET", headers: dict[str, str] | None = None, body: dict | None = None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    return urllib.request.urlopen(req, timeout=10)


def test_validate_host_rejects_non_loopback():
    for ok in ("127.0.0.1", "localhost", "::1"):
        assert bridge.validate_host(ok) == ok
    for bad in ("0.0.0.0", "192.168.1.5", "example.com", ""):
        with pytest.raises(ValueError):
            bridge.validate_host(bad)


def test_auth_origin_and_pna_preflight(running_bridge):
    base, token, origin = running_bridge

    # Missing/wrong token rejected with 401 across all endpoints
    for method, path, body in (
        ("GET", "/health", None),
        ("POST", "/v1/complete", {"model": "neon", "messages": [{"role": "user", "content": "hi"}]}),
        ("POST", "/v1/stream", {"model": "neon", "messages": [{"role": "user", "content": "hi"}]}),
    ):
        hdrs = {"Origin": origin, "Content-Type": "application/json"}
        with pytest.raises(urllib.error.HTTPError) as exc:
            _req(f"{base}{path}", method=method, headers=hdrs, body=body)
        assert exc.value.code == 401

        hdrs["X-VBM-Bridge-Token"] = "wrong"
        with pytest.raises(urllib.error.HTTPError) as exc2:
            _req(f"{base}{path}", method=method, headers=hdrs, body=body)
        assert exc2.value.code == 401

    # Disallowed Origin rejected with 403 and NO CORS header
    with pytest.raises(urllib.error.HTTPError) as exc:
        _req(f"{base}/health", headers={"Origin": "https://evil.example", "X-VBM-Bridge-Token": token})
    assert exc.value.code == 403
    assert exc.value.headers.get("Access-Control-Allow-Origin") is None

    # Allowed OPTIONS preflight returns 204 + CORS + Private Network Access
    with _req(f"{base}/v1/stream", method="OPTIONS", headers={"Origin": origin}) as resp:
        assert resp.status == 204
        assert resp.headers.get("Access-Control-Allow-Origin") == origin
        assert resp.headers.get("Access-Control-Allow-Private-Network") == "true"
        assert resp.headers.get("Vary") == "Origin"


def test_health_stream_complete_and_error(running_bridge):
    base, token, origin = running_bridge
    hdrs = {"Origin": origin, "X-VBM-Bridge-Token": token, "Content-Type": "application/json"}

    with _req(f"{base}/health", headers={"Origin": origin, "X-VBM-Bridge-Token": token}) as resp:
        assert resp.status == 200
        h = json.loads(resp.read().decode("utf-8"))
        assert h["ok"] is True
        assert all(h["models"][m]["ready"] is True for m in ("neon", "fable", "astra"))

    for model_id, expected_text, expected_in, expected_out in (
        ("neon", "Neon OK", 11, 2),
        ("fable", "Fable OK", 15, 4),
        ("astra", "Astra OK", 7, 5),
    ):
        with _req(
            f"{base}/v1/stream",
            method="POST",
            headers=hdrs,
            body={"model": model_id, "system_prompt": "Be concise", "messages": [{"role": "user", "content": "test"}]},
        ) as resp:
            assert resp.status == 200
            raw = resp.read().decode("utf-8")
        events = []
        for blk in raw.strip().split("\n\n"):
            ev, data = "", None
            for line in blk.splitlines():
                if line.startswith("event: "):
                    ev = line[7:]
                elif line.startswith("data: "):
                    data = json.loads(line[6:])
            if ev:
                events.append((ev, data))
        assert events[-1][0] == "done"
        assert events[-1][1]["text"] == expected_text
        assert events[-1][1]["input_tokens"] == expected_in
        assert events[-1][1]["output_tokens"] == expected_out
        assert "".join(d["delta"] for e, d in events if e == "delta") == expected_text

    # /v1/complete success
    with _req(
        f"{base}/v1/complete",
        method="POST",
        headers=hdrs,
        body={"model": "fable", "messages": [{"role": "user", "content": "hello"}]},
    ) as resp:
        c = json.loads(resp.read().decode("utf-8"))
        assert c["ok"] is True and c["text"] == "Fable OK" and c["input_tokens"] == 15 and c["output_tokens"] == 4

    # CLI error surfaces cleanly as 502 without hanging
    with pytest.raises(urllib.error.HTTPError) as exc:
        _req(
            f"{base}/v1/complete",
            method="POST",
            headers=hdrs,
            body={"model": "fable", "messages": [{"role": "user", "content": "FAIL_TEST"}]},
        )
    assert exc.value.code == 502
    err_body = json.loads(exc.value.read().decode("utf-8"))
    assert err_body["ok"] is False and "boom" in err_body["error"]


def test_loopback_tls_mode(tmp_path: Path, monkeypatch):
    import shutil
    import ssl

    if not shutil.which("openssl"):
        pytest.skip("openssl not installed")

    monkeypatch.setattr(bridge.Path, "home", lambda: tmp_path)
    server = bridge.create_server(
        "127.0.0.1",
        0,
        allowed_origins=("https://vbm.gigalean.org",),
        token="vbm_bridge_tls_tok_999",
        clis={"neon": "/bin/echo", "fable": None, "astra": None},
        tls=True,
    )
    cert_path = tmp_path / ".local" / "share" / "vbm-bridge" / "loopback.crt"
    assert cert_path.is_file()
    assert bridge._cert_has_server_auth(shutil.which("openssl"), cert_path)
    # A stale cert missing extendedKeyUsage=serverAuth is automatically regenerated.
    cert_path.write_text("stale", encoding="utf-8")
    regen_cert, _ = bridge._ensure_loopback_tls_cert()
    assert bridge._cert_has_server_auth(shutil.which("openssl"), regen_cert)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        req = urllib.request.Request(
            f"https://127.0.0.1:{port}/health",
            headers={"Origin": "https://vbm.gigalean.org", "X-VBM-Bridge-Token": "vbm_bridge_tls_tok_999"},
        )
        with urllib.request.urlopen(req, context=ctx, timeout=5) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["ok"] is True and data["models"]["neon"]["ready"] is True
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)
