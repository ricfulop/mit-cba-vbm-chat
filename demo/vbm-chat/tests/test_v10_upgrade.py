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
    assert "(try simp only [Stored.Base])" in variants[0]
    assert "Nat.add_comm" not in variants[0]
    assert "(rfl; done)" in variants[1] and "(omega; done)" in variants[1] and "(grind; done)" in variants[1]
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
    assert "MID-PROOF RETRIEVED LEMMAS FOR THIS SUBGOAL:" in prompt
    assert "List.reverse_append" in prompt
    assert "have h_bridge" in prompt
    # P3: Stored.RevEq should rank above Stored.UnrelatedMul
    assert prompt.index("Stored.RevEq") < prompt.index("Stored.UnrelatedMul")


def test_mathlib_p0_finishers_and_failing_tail_recovery():
    code = "theorem Stored.Alg (x y : Real) : (x + y)^2 = x^2 + 2*x*y + y^2 := by\n  intro h\n  bad_tactic"
    # Unsolved goals with Mathlib loaded gets the full Mathlib finisher ladder
    unsolved_vars = amplify_tactic_theorem_code(
        code,
        stored_names=["Stored.Helper"],
        mathlib_loaded=True,
        error_text="unsolved goals\n⊢ (x + y)^2 = x^2 + 2*x*y + y^2",
    )
    assert any("(ring; done)" in v and "(linarith; done)" in v and "(grind; done)" in v for v in unsolved_vars)
    assert any("Stored.Helper" in v for v in unsolved_vars)

    # Failing-tail recovery strips the failing final line and applies the finisher ladder
    tail_vars = amplify_tactic_theorem_code(
        code,
        stored_names=["Stored.Helper"],
        mathlib_loaded=True,
        error_text="unknown tactic 'bad_tactic'",
    )
    assert tail_vars
    assert all("bad_tactic" not in v for v in tail_vars)
    assert any("ring" in v and "intro h" in v for v in tail_vars)


def test_mathlib_vs_external_gigalean_hit_partitioning():
    from backend.gigalean import merge_hits, partition_hits
    from backend.prompts import formalizer_system_prompt

    ext_hit = GigaLeanHit(
        name="MyPaper.special_lemma",
        kind="theorem",
        repo="someone/external-paper",
        type_sig="∀ x, x = x",
        trust_level="verified_core",
        sorry_free=True,
    )
    ml_hit = GigaLeanHit(
        name="Real.add_sq",
        kind="theorem",
        repo="leanprover-community/mathlib4",
        type_sig="∀ a b : ℝ, (a + b) ^ 2 = a ^ 2 + 2 * a * b + b ^ 2",
        trust_level="verified_core",
        sorry_free=True,
    )
    mathlib_hits, external_hits = partition_hits([ext_hit, ml_hit])
    assert [h.name for h in mathlib_hits] == ["Real.add_sq"]
    assert [h.name for h in external_hits] == ["MyPaper.special_lemma"]

    merged = merge_hits([[ext_hit, ml_hit]], 4, prefer_mathlib=True)
    assert merged[0].name == "Real.add_sq"

    prompt = formalizer_system_prompt(True, [], [], [ext_hit, ml_hit], 2)
    assert "MATHLIB 4 LEMMAS (already imported — directly callable by exact name):" in prompt
    assert "EXTERNAL GIGALEAN PATTERNS (other repos — orientation only, cannot import directly):" in prompt
    assert prompt.index("Real.add_sq") < prompt.index("MyPaper.special_lemma")


