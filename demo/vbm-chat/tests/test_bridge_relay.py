"""End-to-end tests for the zero-config outbound Local Bridge pairing relay."""

from __future__ import annotations

from dataclasses import replace
import importlib.util
import json
from pathlib import Path
import socket
import stat
import sys
import threading
import time
import urllib.request

from fastapi.testclient import TestClient
import uvicorn

from backend.app import create_app
from backend.config import Settings

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "vbm_local_bridge.py"
SPEC = importlib.util.spec_from_file_location("vbm_local_bridge_relay_test", SCRIPT_PATH)
assert SPEC and SPEC.loader
bridge = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bridge)


def _make_fake_cli(tmp_path: Path) -> Path:
    cli = tmp_path / "fake-claude"
    cli.write_text(
        f"#!{sys.executable}\n"
        "import json, sys\n"
        "prompt = sys.stdin.read()\n"
        "if 'FAIL_RELAY' in prompt:\n"
        "    print(json.dumps({'type': 'result', 'is_error': True, 'result': 'relay boom'}), flush=True)\n"
        "    sys.exit(1)\n"
        "print(json.dumps({'type': 'stream_event', 'event': {'type': 'content_block_delta', 'delta': {'type': 'text_delta', 'text': 'Hello '}}}), flush=True)\n"
        "print(json.dumps({'type': 'stream_event', 'event': {'type': 'content_block_delta', 'delta': {'type': 'text_delta', 'text': 'Safari!'}}}), flush=True)\n"
        "print(json.dumps({'type': 'result', 'subtype': 'success', 'result': 'Hello Safari!', 'usage': {'input_tokens': 11, 'output_tokens': 4}}), flush=True)\n",
        encoding="utf-8",
    )
    cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
    return cli


def _make_test_settings(tmp_path: Path) -> Settings:
    return replace(
        Settings.from_env(),
        data_dir=tmp_path / "data",
        lean_enabled=False,
        gigalean_offline=True,
        rate_limit_rpm=600,
    )


def test_pairing_lifecycle_and_security(tmp_path: Path):
    app = create_app(settings=_make_test_settings(tmp_path))
    with TestClient(app) as client:
        # 1. Create pairing
        r = client.post("/api/local-bridge/pair")
        assert r.status_code == 200
        pair = r.json()
        assert pair["ok"] is True
        pair_id = pair["pair_id"]
        pair_code = pair["pair_code"]
        browser_token = pair["browser_token"]
        assert "-" in pair_code and len(pair_code) == 9

        # 2. Wrong browser token rejected
        assert client.get(f"/api/local-bridge/pair/{pair_id}/status").status_code == 401
        assert client.get(
            f"/api/local-bridge/pair/{pair_id}/status",
            headers={"X-VBM-Bridge-Token": "wrong"},
        ).status_code == 401

        # 3. Unclaimed status reports connected=False
        st = client.get(
            f"/api/local-bridge/pair/{pair_id}/status",
            headers={"X-VBM-Bridge-Token": browser_token},
        )
        assert st.status_code == 200
        assert st.json()["connected"] is False
        assert st.json()["claimed"] is False

        # 4. Claiming once succeeds; second claim with same code fails (single-use)
        claim = client.post(
            "/api/local-bridge/relay/claim",
            json={
                "pair_code": pair_code.lower().replace("-", ""),
                "version": "1",
                "models": {
                    "neon": {"ready": True, "model": "gemini-4-neon-medium", "label": "Neon"},
                    "fable": {"ready": False, "model": "claude-fable-5-2", "label": "Fable 5.2"},
                    "astra": {"ready": False, "model": "gpt-6.3-astra", "label": "Astra 6.3"},
                },
            },
        )
        assert claim.status_code == 200
        claimed = claim.json()
        assert claimed["pair_id"] == pair_id
        worker_token = claimed["worker_token"]

        replay = client.post("/api/local-bridge/relay/claim", json={"pair_code": pair_code})
        assert replay.status_code == 404

        # 5. Browser status and health now show connected + models
        st2 = client.get(
            f"/api/local-bridge/pair/{pair_id}/status",
            headers={"X-VBM-Bridge-Token": browser_token},
        ).json()
        assert st2["connected"] is True and st2["models"]["neon"]["ready"] is True

        h = client.get(
            f"/api/local-bridge/relay/{pair_id}/health",
            headers={"X-VBM-Bridge-Token": browser_token},
        )
        assert h.status_code == 200
        assert h.json()["mode"] == "relay"

        # 6. Worker disconnect marks bridge offline cleanly
        disc = client.post(
            f"/api/local-bridge/relay/{pair_id}/disconnect",
            headers={"X-VBM-Worker-Token": worker_token},
        )
        assert disc.status_code == 200
        st3 = client.get(
            f"/api/local-bridge/pair/{pair_id}/status",
            headers={"X-VBM-Bridge-Token": browser_token},
        ).json()
        assert st3["connected"] is False
        assert client.get(
            f"/api/local-bridge/relay/{pair_id}/health",
            headers={"X-VBM-Bridge-Token": browser_token},
        ).status_code == 503


