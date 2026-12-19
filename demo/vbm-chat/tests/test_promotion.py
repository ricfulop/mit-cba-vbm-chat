"""Phase 3 tests: Monotone GigaLean promotion loop, usefulness gates, dedupe, and API."""

from __future__ import annotations

import asyncio
from pathlib import Path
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
    BlockNode,
    DagEdge,
    DagSnapshot,
    ModelId,
)
from backend.promotion import evaluate_promotion_candidates, promote_job_blocks  # noqa: E402
from backend.store_manager import SessionStoreManager  # noqa: E402
from test_autoresearch import (  # noqa: E402
    _FakeAutopilotLlm,
    _FakeGigaLean,
    _FakeVerifier,
    _make_settings,
)


class _RecordingGigaLean(_FakeGigaLean):
    def __init__(self, *, offline: bool = False, fail_submit: bool = False) -> None:
        super().__init__()
        self.offline = offline
        self.fail_submit = fail_submit
        self.submissions: list[dict[str, Any]] = []
        self.registrations: list[dict[str, Any]] = []

    async def submit_proof(self, **kwargs: Any) -> dict[str, Any]:
        if self.fail_submit:
            raise RuntimeError("GigaLean temporarily unavailable")
        self.submissions.append(dict(kwargs))
        return {"submission_id": f"sub_{len(self.submissions)}"}

    async def register_vbm_block(self, **kwargs: Any) -> dict[str, Any]:
        self.registrations.append(dict(kwargs))
        return {"block_id": f"vbm_{len(self.registrations)}"}


def _node(
    block_id: str,
    const_name: str,
    stmt: str,
    *,
    code: str = "",
    deps: list[str] | None = None,
    dep_names: list[str] | None = None,
    model: str = "Claude Fable 5.2",
    decl_kind: str = "theorem",
    axioms: list[str] | None = None,
    olean_sha256: str = "abc123def456",
    slot: int = 0,
) -> BlockNode:
    lean_code = code or (
        f"def {const_name} : Nat := 1" if decl_kind == "definition" else f"theorem {const_name} : {stmt} := trivial"
    )
    return BlockNode(
        block_id=block_id,
        const_name=const_name,
        mod_name=f"Stored.{block_id}",
        statement=stmt,
        pretty_type=stmt,
        lean_code=lean_code,
        decl_kind=decl_kind,  # type: ignore[arg-type]
        axioms=list(axioms or []),
        direct_dep_ids=list(deps or []),
        direct_dep_names=list(dep_names or []),
        proved_by_model=model,
        olean_sha256=olean_sha256,
        slot=slot,
    )