def test_p2_prefix_goal_extraction_and_speculative_bridges():
    from backend.models import VerifyOutcome
    from backend.orchestrator import extract_speculative_bridges, extract_stuck_goal_via_verifier

    class _FakePrefixVerifier:
        def __init__(self) -> None:
            self.calls = 0

        async def verify_theorem_async(self, ident, code, **kwargs):
            self.calls += 1
            # Prefix without bad_step produces a stuck goal state; full proof fails without ⊢
            if "bad_step" not in code:
                return VerifyOutcome(
                    ok=False, stage="elab", ident=ident,
                    error="unsolved goals\nn : Nat\n⊢ n + 0 = n",
                )
            return VerifyOutcome(ok=False, stage="elab", ident=ident, error="type mismatch")

    async def _run():
        v = _FakePrefixVerifier()
        code = "theorem Stored.P (n : Nat) : n + 0 = n := by\n  induction n\n  simp\n  bad_step"
        stuck = await extract_stuck_goal_via_verifier(
            v, "Stored.P", code,
            base_import="Init", direct_stored_mods=[], authorized_stored=[], retired=[],
            diagnostic="type mismatch",
        )
        assert "⊢ n + 0 = n" in stuck
        assert 1 <= v.calls <= 3

    asyncio.run(_run())

    bridge_src = (
        "open Nat\n"
        "theorem Stored.Main (n : Nat) : n + 0 = n := by\n"
        "  have h_bridge : ∀ k : Nat, k + 0 = k := by\n"
        "    intro k\n"
        "    omega\n"
        "  have h_local : n = n := by rfl\n"
        "  exact h_bridge n\n"
    )
    bridges = extract_speculative_bridges(bridge_src, base_ident="Stored.Main")
    assert len(bridges) == 1
    br_ident, br_code = bridges[0]
    assert br_ident == "Stored.Main_H_Bridge"
    assert "theorem Stored.Main_H_Bridge : ∀ k : Nat, k + 0 = k := by" in br_code
    assert "open Nat" in br_code


def test_claim_waves_prompt_caching_and_health_telemetry(tmp_path: Path):
    from fastapi.testclient import TestClient

    from backend.app import create_app
    from backend.llm import LlmRouter
    from backend.orchestrator import _partition_claim_waves

    specs = [
        {"ident": "Stored.A", "lean_code": "theorem Stored.A : 1 = 1 := by rfl"},
        {"ident": "Stored.B", "lean_code": "theorem Stored.B : 2 = 2 := by rfl"},
        {"ident": "Stored.C", "lean_code": "theorem Stored.C : 1 = 1 := by exact Stored.A"},
    ]
    waves = _partition_claim_waves(specs)
    assert len(waves) == 2
    assert [s["ident"] for _, s in waves[0]] == ["Stored.A", "Stored.B"]
    assert [s["ident"] for _, s in waves[1]] == ["Stored.C"]

    settings = _test_settings(tmp_path, lean_enabled=False, gigalean_offline=True)
    router = LlmRouter(settings)
    short_payload = router._anthropic_payload("claude-test", "SHORT", [("user", "hi")], 100, 0.1, stream=False)
    assert short_payload["system"] == "SHORT"
    long_sys = "X" * 2500
    long_payload = router._anthropic_payload("claude-test", long_sys, [("user", "hi")], 100, 0.1, stream=False)
    assert isinstance(long_payload["system"], list)
    assert long_payload["system"][0]["cache_control"] == {"type": "ephemeral"}

    app = create_app(settings=settings)
    with TestClient(app) as client:
        h = client.get("/api/health").json()
        assert h["vbm_version"] == "0.1.0-dev.10"
        assert "p0_saves" in h["v10_telemetry"]
        assert "fanout_saves" in h["v10_telemetry"]
        assert "bridge_promotions" in h["v10_telemetry"]