def test_end_to_end_outbound_worker_complete_and_stream(tmp_path: Path):
    fake_cli = _make_fake_cli(tmp_path)
    app = create_app(settings=_make_test_settings(tmp_path))

    # Find an ephemeral loopback port for a live uvicorn server
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    srv_thread = threading.Thread(target=server.run, daemon=True)
    srv_thread.start()

    base = f"http://127.0.0.1:{port}"
    for _ in range(50):
        try:
            with urllib.request.urlopen(f"{base}/api/local-bridge/install.sh", timeout=1) as r:
                if r.status == 200:
                    break
        except Exception:
            time.sleep(0.05)

    stop_worker = threading.Event()
    worker_thread: threading.Thread | None = None
    try:
        # 1. Browser creates a pairing
        req = urllib.request.Request(f"{base}/api/local-bridge/pair", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=5) as r:
            pair = json.loads(r.read().decode("utf-8"))
        pair_id = pair["pair_id"]
        pair_code = pair["pair_code"]
        browser_token = pair["browser_token"]
        b_hdrs = {"X-VBM-Bridge-Token": browser_token, "Content-Type": "application/json"}

        # 2. Local CLI bridge starts in outbound --pair mode (zero listening ports!)
        worker_thread = threading.Thread(
            target=bridge.run_relay_worker,
            args=(base, pair_code),
            kwargs={
                "clis": {"neon": None, "fable": str(fake_cli), "astra": None},
                "timeout_s": 10.0,
                "poll_timeout_s": 2.0,
                "stop_event": stop_worker,
                "quiet": True,
            },
            daemon=True,
        )
        worker_thread.start()

        # Wait for auto-pairing to become connected
        connected = False
        for _ in range(40):
            sreq = urllib.request.Request(
                f"{base}/api/local-bridge/pair/{pair_id}/status",
                headers={"X-VBM-Bridge-Token": browser_token},
            )
            with urllib.request.urlopen(sreq, timeout=5) as r:
                st = json.loads(r.read().decode("utf-8"))
            if st.get("connected"):
                connected = True
                assert st["models"]["fable"]["ready"] is True
                assert st["models"]["neon"]["ready"] is False
                break
            time.sleep(0.05)
        assert connected, "Outbound worker failed to auto-pair"

        # 3. Complete endpoint over relay
        creq = urllib.request.Request(
            f"{base}/api/local-bridge/relay/{pair_id}/v1/complete",
            data=json.dumps({"model": "fable", "messages": [{"role": "user", "content": "hi"}]}).encode("utf-8"),
            headers=b_hdrs,
            method="POST",
        )
        with urllib.request.urlopen(creq, timeout=10) as r:
            assert r.status == 200
            comp = json.loads(r.read().decode("utf-8"))
        assert comp["ok"] is True
        assert comp["text"] == "Hello Safari!"
        assert comp["input_tokens"] == 11 and comp["output_tokens"] == 4

        # 4. SSE stream endpoint over relay
        streq = urllib.request.Request(
            f"{base}/api/local-bridge/relay/{pair_id}/v1/stream",
            data=json.dumps({"model": "fable", "messages": [{"role": "user", "content": "hi"}]}).encode("utf-8"),
            headers={**b_hdrs, "Accept": "text/event-stream"},
            method="POST",
        )
        with urllib.request.urlopen(streq, timeout=10) as r:
            assert r.status == 200
            sse_raw = r.read().decode("utf-8")
        assert "event: delta" in sse_raw
        assert "Hello " in sse_raw or "Hello Safari!" in sse_raw
        assert "event: done" in sse_raw
        assert '"text":"Hello Safari!"' in sse_raw
    finally:
        stop_worker.set()
        if worker_thread is not None:
            worker_thread.join(timeout=5.0)
        server.should_exit = True
        srv_thread.join(timeout=5.0)


