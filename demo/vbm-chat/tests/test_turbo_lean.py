"""Tests for turbo-lean API endpoint, health metadata, and promotion anti-vacuity gate."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from backend.app import create_app
from backend.config import Settings
from backend.models import BlockNode, DagSnapshot
from backend.promotion import evaluate_promotion_candidates
from vbm_v9.turbo_lean import find_turbo_lean_binary


def _make_client(tmp_path: Path) -> TestClient:
    settings = replace(
        Settings.from_env(),
        data_dir=tmp_path,
        gigalean_offline=True,
        lean_enabled=False,
    )
    app = create_app(settings=settings)
    return TestClient(app)


def test_health_exposes_turbo_lean_fields(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        resp = client.get("/api/health")
        assert resp.status_code == 200
        data = resp.json()
        assert data["lean_commit"] == "6be762c4573d467cf3159beda61a8e74cc269a36"
        assert "turbo_lean_available" in data
        assert "turbo_lean_version" in data
        assert "turbo_lean_bwrap" in data
        if find_turbo_lean_binary():
            assert data["turbo_lean_available"] is True
            assert "turbo-lean" in data["turbo_lean_version"]


@pytest.mark.skipif(not find_turbo_lean_binary(), reason="turbo-lean not installed")
def test_turbo_lean_audit_endpoint_valid_vacuous_falsify_and_quarantine(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        # 1. Valid theorem passes audit-spec
        r_ok = client.post(
            "/api/turbo-lean/audit",
            json={"lean_code": "theorem add_comm_t (a b : Nat) : a + b = b + a := Nat.add_comm a b\n"},
        )
        assert r_ok.status_code == 200
        d_ok = r_ok.json()
        assert d_ok["available"] is True
        assert d_ok["ok"] is True
        assert d_ok["audit_spec"]["vacuous"] is False

        # 2. Vacuous precondition rejected
        r_vac = client.post(
            "/api/turbo-lean/audit",
            json={"lean_code": "theorem vac_t (n : Nat) (h : n < 0) : n = 7 := by omega\n"},
        )
        assert r_vac.status_code == 200
        d_vac = r_vac.json()
        assert d_vac["ok"] is False
        assert d_vac["audit_spec"]["vacuous"] is True

        # 3. False conjecture refuted with kernel-certified counterexample
        r_fal = client.post(
            "/api/turbo-lean/audit",
            json={
                "lean_code": "theorem bad_lt5 (n : Nat) : n < 5 := by sorry\n",
                "run_falsify": True,
                "falsify_budget_ms": 4000,
            },
        )
        assert r_fal.status_code == 200
        d_fal = r_fal.json()
        assert d_fal["ok"] is False
        assert d_fal["falsify"]["falsified"] is True
        assert d_fal["falsify"]["kernel_certified"] is True

        # 4. Quarantine verification produces verified VerificationReceipt
        r_q = client.post(
            "/api/turbo-lean/audit",
            json={
                "lean_code": "theorem add_zero_t (n : Nat) : n + 0 = n := Nat.add_zero n\n",
                "run_quarantine": True,
            },
        )
        assert r_q.status_code == 200
        d_q = r_q.json()
        assert d_q["ok"] is True
        assert d_q["quarantine"]["status"] == "t0_kernel_verified"
        assert d_q["quarantine"]["receipt"] is not None
        assert d_q["quarantine"]["receipt_verified"] is True


@pytest.mark.skipif(not find_turbo_lean_binary(), reason="turbo-lean not installed")
def test_promotion_gate_blocks_vacuous_theorem() -> None:
    vacuous_node = BlockNode(
        block_id="blk_vac_1",
        const_name="Stored.vacuous_claim",
        mod_name="Stored.vacuous_claim",
        decl_kind="theorem",
        lean_code="theorem vacuous_claim (n : Nat) (h : n < 0) : n = 99 := by omega",
        pretty_type="forall n : Nat, n < 0 -> n = 99",
        olean_sha256="a" * 64,
        axioms=["propext"],
        status="active",
    )
    good_node = BlockNode(
        block_id="blk_good_1",
        const_name="Stored.add_comm_nat",
        mod_name="Stored.add_comm_nat",
        decl_kind="theorem",
        lean_code="theorem add_comm_nat (a b : Nat) : a + b = b + a := Nat.add_comm a b",
        pretty_type="forall a b : Nat, a + b = b + a",
        olean_sha256="b" * 64,
        axioms=["propext"],
        status="active",
    )
    dag = DagSnapshot(
        session_id="sess_test_1234",
        scope_sha256="c" * 64,
        active_count=2,
        nodes=[vacuous_node, good_node],
        edges=[],
    )
    cands = evaluate_promotion_candidates(dag, team_solved=True)
    const_names = [n.const_name for n, _, _ in cands]
    assert "Stored.add_comm_nat" in const_names
    assert "Stored.vacuous_claim" not in const_names


def test_audit_endpoint_statement_alignment_informal_drift_and_export_bundle(tmp_path: Path) -> None:
    import hashlib
    from backend.prompts import _block_lines

    with _make_client(tmp_path) as client:
        # 1. Statement-specification alignment + informal mismatch works even without falsify
        resp = client.post(
            "/api/turbo-lean/audit",
            json={
                "lean_code": "theorem sub_drift (a b : Nat) : a - b + b = a := by omega\n",
                "informal_statement": "For all positive real numbers a and b, there exists a unique x with a - b + b = a.",
                "include_spec_card": True,
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["statement_alignment"] is not None
        finding_codes = {f["code"] for f in data["statement_alignment"]["findings"]}
        assert "nat_truncated_subtraction" in finding_codes
        assert data["statement_alignment"]["informal_alignment"]["aligned"] is False
        assert data["statement_alignment"]["informal_alignment"]["mismatch_count"] >= 2

        # 2. Local-first session export bundle returns pinned lean-toolchain, manifest & SHA-256s
        exp_resp = client.get("/api/sessions/sess_export_1234/export-bundle")
        assert exp_resp.status_code == 200
        exp = exp_resp.json()
        assert exp["ok"] is True
        assert exp["lean_toolchain"] == "leanprover/lean4:v4.37.1"
        assert exp["authority_policy"]["hosted_registry_role"] == "convenience_cache"
        assert exp["authority_policy"]["authoritative"] is False
        assert "lean-toolchain" in exp["files"]
        assert "lakefile.toml" in exp["files"]
        assert "turbo-lean.toml" in exp["files"]
        assert "Blocks.lean" in exp["files"]
        assert "recheck_local.sh" in exp["files"]
        assert "vbm_manifest.json" in exp["files"]
        for rel, content in exp["files"].items():
            assert hashlib.sha256(content.encode("utf-8")).hexdigest() == exp["file_sha256s"][rel]

    # 3. Name-invariant _block_lines emits structural rewrite hint even for anonymized Stored.B_ names
    anon_node = BlockNode(
        block_id="blk_anon_1",
        const_name="Stored.B_001",
        mod_name="Stored.B_001",
        statement="theorem Stored.B_001 (x y : Nat) : x + y = y + x",
        pretty_type="forall x y : Nat, x + y = y + x",
        status="active",
    )
    lines = _block_lines([anon_node], goal_text="∀ (a b : Nat), a + b = b + a")
    assert "Stored.B_001" in lines
    assert "rw" in lines or "=" in lines

