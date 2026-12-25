"""Comprehensive tests for Phases 1–3 real-time team collaboration (Teams, WS rooms, live streams, cursors, follow, OT co-editing)."""

from __future__ import annotations

from pathlib import Path
import sys
import threading

from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

DEMO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO_ROOT))

from backend.app import create_app  # noqa: E402
from backend.collab import TextOp, apply_op, transform_index, transform_op  # noqa: E402
from backend.models import GigaLeanProfile  # noqa: E402
from test_autoresearch import (  # noqa: E402
    _FakeAutopilotLlm,
    _FakeVerifier,
    _make_settings,
)
from test_gigalean_auth import _AuthFakeGigaLean  # noqa: E402


class _CollabFakeGigaLean(_AuthFakeGigaLean):
    def __init__(self) -> None:
        super().__init__()
        self.profiles["bob"] = GigaLeanProfile(
            handle="bob",
            display_name="Bob Viewer",
            affiliation="MIT Physics",
            profile_url="https://gigalean.org/@bob",
            verified_level="github_verified",
            claimed=True,
        )
        self.keys["bob"] = "bob-key"


def _login(client: TestClient, handle: str, key: str) -> str:
    res = client.post("/api/gigalean/auth/login", json={"handle": handle, "login_key": key})
    assert res.status_code == 200, res.text
    return res.json()["session_token"]


def _recv_until(ws, target_type: str, max_msgs: int = 25) -> dict:
    seen = []
    for _ in range(max_msgs):
        msg = ws.receive_json()
        seen.append(msg.get("type"))
        if msg.get("type") == target_type:
            return msg
    raise AssertionError(f"Did not receive {target_type!r}; saw {seen!r}")


