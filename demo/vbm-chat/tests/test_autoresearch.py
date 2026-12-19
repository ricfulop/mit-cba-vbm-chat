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
        attempt_prompts = [u for s, u in llm.prompts if "Lean 4.36 prover" in s]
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
        bad_team = client.post("/api/autopilot/stream", json={"challenge_id": "henon-radius", "team_count": 9})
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