def test_repair_fanout_parallel_orthogonal_strategy_wins(tmp_path: Path):
    from backend.llm import ApiKeys, LlmUsage
    from backend.models import ClaimRecord, ModelId, TrustLevel, VerifyOutcome
    from backend.orchestrator import ChatOrchestrator, LeanState, v10_telemetry
    from backend.store_manager import SessionStoreManager

    class _FanoutVerifier:
        def health(self) -> dict[str, Any]:
            return {"ok": True, "ready": True, "mathlib_loaded": True, "base_mods": ["Mathlib"]}

        async def verify_theorem_async(self, ident, code, **kwargs):
            if "exact trivial" in code:
                import hashlib

                out = kwargs.get("out_olean")
                raw = b"fake-olean"
                if out is not None:
                    Path(out).parent.mkdir(parents=True, exist_ok=True)
                    Path(out).write_bytes(raw)
                return VerifyOutcome(
                    ok=True,
                    stage="done",
                    ident=ident,
                    pretty_type="True",
                    olean_path=str(out) if out else "",
                    olean_sha256=hashlib.sha256(raw).hexdigest(),
                    verdict={"ok": True, "axioms": [], "direct_deps": []},
                    kernel_ms=1.2,
                    elab_ms=3.4,
                )
            return VerifyOutcome(ok=False, stage="elab", ident=ident, error="unsolved goals\n⊢ True")

    class _FanoutLlm:
        def resolve_model_name(self, model, override=None):
            return "test-model"

        async def complete_json(self, model, system_prompt, user_prompt, **kwargs):
            u = LlmUsage(input_tokens=10, output_tokens=10, model_name="test-model", elapsed_ms=1.0)
            if "ORTHOGONAL STRATEGY" in user_prompt:
                return {"lean_code": "theorem Stored.Fan : True := by\n  exact trivial"}, u
            return {"lean_code": "theorem Stored.Fan : True := by\n  skip"}, u

    class _NoopGigaLean:
        offline = True

    async def _run():
        settings = _test_settings(tmp_path, lean_enabled=True, gigalean_offline=True, repair_fanout=2, max_repair_rounds=1)
        stores = SessionStoreManager(settings)
        orch = ChatOrchestrator(settings, _FanoutVerifier(), _NoopGigaLean(), _FanoutLlm(), stores, lean_state=LeanState(ready=True))
        before = v10_telemetry.snapshot()["fanout_saves"]
        claim = ClaimRecord(
            claim_id="c1",
            title="Fanout test",
            const_name="Stored.Fan",
            lean_code="theorem Stored.Fan : True := by\n  skip",
        )
        res = await orch._verify_code(
            "sess-fanout-01",
            claim,
            ModelId.NEON,
            None,
            ApiKeys(),
            allow_repair=True,
            use_global=False,
            turn=None,
        )
        assert res.trust_level == TrustLevel.T0_KERNEL
        assert "exact trivial" in res.lean_code
        assert v10_telemetry.snapshot()["fanout_saves"] == before + 1

    asyncio.run(_run())


def test_progressive_fanout_uses_k1_then_escalates_to_k2(tmp_path: Path):
    from backend.llm import ApiKeys, LlmUsage
    from backend.models import ClaimRecord, ModelId, TrustLevel, VerifyOutcome
    from backend.orchestrator import ChatOrchestrator, LeanState, v10_telemetry
    from backend.store_manager import SessionStoreManager

    class _ProgressiveVerifier:
        def health(self) -> dict[str, Any]:
            return {"ok": True, "ready": True, "mathlib_loaded": True, "base_mods": ["Mathlib"]}

        async def verify_theorem_async(self, ident, code, **kwargs):
            if "exact trivial" in code:
                import hashlib

                out = kwargs.get("out_olean")
                raw = b"fake-olean-2"
                if out is not None:
                    Path(out).parent.mkdir(parents=True, exist_ok=True)
                    Path(out).write_bytes(raw)
                return VerifyOutcome(
                    ok=True, stage="done", ident=ident, pretty_type="True",
                    olean_path=str(out) if out else "", olean_sha256=hashlib.sha256(raw).hexdigest(),
                    verdict={"ok": True, "axioms": [], "direct_deps": []},
                    kernel_ms=1.0, elab_ms=2.0,
                )
            return VerifyOutcome(ok=False, stage="elab", ident=ident, error="unsolved goals\n⊢ True")

    class _ProgressiveLlm:
        def __init__(self) -> None:
            self.calls: list[bool] = []

        def resolve_model_name(self, model, override=None):
            return "test-model"

        async def complete_json(self, model, system_prompt, user_prompt, **kwargs):
            is_ortho = "ORTHOGONAL STRATEGY" in user_prompt
            self.calls.append(is_ortho)
            u = LlmUsage(input_tokens=10, output_tokens=10, model_name="test-model", elapsed_ms=1.0)
            if is_ortho:
                return {"lean_code": "theorem Stored.Prog : True := by\n  exact trivial"}, u
            return {"lean_code": "theorem Stored.Prog : True := by\n  skip"}, u

    class _NoopGigaLean:
        offline = True

    async def _run():
        settings = _test_settings(tmp_path, lean_enabled=True, gigalean_offline=True, repair_fanout=2, max_repair_rounds=2)
        stores = SessionStoreManager(settings)
        llm = _ProgressiveLlm()
        orch = ChatOrchestrator(settings, _ProgressiveVerifier(), _NoopGigaLean(), llm, stores, lean_state=LeanState(ready=True))
        claim = ClaimRecord(
            claim_id="c1", title="Prog test", const_name="Stored.Prog",
            lean_code="theorem Stored.Prog : True := by\n  skip",
        )
        res = await orch._verify_code(
            "sess-prog-01", claim, ModelId.NEON, None, ApiKeys(),
            allow_repair=True, use_global=False, turn=None,
        )
        assert res.trust_level == TrustLevel.T0_KERNEL
        # Round 1 used k=1 (False); Round 2 escalated to k=2 (False, True) => 3 total calls (not 4).
        assert llm.calls == [False, False, True]

    asyncio.run(_run())