def test_phase1_teams_roles_invites_and_viewer_guards(tmp_path: Path):
    gl = _CollabFakeGigaLean()
    app = create_app(_make_settings(tmp_path / "p1"), _FakeVerifier(), gl, _FakeAutopilotLlm(configured=False))

    with TestClient(app) as client:
        # Unauthenticated team creation -> 401
        assert client.post("/api/teams", json={"name": "NoAuth"}).status_code == 401

        ric_tok = _login(client, "ricfulop", "good-key")
        alice_tok = _login(client, "alice", "alice-key")
        bob_tok = _login(client, "bob", "bob-key")
        ric_h = {"Authorization": f"Bearer {ric_tok}"}
        alice_h = {"Authorization": f"Bearer {alice_tok}"}
        bob_h = {"Authorization": f"Bearer {bob_tok}"}

        # Create team as @ricfulop (owner)
        tr = client.post("/api/teams", json={"name": "CBA Formal Lab", "description": "Navier-Stokes"}, headers=ric_h)
        assert tr.status_code == 200, tr.text
        team = tr.json()
        tid = team["team_id"]
        assert team["my_role"] == "owner" and team["member_count"] == 1

        # Non-member cannot read team or scope
        assert client.get(f"/api/teams/{tid}", headers=alice_h).status_code in (403, 404)
        assert client.get("/api/projects", headers={**alice_h, "X-Vbm-Team-Id": tid}).status_code == 403

        # Add @alice as member, create invite for @bob as viewer
        add_res = client.post(
            f"/api/teams/{tid}/members",
            json={"handle": "@alice", "role": "member"},
            headers=ric_h,
        )
        assert add_res.status_code == 200 and add_res.json()["handle"] == "alice"

        # Member cannot add members or create invites (owner-only)
        assert (
            client.post(f"/api/teams/{tid}/members", json={"handle": "bob", "role": "viewer"}, headers=alice_h).status_code
            == 403
        )
        assert client.post(f"/api/teams/{tid}/invites", json={"role": "viewer"}, headers=alice_h).status_code == 403

        # Owner creates handle-locked invite for @bob
        inv = client.post(
            f"/api/teams/{tid}/invites",
            json={"role": "viewer", "target_handle": "bob", "expires_hours": 24},
            headers=ric_h,
        ).json()
        token = inv["token"]
        assert token.startswith("inv_")

        # Public invite preview works without auth
        prev = client.get(f"/api/teams/invites/{token}").json()
        assert prev["valid"] is True and prev["team_name"] == "CBA Formal Lab" and prev["role"] == "viewer"

        # Wrong handle (@alice) rejected when accepting @bob's locked invite
        assert client.post(f"/api/teams/invites/{token}/accept", headers=alice_h).status_code == 403

        # @bob accepts invite -> becomes viewer
        acc = client.post(f"/api/teams/invites/{token}/accept", headers=bob_h)
        assert acc.status_code == 200 and acc.json()["my_role"] == "viewer"

        # Team-scoped project created by @alice (member)
        alice_team_h = {**alice_h, "X-Vbm-Team-Id": tid}
        bob_team_h = {**bob_h, "X-Vbm-Team-Id": tid}
        ric_team_h = {**ric_h, "X-Vbm-Team-Id": tid}

        pr = client.post(
            "/api/projects",
            json={"name": "Shared Energy Bounds", "shared_vbm": True, "instructions": "Assume smooth u."},
            headers=alice_team_h,
        )
        assert pr.status_code == 200, pr.text
        proj = pr.json()
        pid = proj["project_id"]

        # @alice saves a chat in the team workspace
        cr = client.put(
            "/api/chats/chat_team001",
            json={
                "session_id": proj["vbm_session_id"],
                "project_id": pid,
                "title": "Team Proof 1",
                "turns": [{"turnId": "t1", "question": "Prove lemma", "author": {"handle": "alice"}}],
            },
            headers=alice_team_h,
        )
        assert cr.status_code == 200

        # @bob (viewer) can read team projects & chats, but gets 403 on every write!
        assert len(client.get("/api/projects", headers=bob_team_h).json()) == 1
        assert len(client.get("/api/chats", headers=bob_team_h).json()) == 1
        assert client.get("/api/chats/chat_team001", headers=bob_team_h).status_code == 200
        assert client.post("/api/projects", json={"name": "Forbidden"}, headers=bob_team_h).status_code == 403
        assert client.patch(f"/api/projects/{pid}", json={"name": "Nope"}, headers=bob_team_h).status_code == 403
        assert (
            client.put(
                "/api/chats/chat_team001",
                json={"session_id": proj["vbm_session_id"], "title": "Tamper"},
                headers=bob_team_h,
            ).status_code
            == 403
        )
        assert client.delete("/api/chats/chat_team001", headers=bob_team_h).status_code == 403

        # Last-owner protection: @ricfulop cannot demote or remove self while sole owner
        assert client.patch(f"/api/teams/{tid}/members/ricfulop", json={"role": "member"}, headers=ric_h).status_code == 400
        assert client.delete(f"/api/teams/{tid}/members/ricfulop", headers=ric_h).status_code == 400

        # Promote @alice to owner, then @ricfulop can leave
        assert client.patch(f"/api/teams/{tid}/members/alice", json={"role": "owner"}, headers=ric_h).status_code == 200
        assert client.delete(f"/api/teams/{tid}/members/ricfulop", headers=ric_h).status_code == 200
        assert client.get("/api/projects", headers=ric_team_h).status_code == 403

        # @alice (now owner) revokes an invite and deletes team
        inv2 = client.post(f"/api/teams/{tid}/invites", json={"role": "member"}, headers=alice_h).json()
        assert client.delete(f"/api/teams/{tid}/invites/{inv2['token']}", headers=alice_h).status_code == 200
        assert client.get(f"/api/teams/invites/{inv2['token']}").json()["valid"] is False
        assert client.delete(f"/api/teams/{tid}", headers=alice_h).status_code == 200


