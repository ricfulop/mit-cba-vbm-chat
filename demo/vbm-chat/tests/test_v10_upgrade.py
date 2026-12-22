"""Tests for VBM v10 (vbm_v9 soundness + P0-P3 proving stack) integration in vbm-chat."""

from __future__ import annotations

import asyncio
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx

_APP_DIR = Path(__file__).resolve().parent.parent
if str(_APP_DIR) not in sys.path:
    sys.path.insert(0, str(_APP_DIR))

import backend  # noqa: F401 - ensures inference/dev10/python is on sys.path
import vbm_v9
from backend.config import Settings
from backend.gigalean import GigaLeanBridge
from backend.lean_daemon import ChatVerifierPool
from backend.models import BlockNode, GigaLeanHit
from backend.orchestrator import amplify_tactic_theorem_code
from backend.prompts import repair_prompt


def test_vbm_v9_dev10_runtime_loaded():
    assert vbm_v9.RELEASE_VERSION == "0.1.0-dev.10"
    assert "of_eq_true" in vbm_v9.SAFE_SIMP_PLUMBING
    assert len(vbm_v9.DEFAULT_STRATEGIES_8) == 8


def _test_settings(tmp_path: Path, **overrides: Any) -> Settings:
    return replace(Settings.from_env(), data_dir=tmp_path, **overrides)


def test_s1_chat_verifier_pool_recycles_only_stale_workers(tmp_path: Path):
    settings = _test_settings(tmp_path, lean_enabled=False)
    pool = ChatVerifierPool(settings)

    class _DummyWorker:
        def __init__(self, name: str) -> None:
            self.name = name
            self.closed = 0

        def close(self) -> None:
            self.closed += 1

    w_stale = _DummyWorker("stale")
    w_clean = _DummyWorker("clean")
    pool._idle.extend([w_stale, w_clean])  # type: ignore[arg-type]
    pool._worker_loaded_blocks[id(w_stale)] = {"blk-retired", "blk-ok"}
    pool._worker_loaded_blocks[id(w_clean)] = {"blk-ok"}

    recycled = pool.discard_stale_workers(retired_block_ids=["blk-retired"])
    assert recycled == 1
    assert w_stale.closed == 1
    assert w_clean.closed == 0
    assert pool._worker_loaded_blocks[id(w_stale)] == set()
    assert pool._worker_loaded_blocks[id(w_clean)] == {"blk-ok"}


def test_p0_amplify_tactic_theorem_code():
    code = "theorem Stored.AddZero (n : Nat) : n + 0 = n := by\n  induction n"
    variants = amplify_tactic_theorem_code(code, stored_names=["Stored.Base", "Nat.add_comm"])
    assert len(variants) == 2
    assert "try simp only [Stored.Base]" in variants[0]
    assert "Nat.add_comm" not in variants[0]
    assert "try rfl <;> try omega" in variants[1]
    assert amplify_tactic_theorem_code("theorem Stored.Term : True := trivial") == []


def test_p1_gigalean_circuit_breaker_and_subgoal_retrieval(tmp_path: Path):
    async def _run() -> None:
        calls = 0

        def handler(req: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(500, json={"error": "sqlite malformed"})

        transport = httpx.MockTransport(handler)
        async with httpx.AsyncClient(base_url="https://api.gigalean.org", transport=transport) as client:
            settings = _test_settings(tmp_path, gigalean_offline=False, search_cache_ttl_s=0)
            bridge = GigaLeanBridge(settings, client=client)
            for i in range(3):
                r = await bridge.search(f"Nat.add_{i}", mode="typesearch", limit=2)
                assert r.error is not None
            assert bridge.circuit_open is True
            before = calls
            r4 = await bridge.search("Nat.mul_assoc", mode="typesearch", limit=2)
            assert "circuit breaker" in (r4.error or "").lower()
            assert calls == before

            # Now verify P1 subgoal retrieval succeeds cleanly against a healthy endpoint
            bridge._record_success()

        def ok_handler(req: httpx.Request) -> httpx.Response:
            q = req.url.params.get("q", "")
            return httpx.Response(
                200,
                json={
                    "snapshot_id": "snap-test",
                    "hits": [
                        {
                            "name": q,
                            "kind": "theorem",
                            "repo": "leanprover/lean4",
                            "path": "Init/Data/List/Lemmas.lean",
                            "type_sig": f"theorem {q}",
                            "trust_level": "verified_core",
                            "sorry_free": True,
                        }
                    ],
                },
            )

        async with httpx.AsyncClient(base_url="https://api.gigalean.org", transport=httpx.MockTransport(ok_handler)) as client2:
            settings = _test_settings(tmp_path, gigalean_offline=False, search_cache_ttl_s=0)
            bridge2 = GigaLeanBridge(settings, client=client2)
            hits = await bridge2.retrieve_subgoal_lemmas(
                "∀ xs : List Nat, xs.reverse.reverse = xs",
                "unsolved goals\n⊢ (xs.reverse ++ [a]).reverse = a :: xs",
                failed_code="theorem Stored.T := by rw [List.reverse_append]",
                max_queries=3,
                limit=4,
            )
            names = {h.name for h in hits}
            assert "List.reverse_append" in names

    asyncio.run(_run())


def test_p2_p3_repair_prompt_includes_stuck_goal_midproof_hits_and_ranked_blocks():
    blocks = [
        BlockNode(
            block_id="b1",
            const_name="Stored.UnrelatedMul",
            mod_name="Stored.B_0000000000000001",
            statement="theorem Stored.UnrelatedMul : ∀ n, n * 1 = n",
            pretty_type="∀ n : Nat, n * 1 = n",
        ),
        BlockNode(
            block_id="b2",
            const_name="Stored.RevEq",
            mod_name="Stored.B_0000000000000002",
            statement="theorem Stored.RevEq : ∀ xs, List.reverse xs = xs.reverse",
            pretty_type="∀ xs : List Nat, List.reverse xs = xs.reverse",
        ),
    ]
    hit = GigaLeanHit(
        name="List.reverse_append",
        kind="theorem",
        repo="leanprover/lean4",
        type_sig="∀ l₁ l₂, (l₁ ++ l₂).reverse = l₂.reverse ++ l₁.reverse",
    )
    prompt = repair_prompt(
        "Reverse involution",
        "Stored.RevInv",
        "theorem Stored.RevInv (xs : List Nat) : (List.reverse xs).reverse = xs := by induction xs",
        "unsolved goals\ncase cons\n⊢ (List.reverse xs).reverse = xs",
        "elab",
        False,
        blocks,
        midproof_hits=[hit],
        is_final_round=True,
    )
    assert "EXACT STUCK LEAN SUBGOAL:" in prompt
    assert "⊢ (List.reverse xs).reverse = xs" in prompt
    assert "MID-PROOF GIGALEAN LEMMAS RETRIEVED FOR THIS SUBGOAL:" in prompt
    assert "List.reverse_append" in prompt
    assert "have h_bridge" in prompt
    # P3: Stored.RevEq should rank above Stored.UnrelatedMul
    assert prompt.index("Stored.RevEq") < prompt.index("Stored.UnrelatedMul")