def test_usefulness_soundness_and_dedupe_gates():
    base_reused = _node("b1", "Stored.BaseReused", "Nat → True", model="Fable", slot=1)
    leaf_a = _node("b2", "Stored.LeafA", "True", deps=["b1"], dep_names=["Stored.BaseReused"], model="Fable", slot=2)
    leaf_b = _node("b3", "Stored.LeafB", "True", deps=["b1"], dep_names=["Stored.BaseReused"], model="Fable", slot=3)
    unused_leaf = _node("b4", "Stored.Unused", "1 = 1", code="theorem Stored.Unused : 1 = 1 := rfl", model="Fable", slot=4)
    relay_src = _node("b5", "Stored.RelaySrc", "2 = 2", code="theorem Stored.RelaySrc : 2 = 2 := rfl", model="Fable", slot=5)
    relay_dst = _node("b6", "Stored.RelayDst", "3 = 3", deps=["b5"], dep_names=["Stored.RelaySrc"], model="Neon", slot=6)
    synth_def = _node("b7", "Stored.SynthV", "Nat → Int", decl_kind="definition", model="T4→T0", slot=7)
    synth_thm = _node("b8", "Stored.SynthSpec", "0 < Stored.SynthV 7", deps=["b7"], dep_names=["Stored.SynthV"], model="T4→T0", slot=8)
    bad_axiom = _node("b9", "Stored.BadAx", "False", axioms=["CustomAxiom"], model="Fable", slot=9)
    bad_sorry = _node("b10", "Stored.BadSorry", "False", code="theorem Stored.BadSorry : False := by sorry", model="Fable", slot=10)

    dag = DagSnapshot(
        session_id="sess_gates",
        active_count=10,
        nodes=[base_reused, leaf_a, leaf_b, unused_leaf, relay_src, relay_dst, synth_def, synth_thm, bad_axiom, bad_sorry],
        edges=[
            DagEdge(source_id="b1", target_id="b2", source_name="Stored.BaseReused", target_name="Stored.LeafA"),
            DagEdge(source_id="b1", target_id="b3", source_name="Stored.BaseReused", target_name="Stored.LeafB"),
            DagEdge(source_id="b5", target_id="b6", source_name="Stored.RelaySrc", target_name="Stored.RelayDst"),
            DagEdge(source_id="b7", target_id="b8", source_name="Stored.SynthV", target_name="Stored.SynthSpec"),
        ],
    )

    cands = evaluate_promotion_candidates(dag, team_solved=False)
    names = {n.const_name: reason for n, _sha, reason in cands}
    assert "Stored.BaseReused" in names and "2 downstream" in names["Stored.BaseReused"]
    assert "Stored.RelaySrc" in names and "cross-model relay" in names["Stored.RelaySrc"]
    assert "Stored.SynthV" in names and "definition" in names["Stored.SynthV"]
    assert "Stored.Unused" not in names
    assert "Stored.BadAx" not in names
    assert "Stored.BadSorry" not in names

    # If team is solved, top-level theorem sinks also qualify.
    solved_cands = evaluate_promotion_candidates(dag, team_solved=True)
    solved_names = {n.const_name for n, _sha, _reason in solved_cands}
    assert "Stored.SynthSpec" in solved_names
    assert "Stored.BadAx" not in solved_names
    assert "Stored.BadSorry" not in solved_names

    # Deduplication by statement SHA skips already-promoted statements.
    already = {sha for _n, sha, _r in cands}
    deduped = evaluate_promotion_candidates(dag, team_solved=False, already_promoted_shas=already)
    assert deduped == []


def test_offline_resilience_and_global_cache(tmp_path: Path):
    settings = _make_settings(tmp_path / "offline")
    stores = SessionStoreManager(settings)
    jstore = JobStore(settings.data_dir / "jobs.db")
    verifier = _FakeVerifier()

    async def _run():
        sess_id = "sess_promo_off"
        # Admit a zero-dep definition + theorem citing it via fake verifier
        target_id1, mod1, out1 = stores.prepare_emission_target(sess_id, "Stored.OffDef", "Nat → Nat", "def Stored.OffDef (n : Nat) : Nat := n")
        v1 = await verifier.verify_theorem_async("Stored.OffDef", "def Stored.OffDef (n : Nat) : Nat := n", mod_name=mod1, out_olean=out1)
        v1.verdict["decl_kind"] = "definition"
        stores.admit_verified(
            sess_id,
            block_id=target_id1,
            mod_name=mod1,
            const_name="Stored.OffDef",
            statement=v1.pretty_type,
            lean_code="def Stored.OffDef (n : Nat) : Nat := n",
            pretty_type=v1.pretty_type,
            title="OffDef",
            summary="",
            verdict=v1.verdict,
            olean_path=out1,
            olean_sha256=v1.olean_sha256,
            proved_by_model="Fable",
            kernel_ms=1.0,
            elab_ms=1.0,
            base_import="Init",
            promote_global=False,
        )
        target_id2, mod2, out2 = stores.prepare_emission_target(sess_id, "Stored.OffThm", "Stored.OffDef 1 = 1", "theorem Stored.OffThm : Stored.OffDef 1 = 1 := rfl")
        v2 = await verifier.verify_theorem_async(
            "Stored.OffThm",
            "theorem Stored.OffThm : Stored.OffDef 1 = 1 := rfl",
            mod_name=mod2,
            out_olean=out2,
            authorized_stored=[],
        )
        v2.verdict["deps"] = ["Stored.OffDef"]
        stores.admit_verified(
            sess_id,
            block_id=target_id2,
            mod_name=mod2,
            const_name="Stored.OffThm",
            statement=v2.pretty_type,
            lean_code="theorem Stored.OffThm : Stored.OffDef 1 = 1 := rfl",
            pretty_type=v2.pretty_type,
            title="OffThm",
            summary="",
            verdict=v2.verdict,
            olean_path=out2,
            olean_sha256=v2.olean_sha256,
            proved_by_model="Neon",
            kernel_ms=1.0,
            elab_ms=1.0,
            base_import="Init",
            promote_global=False,
        )

        run = _RunState(
            run_id="run_off1",
            challenge=_challenge_henon(),
            mode=AutopilotMode.KERNEL_DEMO,
            last_req=AutopilotStartRequest(challenge_id="henon-radius", mode=AutopilotMode.KERNEL_DEMO),
            mathlib=False,
            base_import="Init",
            gl_hits=[],
            teams=[
                _TeamState(
                    team_id="t1",
                    label="Team A",
                    session_id=sess_id,
                    is_solo=False,
                    strategy_basin="test",
                    model_ids=[ModelId.FABLE],
                    frontier=[],
                    best_metric=None,
                    solved=True,
                    status=AutopilotStatus.SOLVED,
                )
            ],
        )
        # Offline GigaLean falls back cleanly to local global cache for zero-dep def
        gl_off = _RecordingGigaLean(offline=True)
        recs1 = await promote_job_blocks(run, stores=stores, gigalean=gl_off, job_store=jstore)
        by_name = {r.const_name: r for r in recs1}
        assert by_name["Stored.OffDef"].status == "global_cached"
        assert by_name["Stored.OffThm"].status == "skipped_offline"

        # Erroring GigaLean never raises
        gl_err = _RecordingGigaLean(fail_submit=True)
        recs_err = await promote_job_blocks(run, stores=stores, gigalean=gl_err, job_store=jstore)
        assert all(r.status in ("failed", "global_cached") for r in recs_err)
        assert "Stored.OffDef" not in {r.const_name for r in recs_err}  # already global_cached & deduped!

    asyncio.run(_run())
    jstore.close()


