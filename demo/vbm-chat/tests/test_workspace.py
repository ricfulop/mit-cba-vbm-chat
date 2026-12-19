"""Tests for Projects, Chat History, shared VBM libraries, scope isolation, guest claim, and TTL protection."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import time

from fastapi.testclient import TestClient

DEMO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO_ROOT))

from backend.app import create_app  # noqa: E402
from backend.store_manager import SessionStoreManager  # noqa: E402
from backend.workspace_store import WorkspaceStore  # noqa: E402
from test_autoresearch import (  # noqa: E402
    _FakeAutopilotLlm,
    _FakeVerifier,
    _make_settings,
)
from test_gigalean_auth import _AuthFakeGigaLean  # noqa: E402


def test_projects_and_chats_crud_shared_vbm_and_search(tmp_path: Path):
    settings = _make_settings(tmp_path / "ws_crud")
    gl = _AuthFakeGigaLean()
    app = create_app(settings, _FakeVerifier(), gl, _FakeAutopilotLlm(configured=False))
    guest_a = {"X-Vbm-Client-Id": "cli_guest_aaaa1111"}
    guest_b = {"X-Vbm-Client-Id": "cli_guest_bbbb2222"}

    with TestClient(app) as client:
        # Missing client id & auth -> 400
        assert client.get("/api/projects").status_code == 400
        assert client.get("/api/chats").status_code == 400

        # Create shared-VBM project
        pr = client.post(
            "/api/projects",
            json={
                "name": "Henon Bounds",
                "description": "Shared escape-radius proofs",
                "shared_vbm": True,
                "default_model": "fable",
                "default_verify_mode": "verify",
            },
            headers=guest_a,
        )
        assert pr.status_code == 200, pr.text
        proj = pr.json()
        pid = proj["project_id"]
        vbm_sid = proj["vbm_session_id"]
        assert proj["shared_vbm"] is True and vbm_sid.startswith("proj_")

        # Admit a T0 block into the project's shared VBM session
        vr = client.post(
            "/api/claims/verify",
            json={
                "session_id": vbm_sid,
                "title": "Base",
                "const_name": "Stored.ProjBase",
                "lean_code": "theorem Stored.ProjBase : True := trivial",
                "use_global_cache": False,
            },
        )
        assert vr.status_code == 200

        # Verify active_blocks updates on GET /api/projects
        plist = client.get("/api/projects", headers=guest_a).json()
        assert len(plist) == 1 and plist[0]["active_blocks"] == 1

        # Save two chats sharing that project's vbm_session_id
        c1 = client.put(
            "/api/chats/chat_alpha111",
            json={
                "session_id": vbm_sid,
                "project_id": pid,
                "title": "First escape proof",
                "model": "fable",
                "verify_mode": "verify",
                "turns": [{"turnId": "t1", "question": "Prove base"}],
                "totals": {"verifiedCount": 1},
                "verified_count": 1,
                "preview": "Base theorem verified",
            },
            headers=guest_a,
        )
        assert c1.status_code == 200, c1.text
        c2 = client.put(
            "/api/chats/chat_beta2222",
            json={
                "session_id": vbm_sid,
                "project_id": pid,
                "title": "Follow-up theorem",
                "turns": [{"turnId": "t2", "question": "Reuse base"}],
                "preview": "Reuses Stored.ProjBase",
            },
            headers=guest_a,
        )
        assert c2.status_code == 200

        # Chat count = 2, pin ordering works, search works
        plist2 = client.get("/api/projects", headers=guest_a).json()
        assert plist2[0]["chat_count"] == 2
        assert client.patch("/api/chats/chat_alpha111", json={"pinned": True}, headers=guest_a).status_code == 200
        clist = client.get("/api/chats", headers=guest_a).json()
        assert clist[0]["chat_id"] == "chat_alpha111" and clist[0]["pinned"] is True
        searched = client.get("/api/chats?q=follow-up", headers=guest_a).json()
        assert [c["chat_id"] for c in searched] == ["chat_beta2222"]
        filtered = client.get(f"/api/chats?project_id={pid}", headers=guest_a).json()
        assert len(filtered) == 2

        # GET chat detail returns turns + live shared DAG
        det = client.get("/api/chats/chat_beta2222", headers=guest_a).json()
        assert len(det["turns"]) == 1 and det["dag"]["active_count"] == 1

        # Scope isolation: Guest B cannot read, mutate, or delete Guest A's data
        assert client.get("/api/projects", headers=guest_b).json() == []
        assert client.get("/api/chats/chat_alpha111", headers=guest_b).status_code == 404
        assert client.put(
            "/api/chats/chat_alpha111",
            json={"session_id": "sess_intrude111", "title": "Hijack"},
            headers=guest_b,
        ).status_code == 403
        assert client.patch(f"/api/projects/{pid}", json={"name": "Nope"}, headers=guest_b).status_code == 404
        assert client.delete("/api/chats/chat_alpha111", headers=guest_b).status_code == 404

        # Deleting one chat does NOT wipe the shared VBM session store still used by project + c2
        assert client.delete("/api/chats/chat_alpha111", headers=guest_a).status_code == 200
        assert client.get(f"/api/sessions/{vbm_sid}/dag").json()["active_count"] == 1

        # Deleting project with delete_chats=False keeps chat_beta2222 unassigned
        assert client.delete(f"/api/projects/{pid}?delete_chats=false", headers=guest_a).status_code == 200
        rem = client.get("/api/chats", headers=guest_a).json()
        assert len(rem) == 1 and rem[0]["chat_id"] == "chat_beta2222" and rem[0]["project_id"] is None

        # Rename & update metadata
        ren = client.patch("/api/chats/chat_beta2222", json={"title": "Renamed Chat"}, headers=guest_a).json()
        assert ren["title"] == "Renamed Chat"

        # Update project works before delete
        pr2 = client.post("/api/projects", json={"name": "Temp"}, headers=guest_a).json()
        upd = client.patch(f"/api/projects/{pr2['project_id']}", json={"name": "Renamed Project"}, headers=guest_a).json()
        assert upd["name"] == "Renamed Project"


def test_claim_guest_workspace_and_ttl_protection(tmp_path: Path):
    settings = _make_settings(tmp_path / "ws_claim")
    gl = _AuthFakeGigaLean()
    app = create_app(settings, _FakeVerifier(), gl, _FakeAutopilotLlm(configured=False))
    guest = {"X-Vbm-Client-Id": "cli_claim_9999aaaa"}

    with TestClient(app) as client:
        pr = client.post("/api/projects", json={"name": "Guest Proj"}, headers=guest).json()
        client.put(
            "/api/chats/chat_guest001",
            json={"session_id": pr["vbm_session_id"], "project_id": pr["project_id"], "title": "Guest Chat"},
            headers=guest,
        )
        summary = client.get("/api/workspace/guest-summary", headers=guest).json()
        assert summary == {"projects": 1, "chats": 1}

        # Claim requires auth
        assert client.post("/api/workspace/claim-guest", headers=guest).status_code == 401

        tok = client.post("/api/gigalean/auth/login", json={"handle": "ricfulop", "login_key": "good-key"}).json()["session_token"]
        auth_headers = {**guest, "Authorization": f"Bearer {tok}"}
        claimed = client.post("/api/workspace/claim-guest", headers=auth_headers).json()
        assert claimed == {"ok": True, "projects_moved": 1, "chats_moved": 1}

        # Now visible under @ricfulop and empty under guest
        assert client.get("/api/projects", headers=guest).json() == []
        ric_projs = client.get("/api/projects", headers={"Authorization": f"Bearer {tok}"}).json()
        assert len(ric_projs) == 1 and ric_projs[0]["owner_handle"] == "ricfulop"
        ric_chats = client.get("/api/chats", headers={"Authorization": f"Bearer {tok}"}).json()
        assert len(ric_chats) == 1 and ric_chats[0]["owner_handle"] == "ricfulop"

    # Purge protection keeps active project/chat sessions past TTL while purging unreferenced ones
    stores = SessionStoreManager(settings)
    ws = WorkspaceStore(settings.data_dir / "workspace.db")
    kept_sid = "sess_keep_11112222"
    drop_sid = "sess_drop_33334444"
    for sid in (kept_sid, drop_sid):
        d = stores.session_dir(sid)
        d.mkdir(parents=True, exist_ok=True)
        db = d / "store.db"
        db.write_bytes(b"sqlite")
        old = time.time() - 48 * 3600
        os.utime(db, (old, old))
        os.utime(d, (old, old))
    ws.upsert_chat("chat_keep1", "guest:g1", "", session_id=kept_sid, title="Kept")
    removed = stores.purge_expired(protected=ws.active_session_ids())
    assert removed == 1
    assert stores.session_dir(kept_sid).exists()
    assert not stores.session_dir(drop_sid).exists()
    ws.close()
