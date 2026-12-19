"""Tests for GigaLean researcher profile auth, owner-scoped durable jobs, and attribution."""

from __future__ import annotations

import asyncio
from pathlib import Path
import sqlite3
import sys
import time
from typing import Any

from fastapi.testclient import TestClient

DEMO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO_ROOT))

from backend.app import create_app  # noqa: E402
from backend.autoresearch import _RunState, _TeamState, _challenge_henon  # noqa: E402
from backend.job_store import JobStore  # noqa: E402
from backend.models import (  # noqa: E402
    AutopilotMode,
    AutopilotStartRequest,
    AutopilotStatus,
    GigaLeanProfile,
    ModelId,
)
from backend.promotion import promote_job_blocks  # noqa: E402
from backend.store_manager import SessionStoreManager  # noqa: E402
from test_autoresearch import (  # noqa: E402
    _FakeAutopilotLlm,
    _FakeGigaLean,
    _FakeVerifier,
    _make_settings,
)


class _AuthFakeGigaLean(_FakeGigaLean):
    def __init__(self) -> None:
        super().__init__()
        self.offline = False
        self.profiles: dict[str, GigaLeanProfile] = {
            "ricfulop": GigaLeanProfile(
                handle="ricfulop",
                display_name="Ric Fulop",
                affiliation="MIT Center for Bits and Atoms",
                avatar_url="https://avatars.githubusercontent.com/u/37522547?v=4",
                profile_url="https://gigalean.org/@ricfulop",
                verified_level="github_verified",
                claimed=True,
                repo_count=4,
                paper_count=2,
            ),
            "alice": GigaLeanProfile(
                handle="alice",
                display_name="Alice Researcher",
                affiliation="MIT CSAIL",
                profile_url="https://gigalean.org/@alice",
                verified_level="github_verified",
                claimed=True,
            ),
        }
        self.keys: dict[str, str] = {"ricfulop": "good-key", "alice": "alice-key"}
        self.tokens: dict[str, str] = {}
        self.submissions: list[dict[str, Any]] = []
        self.registrations: list[dict[str, Any]] = []

    async def auth_login(self, *, handle: str, login_key: str):
        h = handle.strip().lstrip("@").lower()
        if self.keys.get(h) != login_key:
            raise PermissionError("Invalid GigaLean @handle or sign-in key.")
        tok = f"tok_{h}_{len(self.tokens) + 1}"
        self.tokens[tok] = h
        return tok, self.profiles[h], True, True

    async def auth_me(self, session_token: str, *, force: bool = False):
        h = self.tokens.get(session_token.strip())
        if not h:
            return False, None, False, False
        return True, self.profiles[h], True, True

    async def auth_logout(self, session_token: str) -> bool:
        return self.tokens.pop(session_token.strip(), None) is not None

    async def get_profile(self, handle: str) -> GigaLeanProfile | None:
        return self.profiles.get(handle.strip().lstrip("@").lower())

    async def submit_proof(self, **kwargs: Any) -> dict[str, Any]:
        self.submissions.append(dict(kwargs))
        return {"submission": {"submission_id": f"sub_{len(self.submissions)}", "status": "queued"}}

    async def register_vbm_block(self, **kwargs: Any) -> dict[str, Any]:
        self.registrations.append(dict(kwargs))
        return {"block_id": f"vbm_{len(self.registrations)}"}