def test_promotion_api_endpoints_submit_and_register(tmp_path: Path):
    settings = _make_settings(tmp_path / "promo_api")
    gl = _RecordingGigaLean()
    app = create_app(settings, _FakeVerifier(), gl, _FakeAutopilotLlm(configured=False))
    with TestClient(app) as client:
        r = client.post(
            "/api/autopilot/jobs",
            json={
                "challenge_id": "henon-radius",
                "mode": "kernel_demo",
                "verification_mode": "verify",
                "team_count": 1,
                "max_rounds": 4,
                "enable_t4_synthesis": False,
                "auto_publish_gigalean": False,
            },
        )
        assert r.status_code == 200, r.text
        run_id = r.json()["run_id"]

        # Wait for kernel demo job to finish cleanly.
        deadline = time.time() + 10.0
        while time.time() < deadline:
            detail = client.get(f"/api/autopilot/jobs/{run_id}").json()
            if detail["status"] != "running":
                break
            time.sleep(0.05)
        assert detail["status"] in ("solved", "budget_exhausted", "paused")

        # Promote with X-GigaLean-Key triggers submit_proof + register_vbm_block
        pr = client.post(
            f"/api/autopilot/jobs/{run_id}/promote",
            headers={"X-GigaLean-Key": "test-gl-key"},
        )
        assert pr.status_code == 200, pr.text
        promoted = pr.json()
        assert len(promoted) >= 1
        assert all(p["status"] == "registered" for p in promoted)
        assert len(gl.submissions) == len(promoted)
        assert len(gl.registrations) == len(promoted)
        assert gl.registrations[0]["gigalean_key"] == "test-gl-key"

        # Second promote call is idempotent / deduplicated
        pr2 = client.post(f"/api/autopilot/jobs/{run_id}/promote")
        assert pr2.status_code == 200
        assert pr2.json() == []

        # GET /promotions returns persisted history
        hist = client.get(f"/api/autopilot/jobs/{run_id}/promotions")
        assert hist.status_code == 200
        assert len(hist.json()) == len(promoted)

        # Unknown job -> 404
        assert client.get("/api/autopilot/jobs/does_not_exist/promotions").status_code == 404
        assert client.post("/api/autopilot/jobs/does_not_exist/promote").status_code == 404
