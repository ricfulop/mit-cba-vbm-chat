"""Unit & API tests for Self-Driving VBM Autoresearch Mode."""

from __future__ import annotations

from collections.abc import Sequence
import dataclasses
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

from fastapi.testclient import TestClient
import pytest

DEMO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO_ROOT))

from backend.app import create_app  # noqa: E402
from backend.autoresearch import extract_henon_bound, extract_lyapunov_bound  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.llm import LlmUsage  # noqa: E402
from backend.models import (  # noqa: E402
    GigaLeanHit,
    GigaLeanSearchResponse,
    GigaLeanStats,
    ModelId,
    ModelStatus,
    StaticAuditResult,
    VerifyOutcome,
)
from backend.store_manager import extract_statement, normalize_statement  # noqa: E402


def _parse_sse(text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    cur_event = "message"
    data_lines: list[str] = []
    for line in text.splitlines():
        if line == "":
            if data_lines:
                events.append((cur_event, json.loads("\n".join(data_lines))))
            cur_event = "message"
            data_lines = []
        elif line.startswith(":"):
            continue
        elif line.startswith("event:"):
            cur_event = line[6:].strip()
        elif line.startswith("data:"):
            data_lines.append(line[5:].strip())
    if data_lines:
        events.append((cur_event, json.loads("\n".join(data_lines))))
    return events


class _FakeVerifier:
    """Fake Lean verifier exercising real store admission, dep resolution, and failure paths."""

    def start(self) -> None:
        pass

    def close(self) -> None:
        pass

    def health(self) -> dict[str, Any]:
        return {"ok": True, "ready": True, "mathlib_loaded": False, "base_mods": ["Init"], "base_const_count": 10}

    async def verify_theorem_async(
        self, ident: str, code: str, *, mod_name: str = "", base_import: str = "",
        direct_stored_mods: Sequence[str] = (), out_olean: str | Path = "",
        authorized_stored: Sequence[Any] = (), retired: Sequence[str] = (), emit: bool = True,
        max_heartbeats: int | None = None, timeout_s: float | None = None,
    ) -> VerifyOutcome:
        if "FAIL_MARKER" in code or any(
            bad in ident for bad in ("EscapeR5", "EscapeR7", "EscapeR8", "EscapeR10", "MarginFail", "Settle6")
        ) or ("WrongScale" in code and "CubeSum" in ident) or (ident == "Stored.Nico_CubeSum" and "StepAlg" not in code):
            return VerifyOutcome(ok=False, stage="elab", ident=ident, error="omega could not prove the goal")
        deps = [r.const_name for r in authorized_stored if r.const_name in code and r.const_name != ident]
        verdict = {
            "ok": True, "key": ident, "direct": deps, "deps": deps, "transitive": deps,
            "axioms": ["propext"], "closure": [], "type_hash": "t", "body_hash": "b",
        }
        pretty = normalize_statement(extract_statement(code))
        if not emit:
            return VerifyOutcome(ok=True, stage="done", ident=ident, verdict=verdict, pretty_type=pretty, elab_ms=1.0, kernel_ms=1.0)
        data = b"FAKE-AR:" + mod_name.encode() + b":" + code.encode()
        out = Path(out_olean)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        return VerifyOutcome(
            ok=True, stage="done", ident=ident, verdict=verdict, pretty_type=pretty,
            olean_sha256=hashlib.sha256(data).hexdigest(), olean_path=str(out),
            elab_ms=1.5, kernel_ms=2.0,
        )


class _FakeGigaLean:
    snapshot_id = "snap-ar"

    async def get_stats(self, force: bool = False) -> GigaLeanStats:
        return GigaLeanStats(decl_count=131_000_000, repo_count=1900, snapshot_id="snap-ar")

    async def search(self, query: str, *, mode: str = "hybrid", domain: str | None = None,
                     verified_only: bool = False, limit: int = 10) -> GigaLeanSearchResponse:
        return GigaLeanSearchResponse(
            query=query, mode=mode, snapshot_id="snap-ar", elapsed_ms=1.0,
            hits=[GigaLeanHit(name="Int.natAbs_sub_le", repo="leanprover/lean4", trust_level="verified_core", sorry_free=True)],
        )

    async def audit_lean(self, lean_code: str) -> StaticAuditResult:
        return StaticAuditResult(ok=True, sorry_free=True, axiom_free=True)

    async def close(self) -> None:
        pass


class _FakeAutopilotLlm:
    def __init__(self, *, configured: bool = True) -> None:
        self.configured = configured
        self.prompts: list[tuple[str, str]] = []
        self.attempt_count = 0

    def model_status(self) -> dict[str, ModelStatus]:
        return {
            m.value: ModelStatus(
                id=m, label=m.value, model=f"fake-{m.value}",
                api_configured=self.configured, cli_available=False, ready=self.configured,
            )
            for m in ModelId
        }

    def resolve_model_name(self, model: ModelId, override: str | None = None) -> str:
        return override or f"fake-{model.value}"

    async def complete_json(
        self, model: ModelId, system_prompt: str, user_prompt: str, *,
        api_keys: Any = None, model_override: str | None = None, max_tokens: int = 2000,
    ) -> tuple[dict[str, Any], LlmUsage]:
        self.prompts.append((system_prompt, user_prompt))
        if "outside whole-DAG reviewer" in system_prompt:
            return (
                {
                    "diagnosis": "Drop dead anchor Stored.BadAnchor and add bridge b1.",
                    "new_basin": "Quadratic Bridge Basin",
                    "withdraw_consts": ["Stored.BadAnchor"],
                    "new_subgoals": [
                        {"id": "b1", "title": "Quadratic bridge", "statement": "7 ≤ n → 5*n + 12 < n*n"}
                    ],
                },
                LlmUsage(input_tokens=900, output_tokens=180, model_name=model.value, elapsed_ms=10.0),
            )
        self.attempt_count += 1
        if self.attempt_count == 1:
            return (
                {
                    "title": "Bad anchor",
                    "ident": "Stored.BadAnchor",
                    "lean_code": "theorem Stored.BadAnchor (n : Nat) : n = n := rfl",
                    "notes": "Seeded dead anchor",
                },
                LlmUsage(input_tokens=1500, output_tokens=200, model_name=model.value, elapsed_ms=10.0),
            )
        if self.attempt_count in (2, 3, 4):
            return (
                {
                    "title": f"Failing try {self.attempt_count}",
                    "ident": "Stored.FailTry",
                    "lean_code": "theorem Stored.FailTry : True := by FAIL_MARKER",
                    "notes": "Intentional fail",
                },
                LlmUsage(input_tokens=2200, output_tokens=150, model_name=model.value, elapsed_ms=10.0),
            )
        return (
            {
                "title": "Optimal R=6",
                "ident": "Stored.Henon_EscapeR6",
                "lean_code": (
                    "theorem Stored.Henon_EscapeR6 (b c x y : Int) "
                    "(hb : b.natAbs ≤ 4) (hc : c.natAbs ≤ 12) (hx : 6 < x.natAbs) (hxy : y.natAbs ≤ x.natAbs) : "
                    "x.natAbs < (x * x + c - b * y).natAbs := by trivial"
                ),
                "notes": "Solved exact floor",
            },
            LlmUsage(input_tokens=1100, output_tokens=260, model_name=model.value, elapsed_ms=10.0),
        )

    async def close(self) -> None:
        pass


def _make_settings(tmp_path: Path) -> Settings:
    return dataclasses.replace(
        Settings.from_env(),
        data_dir=tmp_path / "data",
        lean_enabled=True,
        base_mods=("Init",),
        use_global_cache=True,
        rate_limit_rpm=0,
    )


def test_bound_extractors_and_anti_cheat():
    real_henon = (
        "∀ (b c x y : Int),\n"
        "  b.natAbs ≤ 4 → c.natAbs ≤ 12 → 20 < x.natAbs → y.natAbs ≤ x.natAbs → x.natAbs < (x * x + c - b * y).natAbs"
    )
    assert extract_henon_bound(real_henon) == 20.0
    assert extract_henon_bound(
        "theorem Stored.H (b c x y : Int) (hb : b.natAbs <= 4) (hc : c.natAbs <= 12) "
        "(hx : 7 <= x.natAbs) (hxy : y.natAbs <= x.natAbs) : x.natAbs < (x * x + c - b * y).natAbs"
    ) == 6.0
    # Reject weakened bounds, False assumptions, or unrelated statements
    assert extract_henon_bound(real_henon.replace("b.natAbs ≤ 4", "b.natAbs ≤ 1")) is None
    assert extract_henon_bound("False → " + real_henon) is None
    assert extract_henon_bound("∀ (n : Nat), n + 0 = n") is None

    real_lyap = "∀ (V : Nat → Nat), V 0 ≤ 64 → (∀ (k : Nat), 2 * V (k + 1) ≤ V k) → V 7 = 0"
    assert extract_lyapunov_bound(real_lyap) == 7.0
    assert extract_lyapunov_bound("∀ (V : Nat → Nat), V 0 <= 64 → (∀ (m : Nat), 2 * V (m + 1) <= V m) → V 32 = 0") == 32.0
    assert extract_lyapunov_bound(real_lyap.replace("V 0 ≤ 64", "V 0 ≤ 1")) is None
    assert extract_lyapunov_bound("False → " + real_lyap) is None
    assert extract_lyapunov_bound(real_lyap.replace("V 7 = 0", "V 7 ≤ 1")) is None


def test_list_challenges_endpoint(tmp_path: Path):
    app = create_app(_make_settings(tmp_path), _FakeVerifier(), _FakeGigaLean(), _FakeAutopilotLlm())
    with TestClient(app) as client:
        resp = client.get("/api/autopilot/challenges")
        assert resp.status_code == 200
        ids = {c["id"] for c in resp.json()}
        assert ids == {"henon-radius", "lyapunov-horizon", "nicomachus-tower", "custom"}


@pytest.mark.parametrize(
    ("challenge_id", "want_t1_best", "want_solo_best"),
    [
        ("henon-radius", 6.0, 14.0),
        ("lyapunov-horizon", 7.0, 8.0),
        ("nicomachus-tower", None, None),
    ],
)
def test_kernel_demo_stream_isolation_and_levers(tmp_path: Path, challenge_id: str, want_t1_best: float | None, want_solo_best: float | None):
    settings = _make_settings(tmp_path)
    app = create_app(settings, _FakeVerifier(), _FakeGigaLean(), _FakeAutopilotLlm(configured=False))
    with TestClient(app) as client:
        resp = client.post(
            "/api/autopilot/stream",
            json={
                "challenge_id": challenge_id,
                "mode": "kernel_demo",
                "team_count": 2,
                "include_solo_baseline": True,
            },
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        names = [e[0] for e in events]
        assert "autopilot.start" in names
        assert "autopilot.work_point" in names
        assert "autopilot.event" in names
        assert "autopilot.team" in names
        assert names[-1] == "autopilot.done"

        actions = {p["action"] for n, p in events if n == "autopilot.event"}
        assert {"refresh", "outside_review", "withdraw", "relay", "solved"}.issubset(actions)

        done = next(p for n, p in events if n == "autopilot.done")
        by_id = {t["team_id"]: t for t in done["teams"]}
        assert set(by_id) == {"t1", "t2", "solo"}
        assert by_id["t1"]["solved"] is True
        assert by_id["t2"]["solved"] is True
        assert by_id["solo"]["solved"] is False
        if want_t1_best is not None:
            assert by_id["t1"]["best_metric"] == want_t1_best
            assert by_id["solo"]["best_metric"] == want_solo_best

        # No global store pollution across teams
        assert not (settings.global_store_dir / "store.db").exists()

        # Each team exposes a valid isolated DAG via REST
        for t in done["teams"]:
            dag_resp = client.get(f"/api/sessions/{t['session_id']}/dag")
            assert dag_resp.status_code == 200
            dag = dag_resp.json()
            assert dag["active_count"] > 0
        assert by_id["t1"]["withdrawn_count"] >= 1


def test_live_mode_refresh_outside_review_and_effective_work(tmp_path: Path):
    llm = _FakeAutopilotLlm(configured=True)
    app = create_app(_make_settings(tmp_path), _FakeVerifier(), _FakeGigaLean(), llm)
    with TestClient(app) as client:
        resp = client.post(
            "/api/autopilot/stream",
            json={
                "challenge_id": "henon-radius",
                "mode": "live",
                "team_count": 1,
                "max_rounds": 8,
                "models": ["fable"],
                "include_solo_baseline": False,
                "enable_refresh": True,
                "enable_outside_review": True,
                "enable_escalation": True,
            },
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        ev_actions = [p["action"] for n, p in events if n == "autopilot.event"]
        assert "refresh" in ev_actions
        assert "outside_review" in ev_actions
        assert "withdraw" in ev_actions
        assert "solved" in ev_actions

        # Verify refresh cleared scratchpad before next attempt prompt
        attempt_prompts = [u for s, u in llm.prompts if "Lean 4.37.1 prover" in s]
        assert len(attempt_prompts) >= 4
        assert "RECENT WORKING NOTES:\n  (fresh context)" in attempt_prompts[3]

        # Verify outside review saw zero edit-loop scratchpad
        review_prompts = [u for s, u in llm.prompts if "outside whole-DAG reviewer" in s]
        assert len(review_prompts) == 1
        assert "RECENT WORKING NOTES" not in review_prompts[0]

        done = next(p for n, p in events if n == "autopilot.done")
        t1 = done["teams"][0]
        assert t1["solved"] is True
        assert t1["best_metric"] == 6.0
        assert t1["withdrawals"] == 1
        # Effective work W counts output tokens (200 + 150 + 150 + 150 + 180 + 260 = 1090), not input tokens
        assert t1["effective_work_w"] == 1090
        assert t1["input_tokens"] > t1["effective_work_w"]


def test_validation_and_unconfigured_live_errors(tmp_path: Path):
    app = create_app(_make_settings(tmp_path), _FakeVerifier(), _FakeGigaLean(), _FakeAutopilotLlm(configured=False))
    with TestClient(app) as client:
        bad_team = client.post("/api/autopilot/stream", json={"challenge_id": "henon-radius", "team_count": 11})
        assert bad_team.status_code == 422

        custom_demo = _parse_sse(
            client.post("/api/autopilot/stream", json={"challenge_id": "custom", "mode": "kernel_demo"}).text
        )
        assert custom_demo[0][0] == "error"

        no_llm = _parse_sse(
            client.post("/api/autopilot/stream", json={"challenge_id": "henon-radius", "mode": "live"}).text
        )
        assert no_llm[0][0] == "error"
        assert "Zero-Key Kernel Demo" in no_llm[0][1]["message"]


def test_custom_team_and_round_counts(tmp_path: Path):
    app = create_app(_make_settings(tmp_path), _FakeVerifier(), _FakeGigaLean(), _FakeAutopilotLlm(configured=False))
    with TestClient(app) as client:
        resp = client.post(
            "/api/autopilot/stream",
            json={
                "challenge_id": "henon-radius",
                "mode": "kernel_demo",
                "team_count": 5,
                "max_rounds": 16,
                "include_solo_baseline": True,
            },
        )
        assert resp.status_code == 200
        events = _parse_sse(resp.text)
        done = next(p for n, p in events if n == "autopilot.done")
        assert len(done["teams"]) == 6
        assert all(t["solved"] for t in done["teams"] if not t["is_solo"])


class _StreamingAutopilotLlm(_FakeAutopilotLlm):
    async def stream_text(
        self, model: ModelId, system_prompt: str, messages: Sequence[Any], *,
        api_keys: Any = None, model_override: str | None = None, max_tokens: int = 2000,
        on_usage: Any = None,
    ):
        user_prompt = messages[-1].content if hasattr(messages[-1], "content") else str(messages[-1]["content"])
        if "educator explaining a kernel-verified proof" in system_prompt:
            yield "## Plain-English Intuition & Big Picture\n\n"
            yield "Triangle inequality isolates $x^2$, yielding **$R^* = 6$**.\n"
            if on_usage:
                on_usage(LlmUsage(input_tokens=400, output_tokens=30, model_name=model.value, elapsed_ms=5.0))
            return
        data, usage = await self.complete_json(model, system_prompt, user_prompt, api_keys=api_keys, model_override=model_override, max_tokens=max_tokens)
        raw = json.dumps(data)
        mid = len(raw) // 2
        yield raw[:mid]
        yield raw[mid:]
        if on_usage:
            on_usage(usage)


def test_continue_steer_activity_and_explain(tmp_path: Path):
    llm = _StreamingAutopilotLlm(configured=True)
    app = create_app(_make_settings(tmp_path), _FakeVerifier(), _FakeGigaLean(), llm)
    with TestClient(app) as client:
        # 1) Start a live run capped at 2 rounds so it exhausts before solving
        r1 = client.post(
            "/api/autopilot/stream",
            json={
                "challenge_id": "henon-radius",
                "mode": "live",
                "team_count": 1,
                "max_rounds": 2,
                "models": ["fable"],
                "include_solo_baseline": False,
            },
        )
        assert r1.status_code == 200
        ev1 = _parse_sse(r1.text)
        activities = [p for n, p in ev1 if n == "autopilot.activity"]
        phases = {a["phase"] for a in activities}
        assert {"gigalean_search", "llm_generating", "lean_verifying"}.issubset(phases)

        done1 = next(p for n, p in ev1 if n == "autopilot.done")
        run_id = done1["run_id"]
        t1_before = done1["teams"][0]
        assert t1_before["solved"] is False
        orig_session = t1_before["session_id"]
        w_before = t1_before["effective_work_w"]

        # 2) Continue the exact same session with user steering, refresh, and bridge subgoal
        r2 = client.post(
            "/api/autopilot/continue",
            json={
                "run_id": run_id,
                "extra_rounds": 4,
                "extra_work_tokens": 24000,
                "steering_note": "Factor out quadratic core before omega",
                "force_refresh": True,
                "add_subgoal_title": "User bridge",
                "add_subgoal_statement": "7 <= n -> 5 * n + 12 < n * n",
            },
        )
        assert r2.status_code == 200
        ev2 = _parse_sse(r2.text)
        ev2_names = [n for n, _ in ev2]
        assert "autopilot.resumed" in ev2_names
        actions2 = [p["action"] for n, p in ev2 if n == "autopilot.event"]
        assert "steer" in actions2
        assert "refresh" in actions2
        assert "solved" in actions2

        done2 = next(p for n, p in ev2 if n == "autopilot.done")
        t1_after = done2["teams"][0]
        assert t1_after["session_id"] == orig_session
        assert t1_after["solved"] is True
        assert t1_after["best_metric"] == 6.0
        assert t1_after["effective_work_w"] > w_before
        assert any("Factor out quadratic core before omega" in u for _, u in llm.prompts)

        # 3) Live LLM Explain
        rexp = client.post(
            "/api/autopilot/explain",
            json={"run_id": run_id, "session_id": orig_session, "team_id": "t1", "model": "fable"},
        )
        assert rexp.status_code == 200
        ex_ev = _parse_sse(rexp.text)
        ex_done = next(p for n, p in ex_ev if n == "explain.done")
        assert ex_done["source"] == "llm"
        assert "Plain-English Intuition" in ex_done["text"]

    # 4) Zero-key deterministic Explain fallback
    app_nokey = create_app(_make_settings(tmp_path / "nk"), _FakeVerifier(), _FakeGigaLean(), _FakeAutopilotLlm(configured=False))
    with TestClient(app_nokey) as client:
        rd = client.post(
            "/api/autopilot/stream",
            json={"challenge_id": "henon-radius", "mode": "kernel_demo", "team_count": 1, "include_solo_baseline": False},
        )
        ddone = next(p for n, p in _parse_sse(rd.text) if n == "autopilot.done")
        sid = ddone["teams"][0]["session_id"]
        re_det = client.post("/api/autopilot/explain", json={"run_id": ddone["run_id"], "session_id": sid, "team_id": "t1"})
        assert re_det.status_code == 200
        det_done = next(p for n, p in _parse_sse(re_det.text) if n == "explain.done")
        assert det_done["source"] == "deterministic"
        assert "Stored.Henon_EscapeR6" in det_done["text"]
        assert det_done["scope_sha256"]


def test_build_topological_lean_bundle_orders_deps():
    from backend.autoresearch import build_topological_lean_bundle
    from backend.models import BlockNode, DagSnapshot

    child = BlockNode(
        block_id="b2", const_name="Stored.Child", mod_name="Stored.B_2",
        slot=2, status="active", direct_dep_ids=["b1"], direct_dep_names=["Stored.Parent"],
        lean_code="theorem Stored.Child : True := Stored.Parent", olean_sha256="2" * 64,
    )
    parent = BlockNode(
        block_id="b1", const_name="Stored.Parent", mod_name="Stored.B_1",
        slot=1, status="active", lean_code="theorem Stored.Parent : True := trivial", olean_sha256="1" * 64,
    )
    dag = DagSnapshot(session_id="sess_topo1", scope_sha256="abc123", active_count=2, nodes=[child, parent])
    bundle = build_topological_lean_bundle(dag, title="Topo Test")
    assert bundle.index("theorem Stored.Parent") < bundle.index("theorem Stored.Child")
    assert "abc123" in bundle


def test_autopilot_fast_mode_skips_lean_kernel_and_reuses_cache(tmp_path: Path):
    class _SpyVerifier(_FakeVerifier):
        def __init__(self) -> None:
            self.calls = 0

        async def verify_theorem_async(self, *args: Any, **kwargs: Any) -> VerifyOutcome:
            self.calls += 1
            return await super().verify_theorem_async(*args, **kwargs)

    class _FastGl(_FakeGigaLean):
        def __init__(self) -> None:
            self.audits = 0

        async def audit_lean(self, lean_code: str) -> StaticAuditResult:
            self.audits += 1
            if "sorry" in lean_code:
                return StaticAuditResult(ok=True, sorry_free=False, sorry_lines=[1], axiom_free=True)
            return StaticAuditResult(ok=True, sorry_free=True, axiom_free=True)

    spy = _SpyVerifier()
    gl = _FastGl()
    app = create_app(_make_settings(tmp_path / "fast"), spy, gl, _FakeAutopilotLlm(configured=False))
    with TestClient(app) as client:
        r = client.post(
            "/api/autopilot/stream",
            json={
                "challenge_id": "henon-radius",
                "mode": "kernel_demo",
                "verification_mode": "fast",
                "team_count": 1,
                "include_solo_baseline": False,
            },
        )
        assert r.status_code == 200
        events = _parse_sse(r.text)
        start = next(p for n, p in events if n == "autopilot.start")
        done = next(p for n, p in events if n == "autopilot.done")
        assert start["verification_mode"] == "fast"
        assert done["verification_mode"] == "fast"
        assert spy.calls == 0
        assert gl.audits > 0
        verified_evs = [p for n, p in events if n == "autopilot.event" and p["action"] == "verified"]
        assert verified_evs
        assert all(ev["trust_level"] in {"T3_STATIC", "T0_CACHED", "UNVERIFIED"} for ev in verified_evs)
        assert done["teams"][0]["fast_checked_count"] > 0

    # Also test direct _fast_check_and_reuse rejects `sorry` and reuses cached T0 blocks
    import asyncio
    from backend.autoresearch import _TeamState
    from backend.models import AutopilotVerifyMode

    async def _check_cache_and_sorry() -> None:
        engine = app.state.autopilot
        sid = "sess_fast_cache_01"
        cached_code = "theorem Stored.CachedAdd (a b : Nat) : a + b = b + a := Nat.add_comm a b"
        cached_stmt = "∀ (a b : Nat), a + b = b + a"
        blk_id, mod_name, out_olean = app.state.stores.prepare_emission_target(
            sid, "Stored.CachedAdd", cached_stmt, cached_code
        )
        out_olean.parent.mkdir(parents=True, exist_ok=True)
        out_olean.write_bytes(b"olean")
        sha = hashlib.sha256(b"olean").hexdigest()
        node = app.state.stores.admit_verified(
            sid,
            block_id=blk_id,
            mod_name=mod_name,
            const_name="Stored.CachedAdd",
            statement=cached_stmt,
            lean_code=cached_code,
            pretty_type=cached_stmt,
            title="Cached add",
            summary="",
            verdict={"ok": True, "decl_name": "Stored.CachedAdd", "axioms": [], "deps": []},
            olean_path=out_olean,
            olean_sha256=sha,
            proved_by_model="test",
            kernel_ms=1.0,
            elab_ms=1.0,
            base_import="Init",
            promote_global=False,
        )
        ts = _TeamState(
            team_id="t1", label="Team 1", session_id=sid, is_solo=False,
            strategy_basin="Fast", model_ids=[ModelId.NEON], frontier=[], best_metric=None,
            verification_mode=AutopilotVerifyMode.FAST,
        )
        bad_out, bad_node, _, bad_trust = await engine._fast_check_and_reuse(
            ts, desired_ident="Stored.BadSorry", title="Bad", summary="",
            raw_code="theorem Stored.BadSorry : True := by sorry", proved_by_model="Neon",
        )
        assert bad_out.ok is False and bad_node is None and bad_trust == "UNVERIFIED"

        hit_out, hit_node, _, hit_trust = await engine._fast_check_and_reuse(
            ts, desired_ident="Stored.CachedAdd", title="Cached add", summary="",
            raw_code="theorem Stored.CachedAdd (a b : Nat) : a + b = b + a := Nat.add_comm a b",
            proved_by_model="Neon",
        )
        assert hit_out.ok is True
        assert hit_node is not None and hit_node.const_name == node.const_name
        assert hit_trust == "T0_CACHED"
        assert ts.cache_hits == 1
        assert spy.calls == 0

    (tmp_path / "cached.olean").write_bytes(b"olean")
    asyncio.run(_check_cache_and_sorry())


def test_autopilot_fast_to_verify_continue(tmp_path: Path):
    class _SpyVerifier(_FakeVerifier):
        def __init__(self) -> None:
            self.calls = 0

        async def verify_theorem_async(self, *args: Any, **kwargs: Any) -> VerifyOutcome:
            self.calls += 1
            return await super().verify_theorem_async(*args, **kwargs)

    class _ShortLlm(_FakeAutopilotLlm):
        async def complete_json(
            self, model: ModelId, system_prompt: str, user_prompt: str, *,
            api_keys: Any = None, model_override: str | None = None, max_tokens: int = 2000,
        ) -> tuple[dict[str, Any], LlmUsage]:
            self.attempt_count += 1
            if "USER STEERING" in user_prompt or self.attempt_count >= 2:
                return (
                    {
                        "title": "Tight escape R*=6",
                        "ident": "Stored.Henon_EscapeR6",
                        "lean_code": (
                            "theorem Stored.Henon_EscapeR6 (x y b c : Int) (hb : b.natAbs ≤ 4) "
                            "(hc : c.natAbs ≤ 12) (hy : y.natAbs ≤ x.natAbs) (hx : 6 < x.natAbs) : "
                            "x.natAbs < (x * x + c - b * y).natAbs := by omega"
                        ),
                        "notes": "Solved R*=6",
                    },
                    LlmUsage(input_tokens=100, output_tokens=50, model_name="fake", elapsed_ms=1.0),
                )
            return (
                {
                    "title": "Wide escape R=24",
                    "ident": "Stored.Henon_EscapeR24",
                    "lean_code": (
                        "theorem Stored.Henon_EscapeR24 (x y b c : Int) (hb : b.natAbs ≤ 4) "
                        "(hc : c.natAbs ≤ 12) (hy : y.natAbs ≤ x.natAbs) (hx : 24 < x.natAbs) : "
                        "x.natAbs < (x * x + c - b * y).natAbs := by omega"
                    ),
                    "notes": "Initial bound",
                },
                LlmUsage(input_tokens=80, output_tokens=40, model_name="fake", elapsed_ms=1.0),
            )

    spy = _SpyVerifier()
    app = create_app(_make_settings(tmp_path / "f2v"), spy, _FakeGigaLean(), _ShortLlm(configured=True))
    with TestClient(app) as client:
        r1 = client.post(
            "/api/autopilot/stream",
            json={
                "challenge_id": "henon-radius",
                "mode": "live",
                "verification_mode": "fast",
                "team_count": 1,
                "max_rounds": 1,
                "include_solo_baseline": False,
            },
        )
        assert r1.status_code == 200
        d1 = next(p for n, p in _parse_sse(r1.text) if n == "autopilot.done")
        assert d1["verification_mode"] == "fast"
        assert spy.calls == 0

        r2 = client.post(
            "/api/autopilot/continue",
            json={
                "run_id": d1["run_id"],
                "extra_rounds": 2,
                "extra_work_tokens": 12000,
                "steering_note": "Prove tight R*=6 in Lean kernel",
                "verification_mode": "verify",
            },
        )
        assert r2.status_code == 200
        ev2 = _parse_sse(r2.text)
        resumed = next(p for n, p in ev2 if n == "autopilot.resumed")
        d2 = next(p for n, p in ev2 if n == "autopilot.done")
        assert resumed["verification_mode"] == "verify"
        assert d2["verification_mode"] == "verify"
        assert spy.calls >= 1
        assert any(
            n == "autopilot.event" and p["action"] == "verified" and p["trust_level"] == "T0_KERNEL"
            for n, p in ev2
        )


def test_continue_already_solved_run_executes_new_rounds(tmp_path: Path):
    """Clicking Continue & Authorize More Work on a solved run with no steering note must still run fresh rounds."""
    llm = _StreamingAutopilotLlm(configured=True)
    app = create_app(_make_settings(tmp_path), _FakeVerifier(), _FakeGigaLean(), llm)
    with TestClient(app) as client:
        # 1) Solve a kernel_demo run completely (no solo baseline -> all teams solved)
        r1 = client.post(
            "/api/autopilot/stream",
            json={
                "challenge_id": "henon-radius",
                "mode": "kernel_demo",
                "team_count": 1,
                "max_rounds": 6,
                "include_solo_baseline": False,
            },
        )
        assert r1.status_code == 200
        d1 = next(p for n, p in _parse_sse(r1.text) if n == "autopilot.done")
        assert d1["teams"][0]["solved"] is True
        rounds_before = d1["teams"][0]["rounds"]
        prompts_before = len(llm.prompts)

        # 2) Continue with empty steering_note and no manual bridge subgoal
        r2 = client.post(
            "/api/autopilot/continue",
            json={
                "run_id": d1["run_id"],
                "extra_rounds": 2,
                "extra_work_tokens": 12000,
                "steering_note": "",
                "force_refresh": True,
                "models": ["fable"],
            },
        )
        assert r2.status_code == 200
        ev2 = _parse_sse(r2.text)
        actions2 = [p["action"] for n, p in ev2 if n == "autopilot.event"]
        phases2 = {p["phase"] for n, p in ev2 if n == "autopilot.activity"}
        d2 = next(p for n, p in ev2 if n == "autopilot.done")
        assert "steer" in actions2
        assert "starting" in phases2
        assert "llm_generating" in phases2
        assert len(llm.prompts) > prompts_before
        assert d2["teams"][0]["rounds"] > rounds_before