def test_native_batch_typesearch_single_rtt_and_prefer_mathlib(tmp_path: Path):
    import json as _json

    async def _run() -> None:
        seen_requests: list[tuple[str, str, dict[str, Any]]] = []

        def batch_handler(req: httpx.Request) -> httpx.Response:
            if req.method == "POST" and req.url.path in ("/api/v1/subgoal-retrieve", "/api/v1/typesearch/batch"):
                body = _json.loads(req.content.decode("utf-8"))
                seen_requests.append((req.method, req.url.path, body))
                return httpx.Response(
                    200,
                    headers={"x-snapshot-id": "snap-batch-1"},
                    json={
                        "ok": True,
                        "snapshot_id": "snap-batch-1",
                        "merged_hits": [
                            {
                                "name": "List.reverse_append",
                                "kind": "theorem",
                                "repo": "leanprover/lean4",
                                "path": "Init/Data/List/Lemmas.lean",
                                "type_sig": "∀ l₁ l₂, (l₁ ++ l₂).reverse = l₂.reverse ++ l₁.reverse",
                                "trust_level": "verified_core",
                                "sorry_free": True,
                                "is_mathlib_core": True,
                            }
                        ],
                    },
                )
            seen_requests.append((req.method, req.url.path, dict(req.url.params)))
            return httpx.Response(200, json={"snapshot_id": "snap-batch-1", "hits": []})

        async with httpx.AsyncClient(base_url="https://api.gigalean.org", transport=httpx.MockTransport(batch_handler)) as client:
            settings = _test_settings(tmp_path, gigalean_offline=False, search_cache_ttl_s=0)
            bridge = GigaLeanBridge(settings, client=client)
            hits = await bridge.retrieve_subgoal_lemmas(
                "∀ xs : List Nat, xs.reverse.reverse = xs",
                "unsolved goals\n⊢ (xs.reverse ++ [a]).reverse = a :: xs",
                failed_code="theorem Stored.T := by rw [List.reverse_append]",
                max_queries=4,
                limit=6,
            )
            assert len(hits) == 1
            assert hits[0].name == "List.reverse_append"
            assert bridge.snapshot_id == "snap-batch-1"
            # Exactly ONE HTTP call via Stage 3 POST /api/v1/subgoal-retrieve
            assert len(seen_requests) == 1
            method, path, payload = seen_requests[0]
            assert method == "POST" and path == "/api/v1/subgoal-retrieve"
            assert payload["prefer_mathlib"] is True
            assert payload["exclude_private"] is True
            assert payload["sorry_free"] is True

            # Planner batched type search uses single-RTT POST /api/v1/typesearch/batch
            batch_res = await bridge.search_types_batch(["List.reverse_append", "List.reverse_reverse"])
            assert len(batch_res.hits) == 1
            m_b, p_b, payload_b = seen_requests[1]
            assert m_b == "POST" and p_b == "/api/v1/typesearch/batch"
            assert payload_b["prefer_mathlib"] is True and payload_b["exclude_private"] is True

            # Single GET search also passes prefer_mathlib=true and exclude_private=true
            await bridge.search("List.reverse_append", mode="typesearch", limit=4)
            m2, p2, params2 = seen_requests[2]
            assert m2 == "GET" and p2 == "/api/v1/typesearch"
            assert params2.get("prefer_mathlib") == "true"
            assert params2.get("exclude_private") == "true"

    asyncio.run(_run())