def test_gigalean_auth_login_me_logout_and_profile(tmp_path: Path):
    gl = _AuthFakeGigaLean()
    app = create_app(_make_settings(tmp_path / "gl_auth"), _FakeVerifier(), gl, _FakeAutopilotLlm(configured=False))
    with TestClient(app) as client:
        # Unauthenticated auth/me
        me0 = client.get("/api/gigalean/auth/me")
        assert me0.status_code == 200 and me0.json()["authenticated"] is False

        # Bad credentials -> 401
        bad = client.post("/api/gigalean/auth/login", json={"handle": "@ricfulop", "login_key": "wrong"})
        assert bad.status_code == 401

        # Valid login -> returns session_token + profile
        ok = client.post("/api/gigalean/auth/login", json={"handle": "@ricfulop", "login_key": "good-key"})
        assert ok.status_code == 200, ok.text
        body = ok.json()
        assert body["authenticated"] is True
        tok = body["session_token"]
        assert body["profile"]["handle"] == "ricfulop"
        assert body["profile"]["affiliation"] == "MIT Center for Bits and Atoms"

        # Authenticated auth/me
        me1 = client.get("/api/gigalean/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert me1.status_code == 200 and me1.json()["authenticated"] is True
        assert me1.json()["profile"]["handle"] == "ricfulop"

        # Public profile fetch (200 + 404)
        p = client.get("/api/gigalean/profiles/ricfulop")
        assert p.status_code == 200 and p.json()["display_name"] == "Ric Fulop"
        assert client.get("/api/gigalean/profiles/nobody").status_code == 404

        # Logout revokes session
        lo = client.post("/api/gigalean/auth/logout", headers={"Authorization": f"Bearer {tok}"})
        assert lo.status_code == 200 and lo.json()["revoked"] is True
        me2 = client.get("/api/gigalean/auth/me", headers={"Authorization": f"Bearer {tok}"})
        assert me2.status_code == 200 and me2.json()["authenticated"] is False


def test_owner_scoped_jobs_and_legacy_db_migration(tmp_path: Path):
    # First prove JobStore migrates a legacy DB missing owner_handle.
    legacy_db = tmp_path / "legacy_jobs.db"
    conn = sqlite3.connect(str(legacy_db))
    conn.executescript(
        """
        CREATE TABLE jobs (
            run_id TEXT PRIMARY KEY,
            challenge_id TEXT NOT NULL,
            title TEXT NOT NULL,
            problem TEXT NOT NULL,
            mode TEXT NOT NULL,
            verification_mode TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            max_hours REAL NOT NULL,
            max_rounds INTEGER NOT NULL,
            max_work_tokens INTEGER NOT NULL,
            enable_t4_synthesis INTEGER NOT NULL DEFAULT 1,
            auto_publish_gigalean INTEGER NOT NULL DEFAULT 0,
            state_json TEXT NOT NULL
        );
        INSERT INTO jobs VALUES (
            'old1', 'henon-radius', 'Legacy', 'p', 'kernel_demo', 'verify', 'paused',
            1.0, 1.0, 24.0, 6, 10000, 1, 0, '{"run_id":"old1","teams":[]}'
        );
        """
    )
    conn.commit()
    conn.close()
    migrated = JobStore(legacy_db)
    old_row = migrated.get_job("old1")
    assert old_row is not None and old_row["owner_handle"] == ""
    migrated.close()

    gl = _AuthFakeGigaLean()
    app = create_app(_make_settings(tmp_path / "gl_jobs"), _FakeVerifier(), gl, _FakeAutopilotLlm(configured=False))
    with TestClient(app) as client:
        ric_tok = client.post("/api/gigalean/auth/login", json={"handle": "ricfulop", "login_key": "good-key"}).json()["session_token"]
        alice_tok = client.post("/api/gigalean/auth/login", json={"handle": "alice", "login_key": "alice-key"}).json()["session_token"]

        # Create unowned job and Ric-owned job
        j_anon = client.post("/api/autopilot/jobs", json={"challenge_id": "henon-radius", "mode": "kernel_demo", "team_count": 1, "max_rounds": 4, "enable_t4_synthesis": False}).json()
        j_ric = client.post(
            "/api/autopilot/jobs",
            json={"challenge_id": "henon-radius", "mode": "kernel_demo", "team_count": 1, "max_rounds": 4, "enable_t4_synthesis": False},
            headers={"Authorization": f"Bearer {ric_tok}"},
        ).json()
        assert j_anon["owner_handle"] == ""
        assert j_ric["owner_handle"] == "ricfulop"
        assert j_ric["owner_display_name"] == "Ric Fulop"

        # Wait for both kernel demos to finish
        deadline = time.time() + 10.0
        while time.time() < deadline:
            s1 = client.get(f"/api/autopilot/jobs/{j_anon['run_id']}").json()["status"]
            s2 = client.get(f"/api/autopilot/jobs/{j_ric['run_id']}").json()["status"]
            if s1 != "running" and s2 != "running":
                break
            time.sleep(0.05)

        # ?owner=me filters strictly
        assert client.get("/api/autopilot/jobs?owner=me").json() == []
        ric_list = client.get("/api/autopilot/jobs?owner=me", headers={"Authorization": f"Bearer {ric_tok}"}).json()
        assert [j["run_id"] for j in ric_list] == [j_ric["run_id"]]

        # Unauthenticated or wrong user gets 403 on Ric's owned job
        for bad_headers in ({}, {"Authorization": f"Bearer {alice_tok}"}):
            assert client.post(f"/api/autopilot/jobs/{j_ric['run_id']}/pause", headers=bad_headers).status_code == 403
            assert client.post(f"/api/autopilot/jobs/{j_ric['run_id']}/stop", headers=bad_headers).status_code == 403
            assert client.post(f"/api/autopilot/jobs/{j_ric['run_id']}/steer", json={"steering_note": "hi"}, headers=bad_headers).status_code == 403
            assert client.post(f"/api/autopilot/jobs/{j_ric['run_id']}/promote", headers=bad_headers).status_code == 403
            assert client.post(f"/api/autopilot/jobs/{j_ric['run_id']}/resume", json={}, headers=bad_headers).status_code == 403

        # Owner succeeds and promotion attributes to @ricfulop
        assert client.post(f"/api/autopilot/jobs/{j_ric['run_id']}/steer", json={"steering_note": "ok"}, headers={"Authorization": f"Bearer {ric_tok}"}).status_code == 200
        pr = client.post(f"/api/autopilot/jobs/{j_ric['run_id']}/promote", headers={"Authorization": f"Bearer {ric_tok}"})
        assert pr.status_code == 200 and len(pr.json()) >= 1
        assert gl.submissions[0]["author"] == "Ric Fulop (@ricfulop)"
        assert gl.submissions[0]["affiliation"] == "MIT Center for Bits and Atoms"
        assert gl.submissions[0]["auth_token"] == ric_tok
        assert gl.submissions[0]["handle"] == "ricfulop"
        assert "researcher=@ricfulop" in gl.submissions[0]["notes"]

        # Unowned legacy job stays mutable without auth
        assert client.post(f"/api/autopilot/jobs/{j_anon['run_id']}/pause").status_code == 200


def test_publish_gigalean_forwards_auth_and_handle(tmp_path: Path):
    gl = _AuthFakeGigaLean()
    settings = _make_settings(tmp_path / "gl_pub")
    verifier = _FakeVerifier()
    app = create_app(settings, verifier, gl, _FakeAutopilotLlm(configured=False))
    with TestClient(app) as client:
        ric_tok = client.post("/api/gigalean/auth/login", json={"handle": "ricfulop", "login_key": "good-key"}).json()["session_token"]
        sess_id = "sess_pub_auth1"
        v = client.post(
            "/api/claims/verify",
            json={
                "session_id": sess_id,
                "title": "Simple",
                "const_name": "Stored.PubAuth1",
                "lean_code": "theorem Stored.PubAuth1 : True := trivial",
                "use_global_cache": False,
            },
        )
        assert v.status_code == 200
        pub = client.post(
            f"/api/sessions/{sess_id}/publish-gigalean",
            json={
                "session_id": sess_id,
                "title": "Attributed Proof",
                "author": "Ric Fulop",
                "affiliation": "MIT Center for Bits and Atoms",
                "register_vbm_block": True,
            },
            headers={"Authorization": f"Bearer {ric_tok}", "X-GigaLean-Key": "write-key"},
        )
        assert pub.status_code == 200, pub.text
        assert gl.submissions[0]["auth_token"] == ric_tok
        assert gl.submissions[0]["handle"] == "ricfulop"
        assert "Researcher: @ricfulop (https://gigalean.org/@ricfulop)" in gl.submissions[0]["notes"]
        assert gl.registrations[0]["auth_token"] == ric_tok
        assert gl.registrations[0]["handle"] == "ricfulop"