def test_phase2_ws_presence_typing_live_stream_and_dag_sync(tmp_path: Path):
    gl = _CollabFakeGigaLean()
    app = create_app(_make_settings(tmp_path / "p2"), _FakeVerifier(), gl, _FakeAutopilotLlm(configured=False))

    with TestClient(app) as client:
        ric_tok = _login(client, "ricfulop", "good-key")
        alice_tok = _login(client, "alice", "alice-key")
        bob_tok = _login(client, "bob", "bob-key")
        ric_h = {"Authorization": f"Bearer {ric_tok}"}
        alice_h = {"Authorization": f"Bearer {alice_tok}"}

        tid = client.post("/api/teams", json={"name": "Live Room Team"}, headers=ric_h).json()["team_id"]
        client.post(f"/api/teams/{tid}/members", json={"handle": "alice", "role": "member"}, headers=ric_h)
        proj = client.post(
            "/api/projects",
            json={"name": "Live Proof", "shared_vbm": True},
            headers={**ric_h, "X-Vbm-Team-Id": tid},
        ).json()
        sid = proj["vbm_session_id"]
        chat_id = "chat_live_room1"

        # Non-member (@bob) receives error frame and is closed with 4403 on WS handshake
        with client.websocket_connect("/api/ws/collab") as ws_bad:
            ws_bad.send_json({"type": "hello", "token": bob_tok, "team_id": tid, "chat_id": chat_id, "session_id": sid})
            err_frame = ws_bad.receive_json()
            assert err_frame["type"] == "error"
            with pytest.raises(WebSocketDisconnect) as exc_info:
                ws_bad.receive_json()
            assert exc_info.value.code == 4403

        # Connect @ricfulop and @alice into the same team chat + VBM session room
        with client.websocket_connect("/api/ws/collab") as ws_ric, client.websocket_connect("/api/ws/collab") as ws_alice:
            ws_ric.send_json(
                {
                    "type": "hello",
                    "token": ric_tok,
                    "team_id": tid,
                    "project_id": proj["project_id"],
                    "chat_id": chat_id,
                    "session_id": sid,
                }
            )
            w_ric = _recv_until(ws_ric, "welcome")
            ric_peer_id = w_ric["peer"]["peer_id"]
            assert w_ric["peer"]["handle"] == "ricfulop"

            ws_alice.send_json(
                {
                    "type": "hello",
                    "token": alice_tok,
                    "team_id": tid,
                    "project_id": proj["project_id"],
                    "chat_id": chat_id,
                    "session_id": sid,
                }
            )
            w_alice = _recv_until(ws_alice, "welcome")
            assert len(w_alice["peers"]) == 2

            joined = _recv_until(ws_ric, "presence.join")
            assert joined["peer"]["handle"] == "alice"

            # Typing draft preview (Option A) broadcasts from @alice to @ricfulop
            ws_alice.send_json({"type": "typing.update", "text": "Can we prove Cauchy-Schwarz?", "is_typing": True})
            upd = _recv_until(ws_ric, "typing.update")
            assert upd["handle"] == "alice"
            assert upd["text"] == "Can we prove Cauchy-Schwarz?"
            assert upd["is_typing"] is True

            # Live chat stream by @ricfulop broadcasts turn.stream to @alice (and excludes sender peer_id)
            stream_resp = client.post(
                "/api/chat/stream",
                json={
                    "session_id": sid,
                    "chat_id": chat_id,
                    "project_id": proj["project_id"],
                    "team_id": tid,
                    "message": "Prove triviality",
                    "model": "neon",
                    "verify_mode": "fast",
                },
                headers={**ric_h, "X-Vbm-Team-Id": tid, "X-Vbm-Peer-Id": ric_peer_id},
            )
            assert stream_resp.status_code == 200

            # @alice receives turn.stream events with @ricfulop author attribution
            ev_msg = _recv_until(ws_alice, "turn.stream")
            assert ev_msg["chat_id"] == chat_id
            assert ev_msg["author"]["handle"] == "ricfulop"
            assert ev_msg["question"] == "Prove triviality"

            # Atomic server-side append_or_update_turn persisted the turn into SQLite!
            detail = client.get(f"/api/chats/{chat_id}", headers={**alice_h, "X-Vbm-Team-Id": tid}).json()
            assert len(detail["turns"]) == 1
            assert detail["turns"][0]["author"]["handle"] == "ricfulop"

            # Verify a claim -> broadcasts dag.sync to @alice
            vr = client.post(
                "/api/claims/verify",
                json={
                    "session_id": sid,
                    "title": "Team Lemma",
                    "const_name": "Stored.TeamLemma1",
                    "lean_code": "theorem Stored.TeamLemma1 : True := trivial",
                    "use_global_cache": False,
                },
                headers={**ric_h, "X-Vbm-Peer-Id": ric_peer_id},
            )
            assert vr.status_code == 200
            dag_sync = _recv_until(ws_alice, "dag.sync")
            assert dag_sync["action"] == "verify_claim"
            assert dag_sync["dag"]["active_count"] == 1
            assert dag_sync["actor"]["handle"] == "ricfulop"

            # Withdraw block -> broadcasts dag.sync withdrawal to @alice
            wd = client.post(
                f"/api/sessions/{sid}/withdraw",
                json={"const_name": "Stored.TeamLemma1"},
                headers={**ric_h, "X-Vbm-Peer-Id": ric_peer_id},
            )
            assert wd.status_code == 200
            dag_wd = _recv_until(ws_alice, "dag.sync")
            assert dag_wd["action"] == "withdraw"
            assert "Stored.TeamLemma1" in dag_wd["retired_const_names"]
            assert dag_wd["dag"]["active_count"] == 0


