"""Phase 1 tests: Durable SQLite job ledger and detached background job runner."""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any

from fastapi.testclient import TestClient

DEMO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO_ROOT))

from backend.app import create_app  # noqa: E402
from backend.job_store import JobStore  # noqa: E402
from backend.models import ModelId, StaticAuditResult  # noqa: E402
from test_autoresearch import (  # noqa: E402
    _FakeAutopilotLlm,
    _FakeGigaLean,
    _FakeVerifier,
    _make_settings,
    _parse_sse,
)


def _wait_job_done(client: TestClient, run_id: str, timeout_s: float = 10.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_s
    last: dict[str, Any] = {}
    while time.monotonic() < deadline:
        r = client.get(f"/api/autopilot/jobs/{run_id}")
        assert r.status_code == 200
        last = r.json()
        if last["status"] != "running":
            return last
        time.sleep(0.05)
    raise AssertionError(f"Job {run_id} did not finish in {timeout_s}s; last={last['status']}")


def test_job_store_restart_recovery_and_replay(tmp_path: Path):
    db_path = tmp_path / "jobs.db"
    js = JobStore(db_path)
    js.upsert_job(
        run_id="job_abc1",
        challenge_id="henon-radius",
        title="Hénon Escape",
        problem="Find tight escape radius",
        mode="kernel_demo",
        verification_mode="verify",
        status="running",
        max_hours=168.0,
        max_rounds=500,
        max_work_tokens=1_000_000,
        enable_t4_synthesis=True,
        auto_publish_gigalean=False,
        state={"run_id": "job_abc1", "teams": []},
    )
    js.append_event("job_abc1", 1, "autopilot.event", {"seq": 1, "title": "First"})
    js.append_event("job_abc1", 2, "autopilot.event", {"seq": 2, "title": "Second"})
    js.append_work_point("job_abc1", {"team_id": "t1", "round": 1, "effective_work_w": 100})
    js.close()

    # Simulate process restart with fresh JobStore handle.
    js2 = JobStore(db_path)
    paused = js2.mark_interrupted_jobs_paused()
    assert paused == 1
    row = js2.get_job("job_abc1")
    assert row is not None and row["status"] == "paused"
    evs_all = js2.get_events_after("job_abc1", after_seq=0)
    assert [e[0] for e in evs_all] == [1, 2]
    evs_after = js2.get_events_after("job_abc1", after_seq=1)
    assert [e[0] for e in evs_after] == [2]
    assert len(js2.get_work_points("job_abc1")) == 1
    js2.close()


def test_durable_jobs_api_lifecycle_and_no_secret_persistence(tmp_path: Path):
    data_dir = tmp_path / "data"
    settings = _make_settings(data_dir)
    secret_key = "sk-super-secret-byok-key-9999"
    gl_key = "glk-secret-write-token-8888"

    app = create_app(settings, _FakeVerifier(), _FakeGigaLean(), _FakeAutopilotLlm(configured=False))
    with TestClient(app) as client:
        r = client.post(
            "/api/autopilot/jobs",
            headers={"X-Gemini-Api-Key": secret_key, "X-GigaLean-Key": gl_key},
            json={
                "challenge_id": "henon-radius",
                "mode": "kernel_demo",
                "verification_mode": "verify",
                "team_count": 1,
                "max_rounds": 120,
                "max_work_tokens": 500_000,
                "max_hours": 168.0,
                "include_solo_baseline": False,
            },
        )
        assert r.status_code == 200
        created = r.json()
        run_id = created["run_id"]
        assert created["max_hours"] == 168.0
        assert created["max_rounds"] == 120

        detail = _wait_job_done(client, run_id)
        assert detail["status"] == "solved"
        assert detail["last_seq"] > 0
        assert len(detail["events"]) > 0
        assert len(detail["work_points"]) > 0

        listed = client.get("/api/autopilot/jobs")
        assert listed.status_code == 200
        assert any(j["run_id"] == run_id for j in listed.json())

        # Full replay from after_seq=0
        ev_full = client.get(f"/api/autopilot/jobs/{run_id}/events?after_seq=0")
        assert ev_full.status_code == 200
        frames = _parse_sse(ev_full.text)
        seqs = [p["seq"] for n, p in frames if n == "autopilot.event"]
        assert seqs and seqs == sorted(seqs)

        # Incremental replay after midpoint
        mid = seqs[len(seqs) // 2]
        ev_inc = client.get(f"/api/autopilot/jobs/{run_id}/events?after_seq={mid}")
        assert ev_inc.status_code == 200
        inc_seqs = [p["seq"] for n, p in _parse_sse(ev_inc.text) if n == "autopilot.event"]
        assert all(s > mid for s in inc_seqs)

        # Steer + pause + stop + resume validation
        steered = client.post(
            f"/api/autopilot/jobs/{run_id}/steer",
            json={"steering_note": "Check sharper constant", "add_subgoal_title": "Sharper R=5 test"},
        )
        assert steered.status_code == 200
        paused = client.post(f"/api/autopilot/jobs/{run_id}/pause")
        assert paused.status_code == 200
        resumed = client.post(
            f"/api/autopilot/jobs/{run_id}/resume",
            json={"extra_rounds": 4, "extra_work_tokens": 12000, "extra_hours": 24.0},
        )
        assert resumed.status_code == 200
        _wait_job_done(client, run_id)
        stopped = client.post(f"/api/autopilot/jobs/{run_id}/stop")
        assert stopped.status_code == 200 and stopped.json()["status"] == "stopped"

        assert client.get("/api/autopilot/jobs/missing99").status_code == 404

    # Guarantee neither BYOK key nor GigaLean write token ever touched SQLite.
    db_file = data_dir / "autoresearch_jobs.db"
    conn = sqlite3.connect(str(db_file))
    dump = "\n".join(conn.iterdump())
    conn.close()
    assert secret_key not in dump
    assert gl_key not in dump