def test_cslib_prefer_cslib_bridge_and_overlay_path_assembly(tmp_path: Path):
    import json as _json
    from backend.gigalean import is_cslib_hit, merge_hits
    from backend.lean_daemon import _resolve_lean_paths_and_cslib

    cslib_hit = GigaLeanHit(
        name="Cslib.Automata.DA.FinAcc",
        kind="structure",
        repo="leanprover/cslib",
        type_sig="Type",
        trust_level="verified_core",
        sorry_free=True,
    )
    ext_hit = GigaLeanHit(
        name="Other.Automata.DFA",
        kind="structure",
        repo="someone/other-repo",
        type_sig="Type",
        trust_level="verified_core",
        sorry_free=True,
    )
    mathlib_hit = GigaLeanHit(
        name="Mathlib.Automata.DFA",
        kind="structure",
        repo="leanprover-community/mathlib4",
        type_sig="Type",
        trust_level="verified_core",
        sorry_free=True,
    )
    assert is_cslib_hit(cslib_hit) is True
    assert is_cslib_hit(ext_hit) is False
    ranked = merge_hits([[ext_hit, mathlib_hit, cslib_hit]], 4, prefer_mathlib=True, prefer_cslib=True)
    assert [h.name for h in ranked] == [
        "Cslib.Automata.DA.FinAcc",
        "Mathlib.Automata.DFA",
        "Other.Automata.DFA",
    ]

    async def _run() -> None:
        seen: list[tuple[str, str, Any]] = []

        def handler(req: httpx.Request) -> httpx.Response:
            if req.method == "POST":
                body = _json.loads(req.content.decode("utf-8"))
                seen.append((req.method, req.url.path, body))
                return httpx.Response(
                    200,
                    json={
                        "ok": True,
                        "snapshot_id": "snap-cslib",
                        "prefer_cslib": True if body.get("domain") == "computer-science-verification" else body.get("prefer_cslib"),
                        "declarations": [
                            {
                                "name": "Mathlib.LTS.Bisim",
                                "kind": "def",
                                "repo": "leanprover-community/mathlib4",
                                "path": "Mathlib/LTS.lean",
                                "type_sig": "Prop",
                                "trust_level": "verified_core",
                                "sorry_free": True,
                            },
                            {
                                "name": "Cslib.LTS.Bisimilarity",
                                "kind": "def",
                                "repo": "leanprover/cslib",
                                "path": "Cslib/Foundations/Semantics/LTS/Bisimulation.lean",
                                "type_sig": "Prop",
                                "trust_level": "verified_core",
                                "sorry_free": True,
                            },
                        ],
                        "papers": [],
                        "merged_hits": [
                            {
                                "name": "Mathlib.LTS.Bisim",
                                "kind": "def",
                                "repo": "leanprover-community/mathlib4",
                                "path": "Mathlib/LTS.lean",
                                "type_sig": "Prop",
                                "trust_level": "verified_core",
                                "sorry_free": True,
                            },
                            {
                                "name": "Cslib.LTS.Bisimilarity",
                                "kind": "def",
                                "repo": "leanprover/cslib",
                                "path": "Cslib/Foundations/Semantics/LTS/Bisimulation.lean",
                                "type_sig": "Prop",
                                "trust_level": "verified_core",
                                "sorry_free": True,
                            },
                        ],
                    },
                )
            seen.append((req.method, req.url.path, dict(req.url.params)))
            return httpx.Response(200, json={"snapshot_id": "snap-cslib", "hits": []})

        async with httpx.AsyncClient(base_url="https://api.gigalean.org", transport=httpx.MockTransport(handler)) as client:
            settings = _test_settings(tmp_path, gigalean_offline=False, search_cache_ttl_s=60.0)
            bridge = GigaLeanBridge(settings, client=client)

            # Cache key must isolate prefer_cslib=None vs False vs True; None omits wire key
            r_none = await bridge.search("Bisimilarity", mode="hybrid", limit=4, prefer_cslib=None)
            r_false = await bridge.search("Bisimilarity", mode="hybrid", limit=4, prefer_cslib=False)
            r_true = await bridge.search("Bisimilarity", mode="hybrid", limit=4, prefer_cslib=True)
            assert len(seen) == 3
            assert "prefer_cslib" not in seen[0][2]
            assert seen[1][2].get("prefer_cslib") is False
            assert seen[2][2].get("prefer_cslib") is True
            assert r_none.hits[0].name == "Mathlib.LTS.Bisim"
            assert r_false.hits[0].name == "Mathlib.LTS.Bisim"
            assert r_true.hits[0].name == "Cslib.LTS.Bisimilarity"

            # Server-side auto-activated prefer_cslib=True must not be clobbered by merge_hits
            r_auto = await bridge.search(
                "Bisimilarity",
                mode="hybrid",
                domain="computer-science-verification",
                limit=4,
                prefer_cslib=None,
            )
            assert "prefer_cslib" not in seen[3][2]
            assert r_auto.hits[0].name == "Cslib.LTS.Bisimilarity"

            await bridge.search("Bisimilarity", mode="typesearch", limit=4, prefer_cslib=True)
            assert seen[4][0] == "GET" and seen[4][2].get("prefer_cslib") == "true"

            await bridge.search_types_batch(["Cslib.LTS.Bisimilarity"], prefer_cslib=True)
            assert seen[5][1] == "/api/v1/typesearch/batch"
            assert seen[5][2].get("prefer_cslib") is True

            # Auto-detect Cslib hint inside retrieve_subgoal_lemmas
            await bridge.retrieve_subgoal_lemmas(
                "Cslib.LTS.Bisimilarity lts s1 s2",
                "⊢ Cslib.LTS.Bisimilarity lts s1 s2",
                max_queries=2,
                limit=4,
            )
            assert seen[6][1] == "/api/v1/subgoal-retrieve"
            assert seen[6][2].get("prefer_cslib") is True

        # Non-200 POST fallbacks preserve prefer_cslib=True down to GET /api/v1/typesearch
        fb_seen: list[tuple[str, str, Any]] = []

        def fallback_handler(req: httpx.Request) -> httpx.Response:
            if req.method == "POST":
                fb_seen.append((req.method, req.url.path, _json.loads(req.content.decode("utf-8"))))
                return httpx.Response(503, json={"error": "fallback"})
            fb_seen.append((req.method, req.url.path, dict(req.url.params)))
            return httpx.Response(
                200,
                json={
                    "snapshot_id": "snap-fb",
                    "prefer_cslib": True,
                    "hits": [
                        {
                            "name": "Mathlib.Automata.DFA",
                            "kind": "structure",
                            "repo": "leanprover-community/mathlib4",
                            "type_sig": "Type",
                            "trust_level": "verified_core",
                            "sorry_free": True,
                        },
                        {
                            "name": "Cslib.Automata.DA.FinAcc",
                            "kind": "structure",
                            "repo": "leanprover/cslib",
                            "type_sig": "Type",
                            "trust_level": "verified_core",
                            "sorry_free": True,
                        },
                    ],
                },
            )

        async with httpx.AsyncClient(base_url="https://api.gigalean.org", transport=httpx.MockTransport(fallback_handler)) as fb_client:
            fb_settings = _test_settings(tmp_path, gigalean_offline=False, search_cache_ttl_s=0.0)
            fb_bridge = GigaLeanBridge(fb_settings, client=fb_client)
            r_fb = await fb_bridge.search("DA.FinAcc", mode="hybrid", limit=4, prefer_cslib=True)
            assert r_fb.hits[0].name == "Cslib.Automata.DA.FinAcc"
            ts_gets = [p for m, path, p in fb_seen if m == "GET" and path == "/api/v1/typesearch"]
            assert ts_gets and ts_gets[-1].get("prefer_cslib") == "true"

            r_bfb = await fb_bridge.search_types_batch(["DA.FinAcc"], prefer_cslib=True)
            assert r_bfb.hits[0].name == "Cslib.Automata.DA.FinAcc"
            ts_gets2 = [p for m, path, p in fb_seen if m == "GET" and path == "/api/v1/typesearch"]
            assert len(ts_gets2) >= 2 and ts_gets2[-1].get("prefer_cslib") == "true"

            sub_hits = await fb_bridge.retrieve_subgoal_lemmas(
                "Cslib.Automata.DA.FinAcc",
                "⊢ Cslib.Automata.DA.FinAcc",
                max_queries=1,
                limit=4,
            )
            assert sub_hits and sub_hits[0].name == "Cslib.Automata.DA.FinAcc"
            ts_gets3 = [p for m, path, p in fb_seen if m == "GET" and path == "/api/v1/typesearch"]
            assert len(ts_gets3) >= 3 and ts_gets3[-1].get("prefer_cslib") == "true"

    asyncio.run(_run())

    # ChatVerifierPool health formatting & close() reset
    pool = ChatVerifierPool(_test_settings(tmp_path, lean_enabled=False, base_mods=("Mathlib", "Cslib")))
    pool._cslib_overlay_ready = True
    h_pos = pool._format_health({"ok": True, "base_mods": None})
    assert h_pos["cslib_loaded"] is True
    assert h_pos["cslib_overlay_ready"] is True
    pool._started = True
    pool._idle.clear()
    pool.settings = replace(pool.settings, lean_workers=0)
    pool.close()
    assert pool._cslib_overlay_ready is False
    h_closed = pool._format_health({"ok": False})
    assert h_closed["cslib_overlay_ready"] is False

    # Optional CSLib overlay merges paths while keeping sysroot last and failing soft when mismatched
    base_dir = tmp_path / "base_olean"
    base_dir.mkdir()
    sysroot = tmp_path / "toolchains" / "leanprover--lean4---v4.37.1"
    (sysroot / "lib" / "lean").mkdir(parents=True)

    good_overlay = tmp_path / "cslib_good"
    cslib_lib = good_overlay / ".lake" / "build" / "lib" / "lean"
    cslib_lib.mkdir(parents=True)
    (cslib_lib / "Cslib.olean").write_bytes(b"fake-olean")
    (good_overlay / "lean-toolchain").write_text("leanprover/lean4:v4.37.1\n", encoding="utf-8")

    s_good = _test_settings(
        tmp_path,
        lean_sysroot=sysroot,
        lean_path_override=str(base_dir),
        base_mods=("Init",),
        cslib_overlay_dir=good_overlay,
    )
    paths, ready = _resolve_lean_paths_and_cslib(s_good)
    assert ready is True
    assert cslib_lib.resolve() in [p.resolve() for p in paths]
    assert paths[-1].resolve() == (sysroot / "lib" / "lean").resolve()

    # Toolchain mismatch fails soft when Cslib is NOT in base_mods
    bad_overlay = tmp_path / "cslib_bad"
    bad_lib = bad_overlay / ".lake" / "build" / "lib" / "lean"
    bad_lib.mkdir(parents=True)
    (bad_lib / "Cslib.olean").write_bytes(b"fake-olean")
    (bad_overlay / "lean-toolchain").write_text("leanprover/lean4:v4.29.0-rc8\n", encoding="utf-8")

    s_soft = _test_settings(
        tmp_path,
        lean_sysroot=sysroot,
        lean_path_override=str(base_dir),
        base_mods=("Init",),
        cslib_overlay_dir=bad_overlay,
    )
    paths_soft, ready_soft = _resolve_lean_paths_and_cslib(s_soft)
    assert ready_soft is False
    assert bad_lib.resolve() not in [p.resolve() for p in paths_soft]

    # Toolchain mismatch fails closed when Cslib IS explicitly in base_mods
    s_strict = _test_settings(
        tmp_path,
        lean_sysroot=sysroot,
        lean_path_override=str(base_dir),
        base_mods=("Cslib",),
        cslib_overlay_dir=bad_overlay,
    )
    try:
        _resolve_lean_paths_and_cslib(s_strict)
        raise AssertionError("expected ValueError on toolchain mismatch when Cslib is in base_mods")
    except ValueError as exc:
        assert "toolchain mismatch" in str(exc).lower()