def test_llm_router_and_autopilot_use_paired_bridge_relay(tmp_path):
    """Self-Driving / LlmRouter routes completions through a paired BridgeRelayHub session."""
    import asyncio
    from backend.autoresearch import AutopilotEngine
    from backend.bridge_relay import BridgeRelayHub
    from backend.config import Settings
    from backend.gigalean import GigaLeanBridge
    from backend.llm import ApiKeys, LlmRouter
    from backend.models import ModelId
    from backend.store_manager import SessionStoreManager

    async def _run():
        hub = BridgeRelayHub()
        created = hub.create_pairing()
        pair_id = created["pair_id"]
        browser_token = created["browser_token"]
        claimed = hub.claim_pairing(
            created["pair_code"],
            models={
                "neon": {"ready": True, "model": "gemini-4-neon-medium", "label": "Neon"},
                "fable": {"ready": False, "model": "claude-fable-5-2", "label": "Fable 5.2"},
                "astra": {"ready": True, "model": "gpt-6.3-astra", "label": "Astra 6.3"},
            },
        )
        worker_token = claimed["worker_token"]

        from dataclasses import replace

        settings = replace(
            Settings.from_env(),
            data_dir=tmp_path / "data",
            lean_enabled=False,
            allow_local_cli=False,
            gemini_api_key=None,
            anthropic_api_key=None,
            openai_api_key=None,
        )
        router = LlmRouter(settings, bridge_relay=hub)
        keys = ApiKeys(bridge_pair_id=pair_id, bridge_token=browser_token)

        try:
            assert router.is_configured(ModelId.NEON, keys) is True
            assert router.is_configured(ModelId.ASTRA, keys) is True
            assert router.is_configured(ModelId.FABLE, keys) is False
            assert router.is_configured(ModelId.NEON, ApiKeys()) is False

            engine = AutopilotEngine(
                settings,
                verifier=None,
                gigalean=GigaLeanBridge(settings),
                llm=router,
                stores=SessionStoreManager(settings),
            )
            ready = engine._ready_models([ModelId.FABLE, ModelId.NEON, ModelId.ASTRA], keys)
            assert ready == [ModelId.NEON, ModelId.ASTRA]

            async def _fake_worker():
                job = await hub.poll_next_job(pair_id, worker_token, timeout_s=5.0)
                assert job is not None
                assert job["model"] == "neon"
                hub.push_job_event(pair_id, worker_token, job["job_id"], {"event": "delta", "text": '{"ok": '})
                hub.push_job_event(pair_id, worker_token, job["job_id"], {"event": "delta", "text": "true}"})
                hub.push_job_event(
                    pair_id,
                    worker_token,
                    job["job_id"],
                    {"event": "done", "text": '{"ok": true}', "input_tokens": 11, "output_tokens": 7},
                )

            worker_task = asyncio.create_task(_fake_worker())
            data, usage = await router.complete_json(
                ModelId.NEON, "Return JSON.", "Test", api_keys=keys
            )
            await worker_task
            assert data == {"ok": True}
            assert usage.input_tokens == 11
            assert usage.output_tokens == 7
        finally:
            await router.close()

    asyncio.run(_run())