def test_phase3_ot_unit_convergence():
    """Verify OT transform_op and transform_index preserve convergence on concurrent edits."""
    base = "Assume smooth solutions u(x,t)."
    # Client A inserts "in R^3 " at index 24 (before u)
    op_a = TextOp(rev=1, pos=24, del_len=0, ins_text="in R^3 ")
    # Client B replaces "smooth" (pos 7, len 6) with "C^inf"
    op_b = TextOp(rev=1, pos=7, del_len=6, ins_text="C^inf")

    # Apply A then transformed B
    state_a = apply_op(base, op_a)
    op_b_prime = transform_op(op_b, op_a)
    res_ab = apply_op(state_a, op_b_prime)

    # Apply B then transformed A
    state_b = apply_op(base, op_b)
    op_a_prime = transform_op(op_a, op_b)
    res_ba = apply_op(state_b, op_a_prime)

    assert res_ab == res_ba == "Assume C^inf solutions in R^3 u(x,t)."

    # Caret transformation shifts forward on earlier insert and clamps on enclosing delete
    assert transform_index(20, TextOp(rev=1, pos=5, del_len=0, ins_text="abc")) == 23
    assert transform_index(10, TextOp(rev=1, pos=8, del_len=5, ins_text="x")) == 9


def test_phase3_cursors_follow_mode_and_ws_ot_coediting(tmp_path: Path):
    gl = _CollabFakeGigaLean()
    app = create_app(_make_settings(tmp_path / "p3"), _FakeVerifier(), gl, _FakeAutopilotLlm(configured=False))

    with TestClient(app) as client:
        ric_tok = _login(client, "ricfulop", "good-key")
        alice_tok = _login(client, "alice", "alice-key")
        ric_h = {"Authorization": f"Bearer {ric_tok}"}
        alice_h = {"Authorization": f"Bearer {alice_tok}"}

        tid = client.post("/api/teams", json={"name": "Co-Edit Lab"}, headers=ric_h).json()["team_id"]
        client.post(f"/api/teams/{tid}/members", json={"handle": "alice", "role": "member"}, headers=ric_h)
        proj = client.post(
            "/api/projects",
            json={"name": "Shared Notes Project", "instructions": "Hello world"},
            headers={**ric_h, "X-Vbm-Team-Id": tid},
        ).json()
        pid = proj["project_id"]
        sid = proj["vbm_session_id"]
        chat_id = "chat_coedit1"

        with client.websocket_connect("/api/ws/collab") as ws_ric, client.websocket_connect("/api/ws/collab") as ws_alice:
            ws_ric.send_json({"type": "hello", "token": ric_tok, "team_id": tid, "project_id": pid, "chat_id": chat_id, "session_id": sid})
            w_ric = _recv_until(ws_ric, "welcome")
            assert w_ric["instructions"]["text"] == "Hello world"
            assert w_ric["instructions"]["rev"] == 0

            ws_alice.send_json({"type": "hello", "token": alice_tok, "team_id": tid, "project_id": pid, "chat_id": chat_id, "session_id": sid})
            w_alice = _recv_until(ws_alice, "welcome")
            ric_peer_id = w_ric["peer"]["peer_id"]
            _recv_until(ws_ric, "presence.join")

            # Anchor-relative cursor move (chat claim anchor + DAG block anchor)
            ws_ric.send_json(
                {
                    "type": "cursor.move",
                    "surface": "right",
                    "anchor_id": "t_1",
                    "sub_anchor": "c_1",
                    "rx": 0.42,
                    "ry": 0.31,
                }
            )
            cm = _recv_until(ws_alice, "cursor.move")
            assert cm["handle"] == "ricfulop"
            assert cm["cursor"]["anchor_id"] == "t_1"
            assert cm["cursor"]["sub_anchor"] == "c_1"

            # Follow mode + view.state sync
            ws_alice.send_json({"type": "follow.set", "target_peer_id": ric_peer_id})
            ws_ric.send_json({"type": "view.state", "active_view": "dag", "selected_dag_node_id": "blk_42"})
            vs = None
            for _ in range(10):
                msg = _recv_until(ws_alice, "presence.update")
                if msg["peer"]["peer_id"] == ric_peer_id and msg["peer"]["active_view"] == "dag":
                    vs = msg
                    break
            assert vs is not None and vs["peer"]["selected_dag_node_id"] == "blk_42"

            # Concurrent OT instructions.patch with same base_rev=0!
            # @ricfulop inserts "Lean " at pos 6 ("Hello Lean world")
            ws_ric.send_json(
                {
                    "type": "instructions.patch",
                    "project_id": pid,
                    "base_rev": 0,
                    "pos": 6,
                    "del_len": 0,
                    "ins_text": "Lean ",
                    "caret_start": 11,
                    "caret_end": 11,
                }
            )
            upd_r1 = _recv_until(ws_ric, "instructions.update")
            upd_a1 = _recv_until(ws_alice, "instructions.update")
            assert upd_r1["rev"] == 1 and upd_a1["rev"] == 1

            # @alice sends a concurrent edit STILL based on base_rev=0: append "!" at pos 11
            ws_alice.send_json(
                {
                    "type": "instructions.patch",
                    "project_id": pid,
                    "base_rev": 0,
                    "pos": 11,
                    "del_len": 0,
                    "ins_text": "!",
                    "caret_start": 12,
                    "caret_end": 12,
                }
            )
            upd_r2 = _recv_until(ws_ric, "instructions.update")
            upd_a2 = _recv_until(ws_alice, "instructions.update")
            assert upd_r2["rev"] == 2 and upd_a2["rev"] == 2
            # Transformed pos should be 11 + len("Lean ") = 16!
            assert upd_r2["op"]["pos"] == 16 and upd_r2["op"]["ins_text"] == "!"

        # Verify SQLite persisted the converged OT document ("Hello Lean world!")
        projs = client.get("/api/projects", headers={**alice_h, "X-Vbm-Team-Id": tid}).json()
        assert projs[0]["instructions"] == "Hello Lean world!"
        assert projs[0]["instructions_rev"] == 2


def test_atomic_append_or_update_turn_concurrent(tmp_path: Path):
    """Concurrent turn appends into the same chat never overwrite each other."""
    from backend.workspace_store import WorkspaceStore

    ws = WorkspaceStore(tmp_path / "atomic.db")
    try:
        errors: list[Exception] = []

        def worker(i: int) -> None:
            try:
                ws.append_or_update_turn(
                    "chat_conc1",
                    "team:t1",
                    "ricfulop",
                    session_id="proj_s1",
                    turn={"turnId": f"t_{i}", "question": f"Q{i}", "author": {"handle": f"u{i}"}},
                    title="Concurrent Chat",
                )
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors
        det = ws.get_chat("chat_conc1", "team:t1")
        assert det is not None
        assert len(det["turns"]) == 8
        assert {t["turnId"] for t in det["turns"]} == {f"t_{i}" for i in range(8)}
    finally:
        ws.close()
