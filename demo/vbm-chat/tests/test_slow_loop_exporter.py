from __future__ import annotations

import dataclasses
import hashlib
import json
import sys
from pathlib import Path

_CHAT_ROOT = Path(__file__).resolve().parent.parent
if str(_CHAT_ROOT) not in sys.path:
    sys.path.insert(0, str(_CHAT_ROOT))

from backend.config import Settings
from backend.models import BlockNode
from backend.store_manager import SessionStoreManager
from scripts.export_slow_loop_traces import (
    build_trace_record,
    export_slow_loop_traces,
    is_slow_loop_eligible,
)


def test_is_slow_loop_eligible_enforces_t0_gates():
    base = BlockNode(
        block_id="blk-1",
        const_name="Stored.AddZero",
        mod_name="VbmSession.B1",
        statement="theorem Stored.AddZero (n : Nat) : n + 0 = n",
        lean_code="theorem Stored.AddZero (n : Nat) : n + 0 = n := by omega",
        status="active",
        decl_kind="theorem",
        olean_sha256="a" * 64,
        axioms=["propext"],
    )
    assert is_slow_loop_eligible(base) == (True, "ok")
    assert is_slow_loop_eligible(base.model_copy(update={"status": "withdrawn"}))[0] is False
    assert is_slow_loop_eligible(base.model_copy(update={"olean_sha256": ""}))[0] is False
    assert is_slow_loop_eligible(base.model_copy(update={"axioms": ["MyCustomAxiom"]}))[0] is False
    assert is_slow_loop_eligible(
        base.model_copy(update={"lean_code": "theorem Stored.AddZero (n : Nat) : n + 0 = n := by sorry"})
    )[0] is False
    assert is_slow_loop_eligible(base.model_copy(update={"decl_kind": "definition"}))[0] is False


def test_export_slow_loop_traces_end_to_end(tmp_path: Path):
    settings = dataclasses.replace(Settings.from_env(), data_dir=tmp_path)
    mgr = SessionStoreManager(settings)
    code1 = "theorem Stored.Demo_One (n : Nat) : n + 0 = n := by omega"
    stmt1 = "theorem Stored.Demo_One (n : Nat) : n + 0 = n"

    fake_bytes = b"fake-olean-bytes"
    fake_sha = hashlib.sha256(fake_bytes).hexdigest()

    # Admit into session 1 and duplicate into session 2 to verify deduplication
    for sid in ("sess_alpha", "sess_beta"):
        bid, mod, out = mgr.prepare_emission_target(sid, "Stored.Demo_One", stmt1, code1)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(fake_bytes)
        mgr.admit_verified(
            sid,
            block_id=bid,
            mod_name=mod,
            const_name="Stored.Demo_One",
            statement=stmt1,
            lean_code=code1,
            pretty_type="∀ (n : Nat), n + 0 = n",
            title="Demo One",
            summary="n + 0 = n",
            verdict={"ok": True, "axioms": ["propext"], "direct_dep_ids": []},
            olean_path=out,
            olean_sha256=fake_sha,
            proved_by_model="claude-fable",
            kernel_ms=12.4,
            elab_ms=34.2,
            base_import="Init",
        )

    out_jsonl = tmp_path / "slow_loop_traces.jsonl"
    summary = export_slow_loop_traces(tmp_path, out_jsonl)
    assert summary["ok"] is True
    assert summary["stores_scanned"] == 3  # _global + sess_alpha + sess_beta
    assert summary["traces_exported"] == 1
    assert summary["skipped"].get("duplicate") == 2

    rows = [json.loads(line) for line in out_jsonl.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 1
    rec = rows[0]
    assert rec["schema_version"] == "vbm.slow_loop.trace.v1"
    assert rec["quarantine_state"] == "pending_quorum"
    assert rec["trust_tier"] == "T0_KERNEL"
    assert rec["const_name"] == "Stored.Demo_One"
    assert rec["olean_sha256"] == fake_sha
    assert "n + 0 = n" in rec["prompt"]
    assert "by omega" in rec["completion"]

    # Ensure build_trace_record includes Stored.* deps when present
    dep_node = BlockNode(
        block_id="blk-2",
        const_name="Stored.Demo_Two",
        mod_name="VbmSession.B2",
        statement="theorem Stored.Demo_Two (n : Nat) : n + 0 = n",
        lean_code="theorem Stored.Demo_Two (n : Nat) : n + 0 = n := Stored.Demo_One n",
        olean_sha256="c" * 64,
        direct_dep_names=["Stored.Demo_One"],
    )
    dep_rec = build_trace_record(dep_node, session_id="sess_alpha", exported_at_utc="2026-12-23T00:00:00Z")
    assert "Stored.Demo_One" in dep_rec["prompt"]
