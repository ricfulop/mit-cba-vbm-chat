"""Backend tests: real IncrementalVbmStore + real HMAC/SHA-256 with fake Lean/LLM/GigaLean."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
import dataclasses
import hashlib
import json
from pathlib import Path
import re
import sys
import threading
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

DEMO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DEMO_ROOT))

from backend.app import create_app  # noqa: E402
from backend.config import Settings  # noqa: E402
from backend.gigalean import GigaLeanBridge, GigaLeanOffline, merge_hits, safe_url, trust_for_tier  # noqa: E402
from backend.llm import (  # noqa: E402
    ApiKeys,
    LlmRouter,
    LlmUsage,
    ProviderNotConfiguredError,
    extract_json_object,
)
from backend.models import (  # noqa: E402
    GigaLeanHit,
    GigaLeanPaper,
    GigaLeanSearchResponse,
    GigaLeanStats,
    ModelId,
    ModelStatus,
    StaticAuditResult,
    VerifyOutcome,
)
from backend.prompts import (  # noqa: E402
    FORMALIZER_HEADER,
    LEFT_SYSTEM_PROMPT,
    PLANNER_SYSTEM_PROMPT,
    REPAIR_SYSTEM_PROMPT,
    STARTER_PROMPTS,
    formalizer_system_prompt,
)
from backend.store_manager import (  # noqa: E402
    SessionStoreManager,
    extract_statement,
    normalize_statement,
)

# --------------------------------------------------------------------------- fakes
GAUSS_CODE = "theorem Stored.Gauss_sum (n : Nat) : 2 * (n * (n + 1) / 2) = n * (n + 1) := by omega"
ODD_CODE = "theorem Stored.Odd_sum (n : Nat) : n + n = 2 * n := by have := Stored.Gauss_sum n; omega"


class FakeVerifier:
    """Writes real bytes to ``out_olean`` so the store's SHA-256/HMAC paths are exercised."""

    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.started = False
        self.closed = False

    def start(self) -> None:
        self.started = True

    def close(self) -> None:
        self.closed = True

    def health(self) -> dict[str, Any]:
        return {"ok": True, "mathlib_loaded": True, "base_mods": ["Mathlib"], "base_const_count": 7}

    async def verify_theorem_async(
        self, ident: str, code: str, *, mod_name: str = "", base_import: str = "",
        direct_stored_mods: Sequence[str] = (), out_olean: str | Path = "", authorized_stored: Sequence[Any] = (),
        retired: Sequence[str] = (), emit: bool = True, max_heartbeats: int | None = None,
        timeout_s: float | None = None,
    ) -> VerifyOutcome:
        self.calls.append({"ident": ident, "code": code, "mod_name": mod_name, "base_import": base_import,
                           "direct_stored_mods": list(direct_stored_mods), "retired": list(retired),
                           "authorized": [r.const_name for r in authorized_stored]})
        if "sorry" in code:
            return VerifyOutcome(ok=False, stage="firewall", ident=ident, error="`sorry` is forbidden")
        if "BROKEN" in code:
            return VerifyOutcome(ok=False, stage="elab", ident=ident, error="type mismatch")
        for rname in retired:
            if rname and re.search(r"(?<![\w.])" + re.escape(rname) + r"(?![\w.])", code):
                return VerifyOutcome(ok=False, stage="firewall", ident=ident, error=f"retired constant in scope {rname}")
        auth_names = {r.const_name for r in authorized_stored}
        for m in re.finditer(r"(?<![\w.])(Stored\.[A-Za-z0-9_]+)(?![\w.])", code):
            ref = m.group(1)
            if ref != ident and ref not in auth_names:
                return VerifyOutcome(ok=False, stage="elab", ident=ident, error=f"unknown identifier `{ref}`")
        deps = [r.const_name for r in authorized_stored if r.const_name in code]
        verdict = {"ok": True, "key": ident, "direct": deps, "deps": deps, "transitive": deps,
                   "axioms": ["propext"], "closure": [], "type_hash": "t", "body_hash": "b"}
        if not emit:
            return VerifyOutcome(
                ok=True, stage="done", ident=ident, verdict=verdict,
                pretty_type=normalize_statement(extract_statement(code)),
                elab_ms=2.5, kernel_ms=1.5,
            )
        data = b"FAKE-OLEAN:" + mod_name.encode() + b":" + code.encode()
        out = Path(out_olean)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        return VerifyOutcome(
            ok=True, stage="done", ident=ident, verdict=verdict,
            pretty_type=normalize_statement(extract_statement(code)),
            olean_sha256=hashlib.sha256(data).hexdigest(), olean_path=str(out),
            elab_ms=2.5, kernel_ms=1.5,
        )


class FakeGigaLean:
    snapshot_id = "snap-test"

    def __init__(self) -> None:
        self.search_calls: list[tuple[str, str]] = []
        self.audit_calls: list[str] = []
        self.closed = False

    async def get_stats(self, force: bool = False) -> GigaLeanStats:
        return GigaLeanStats(decl_count=131_150_609, repo_count=1960, formal_files=6_165_567,
                             formalized_papers=28_520, domain_count=27, snapshot_id="snap-test")

    async def search(self, query: str, *, mode: str = "hybrid", domain: str | None = None,
                     verified_only: bool = False, limit: int = 10) -> GigaLeanSearchResponse:
        self.search_calls.append((mode, query))
        hits = [
            GigaLeanHit(name="Nat.Prime", kind="def", repo="leanprover-community/mathlib4", path="Mathlib/P.lean",
                        trust_level="verified_core", sorry_free=True, type_sig="(p : ℕ)", url="https://example.org/p"),
            GigaLeanHit(name="Foo.module", kind="module", repo="x/y", path="Foo.lean", url="https://example.org/m"),
        ] if mode in ("hybrid", "typesearch", "search") else []
        papers = [GigaLeanPaper(title="A paper", paper_id="arXiv:1", repo="x/y", url="https://example.org/paper")] \
            if mode in ("hybrid", "papers") else []
        return GigaLeanSearchResponse(query=query, mode=mode, snapshot_id="snap-test", elapsed_ms=1.0,
                                      server_db_ms=0.5, hits=hits, papers=papers)

    async def audit_lean(self, lean_code: str) -> StaticAuditResult:
        self.audit_calls.append(lean_code)
        clean = "sorry" not in lean_code
        return StaticAuditResult(ok=True, sha256="a" * 64, sorry_free=clean, axiom_free=True,
                                 sorry_lines=[] if clean else [1], declaration_count=1)

    async def close(self) -> None:
        self.closed = True


class FakeLlm:
    def __init__(self, *, configured: bool = True, claims: dict[str, list[dict[str, str]]] | None = None,
                 repair_code: str = "", has_formal_claims: bool = True) -> None:
        self.configured = configured
        self.claims = claims or {}
        self.repair_code = repair_code
        self.has_formal_claims = has_formal_claims
        self.seen_keys: list[ApiKeys | None] = []
        self.closed = False

    def model_status(self) -> dict[str, ModelStatus]:
        return {m.value: ModelStatus(id=m, label=m.value, model=f"fake-{m.value}", api_configured=self.configured,
                                     cli_available=False, ready=self.configured) for m in ModelId}

    def resolve_model_name(self, model: ModelId, override: str | None = None) -> str:
        return override or f"fake-{model.value}"

    async def stream_text(self, model, system_prompt, messages, *, api_keys=None, model_override=None,
                          max_tokens=2048, temperature=0.2, on_usage=None):
        self.seen_keys.append(api_keys)
        if not self.configured:
            raise ProviderNotConfiguredError("Neon is not configured: set GEMINI_API_KEY.")
        if system_prompt == LEFT_SYSTEM_PROMPT:
            chunks = ["Plain ", "answer ", "$x^2$."]
        else:
            ctx = messages[-1].content
            names = sorted(set(re.findall(r"Stored\.[A-Za-z0-9_]+", ctx)))
            chunks = ["Grounded ", "answer. ", ("Uses " + ", ".join(names) + ".") if names else "No blocks."]
        for i, c in enumerate(chunks):
            if system_prompt == LEFT_SYSTEM_PROMPT and i:
                await asyncio.sleep(0.15)
            yield c
        if on_usage:
            on_usage(LlmUsage(10, 5, self.resolve_model_name(model, model_override), 1.0))

    async def complete_json(self, model, system_prompt, user_prompt, *, api_keys=None, model_override=None,
                            max_tokens=2048):
        self.seen_keys.append(api_keys)
        if not self.configured:
            raise ProviderNotConfiguredError("Neon is not configured: set GEMINI_API_KEY.")
        usage = LlmUsage(7, 3, "fake", 1.0)
        if system_prompt == PLANNER_SYSTEM_PROMPT:
            return {"text_queries": ["prime numbers"], "type_queries": ["Nat.Prime"], "paper_queries": ["primes"],
                    "domain": "number-theory", "has_formal_claims": self.has_formal_claims}, usage
        if system_prompt == REPAIR_SYSTEM_PROMPT:
            return {"lean_code": self.repair_code}, usage
        assert system_prompt.startswith(FORMALIZER_HEADER)
        for marker, claims in self.claims.items():
            if marker in user_prompt:
                return {"claims": claims}, usage
        return {"claims": []}, usage

    async def close(self) -> None:
        self.closed = True


def claim_spec(title: str, ident: str, code: str) -> dict[str, str]:
    return {"title": title, "summary": f"{title} summary", "ident": ident, "lean_code": code}


# ------------------------------------------------------------------------ helpers
def make_settings(tmp_path: Path, **over: Any) -> Settings:
    base = dataclasses.replace(
        Settings.from_env(), data_dir=tmp_path / "data", lean_enabled=True, gigalean_offline=False,
        gemini_api_key=None, anthropic_api_key=None, openai_api_key=None,
        allow_local_cli=False, agy_bin=None, claude_bin=None, codex_bin=None,
        rate_limit_rpm=0, use_global_cache=True, max_repair_rounds=2, max_claims_per_turn=3,
    )
    return dataclasses.replace(base, **over)


def make_env(tmp_path: Path, *, llm: FakeLlm | None = None, **over: Any) -> SimpleNamespace:
    settings = make_settings(tmp_path, **over)
    verifier, giga = FakeVerifier(), FakeGigaLean()
    llm = llm or FakeLlm(claims={"Gauss": [claim_spec("Gauss sum", "Stored.Gauss_sum", GAUSS_CODE)]})
    stores = SessionStoreManager(settings)
    app = create_app(settings, verifier=verifier, gigalean=giga, llm=llm, stores=stores)
    return SimpleNamespace(app=app, settings=settings, verifier=verifier, giga=giga, llm=llm, stores=stores)


@pytest.fixture
def env(tmp_path: Path):
    e = make_env(tmp_path)
    with TestClient(e.app) as client:
        e.client = client
        yield e


def parse_sse(text: str) -> list[tuple[str, Any]]:
    out: list[tuple[str, Any]] = []
    for block in text.split("\n\n"):
        name, data = None, None
        for line in block.splitlines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                data = json.loads(line[6:])
        if name:
            out.append((name, data))
    return out


def chat(client: TestClient, session: str, message: str, mode: str = "fast", **extra: Any):
    body = {"session_id": session, "message": message, "model": "neon", "verify_mode": mode, **extra}
    resp = client.post("/api/chat/stream", json=body, headers=extra.pop("headers", None) if False else None)
    assert resp.status_code == 200, resp.text
    return parse_sse(resp.text)


def names(events: list[tuple[str, Any]]) -> list[str]:
    return [n for n, _ in events]


def last(events: list[tuple[str, Any]], name: str) -> Any:
    return [d for n, d in events if n == name][-1]


def claims_of(events: list[tuple[str, Any]]) -> list[dict[str, Any]]:
    return last(events, "right.done")["claims"]


# ------------------------------------------------------------------- basic routes
def test_health_stats_starters_search(env):
    c = env.client
    assert env.verifier.started
    h = c.get("/api/health").json()
    assert h["ok"] and h["lean_ready"] and h["lean_starting"] is False and h["mathlib_loaded"] and h["base_const_count"] == 7
    assert set(h["models"]) == {"neon", "fable", "astra"}
    assert h["active_sessions"] == 0
    s = c.get("/api/stats").json()
    assert s["decl_count"] == 131_150_609 and s["domain_count"] == 27
    starters = c.get("/api/starters").json()
    assert len(starters) == 9 and len({x["id"] for x in starters}) == 9
    r = c.get("/api/gigalean/search", params={"q": "prime", "mode": "hybrid", "limit": 5}).json()
    assert r["hits"][0]["name"] == "Nat.Prime" and r["papers"]
    assert c.get("/api/gigalean/search", params={"q": "x", "limit": 500}).status_code == 422
    assert c.get("/api/gigalean/search", params={"q": "x", "mode": "bogus"}).status_code == 422


def test_health_never_leaks_keys(tmp_path):
    secret = "AIzaSySECRET-KEY-0123456789"
    ant_secret = "sk-ant-SECRET-KEY-0123456789"
    settings = make_settings(
        tmp_path, gemini_api_key=secret, anthropic_api_key=ant_secret, openai_api_key="sk-SECRET-0123456789"
    )
    app = create_app(settings, verifier=FakeVerifier(), gigalean=FakeGigaLean(), llm=LlmRouter(settings))
    with TestClient(app) as client:
        text = client.get("/api/health").text
    assert secret not in text and ant_secret not in text and "sk-SECRET" not in text
    models = json.loads(text)["models"]
    assert models["neon"]["api_configured"] is True
    assert models["fable"]["api_configured"] is True and models["fable"]["ready"] is True
    assert models["astra"]["ready"] is True


def test_starters_cover_required_topics():
    ids = {s.id for s in STARTER_PROMPTS}
    assert {"henon", "amgm", "gauss-sum", "primes", "trig-cs", "schwarzschild"} <= ids
    assert sum(1 for s in STARTER_PROMPTS if s.follow_up) >= 3


def test_session_id_validation_and_path_traversal(env):
    c = env.client
    for bad in ("../../etc/passwd", "short", "has space here", "x" * 65, "ok_but_bad;rm"):
        r = c.post("/api/chat/stream", json={"session_id": bad, "message": "hi"})
        assert r.status_code == 422, bad
    assert c.get("/api/sessions/short/dag").status_code == 422
    assert c.get("/api/sessions/aaaaaaaa$bb/dag").status_code == 422
    assert c.get("/api/sessions/%2e%2e%2f%2e%2e%2fetc/dag").status_code in (404, 422)
    assert c.delete("/api/sessions/..%2f..%2fx").status_code in (404, 405, 422)  # never reaches the handler
    for bad in ("../x" * 4, "a/b/c/d/e/f/g/h", ""):
        with pytest.raises(ValueError):
            env.stores.validate_session_id(bad)
    # reading an unknown (valid) session never creates a directory
    assert c.get("/api/sessions/valid-session-1/dag").json()["active_count"] == 0
    assert not (env.settings.sessions_dir / "valid-session-1").exists()


def test_message_length_limit_and_rate_limit(tmp_path):
    e = make_env(tmp_path, rate_limit_rpm=3, max_message_chars=300)  # the 413 request also counts
    with TestClient(e.app) as client:
        long_msg = "x" * 301
        assert client.post("/api/chat/stream", json={"session_id": "session-ab-1", "message": long_msg}).status_code == 413
        r1 = client.post("/api/claims/verify", json={"session_id": "session-ab-1", "lean_code": "theorem Foo : True := trivial",
                                                      "allow_repair": False})
        assert r1.status_code == 200
        assert client.post("/api/claims/verify", json={"session_id": "session-ab-1", "lean_code": "theorem Foo : True := trivial"}).status_code in (200,)
        limited = client.post("/api/claims/verify", json={"session_id": "session-ab-1", "lean_code": "theorem Foo : True := trivial"})
        assert limited.status_code == 429 and "retry-after" in limited.headers


# ----------------------------------------------------------------------- chat modes
def test_fast_mode_concurrent_streams_and_no_lean(env):
    ev = chat(env.client, "session-fast-1", "Are there infinitely many primes?", "fast")
    ns = names(ev)
    for required in ("turn.start", "left.delta", "left.done", "right.step", "right.gigalean", "right.claim",
                     "right.delta", "right.done", "dag.update", "turn.done"):
        assert required in ns, required
    assert ns[0] == "turn.start" and ns[-1] == "turn.done"
    # Left streams immediately while Right is still running its pipeline (true concurrency).
    assert ns.index("left.delta") < ns.index("right.done")
    assert ns.index("right.gigalean") < ns.index("left.done")
    assert env.verifier.calls == [] and env.giga.audit_calls == []
    done = last(ev, "right.done")
    assert done["verified_count"] == 0 and done["error"] is None
    assert any(cl["trust_level"] == "T5_GIGALEAN" and cl["gigalean_url"].startswith("https://") for cl in done["claims"])
    assert last(ev, "left.done")["text"] == "Plain answer $x^2$."
    giga = last(ev, "right.gigalean")
    assert giga["snapshot_id"] == "snap-test" and giga["hits"][0]["name"] == "Nat.Prime"
    # planner-driven follow-up searches ran alongside the literal-text search
    assert {m for m, _ in env.giga.search_calls} >= {"hybrid", "search", "typesearch", "papers"}


def test_scan_mode_t3_static_never_t0(env):
    ev = chat(env.client, "session-scan-1", "Prove Gauss sum", "scan")
    cl = [c for c in claims_of(ev) if c["trust_level"] != "T5_GIGALEAN"]
    assert [c["trust_level"] for c in cl] == ["T3_STATIC"]
    assert cl[0]["static_audit"]["sorry_free"] is True
    assert len(env.giga.audit_calls) == 1 and env.verifier.calls == []
    assert last(ev, "dag.update")["active_count"] == 0


def test_verify_mode_admits_t0_kernel_with_receipt(env):
    ev = chat(env.client, "session-verify-1", "Prove Gauss sum", "verify")
    kernel = [c for c in claims_of(ev) if c["trust_level"] == "T0_KERNEL"]
    assert len(kernel) == 1
    c = kernel[0]
    assert c["const_name"] == "Stored.Gauss_sum" and c["block_id"].startswith("blk_") and c["mod_name"].startswith("Stored.B_")
    assert re.fullmatch(r"[0-9a-f]{64}", c["olean_sha256"]) and c["kernel_ms"] == 1.5 and c["attempts"] == 1
    assert env.verifier.calls[0]["base_import"] == "Mathlib"
    dag = last(ev, "dag.update")
    assert dag["active_count"] == 1 and dag["receipt_verified_count"] == 1 and len(dag["scope_sha256"]) == 64
    node = dag["nodes"][0]
    assert node["proved_by_model"] == "fake-neon" and node["lean_code"].startswith("theorem Stored.Gauss_sum")
    assert last(ev, "right.done")["verified_count"] == 1
    # the claim was announced twice: created (unverified) and then upgraded
    seq = [d["claim"]["trust_level"] for n, d in ev if n == "right.claim" and d["claim"]["claim_id"] == c["claim_id"]]
    assert seq == ["UNVERIFIED", "T0_KERNEL"]


def test_session_then_global_cache_isolation_and_withdraw(env):
    c = env.client
    chat(c, "session-aaaa-1", "Prove Gauss sum", "verify")
    assert len(env.verifier.calls) == 1
    # same session repeat -> instant session cache hit
    ev = chat(c, "session-aaaa-1", "Prove Gauss sum again", "verify")
    hit = [x for x in claims_of(ev) if x["trust_level"] == "T0_CACHED"]
    assert len(hit) == 1 and hit[0]["cache_source"] == "session" and last(ev, "right.done")["cache_hits"] == 1
    assert len(env.verifier.calls) == 1
    assert last(ev, "dag.update")["cache_hits"] == 1
    # different session -> global cache hit, materialized into B's own store
    ev = chat(c, "session-bbbb-1", "Prove Gauss sum", "verify")
    hit = [x for x in claims_of(ev) if x["trust_level"] == "T0_CACHED"]
    assert len(hit) == 1 and hit[0]["cache_source"] == "global"
    assert len(env.verifier.calls) == 1
    a_dag = c.get("/api/sessions/session-aaaa-1/dag").json()
    b_dag = c.get("/api/sessions/session-bbbb-1/dag").json()
    assert a_dag["active_count"] == 1 and b_dag["active_count"] == 1
    a_blk, b_blk = a_dag["nodes"][0], b_dag["nodes"][0]
    assert a_blk["block_id"] == b_blk["block_id"] and a_blk["olean_sha256"] == b_blk["olean_sha256"]
    a_olean = env.settings.sessions_dir / "session-aaaa-1" / "Stored" / f"B_{a_blk['block_id'][4:]}.olean"
    b_olean = env.settings.sessions_dir / "session-bbbb-1" / "Stored" / f"B_{b_blk['block_id'][4:]}.olean"
    assert a_olean.is_file() and b_olean.is_file() and a_olean != b_olean
    assert a_olean.read_bytes() == b_olean.read_bytes()
    # withdrawing in B must not touch A
    w = c.post("/api/sessions/session-bbbb-1/withdraw", json={"block_id": b_blk["block_id"]}).json()
    assert w["root_const_name"] == "Stored.Gauss_sum" and w["surviving_active_count"] == 0
    assert w["dag"]["withdrawn_count"] == 1 and w["dag"]["nodes"][0]["status"] == "retracted"
    a_after = c.get("/api/sessions/session-aaaa-1/dag").json()
    assert a_after["active_count"] == 1 and a_after["withdrawn_count"] == 0 and a_olean.is_file()
    # asking again in B cannot reuse the retired constant: fresh kernel run under a new ident
    ev = chat(c, "session-bbbb-1", "Prove Gauss sum", "verify")
    fresh = [x for x in claims_of(ev) if x["trust_level"] == "T0_KERNEL"]
    assert len(fresh) == 1 and fresh[0]["const_name"] == "Stored.Gauss_sum_2"
    assert "Stored.Gauss_sum" in env.verifier.calls[-1]["retired"]
    # withdrawing an unknown block is a 404
    assert c.post("/api/sessions/session-bbbb-1/withdraw", json={"const_name": "Stored.Nope"}).status_code == 404
    assert c.post("/api/sessions/session-bbbb-1/withdraw", json={}).status_code == 422


def test_global_cache_rejects_tampered_olean(env):
    c = env.client
    chat(c, "session-aaaa-1", "Prove Gauss sum", "verify")
    glob = list((env.settings.global_store_dir / "Stored").glob("B_*.olean"))
    assert len(glob) == 1
    glob[0].write_bytes(glob[0].read_bytes() + b"tamper")
    ev = chat(c, "session-cccc-1", "Prove Gauss sum", "verify")
    assert len(env.verifier.calls) == 2  # SHA-256 mismatch -> miss -> fresh verification
    assert [x["trust_level"] for x in claims_of(ev) if x["trust_level"].startswith("T0")] == ["T0_KERNEL"]


def test_global_cache_can_be_disabled_per_request(env):
    chat(env.client, "session-aaaa-1", "Prove Gauss sum", "verify")
    chat(env.client, "session-bbbb-1", "Prove Gauss sum", "verify", use_global_cache=False)
    assert len(env.verifier.calls) == 2


def test_cross_turn_dependency_reuse_and_cascading_withdraw(tmp_path):
    llm = FakeLlm(claims={
        "Gauss": [claim_spec("Gauss sum", "Stored.Gauss_sum", GAUSS_CODE)],
        "odd numbers": [claim_spec("Odd sum", "Stored.Odd_sum", ODD_CODE)],
    })
    e = make_env(tmp_path, llm=llm)
    with TestClient(e.app) as c:
        sid = "session-deps-1"
        chat(c, sid, "Prove Gauss sum", "verify")
        ev = chat(c, sid, "Now the odd numbers corollary", "verify")
        odd = [x for x in claims_of(ev) if x["const_name"] == "Stored.Odd_sum"][0]
        assert odd["trust_level"] == "T0_KERNEL" and odd["direct_deps"] == ["Stored.Gauss_sum"]
        assert odd["reused_blocks"] == ["Stored.Gauss_sum"]
        done = last(ev, "right.done")
        assert done["reused_count"] >= 1 and done["verified_count"] == 1
        call = e.verifier.calls[-1]
        assert call["authorized"] == ["Stored.Gauss_sum"] and len(call["direct_stored_mods"]) == 1
        dag = last(ev, "dag.update")
        assert dag["active_count"] == 2 and len(dag["edges"]) == 1
        edge = dag["edges"][0]
        assert (edge["source_name"], edge["target_name"]) == ("Stored.Gauss_sum", "Stored.Odd_sum")
        # dependent blocks are session-local: never promoted to the global cache
        gl = e.stores.lookup_cached("session-other-1", code=ODD_CODE, use_global=True)
        assert gl is None
        # cascade
        w = c.post(f"/api/sessions/{sid}/withdraw", json={"const_name": "Stored.Gauss_sum"}).json()
        assert sorted(w["retired_const_names"]) == ["Stored.Gauss_sum", "Stored.Odd_sum"]
        assert w["surviving_active_count"] == 0 and w["dag"]["withdrawn_count"] == 2 and len(w["dag"]["edges"]) == 1
        assert w["dag"]["receipt_verified_count"] == 2


def test_fast_mode_cites_active_blocks_as_reuse(env):
    c = env.client
    chat(c, "session-reuse-1", "Prove Gauss sum", "verify")
    ev = chat(c, "session-reuse-1", "Remind me what we proved", "fast")
    done = last(ev, "right.done")
    cached = [x for x in done["claims"] if x["trust_level"] == "T0_CACHED"]
    assert len(cached) == 1 and cached[0]["const_name"] == "Stored.Gauss_sum"
    assert done["reused_count"] == 1 and done["cache_hits"] == 0 and done["verified_count"] == 0
    assert len(env.verifier.calls) == 1


def test_repair_loop_and_failure_diagnostics(tmp_path):
    broken = "theorem Stored.Fixme (n : Nat) : n = n := by BROKEN"
    fixed = "theorem Stored.Fixme (n : Nat) : n = n := rfl"
    llm = FakeLlm(claims={"fix": [claim_spec("Fix me", "Stored.Fixme", broken)]}, repair_code=fixed)
    e = make_env(tmp_path, llm=llm)
    with TestClient(e.app) as c:
        ev = chat(c, "session-repair-1", "please fix it", "verify")
        cl = [x for x in claims_of(ev) if x["trust_level"] == "T0_KERNEL"]
        assert len(cl) == 1 and cl[0]["attempts"] == 2 and len(e.verifier.calls) == 2
        # no repair possible -> honest UNVERIFIED with the daemon diagnostic
        r = c.post("/api/claims/verify", json={
            "session_id": "session-repair-1", "lean_code": "theorem Stored.Bad : False := by sorry",
            "allow_repair": False}).json()
        assert r["claim"]["trust_level"] == "UNVERIFIED" and "[firewall]" in r["claim"]["diagnostic"]
        assert r["dag"]["active_count"] == 1


def test_verify_claim_endpoint_upgrades_scan_claims_and_formalizes_text(env):
    c = env.client
    sid = "session-ondemand-1"
    ev = chat(c, sid, "Prove Gauss sum", "scan")
    scan_claim = [x for x in claims_of(ev) if x["trust_level"] == "T3_STATIC"][0]
    r = c.post("/api/claims/verify", json={
        "session_id": sid, "claim_id": scan_claim["claim_id"], "title": scan_claim["title"],
        "lean_code": scan_claim["lean_code"]}).json()
    assert r["claim"]["trust_level"] == "T0_KERNEL" and r["claim"]["claim_id"] == scan_claim["claim_id"]
    assert r["dag"]["active_count"] == 1
    again = c.post("/api/claims/verify", json={"session_id": sid, "lean_code": scan_claim["lean_code"]}).json()
    assert again["claim"]["trust_level"] == "T0_CACHED" and again["claim"]["cache_source"] == "session"
    # plain-text claim -> formalized by the LLM (marker "Gauss" in the prompt) then verified in a fresh session
    r2 = c.post("/api/claims/verify", json={"session_id": "session-ondemand-2", "title": "Claim",
                                            "lean_code": "Gauss summation formula"}).json()
    assert r2["claim"]["trust_level"] in ("T0_KERNEL", "T0_CACHED")
    # unformalizable text is reported, not faked
    r3 = c.post("/api/claims/verify", json={"session_id": "session-ondemand-2", "lean_code": "vague words"}).json()
    assert r3["claim"]["trust_level"] == "UNVERIFIED" and r3["claim"]["diagnostic"]


def test_provider_not_configured_right_pane_still_searches_and_verifies_raw_lean(tmp_path):
    e = make_env(tmp_path, llm=FakeLlm(configured=False))
    with TestClient(e.app) as c:
        ev = chat(c, "session-nokey-1", "Are there infinitely many primes?", "fast")
        left = last(ev, "left.done")
        assert left["error"] == "provider_not_configured" and "not configured" in left["text"]
        assert any(n == "left.delta" for n in names(ev))
        giga = last(ev, "right.gigalean")
        assert giga["hits"] and any(x["trust_level"] == "T5_GIGALEAN" for x in claims_of(ev))
        assert "No language model" in last(ev, "right.done")["text"]
        assert names(ev)[-1] == "turn.done"
        # raw pasted Lean is verified directly, with no LLM at all
        raw = "```lean\ntheorem Stored.Raw_add (a b : Nat) : a + b = b + a := by omega\n```"
        ev = chat(c, "session-nokey-1", raw, "verify")
        kernel = [x for x in claims_of(ev) if x["trust_level"] == "T0_KERNEL"]
        assert len(kernel) == 1 and kernel[0]["const_name"] == "Stored.Raw_add"
        assert last(ev, "dag.update")["active_count"] == 1
        # a second paste of the same statement under another name is a cache hit
        again = "theorem Stored.Other_name (a b : Nat) : a + b = b + a := by omega"
        ev = chat(c, "session-nokey-1", again, "verify")
        assert [x["cache_source"] for x in claims_of(ev) if x["trust_level"] == "T0_CACHED"] == ["session"]
        assert len(e.verifier.calls) == 1


def test_byok_headers_reach_llm_and_never_echo(env):
    key = "AIzaSyBYOK-SECRET-KEY-99"
    ant_key = "sk-ant-BYOK-SECRET-KEY-99"
    resp = env.client.post(
        "/api/chat/stream",
        json={"session_id": "session-byok-1", "message": "hello", "verify_mode": "fast"},
        headers={
            "X-Gemini-Api-Key": key,
            "X-Anthropic-Api-Key": ant_key,
            "X-OpenAI-Api-Key": "sk-other-secret-key",
        },
    )
    assert key not in resp.text and ant_key not in resp.text and "sk-other" not in resp.text
    seen = [k for k in env.llm.seen_keys if k is not None]
    assert seen and seen[0].gemini == key and seen[0].anthropic == ant_key and seen[0].openai == "sk-other-secret-key"
    assert key not in repr(seen[0]) and ant_key not in repr(seen[0])


def test_open_stored_detects_bare_dependencies(tmp_path):
    odd_open = "open Stored\ntheorem Stored.Odd_open (n : Nat) : n + n = 2 * n := by have := Gauss_sum n; omega"
    llm = FakeLlm(claims={
        "Gauss": [claim_spec("Gauss sum", "Stored.Gauss_sum", GAUSS_CODE)],
        "open-odd": [claim_spec("Odd open", "Stored.Odd_open", odd_open)],
    })
    e = make_env(tmp_path, llm=llm)
    with TestClient(e.app) as c:
        chat(c, "session-open-1", "Prove Gauss sum", "verify")
        chat(c, "session-open-1", "Prove open-odd", "verify")
        assert e.verifier.calls[-1]["authorized"] == ["Stored.Gauss_sum"]


def test_delete_session_removes_only_that_session(env):
    c = env.client
    chat(c, "session-del-aa1", "Prove Gauss sum", "verify")
    chat(c, "session-del-bb1", "Prove Gauss sum", "verify")
    assert c.get("/api/health").json()["active_sessions"] == 2
    assert c.delete("/api/sessions/session-del-aa1").json() == {"ok": True}
    assert not (env.settings.sessions_dir / "session-del-aa1").exists()
    assert c.get("/api/sessions/session-del-aa1/dag").json()["active_count"] == 0
    assert c.get("/api/sessions/session-del-bb1/dag").json()["active_count"] == 1
    assert c.get("/api/health").json()["active_sessions"] == 1


def test_lifespan_closes_resources(tmp_path):
    e = make_env(tmp_path)
    with TestClient(e.app):
        assert e.verifier.started and not e.verifier.closed
    assert e.verifier.closed and e.giga.closed and e.llm.closed


# --------------------------------------------------------------- store manager
def _write_olean(stores: SessionStoreManager, sid: str, ident: str, code: str):
    block_id, mod, out = stores.prepare_emission_target(sid, ident, extract_statement(code), code)
    data = f"olean:{mod}:{code}".encode()
    out.write_bytes(data)
    return block_id, mod, out, hashlib.sha256(data).hexdigest()


def _admit(stores: SessionStoreManager, sid: str, ident: str, code: str, deps: Sequence[str] = ()):
    block_id, mod, out, sha = _write_olean(stores, sid, ident, code)
    return stores.admit_verified(
        sid, block_id=block_id, mod_name=mod, const_name=ident, statement=extract_statement(code), lean_code=code,
        pretty_type="T", title=ident, summary="", verdict={"ok": True, "deps": list(deps), "axioms": []},
        olean_path=out, olean_sha256=sha, proved_by_model="m", kernel_ms=1.0, elab_ms=1.0, base_import="Init",
        promote_global=False,
    )


def test_store_manager_threads_never_hit_sqlite_thread_errors(tmp_path):
    stores = SessionStoreManager(make_settings(tmp_path))
    sid = "thread-session-1"
    errors: list[BaseException] = []

    def worker(i: int) -> None:
        try:
            for j in range(3):
                ident = stores.next_unique_ident(sid, f"Stored.T{i}_{j}")
                _admit(stores, sid, ident, f"theorem {ident} : True := trivial")
                stores.list_active_blocks(sid)
                stores.authorized_refs(sid)
                stores.retired_names(sid)
                stores.get_dag(sid)
        except BaseException as exc:  # sqlite3.ProgrammingError would land here
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert errors == []
    dag = stores.get_dag(sid)
    assert dag.active_count == 24 and dag.receipt_verified_count == 24
    assert len(stores.authorized_refs(sid)) == 24

    async def via_to_thread() -> None:
        await asyncio.gather(*(asyncio.to_thread(stores.get_dag, sid) for _ in range(16)),
                             *(asyncio.to_thread(stores.list_active_blocks, sid) for _ in range(16)))

    asyncio.run(via_to_thread())


def test_store_manager_ident_dependency_and_cascade(tmp_path):
    stores = SessionStoreManager(make_settings(tmp_path))
    sid = "store-session-1"
    assert stores.next_unique_ident(sid, "gauss sum!") == "Stored.gauss_sum"
    assert stores.next_unique_ident(sid, "Stored.9bad") == "Stored.T_9bad"
    a = _admit(stores, sid, "Stored.A", "theorem Stored.A : True := trivial")
    b = _admit(stores, sid, "Stored.B", "theorem Stored.B : True := Stored.A", deps=["Stored.A"])
    assert b.direct_dep_ids == [a.block_id] and b.direct_dep_names == ["Stored.A"]
    assert stores.next_unique_ident(sid, "Stored.A") == "Stored.A_2"
    refs = stores.authorized_refs(sid)
    assert [r.const_name for r in refs] == ["Stored.A", "Stored.B"]  # topological order
    assert [r.const_name for r in stores.authorized_refs(sid, ["Stored.A"])] == ["Stored.A"]
    w = stores.withdraw(sid, const_name="Stored.A")
    assert sorted(w.retired_const_names) == ["Stored.A", "Stored.B"]
    assert stores.retired_names(sid) == ["Stored.A", "Stored.B"]
    assert stores.next_unique_ident(sid, "Stored.A") == "Stored.A_2"
    assert stores.next_unique_ident(sid, "Stored.B") == "Stored.B_2"
    assert stores.list_active_blocks(sid) == []
    with pytest.raises(KeyError):
        stores.withdraw(sid, const_name="Stored.A")
    # a dependency on a non-active Stored.* name fails closed
    block_id, mod, out, sha = _write_olean(stores, sid, "Stored.C", "theorem Stored.C : True := trivial")
    with pytest.raises(Exception):
        stores.admit_verified(
            sid, block_id=block_id, mod_name=mod, const_name="Stored.C", statement="s", lean_code="c",
            pretty_type="", title="", summary="", verdict={"ok": True, "deps": ["Stored.A"], "axioms": []},
            olean_path=out, olean_sha256=sha, proved_by_model="m", kernel_ms=0, elab_ms=0, base_import="Init",
        )
    assert not out.exists()  # orphaned artifact removed on failed admission
    with pytest.raises(ValueError):
        stores.admit_verified(
            sid, block_id="blk_0123456789abcdef", mod_name="Stored.B_0123456789abcdef", const_name="Stored.D",
            statement="s", lean_code="c", pretty_type="", title="", summary="", verdict={"ok": True},
            olean_path=tmp_path / "elsewhere.olean", olean_sha256="a" * 64, proved_by_model="m",
            kernel_ms=0, elab_ms=0, base_import="Init",
        )


def test_normalize_statement_is_deterministic():
    a = "-- hi\ntheorem Stored.Foo  (a b : Nat)\n  : a + b = b + a := by\n  omega"
    b = "/- block /- nested -/ -/ theorem Stored.Bar (a b : Nat) : a + b = b + a := by omega"
    assert normalize_statement(extract_statement(a)) == normalize_statement(extract_statement(b))
    assert normalize_statement(extract_statement(a)) == "theorem Stored._ (a b : Nat) : a + b = b + a"
    assert normalize_statement("∀ a b : Nat,   a + b = b + a") == "∀ a b : Nat, a + b = b + a"
    # `:=` inside binders does not end the signature
    assert extract_statement("theorem T (x : Nat := 3) : x = x := rfl").endswith(": x = x")
    assert normalize_statement(extract_statement("open Real\ntheorem T : 1 = 1 := rfl")).startswith("open Real theorem")


def test_keyword_query_turns_sentences_into_short_index_queries():
    from backend.orchestrator import detect_raw_lean, keyword_query

    q = keyword_query("Write the Schwarzschild metric, derive the geodesic equation for radial infall, "
                      "and find what GigaLean has formalized about it.")
    assert q == "Schwarzschild metric geodesic equation"
    assert keyword_query("Prove that the sum of the first n odd numbers is n²") == "sum first odd numbers"
    assert keyword_query("?? ::") == "?? ::"
    assert detect_raw_lean("Is theorem Foo true?") is None
    assert detect_raw_lean("theorem Foo : True := trivial") is not None
    assert detect_raw_lean("theorem A : True := trivial\ntheorem B : True := trivial") is None  # exactly one theorem


def test_formalizer_prompt_mentions_environment_and_active_blocks():
    from backend.models import BlockNode

    blk = BlockNode(block_id="blk_0123456789abcdef", const_name="Stored.Gauss_sum", mod_name="Stored.B_0123456789abcdef",
                    pretty_type="∀ n, 2 * ...")
    with_ml = formalizer_system_prompt(True, [blk], ["Stored.Old"], [], 3)
    assert "Mathlib 4 is already imported" in with_ml and "Stored.Gauss_sum" in with_ml and "Stored.Old" in with_ml
    assert "NO `import`" in with_ml and "native_decide" in with_ml
    no_ml = formalizer_system_prompt(False, [], [], [], 2)
    assert "NO Mathlib" in no_ml and "at most 2 claims" in no_ml


# ----------------------------------------------------------------------- LLM
def _sse(*chunks: dict[str, Any]) -> bytes:
    return "".join(f"data: {json.dumps(c)}\n\n" for c in chunks).encode()


def test_gemini_key_in_header_not_url_and_stream_parsing(tmp_path):
    key = "AIzaSyTEST-KEY-0123456789"
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith(":streamGenerateContent"):
            body = _sse(
                {"candidates": [{"content": {"parts": [{"text": "Hel"}]}}]},
                {"candidates": [{"content": {"parts": [{"text": "lo", "thought": False}, {"text": "hid", "thought": True}]}}],
                 "usageMetadata": {"promptTokenCount": 11, "candidatesTokenCount": 4, "thoughtsTokenCount": 2}},
            )
            return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": "```json\n{\"ok\": true, \"n\": 2}\n```"}]}}],
            "usageMetadata": {"promptTokenCount": 5, "candidatesTokenCount": 3}})

    settings = make_settings(tmp_path, gemini_model="gemini-test")
    router = LlmRouter(settings, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def run() -> None:
        usage: list[LlmUsage] = []
        out = [d async for d in router.stream_text(
            ModelId.NEON, "SYS", [{"role": "user", "content": "q"}, {"role": "assistant", "content": "a"},
                                   {"role": "user", "content": "q2"}],
            api_keys=ApiKeys(gemini=key), on_usage=usage.append)]
        assert "".join(out) == "Hello"
        assert (usage[0].input_tokens, usage[0].output_tokens, usage[0].model_name) == (11, 6, "gemini-test")
        data, u = await router.complete_json(ModelId.NEON, "SYS", "give json", api_keys=ApiKeys(gemini=key))
        assert data == {"ok": True, "n": 2} and u.input_tokens == 5
        await router.close()

    asyncio.run(run())
    stream_req, json_req = seen
    for req in seen:
        assert req.headers["x-goog-api-key"] == key
        assert key not in str(req.url) and "key=" not in req.url.query.decode()
    assert stream_req.url.path.endswith("/models/gemini-test:streamGenerateContent") and stream_req.url.query == b"alt=sse"
    assert json_req.url.path.endswith("/models/gemini-test:generateContent")
    body = json.loads(stream_req.content)
    assert body["systemInstruction"]["parts"][0]["text"] == "SYS"
    assert [c["role"] for c in body["contents"]] == ["user", "model", "user"]
    assert body["generationConfig"]["maxOutputTokens"] == 2048
    assert json.loads(json_req.content)["generationConfig"]["responseMimeType"] == "application/json"


def test_astra_openai_transport_retries_unsupported_param(tmp_path):
    key = "sk-test-0123456789abcdef"
    payloads: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        payloads.append(payload)
        assert request.headers["authorization"] == f"Bearer {key}"
        assert key not in str(request.url)
        if "temperature" in payload:
            return httpx.Response(400, json={"error": {"message": "Unsupported value: 'temperature' does not support 0.2"}})
        body = _sse({"choices": [{"delta": {"content": "Hi "}}]}, {"choices": [{"delta": {"content": "there"}}]},
                    {"choices": [], "usage": {"prompt_tokens": 8, "completion_tokens": 3}}) + b"data: [DONE]\n\n"
        return httpx.Response(200, content=body)

    router = LlmRouter(make_settings(tmp_path, openai_model="astra-test", openai_base_url="https://api.example.test/v1"),
                       client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def run() -> None:
        usage: list[LlmUsage] = []
        text = "".join([d async for d in router.stream_text(
            ModelId.ASTRA, "SYS", [{"role": "user", "content": "q"}], api_keys=ApiKeys(openai=key), on_usage=usage.append)])
        assert text == "Hi there" and (usage[0].input_tokens, usage[0].output_tokens) == (8, 3)

    asyncio.run(run())
    assert len(payloads) == 2
    assert payloads[0]["stream"] is True and payloads[0]["stream_options"] == {"include_usage": True}
    assert payloads[0]["max_completion_tokens"] == 2048 and "max_tokens" not in payloads[0]
    assert "temperature" not in payloads[1] and payloads[1]["max_completion_tokens"] == 2048
    assert payloads[1]["messages"][0] == {"role": "system", "content": "SYS"}


def test_fable_anthropic_transport_stream_and_complete(tmp_path):
    key = "sk-ant-test-0123456789abcdef"
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        assert request.headers["x-api-key"] == key
        assert request.headers["anthropic-version"] == "2023-06-01"
        assert key not in str(request.url)
        payload = json.loads(request.content)
        if payload.get("stream"):
            body = _sse(
                {"type": "message_start", "message": {"usage": {"input_tokens": 13}}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Fab"}},
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "le!"}},
                {"type": "message_delta", "usage": {"output_tokens": 7}},
            )
            return httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={
            "content": [{"type": "text", "text": '{"ok": true, "model": "fable"}'}],
            "usage": {"input_tokens": 9, "output_tokens": 4},
        })

    settings = make_settings(tmp_path, anthropic_model="claude-fable-test", anthropic_base_url="https://api.example.test/v1")
    router = LlmRouter(settings, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def run() -> None:
        usage: list[LlmUsage] = []
        text = "".join([d async for d in router.stream_text(
            ModelId.FABLE, "SYS",
            [{"role": "assistant", "content": "drop"}, {"role": "user", "content": "q1"}, {"role": "user", "content": "q2"}],
            api_keys=ApiKeys(anthropic=key), on_usage=usage.append)])
        assert text == "Fable!"
        assert (usage[0].input_tokens, usage[0].output_tokens, usage[0].model_name) == (13, 7, "claude-fable-test")
        data, u = await router.complete_json(ModelId.FABLE, "SYS", "json?", api_keys=ApiKeys(anthropic=key))
        assert data == {"ok": True, "model": "fable"} and (u.input_tokens, u.output_tokens) == (9, 4)
        await router.close()

    asyncio.run(run())
    stream_body = json.loads(seen[0].content)
    assert stream_body["system"] == "SYS"
    assert stream_body["messages"] == [{"role": "user", "content": "q1\n\nq2"}]
    assert stream_body["stream"] is True and json.loads(seen[1].content)["stream"] is False


def test_router_not_configured_and_errors_never_leak_key(tmp_path):
    router = LlmRouter(make_settings(tmp_path))
    status = router.model_status()
    assert not status["neon"].ready and not status["fable"].ready and not status["astra"].cli_available
    assert router.resolve_model_name(ModelId.NEON) == "gemini-4-neon-medium" or router.resolve_model_name(ModelId.NEON)
    assert router.resolve_model_name(ModelId.FABLE) == "claude-fable-5-2"
    assert router.resolve_model_name(ModelId.ASTRA, "custom-model") == "custom-model"

    async def run() -> None:
        with pytest.raises(ProviderNotConfiguredError):
            [d async for d in router.stream_text(ModelId.NEON, "s", [{"role": "user", "content": "x"}])]
        with pytest.raises(ProviderNotConfiguredError):
            [d async for d in router.stream_text(ModelId.FABLE, "s", [{"role": "user", "content": "x"}])]
        with pytest.raises(ProviderNotConfiguredError):
            await router.complete_json(ModelId.ASTRA, "s", "x")
        await router.close()

    asyncio.run(run())

    key = "sk-leaky-0123456789abcdef"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text=f"bad key {key}")

    r2 = LlmRouter(make_settings(tmp_path), client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def run2() -> None:
        from backend.llm import LlmError

        with pytest.raises(LlmError) as ei:
            await r2.complete_json(ModelId.ASTRA, "s", "x", api_keys=ApiKeys(openai=key))
        assert key not in str(ei.value) and "401" in str(ei.value)
        with pytest.raises(LlmError) as ei_f:
            await r2.complete_json(ModelId.FABLE, "s", "x", api_keys=ApiKeys(anthropic=key))
        assert key not in str(ei_f.value) and "401" in str(ei_f.value)
        with pytest.raises(LlmError):  # header-injection style keys are rejected before any request
            await r2.complete_json(ModelId.ASTRA, "s", "x", api_keys=ApiKeys(openai="bad\nkey-0123456789"))

    asyncio.run(run2())


def test_extract_json_object_variants():
    assert extract_json_object('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json_object('Sure! Here you go: {"a": {"b": [1, 2]}} done') == {"a": {"b": [1, 2]}}
    assert extract_json_object('{"a": 1}') == {"a": 1}
    from backend.llm import LlmError

    for bad in ("no json here", "{broken", "[1, 2]"):
        with pytest.raises(LlmError):
            extract_json_object(bad)


def _write_cli_script(path: Path, body: str) -> str:
    import sys

    path.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def test_cli_stream_agy_claude_codex_streaming_and_usage(tmp_path):
    agy_rec = tmp_path / "agy_rec.json"
    claude_rec = tmp_path / "claude_rec.json"
    codex_rec = tmp_path / "codex_rec.json"

    agy_bin = _write_cli_script(
        tmp_path / "fake_agy",
        f"""
import json, pathlib, sys
rec = pathlib.Path({str(agy_rec)!r})
calls = json.loads(rec.read_text()) if rec.exists() else []
calls.append({{"argv": sys.argv[1:], "stdin": sys.stdin.read()}})
rec.write_text(json.dumps(calls))
events = [
    {{"event": "init", "conversation_id": "c1", "init": {{}}}},
    {{"event": "step_update", "step_update": {{"step_index": 0, "state": "DONE", "step_type": "user_input"}}}},
    {{"event": "step_update", "step_update": {{"step_index": 1, "state": "DONE", "step_type": "thought", "text_delta": "ignore"}}}},
    {{"event": "step_update", "step_update": {{"step_index": 2, "state": "ACTIVE", "step_type": "agent_response", "text_delta": '{{"ok": '}}}},
    {{"event": "step_update", "step_update": {{"step_index": 2, "state": "DONE", "step_type": "agent_response", "text_delta": 'true}}', "usage": {{"input_tokens": 100, "output_tokens": 7}}}}}},
    {{"event": "result", "result": {{"status": "SUCCESS", "response": '{{"ok": true}}', "usage": {{"input_tokens": 100, "output_tokens": 7}}}}}},
]
for ev in events:
    print(json.dumps(ev), flush=True)
""",
    )

    claude_bin = _write_cli_script(
        tmp_path / "fake_claude",
        f"""
import json, pathlib, sys
rec = pathlib.Path({str(claude_rec)!r})
calls = json.loads(rec.read_text()) if rec.exists() else []
calls.append({{"argv": sys.argv[1:], "stdin": sys.stdin.read()}})
rec.write_text(json.dumps(calls))
events = [
    {{"type": "system", "subtype": "init", "model": "claude-fable-5-2"}},
    {{"type": "stream_event", "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "Fab"}}}}}},
    {{"type": "stream_event", "event": {{"type": "content_block_delta", "delta": {{"type": "text_delta", "text": "le"}}}}}},
    {{"type": "result", "subtype": "success", "is_error": False, "result": "Fable", "usage": {{"input_tokens": 2, "cache_creation_input_tokens": 500, "cache_read_input_tokens": 100, "output_tokens": 9}}}},
]
for ev in events:
    print(json.dumps(ev), flush=True)
""",
    )

    codex_bin = _write_cli_script(
        tmp_path / "fake_codex",
        f"""
import json, pathlib, sys
rec = pathlib.Path({str(codex_rec)!r})
calls = json.loads(rec.read_text()) if rec.exists() else []
calls.append({{"argv": sys.argv[1:], "stdin": sys.stdin.read()}})
rec.write_text(json.dumps(calls))
events = [
    {{"type": "thread.started", "thread_id": "t1"}},
    {{"type": "item.completed", "item": {{"id": "i0", "type": "agent_message", "text": "thinking...", "phase": "commentary"}}}},
    {{"type": "item.completed", "item": {{"id": "i1", "type": "agent_message", "text": "Astra answer", "phase": "final_answer"}}}},
    {{"type": "turn.completed", "usage": {{"input_tokens": 14500, "cached_input_tokens": 9000, "output_tokens": 27}}}},
]
for ev in events:
    print(json.dumps(ev), flush=True)
""",
    )

    settings = make_settings(
        tmp_path,
        allow_local_cli=True,
        agy_bin=agy_bin,
        claude_bin=claude_bin,
        codex_bin=codex_bin,
    )
    router = LlmRouter(settings)

    async def run() -> None:
        neon_usage: list[LlmUsage] = []
        neon_chunks = [
            d async for d in router.stream_text(
                ModelId.NEON, "SYS-N", [{"role": "user", "content": "- leading hyphen"}],
                on_usage=neon_usage.append,
            )
        ]
        assert neon_chunks == ['{"ok": ', "true}"]
        assert (neon_usage[0].input_tokens, neon_usage[0].output_tokens) == (100, 7)
        neon_json, neon_ju = await router.complete_json(ModelId.NEON, "SYS-N", "give json")
        assert neon_json == {"ok": True}
        assert (neon_ju.input_tokens, neon_ju.output_tokens) == (100, 7)

        fable_usage: list[LlmUsage] = []
        fable_chunks = [
            d async for d in router.stream_text(
                ModelId.FABLE, "SYS-F", [{"role": "user", "content": "hello fable"}],
                on_usage=fable_usage.append,
            )
        ]
        assert fable_chunks == ["Fab", "le"]
        assert (fable_usage[0].input_tokens, fable_usage[0].output_tokens) == (602, 9)
        assert fable_usage[0].model_name == "claude-fable-5-2"

        _ = [
            d async for d in router.stream_text(
                ModelId.FABLE, "SYS-F", [{"role": "user", "content": "override"}],
                model_override="claude-opus-4-6",
            )
        ]

        astra_usage: list[LlmUsage] = []
        astra_chunks = [
            d async for d in router.stream_text(
                ModelId.ASTRA, "SYS-A", [{"role": "user", "content": "hello astra"}],
                on_usage=astra_usage.append,
            )
        ]
        assert astra_chunks == ["Astra answer"]
        assert (astra_usage[0].input_tokens, astra_usage[0].output_tokens) == (14500, 27)
        await router.close()

    asyncio.run(run())

    agy_calls = json.loads(agy_rec.read_text())
    agy_argv = agy_calls[0]["argv"]
    assert "--disable-slash-commands" in agy_argv
    assert agy_argv[agy_argv.index("--output-format") + 1] == "stream-json"
    print_args = [a for a in agy_argv if a.startswith("--print=")]
    assert len(print_args) == 1 and "SYS-N" in print_args[0] and "- leading hyphen" in print_args[0]

    claude_calls = json.loads(claude_rec.read_text())
    c0, c1 = claude_calls[0]["argv"], claude_calls[1]["argv"]
    assert c0[c0.index("--model") + 1] == "fable"
    assert c1[c1.index("--model") + 1] == "claude-opus-4-6"
    for flag, val in [
        ("--tools", ""),
        ("--setting-sources", ""),
        ("--output-format", "stream-json"),
        ("--system-prompt", "SYS-F"),
    ]:
        assert c0[c0.index(flag) + 1] == val
    for flag in ("--no-session-persistence", "--disable-slash-commands", "--strict-mcp-config", "--verbose", "--include-partial-messages"):
        assert flag in c0
    assert "hello fable" in claude_calls[0]["stdin"]

    codex_calls = json.loads(codex_rec.read_text())
    x0 = codex_calls[0]["argv"]
    assert x0[0] == "exec" and x0[-1] == "-"
    for flag in ("--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--json"):
        assert flag in x0
    assert x0[x0.index("-s") + 1] == "read-only"
    assert x0[x0.index("-c") + 1] == 'approval_policy="never"'
    assert x0[x0.index("-m") + 1] == "gpt-6.3-astra"
    assert "SYS-A" in codex_calls[0]["stdin"] and "hello astra" in codex_calls[0]["stdin"]


def test_cli_stream_errors_fallback_and_large_lines(tmp_path):
    from backend.llm import LlmError

    err_claude = _write_cli_script(
        tmp_path / "err_claude",
        """
import json
print(json.dumps({"type": "result", "subtype": "error", "is_error": True, "result": "quota exhausted"}), flush=True)
""",
    )
    exit_codex = _write_cli_script(
        tmp_path / "exit_codex",
        """
import sys
sys.stderr.write("login expired\\n")
sys.exit(2)
""",
    )
    large_fallback_claude = _write_cli_script(
        tmp_path / "large_claude",
        """
import json
print(json.dumps({"type": "system", "subtype": "init", "pad": "x" * 90000}), flush=True)
print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "fallback ok", "usage": {"input_tokens": 11, "output_tokens": 3}}), flush=True)
""",
    )

    async def run() -> None:
        r_err = LlmRouter(make_settings(tmp_path, allow_local_cli=True, claude_bin=err_claude))
        with pytest.raises(LlmError, match="quota exhausted"):
            _ = [d async for d in r_err.stream_text(ModelId.FABLE, "s", [{"role": "user", "content": "hi"}])]
        await r_err.close()

        r_exit = LlmRouter(make_settings(tmp_path, allow_local_cli=True, codex_bin=exit_codex))
        with pytest.raises(LlmError, match="login expired"):
            _ = [d async for d in r_exit.stream_text(ModelId.ASTRA, "s", [{"role": "user", "content": "hi"}])]
        await r_exit.close()

        r_large = LlmRouter(make_settings(tmp_path, allow_local_cli=True, claude_bin=large_fallback_claude))
        usage: list[LlmUsage] = []
        chunks = [d async for d in r_large.stream_text(ModelId.FABLE, "s", [{"role": "user", "content": "hi"}], on_usage=usage.append)]
        assert chunks == ["fallback ok"]
        assert (usage[0].input_tokens, usage[0].output_tokens) == (11, 3)
        await r_large.close()

    asyncio.run(run())


# ------------------------------------------------------------------ GigaLean bridge
def _giga_handler(log: list[httpx.Request], *, fail_stats: bool = False):
    def handler(request: httpx.Request) -> httpx.Response:
        log.append(request)
        p, q = request.url.path, dict(request.url.params)
        hdr = {"x-snapshot-id": "snap-xyz", "server-timing": "db;dur=12.5, total;dur=20"}
        if p == "/api/v1/stats":
            if fail_stats:
                return httpx.Response(503)
            return httpx.Response(200, json={
                "checked_at_utc": "2026-12-18T12:19:51Z", "lean4_total_files": 6154720, "grand_total_formal_files": 6165567,
                "total_formalized_papers": 28520, "domain_count": 27, "lean4_repositories": 1970,
                "trust_level_counts": {"curated": {"repositories": 272, "formal_files": 1416332}}}, headers=hdr)
        if p == "/api/v1/typesearch/stats":
            if fail_stats:
                return httpx.Response(503)
            return httpx.Response(200, json={"decl_count": 131150609, "repo_count": 1960, "snapshot_id": "snap-xyz"}, headers=hdr)
        if p == "/api/v1/typesearch":
            return httpx.Response(200, json={"hits": [
                {"name": "Nat.Prime", "kind": "def", "repo": "r/mathlib", "path": "A.lean", "sorry_free": True,
                 "url": "https://github.com/r/mathlib/blob/x/A.lean#L1", "type_sig": "(p : ℕ)"},
                {"name": "Evil.thing", "repo": "r/evil", "path": "B.lean", "sorry_free": False, "url": "javascript:alert(1)"},
                {"name": "Hidden", "is_private": True, "repo": "r", "path": "C.lean"}]}, headers=hdr)
        if p == "/api/v1/search":
            return httpx.Response(200, json={"results": [
                {"repo": "r/mathlib", "path": "A.lean", "module": "A", "tier": "core-foundation", "blob_url": "https://github.com/r/mathlib/blob/x/A.lean"},
                {"repo": "c/community", "path": "D.lean", "module": "D", "tier": "community-discovered", "blob_url": "https://github.com/c/D.lean"},
                {"repo": "p/papers", "path": "E.lean", "module": "E", "tier": "formalized-papers", "blob_url": "ftp://nope"}]}, headers=hdr)
        if p == "/api/v1/papers":
            return httpx.Response(200, json={"papers": [{"paper_id": "arXiv:1", "repo": "p/papers", "primary_domain": "analysis",
                                                          "subarea": "S", "url": "https://github.com/p/papers"}]}, headers=hdr)
        if p == "/api/v1/audit-lean":
            return httpx.Response(200, json={"ok": True, "audit": {
                "sha256": "b" * 64, "imports": ["Mathlib"], "declaration_count": 1, "axioms": [], "sorry_lines": [],
                "megatheorem_lines": [], "axiom_free": True, "sorry_free": True, "sorry_scan_scope": "file_syntax",
                "transitive_status": "unknown"}})
        return httpx.Response(404)

    return handler


def test_gigalean_bridge_hybrid_search_readonly_and_mapping(tmp_path):
    log: list[httpx.Request] = []
    settings = make_settings(tmp_path)
    bridge = GigaLeanBridge(settings, client=httpx.AsyncClient(transport=httpx.MockTransport(_giga_handler(log))))

    async def run() -> GigaLeanSearchResponse:
        r = await bridge.search("Nat.Prime", mode="hybrid", domain="number-theory", verified_only=False, limit=10)
        a = await bridge.audit_lean("theorem T : True := trivial")
        assert a.ok and a.sorry_free and a.axiom_free and a.imports == ["Mathlib"] and a.sha256 == "b" * 64
        await bridge.close()
        return r

    r = asyncio.run(run())
    by = {(h.repo, h.path, h.name): h for h in r.hits}
    assert ("r/mathlib", "A.lean", "Nat.Prime") in by and not any(h.name == "Hidden" for h in r.hits)
    assert r.snapshot_id == "snap-xyz" and r.server_db_ms == 12.5 and r.papers[0].paper_id == "arXiv:1"
    assert all(h.url == "" or h.url.startswith(("https://", "http://")) for h in r.hits)
    assert by[("r/evil", "B.lean", "Evil.thing")].url == ""
    assert by[("p/papers", "E.lean", "E")].url == ""
    tiers = {h.name: h.trust_level for h in r.hits}
    assert tiers["A"] == "verified_core" and tiers["D"] == "community" and tiers["E"] == "curated"
    # trusted / sorry-free hits sort first
    order = [h.name for h in r.hits]
    assert order[0] == "A"  # verified_core outranks everything
    assert order.index("Nat.Prime") < order.index("D") < order.index("Evil.thing") or order.index("Nat.Prime") < order.index("Evil.thing")
    assert order.index("E") < order.index("D")  # curated before community
    assert order.index("Nat.Prime") < order.index("Evil.thing")  # sorry_free=True before sorry_free=False
    # strictly read-only: GETs + documented stateless read-tier POST endpoints
    read_posts = {"/api/v1/audit-lean", "/api/v1/search/hybrid", "/api/v1/typesearch/batch", "/api/v1/subgoal-retrieve"}
    for req in log:
        assert req.method == "GET" or (req.method == "POST" and req.url.path in read_posts)
        assert req.url.path.startswith("/api/v1/") and "register" not in req.url.path and "submit" not in req.url.path
    by_path = {req.url.path: dict(req.url.params) for req in log}
    assert by_path["/api/v1/search"]["exclude_flagged"] == "true" and by_path["/api/v1/search"]["domain"] == "number-theory"
    assert by_path["/api/v1/typesearch"]["exclude_private"] == "true" and by_path["/api/v1/typesearch"]["include_upstream"] == "true"
    assert json.loads(next(q for q in log if q.method == "POST" and q.url.path == "/api/v1/audit-lean").content) == {
        "lean_code": "theorem T : True := trivial"
    }


def test_gigalean_verified_only_and_helpers(tmp_path):
    log: list[httpx.Request] = []
    bridge = GigaLeanBridge(make_settings(tmp_path), client=httpx.AsyncClient(transport=httpx.MockTransport(_giga_handler(log))))

    async def run() -> GigaLeanSearchResponse:
        return await bridge.search("x", mode="search", verified_only=True)

    r = asyncio.run(run())
    assert dict(log[0].url.params)["verified_only"] == "true"
    assert [h.name for h in r.hits] == ["A"]  # community / curated-without-sorry-free filtered
    assert trust_for_tier("mit-cba") == "verified_core" and trust_for_tier("ai-provers") == "curated"
    assert trust_for_tier("community-discovered") == "community" and trust_for_tier("zzz") == ""
    assert trust_for_tier("mit-cba", "explicit") == "explicit"
    assert safe_url("https://a.b") == "https://a.b" and safe_url("javascript:x") == "" and safe_url(None) == ""
    dup = GigaLeanHit(name="n", repo="r", path="p")
    assert len(merge_hits([[dup], [dup.model_copy()]], 10)) == 1


def test_gigalean_stats_merge_cache_and_stale(tmp_path):
    log: list[httpx.Request] = []
    state = {"fail": False}

    def handler(request: httpx.Request) -> httpx.Response:
        if state["fail"] and request.url.path.endswith("stats"):
            log.append(request)
            return httpx.Response(503)
        return _giga_handler(log)(request)

    bridge = GigaLeanBridge(make_settings(tmp_path, stats_ttl_s=3600.0),
                            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def run() -> None:
        s1 = await bridge.get_stats()
        assert s1.decl_count == 131150609 and s1.repo_count == 1960 and s1.formal_files == 6165567
        assert s1.lean4_files == 6154720 and s1.formalized_papers == 28520 and s1.domain_count == 27
        assert s1.snapshot_id == "snap-xyz" and s1.checked_at_utc == "2026-12-18T12:19:51Z"
        assert s1.trust_level_counts["curated"]["repositories"] == 272 and not s1.cached and not s1.stale
        n = len(log)
        s2 = await bridge.get_stats()
        assert s2.cached and not s2.stale and len(log) == n  # served from TTL cache, zero requests
        state["fail"] = True
        s3 = await bridge.get_stats(force=True)
        assert s3.stale and s3.decl_count == 131150609  # transient upstream error -> stale copy
        assert bridge.snapshot_id == "snap-xyz"

    asyncio.run(run())


def test_gigalean_offline_makes_zero_network_calls(tmp_path):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={})

    bridge = GigaLeanBridge(make_settings(tmp_path, gigalean_offline=True),
                            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def run() -> None:
        r = await bridge.search("anything")
        assert r.hits == [] and r.error and "offline" in r.error.lower()
        a = await bridge.audit_lean("theorem T : True := trivial")
        assert not a.ok and "offline" in (a.error or "").lower()
        with pytest.raises(GigaLeanOffline):
            await bridge.get_stats()

    asyncio.run(run())
    assert calls == []


def test_paper_results_and_sandbox_endpoints(env):
    c = env.client
    pr = c.get("/api/paper-results")
    assert pr.status_code == 200
    data = pr.json()
    assert data["fig2_scaling"]["later"][-1]["blocks_solved"] == 59
    assert data["fig3_speed"]["counts_60s"]["blocks"] == 80
    assert data["fig4_transfer"]["total_full_paths"] == 71
    assert data["fig4_transfer"]["total_solved"] == 94
    assert data["fig5_withdrawal"]["failed_count"] == 45

    scs = c.get("/api/sandbox/scenarios")
    assert scs.status_code == 200
    sc_list = scs.json()
    ids = {s["id"] for s in sc_list}
    assert ids == {
        "henon-chain",
        "withdrawal-diamond",
        "withdrawal-contract",
        "plausible-lie",
        "poisoned-firewall",
        "amm-tower",
        "frontier-2026",
        "quorum-safety",
        "horizon-20",
        "scale-100",
        "spec-change-impact",
        "swarm-lift",
        "risk-certificate",
        "verified-escrow",
        "verified-rbac-policy",
        "verified-packet-parser",
        "verified-compiler-opt",
        "exhaust-case-audit",
        "cryptographic-mod-arith",
        "scheduling-deadlock-free",
        "state-machine-liveness",
        "sorting-list-invariants",
        "phys-lorentz-invariance",
        "phys-carnot-thermo",
        "phys-landauer-cba",
        "phys-noether-symplectic",
        "phys-quantum-uncertainty",
        "phys-bell-chsh",
        "phys-lawson-fusion",
        "phys-schwarzschild-gr",
        "phys-maxwell-poynting",
        "phys-orbital-kepler",
        "phys-fluids-bernoulli",
        "phys-optics-snell",
        "phys-statmech-boltzmann",
        "phys-particle-conservation",
        "phys-condensed-supercond",
        # 36 Applied Vertical demos (6 verticals × 6 demos)
        "hw-sta-timing",
        "hw-tolerance-stack",
        "hw-structural-fos",
        "hw-thermal-margin",
        "hw-fifo-depth",
        "hw-power-rail-drop",
        "aero-drone-headwind",
        "aero-cobot-iso",
        "aero-rocket-dv",
        "aero-atc-separation",
        "aero-wing-load",
        "aero-landing-runway",
        "bio-infusion-pump",
        "bio-radiotherapy",
        "bio-renal-dosing",
        "bio-ventilator-pressure",
        "bio-blood-bank",
        "bio-pacemaker-rate",
        "eng-grid-n1",
        "eng-tieline-thermal",
        "eng-bms-thermal",
        "eng-ev-pack-balance",
        "eng-microgrid-island",
        "eng-solar-inverter",
        "ai-perm-lattice",
        "ai-spend-tree",
        "ai-tool-sandbox",
        "ai-context-window",
        "ai-rate-burst",
        "ai-quorum-approval",
        "zk-r1cs-range",
        "zk-merkle-depth",
        "ins-reinsurance-layers",
        "ins-solvency-ratio",
        "rf-link-budget",
        "rf-spectrum-guard",
        # 6 Guidance & Orbital Mechanics demos
        "gnc-hohmann-transfer",
        "gnc-zermelo-powered-descent",
        "gnc-prop-nav-intercept",
        "gnc-iss-rendezvous-koz",
        "gnc-attitude-slew-cmg",
        "gnc-orbital-conjunction",
        # 10 MIT CBA Innovations demos
        "cba-offline-puf",
        "cba-digital-materials",
        "cba-aqufp-zeptojoule",
        "cba-asynchronous-logic-automata",
        "cba-microfluidic-bubble-logic",
        "cba-kirigami-resch-shells",
        "cba-electropermanent-magnets",
        "cba-relative-robots-maxl",
        "cba-nmr-quantum-search",
        "cba-internet0-pan",
        # 2 Flagship Mega-Demos (56 & 62 blocks)
        "mega-lunar-lander-stack",
        "mega-frontier-blueprint-swarm",
        # 4 CSLib (Lean CS Library) demos
        "cslib-auth-gate-dfa",
        "cslib-mutex-lts",
        "cslib-handshake-ccs",
        "cslib-verified-mergesort",
    }
    assert all(
        s["category"]
        in {
            "mega-demos",
            "cslib",
            "physics",
            "code",
            "blind-spots",
            "killer-apps",
            "scale",
            "paper",
            "hardware",
            "aerospace",
            "biomed",
            "energy",
            "ai-safety",
            "zk-finance-rf",
            "gnc-orbital",
            "cba-innovations",
        }
        for s in sc_list
    )

    # Run withdrawal-diamond sandbox via SSE (with FakeVerifier)
    resp = c.post(
        "/api/sandbox/run",
        json={"session_id": "sandbox-api-01", "scenario_id": "withdrawal-diamond", "recipient_model": "astra"},
    )
    assert resp.status_code == 200
    ev = parse_sse(resp.text)
    assert names(ev)[0] == "turn.start" and names(ev)[-1] == "turn.done"
    done = last(ev, "right.done")
    assert done["verified_count"] == 5 and len(done["claims"]) == 5
    assert all(cl["trust_level"] == "T0_KERNEL" for cl in done["claims"])
    dag = last(ev, "dag.update")
    assert dag["active_count"] == 5 and len(dag["edges"]) == 4

    # Re-running same sandbox hits session T0_CACHED without invoking verifier again
    calls_before = len(env.verifier.calls)
    resp2 = c.post(
        "/api/sandbox/run",
        json={"session_id": "sandbox-api-01", "scenario_id": "withdrawal-diamond", "recipient_model": "neon"},
    )
    ev2 = parse_sse(resp2.text)
    assert last(ev2, "right.done")["cache_hits"] == 5
    assert len(env.verifier.calls) == calls_before

    # Withdraw Premise L -> 4 retired, 1 independent survivor
    w = c.post("/api/sessions/sandbox-api-01/withdraw", json={"const_name": "Stored.WithdrawDemo_PremiseL"}).json()
    assert len(w["retired_const_names"]) == 4 and w["surviving_active_count"] == 1

    # Probe retired constant -> mismatched session rejected, valid probe returns ProbeRetiredResponse
    bad_probe = c.post(
        "/api/sessions/sandbox-api-01/probe-retired",
        json={"session_id": "other-session-1", "const_name": "Stored.WithdrawDemo_PremiseL"},
    )
    assert bad_probe.status_code == 422
    probe = c.post(
        "/api/sessions/sandbox-api-01/probe-retired",
        json={"session_id": "sandbox-api-01", "const_name": "Stored.WithdrawDemo_PremiseL"},
    )
    assert probe.status_code == 200
    assert probe.json()["const_name"] == "Stored.WithdrawDemo_PremiseL"
    assert probe.json()["blocked"] is True

    # Poisoned-firewall scenario blocks 2 unsafe claims and verifies 2 clean claims
    pf = c.post(
        "/api/sandbox/run",
        json={"session_id": "sandbox-poison-01", "scenario_id": "poisoned-firewall", "recipient_model": "astra"},
    )
    assert pf.status_code == 200
    pf_done = last(parse_sse(pf.text), "right.done")
    assert pf_done["verified_count"] == 2
    assert sum(1 for cl in pf_done["claims"] if cl["trust_level"] == "UNVERIFIED" and cl["diagnostic"]) == 2

    # Unknown scenario returns SSE error frame cleanly
    unk = c.post(
        "/api/sandbox/run",
        json={"session_id": "sandbox-api-01", "scenario_id": "does-not-exist"},
    )
    assert unk.status_code == 200 and "error" in names(parse_sse(unk.text))

    # Race live LLM mode streams FakeLlm on left pane concurrently with right Lean verification
    rc = c.post(
        "/api/sandbox/run",
        json={
            "session_id": "sandbox-race-01",
            "scenario_id": "swarm-lift",
            "recipient_model": "astra",
            "race_llm": True,
        },
    )
    assert rc.status_code == 200
    rc_ev = parse_sse(rc.text)
    rc_left = last(rc_ev, "left.done")
    rc_right = last(rc_ev, "right.done")
    assert rc_right["verified_count"] == 6
    assert "Live Stateless" in rc_left["model_name"] and rc_left["output_tokens"] > 0

    # What-If surgery: safe edit reverifies downstream cone; broken edit rejects root & keeps unaffected
    wi_ok = c.post(
        "/api/sessions/sandbox-race-01/what-if",
        json={
            "session_id": "sandbox-race-01",
            "const_name": "Stored.Swarm_SquareStep",
            "new_lean_code": "theorem Stored.Swarm_SquareStep (n : Nat) : (n + 1) * (n + 1) = n * n + 2 * n + 1 := by omega",
        },
    )
    assert wi_ok.status_code == 200
    wj = wi_ok.json()
    assert wj["root_ok"] is True and wj["retired_count"] == 5 and wj["surviving_unchanged_count"] == 1
    assert all(r["status"] == "reverified" for r in wj["results"])

    wi_bad = c.post(
        "/api/sessions/sandbox-race-01/what-if",
        json={
            "session_id": "sandbox-race-01",
            "const_name": "Stored.Swarm_CubeStep",
            "new_lean_code": "theorem Stored.Swarm_CubeStep (n : Nat) : True := by sorry",
        },
    )
    assert wi_bad.status_code == 200
    wb = wi_bad.json()
    assert wb["root_ok"] is False and wb["root_stage"] == "firewall"


def test_vendored_katex_assets_served(env):
    c = env.client
    for path in (
        "/static/vendor/katex/katex.min.js",
        "/static/vendor/katex/katex.min.css",
        "/static/vendor/katex/contrib/mhchem.min.js",
        "/static/vendor/katex/contrib/copy-tex.min.js",
        "/static/vendor/katex/fonts/KaTeX_Main-Regular.woff2",
    ):
        resp = c.get(path)
        assert resp.status_code == 200 and len(resp.content) > 0, f"missing {path}"


def test_gigalean_search_cache_and_single_flight(tmp_path):
    calls: list[str] = []
    fail_first = True

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        await asyncio.sleep(0.03)
        if fail_first:
            return httpx.Response(500, json={"error": "transient"})
        if request.url.path == "/api/v1/search/hybrid":
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "snapshot_id": "snap-fast",
                    "db_ms": 4.2,
                    "declarations": [{"name": "Nat.add_comm", "repo": "r/m", "path": "A.lean", "tier": "core-foundation"}],
                    "modules": [{"module": "M.A", "repo": "r/m", "path": "A.lean", "tier": "core-foundation"}],
                    "papers": [],
                },
            )
        if request.url.path == "/api/v1/typesearch":
            return httpx.Response(200, json={"hits": [{"name": "Nat.add_comm", "repo": "r/m", "path": "A.lean", "tier": "core-foundation"}]})
        if request.url.path == "/api/v1/search":
            return httpx.Response(200, json={"results": [{"module": "M.A", "repo": "r/m", "path": "A.lean", "tier": "core-foundation"}]})
        return httpx.Response(200, json={"papers": []})

    bridge = GigaLeanBridge(
        make_settings(tmp_path, search_cache_ttl_s=60.0),
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )

    async def run():
        nonlocal fail_first
        # Transient error must NOT be cached (hybrid fast-path 500 + 3 GET fallback attempts = 4 calls)
        err_res = await bridge.search("comm", mode="hybrid", limit=5)
        assert err_res.error is not None
        assert len(calls) == 4

        fail_first = False
        calls.clear()
        # 4 concurrent identical calls coalesce into 1 single-RTT POST /api/v1/search/hybrid
        results = await asyncio.gather(*[bridge.search("comm", mode="hybrid", limit=5) for _ in range(4)])
        assert all(r.error is None and len(r.hits) == 2 and r.snapshot_id == "snap-fast" for r in results)
        assert calls == ["/api/v1/search/hybrid"]

        # Subsequent repeat hits cache with 0 upstream calls
        repeat = await bridge.search("comm", mode="hybrid", limit=5)
        assert repeat.error is None and len(repeat.hits) == 2
        assert len(calls) == 1
        await bridge.close()

    asyncio.run(run())


def test_gigalean_single_rtt_verify_loop_endpoints(tmp_path):
    seen: list[tuple[str, str]] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        if request.url.path == "/api/v1/typesearch/batch":
            body = json.loads(request.content)
            assert body["queries"] == ["Nat.add_comm", "Nat.mul_comm"]
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "snapshot_id": "snap-batch",
                    "db_ms": 3.1,
                    "merged_hits": [
                        {"name": "Nat.add_comm", "repo": "leanprover-community/mathlib4", "path": "Mathlib/A.lean", "tier": "core-foundation"},
                        {"name": "Nat.mul_comm", "repo": "leanprover-community/mathlib4", "path": "Mathlib/B.lean", "tier": "core-foundation"},
                    ],
                },
            )
        if request.url.path == "/api/v1/subgoal-retrieve":
            body = json.loads(request.content)
            assert "unknown identifier" in body["diagnostic"]
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "snapshot_id": "snap-p1",
                    "merged_hits": [
                        {"name": "Nat.le_add_right", "repo": "leanprover-community/mathlib4", "path": "Mathlib/Order.lean", "tier": "core-foundation"},
                    ],
                },
            )
        return httpx.Response(404, json={"error": "not found"})

    bridge = GigaLeanBridge(
        make_settings(tmp_path),
        client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
    )

    async def run():
        b = await bridge.search_types_batch(["Nat.add_comm", "Nat.mul_comm"], domain="algebra")
        assert b.error is None and b.snapshot_id == "snap-batch" and b.server_db_ms == 3.1
        assert {h.name for h in b.hits} == {"Nat.add_comm", "Nat.mul_comm"}

        p1 = await bridge.retrieve_subgoal_lemmas(
            "theorem T (a b : Nat) : a ≤ a + b",
            "error: unknown identifier 'Nat.le_add_right'",
            failed_code="theorem T (a b : Nat) : a ≤ a + b := by exact Nat.le_add_right a b",
        )
        assert len(p1) == 1 and p1[0].name == "Nat.le_add_right"
        await bridge.close()

    asyncio.run(run())
    assert seen == [("POST", "/api/v1/typesearch/batch"), ("POST", "/api/v1/subgoal-retrieve")]


def test_high_perf_compression_cache_headers_and_proxy_rate_limit(tmp_path):
    e = make_env(tmp_path, rate_limit_rpm=2, trust_proxy_headers=True)
    with TestClient(e.app) as c:
        sc = c.get("/api/sandbox/scenarios", headers={"Accept-Encoding": "gzip"})
        assert sc.status_code == 200
        assert sc.headers.get("content-encoding") == "gzip"
        assert sc.headers.get("cache-control") == "public, max-age=60"

        vendor = c.get("/static/vendor/katex/katex.min.js")
        assert vendor.status_code == 200
        assert vendor.headers.get("cache-control") == "public, max-age=31536000, immutable"

        app_js = c.get("/static/app.js")
        assert app_js.status_code == 200
        assert app_js.headers.get("cache-control") == "no-cache"

        for logo in (
            "/static/logos/mit-lockup-black.png",
            "/static/logos/mit-cba-logo.png",
            "/static/logos/mit-cba-logo-dark.png",
        ):
            lr = c.get(logo)
            assert lr.status_code == 200 and len(lr.content) > 0, logo
            assert lr.headers.get("cache-control") == "public, max-age=31536000, immutable"

        sse = c.post(
            "/api/sandbox/run",
            json={"session_id": "perf-sse-001", "scenario_id": "withdrawal-diamond", "recipient_model": "neon"},
            headers={"Accept-Encoding": "gzip", "Fly-Client-IP": "198.51.100.1"},
        )
        assert sse.status_code == 200
        assert "gzip" not in (sse.headers.get("content-encoding") or "")

        # Per-visitor IP isolation via Fly-Client-IP / X-Forwarded-For
        r_a2 = c.post(
            "/api/claims/verify",
            json={"session_id": "perf-sse-001", "lean_code": "theorem Stored.T : True := trivial", "allow_repair": False},
            headers={"Fly-Client-IP": "198.51.100.1"},
        )
        assert r_a2.status_code == 200
        r_a3 = c.post(
            "/api/claims/verify",
            json={"session_id": "perf-sse-001", "lean_code": "theorem Stored.T : True := trivial", "allow_repair": False},
            headers={"Fly-Client-IP": "198.51.100.1"},
        )
        assert r_a3.status_code == 429

        # Different visitor via X-Forwarded-For is unaffected
        r_b1 = c.post(
            "/api/claims/verify",
            json={"session_id": "perf-sse-001", "lean_code": "theorem Stored.T : True := trivial", "allow_repair": False},
            headers={"X-Forwarded-For": "203.0.113.9, 10.0.0.1"},
        )
        assert r_b1.status_code == 200


def test_local_bridge_script_endpoint_and_skip_left(env):
    c = env.client
    resp = c.get("/api/local-bridge/script")
    assert resp.status_code == 200
    assert "text/x-python" in resp.headers.get("content-type", "")
    assert "vbm_local_bridge.py" in resp.headers.get("content-disposition", "")
    compile(resp.text, "vbm_local_bridge.py", "exec")

    sr = c.post(
        "/api/sandbox/run",
        json={
            "session_id": "bridge-skip-01",
            "scenario_id": "withdrawal-diamond",
            "recipient_model": "neon",
            "skip_left": True,
        },
    )
    assert sr.status_code == 200
    ev = parse_sse(sr.text)
    ev_names = names(ev)
    assert "left.delta" not in ev_names and "left.done" not in ev_names
    assert last(ev, "right.done")["verified_count"] == 5
    assert ev_names[-1] == "turn.done"


def test_gigalean_dynamic_label_and_publish_endpoint(tmp_path):
    # Dynamic corpus_decl_label reflects latest stats (e.g. 149.7M)
    def pub_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/stats":
            return httpx.Response(200, json={"grand_total_formal_files": 6_935_666, "lean4_repositories": 2317})
        if request.url.path == "/api/v1/typesearch/stats":
            return httpx.Response(200, json={"decl_count": 149_674_375, "repo_count": 2314, "snapshot_id": "snap-149"})
        if request.url.path == "/api/v1/submissions" and request.method == "POST":
            body = json.loads(request.content)
            assert body["kind"] == "proof_snippet"
            assert "Stored.Pub_Add" in body["lean_code"]
            return httpx.Response(
                201,
                json={
                    "ok": True,
                    "submission": {"submission_id": "sub-123", "status": "validated"},
                    "formalization_yaml": "title: Test Publish\n",
                },
            )
        if request.url.path == "/api/v1/vbm/blocks" and request.method == "POST":
            if request.headers.get("x-gigalean-key") != "secret-gl-key":
                return httpx.Response(401, json={"error": "unauthorized"})
            return httpx.Response(201, json={"ok": True, "block_id": "vbm-ok", "t0_receipt": {"tier": "T0"}})
        return httpx.Response(404)

    settings = make_settings(tmp_path)
    bridge = GigaLeanBridge(settings, client=httpx.AsyncClient(transport=httpx.MockTransport(pub_handler)))
    assert bridge.corpus_decl_label == "live corpus"
    asyncio.run(bridge.get_stats())
    assert bridge.corpus_decl_label == "149.7M declarations"

    app = create_app(settings, FakeVerifier(), bridge, FakeLlm())
    with TestClient(app) as c:
        # 422 on empty session with no T0 blocks
        empty = c.post(
            "/api/sessions/pub-empty-01/publish-gigalean",
            json={"session_id": "pub-empty-01", "title": "Empty test", "author": "Tester"},
        )
        assert empty.status_code == 422

        # Admit one verified block
        vr = c.post(
            "/api/claims/verify",
            json={
                "session_id": "pub-test-001",
                "title": "Pub Add",
                "const_name": "Stored.Pub_Add",
                "lean_code": "theorem Stored.Pub_Add (n : Nat) : n + 0 = n := rfl",
                "allow_repair": False,
            },
        )
        assert vr.status_code == 200

        # Publish with VBM registration but wrong/missing key -> submission succeeds with warning
        r_warn = c.post(
            "/api/sessions/pub-test-001/publish-gigalean",
            json={
                "session_id": "pub-test-001",
                "title": "Test Publish",
                "author": "Tester",
                "register_vbm_block": True,
            },
        )
        assert r_warn.status_code == 200
        body_warn = r_warn.json()
        assert body_warn["ok"] is True
        assert body_warn["submission_id"] == "sub-123"
        assert body_warn["published_blocks"] == 1
        assert body_warn["warnings"]

        # Publish with valid X-GigaLean-Key -> both succeed cleanly
        r_ok = c.post(
            "/api/sessions/pub-test-001/publish-gigalean",
            json={
                "session_id": "pub-test-001",
                "title": "Test Publish",
                "author": "Tester",
                "register_vbm_block": True,
            },
            headers={"X-GigaLean-Key": "secret-gl-key"},
        )
        assert r_ok.status_code == 200
        body_ok = r_ok.json()
        assert body_ok["vbm_block_id"] == "vbm-ok"
        assert not body_ok["warnings"]

    # Offline mode rejects publish with 503
    off_settings = dataclasses.replace(settings, data_dir=tmp_path / "off", gigalean_offline=True)
    off_bridge = GigaLeanBridge(off_settings, client=httpx.AsyncClient(transport=httpx.MockTransport(pub_handler)))
    off_app = create_app(off_settings, FakeVerifier(), off_bridge, FakeLlm())
    with TestClient(off_app) as c:
        c.post(
            "/api/claims/verify",
            json={
                "session_id": "pub-off-0001",
                "const_name": "Stored.Pub_Add",
                "lean_code": "theorem Stored.Pub_Add (n : Nat) : n + 0 = n := rfl",
                "allow_repair": False,
            },
        )
        r_off = c.post(
            "/api/sessions/pub-off-0001/publish-gigalean",
            json={"session_id": "pub-off-0001", "title": "Offline Publish", "author": "Tester"},
        )
        assert r_off.status_code == 503


def test_share_snapshot_roundtrip_and_validation(env):
    c = env.client
    payload = {
        "title": "Gauss sum check",
        "sandbox_id": "withdrawal-diamond",
        "turns": [
            {
                "turnId": "t_1",
                "question": "Prove Gauss sum",
                "model": "neon",
                "verifyMode": "verify",
                "left": {"text": "Base answer", "done": True},
                "right": {"text": "Verified answer", "done": True, "claims": []},
            }
        ],
        "dag": {"session_id": "s1", "active_count": 1, "nodes": [], "edges": []},
        "totals": {"leftMs": 100, "rightMs": 50},
    }
    created = c.post("/api/shares", json=payload)
    assert created.status_code == 200
    share_id = created.json()["share_id"]
    assert len(share_id) == 12 and all(ch in "0123456789abcdef" for ch in share_id)

    fetched = c.get(f"/api/shares/{share_id}")
    assert fetched.status_code == 200
    assert fetched.headers.get("cache-control") == "public, max-age=3600"
    data = fetched.json()
    assert data["share_id"] == share_id
    assert data["title"] == "Gauss sum check"
    assert data["sandbox_id"] == "withdrawal-diamond"
    assert data["turns"][0]["right"]["text"] == "Verified answer"
    assert data["dag"]["active_count"] == 1

    # Invalid and unknown IDs
    assert c.get("/api/shares/BAD_ID").status_code == 422
    assert c.get("/api/shares/%2e%2e%2fetc").status_code in (404, 422)
    assert c.get("/api/shares/000000000000").status_code == 404

    # Oversized payload rejected with 413
    big_payload = {
        "title": "Big",
        "turns": [{"turnId": "big", "right": {"text": "x" * (520 * 1024)}}],
    }
    assert c.post("/api/shares", json=big_payload).status_code == 413


def test_local_bridge_install_script_endpoint(env):
    c = env.client
    r = c.get("/api/local-bridge/install.sh", headers={"Host": "vbm.gigalean.org", "X-Forwarded-Proto": "https"})
    assert r.status_code == 200
    assert "text/x-shellscript" in r.headers.get("content-type", "")
    assert 'ORIGIN="https://vbm.gigalean.org"' in r.text
    assert 'exec python3 "${DEST}" --server "${ORIGIN}" --allow-origin "${ORIGIN}" "$@"' in r.text

    # Host header with shell metacharacters falls back safely
    r_bad = c.get("/api/local-bridge/install.sh", headers={"X-Forwarded-Host": "evil.com$(id)"})
    assert r_bad.status_code == 200
    assert 'ORIGIN="https://vbm.gigalean.org"' in r_bad.text
    assert "$(id)" not in r_bad.text


def test_sandbox_walkthroughs_equations_and_grounded_narration(env):
    from backend.models import ClaimRecord, TrustLevel
    from backend.paper_sandbox import (
        SANDBOX_EQ_BLOCKS,
        _build_sandbox_summary_markdown,
        get_scenario,
        list_scenarios,
    )
    from backend.prompts import RIGHT_SYSTEM_PROMPT, SANDBOX_NARRATION_SYSTEM_PROMPT

    scenarios = list_scenarios()
    assert len(scenarios) == 95
    applied_verticals = ["hardware", "aerospace", "biomed", "energy", "ai-safety", "zk-finance-rf", "gnc-orbital"]
    tail_cats = [sc.category for sc in scenarios[-52:-10]]
    assert tail_cats == [c for c in applied_verticals for _ in range(6)]
    assert [sc.category for sc in scenarios[-10:]] == ["cba-innovations"] * 10
    for sc in scenarios[-10:]:
        assert all(st.expect_reject is None for st in sc.steps)
        assert sc.default_withdraw_const == ""
    for sc in scenarios:
        assert sc.id in SANDBOX_EQ_BLOCKS
        assert "$$" in SANDBOX_EQ_BLOCKS[sc.id]
    assert "Be concise" not in RIGHT_SYSTEM_PROMPT
    assert "Soundness Firewall" in SANDBOX_NARRATION_SYSTEM_PROMPT

    # Unit check: trap scenario produces both walkthrough and Soundness Firewall callout
    trap_spec = get_scenario("plausible-lie")
    trap_claims = [
        ClaimRecord(
            claim_id=f"c{st.step_num}",
            title=st.title,
            summary=st.summary,
            const_name=st.const_name,
            trust_level=TrustLevel.UNVERIFIED if st.expect_reject else TrustLevel.T0_KERNEL,
            expected_reject=bool(st.expect_reject),
            proved_by_model="Gemini 4 Neon",
            direct_deps=list(st.depends_on),
            diagnostic="[elab] failed to synthesize proof" if st.expect_reject else "",
        )
        for st in trap_spec.steps
    ]
    trap_md = _build_sandbox_summary_markdown(trap_spec, trap_claims, trap_spec.default_withdraw_const)
    assert "How the Verified Proof Chain Works" in trap_md
    assert "Soundness Firewall — Why the Kernel Blocked the Trap" in trap_md
    assert "Blocked by Kernel (Expected" in trap_md
    assert SANDBOX_EQ_BLOCKS["plausible-lie"] in trap_md

    c = env.client
    # 1) Default zero-LLM sandbox run includes walkthrough + equation + table
    r = c.post(
        "/api/sandbox/run",
        json={
            "session_id": "sess_walkthrough_01",
            "scenario_id": "henon-chain",
            "recipient_model": "neon",
            "race_llm": False,
        },
    )
    assert r.status_code == 200
    evs = parse_sse(r.text)
    right_done = [d for ev, d in evs if ev == "right.done"][-1]
    assert "How the Verified Proof Chain Works" in right_done["text"]
    assert SANDBOX_EQ_BLOCKS["henon-chain"] in right_done["text"]
    assert "Stored.Henon_StepDoubles" in right_done["text"]

    # 2) skip_right_prose=True omits right.delta and supplies narration_context + table_markdown for Local Bridge
    r_skip = c.post(
        "/api/sandbox/run",
        json={
            "session_id": "sess_walkthrough_02",
            "scenario_id": "henon-chain",
            "recipient_model": "neon",
            "race_llm": False,
            "skip_left": True,
            "skip_right_prose": True,
        },
    )
    assert r_skip.status_code == 200
    evs_skip = parse_sse(r_skip.text)
    assert not [d for ev, d in evs_skip if ev == "right.delta"]
    done_skip = [d for ev, d in evs_skip if ev == "right.done"][-1]
    assert "Stored.Henon_StepDoubles" in done_skip["narration_context"]
    assert "| Step | Constant |" in done_skip["table_markdown"]

    # 3) race_llm=True streams grounded VBM narration + appends receipt table
    r_race = c.post(
        "/api/sandbox/run",
        json={
            "session_id": "sess_walkthrough_03",
            "scenario_id": "henon-chain",
            "recipient_model": "neon",
            "race_llm": True,
        },
    )
    assert r_race.status_code == 200
    evs_race = parse_sse(r_race.text)
    done_race = [d for ev, d in evs_race if ev == "right.done"][-1]
    assert "VBM Grounded" in done_race["model_name"]
    assert "#### Verification & Dependency Table" in done_race["text"]
    assert any(ev == "right.step" and d.get("step_id") == "narrate" and d.get("status") == "done" for ev, d in evs_race)


def test_withdraw_and_restore_cascade_endpoint(env):
    c = env.client
    sid = "sess_restore_001"
    r = c.post(
        "/api/sandbox/run",
        json={
            "session_id": sid,
            "scenario_id": "withdrawal-diamond",
            "recipient_model": "neon",
            "race_llm": False,
        },
    )
    assert r.status_code == 200
    dag_before = c.get(f"/api/sessions/{sid}/dag").json()
    assert dag_before["active_count"] == 5
    assert dag_before["withdrawn_count"] == 0

    # Withdraw Premise L -> retires L, A, B, C (4 blocks), leaves D active (1)
    rw = c.post(f"/api/sessions/{sid}/withdraw", json={"const_name": "Stored.WithdrawDemo_PremiseL"})
    assert rw.status_code == 200
    wdata = rw.json()
    assert wdata["surviving_active_count"] == 1
    assert len(wdata["retired_block_ids"]) == 4

    # Restore via exact block_ids (Undo toast path) -> brings all 4 blocks back cleanly
    rr = c.post(
        f"/api/sessions/{sid}/restore",
        json={
            "const_name": wdata["root_const_name"],
            "block_ids": wdata["retired_block_ids"],
            "include_dependents": True,
        },
    )
    assert rr.status_code == 200
    rdata = rr.json()
    assert len(rdata["restored_block_ids"]) == 4
    assert rdata["active_count"] == 5
    assert rdata["dag"]["withdrawn_count"] == 0
    assert rdata["dag"]["receipt_verified_count"] == 5

    # Withdraw again, then restore downstream TheoremC -> automatically restores its withdrawn ancestors (L, A, B) too!
    rw2 = c.post(f"/api/sessions/{sid}/withdraw", json={"const_name": "Stored.WithdrawDemo_PremiseL"})
    assert rw2.status_code == 200
    rr2 = c.post(
        f"/api/sessions/{sid}/restore",
        json={"const_name": "Stored.WithdrawDemo_TheoremC", "include_dependents": False},
    )
    assert rr2.status_code == 200
    r2data = rr2.json()
    assert set(r2data["restored_const_names"]) == {
        "Stored.WithdrawDemo_PremiseL",
        "Stored.WithdrawDemo_LemmaA",
        "Stored.WithdrawDemo_LemmaB",
        "Stored.WithdrawDemo_TheoremC",
    }
    assert r2data["active_count"] == 5

    # Restoring an already active block returns 404
    rr_none = c.post(f"/api/sessions/{sid}/restore", json={"const_name": "Stored.WithdrawDemo_PremiseL"})
    assert rr_none.status_code == 404


def test_sandbox_gigalean_step_never_hangs_running(tmp_path, monkeypatch):
    import backend.paper_sandbox as ps

    class SlowGigaLean(FakeGigaLean):
        def __init__(self, delay_s: float) -> None:
            super().__init__()
            self.delay_s = delay_s

        async def search(self, query: str, *, mode: str = "hybrid", verified_only: bool = False, limit: int = 8):
            await asyncio.sleep(self.delay_s)
            return await super().search(query, mode=mode, verified_only=verified_only, limit=limit)

    # Case 1: GigaLean finishes after left+right, within the grace window -> emits hits and closes step as "done"
    monkeypatch.setattr(ps, "_GL_GRACE_TIMEOUT_S", 1.0)
    app_ok = create_app(make_settings(tmp_path / "ok"), FakeVerifier(), SlowGigaLean(0.15), FakeLlm())
    with TestClient(app_ok) as c:
        resp = c.post(
            "/api/sandbox/run",
            json={
                "session_id": "gl-grace-ok",
                "scenario_id": "withdrawal-diamond",
                "recipient_model": "neon",
                "skip_left": True,
            },
        )
        assert resp.status_code == 200
        ev = parse_sse(resp.text)
        gl_steps = [d for n, d in ev if n == "right.step" and d.get("step_id") == "gigalean"]
        assert len(gl_steps) == 2
        assert gl_steps[0]["status"] == "running"
        assert gl_steps[-1]["status"] == "done"
        assert any(n == "right.gigalean" and d.get("hits") for n, d in ev)
        assert names(ev)[-1] == "turn.done"

    # Case 2: GigaLean exceeds grace window -> cancels cleanly and closes step as "warn" before turn.done
    monkeypatch.setattr(ps, "_GL_GRACE_TIMEOUT_S", 0.08)
    app_slow = create_app(make_settings(tmp_path / "slow"), FakeVerifier(), SlowGigaLean(2.0), FakeLlm())
    with TestClient(app_slow) as c:
        resp = c.post(
            "/api/sandbox/run",
            json={
                "session_id": "gl-grace-timeout",
                "scenario_id": "withdrawal-diamond",
                "recipient_model": "neon",
                "skip_left": True,
            },
        )
        assert resp.status_code == 200
        ev = parse_sse(resp.text)
        gl_steps = [d for n, d in ev if n == "right.step" and d.get("step_id") == "gigalean"]
        assert len(gl_steps) == 2
        assert gl_steps[0]["status"] == "running"
        assert gl_steps[-1]["status"] == "warn"
        assert names(ev)[-1] == "turn.done"


def test_publish_gigalean_forwards_write_key_and_preserves_401(tmp_path, monkeypatch):
    def key_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/submissions" and request.method == "POST":
            if request.headers.get("x-gigalean-key") != "valid-write-key":
                return httpx.Response(401, json={"ok": False, "error": "Unauthorized: valid X-GigaLean-Key header required."})
            return httpx.Response(
                201,
                json={"ok": True, "submission": {"submission_id": "sub-key-ok", "status": "pending_review"}},
            )
        return httpx.Response(404)

    monkeypatch.delenv("GIGALEAN_API_KEY", raising=False)
    settings = make_settings(tmp_path)
    bridge = GigaLeanBridge(settings, client=httpx.AsyncClient(transport=httpx.MockTransport(key_handler)))
    app = create_app(settings, FakeVerifier(), bridge, FakeLlm())
    with TestClient(app) as c:
        assert c.get("/api/health").json()["gigalean_write_key_configured"] is False
        c.post(
            "/api/claims/verify",
            json={
                "session_id": "pub-key-01",
                "title": "Add Zero",
                "const_name": "Stored.Pub_KeyZero",
                "lean_code": "theorem Stored.Pub_KeyZero (n : Nat) : n + 0 = n := rfl",
                "allow_repair": False,
            },
        )
        # Missing key -> returns 401 (NOT 502 so reverse proxies don't replace body with HTML 502)
        r_unauth = c.post(
            "/api/sessions/pub-key-01/publish-gigalean",
            json={"session_id": "pub-key-01", "title": "Add Zero", "author": "Tester"},
        )
        assert r_unauth.status_code == 401
        assert "X-GigaLean-Key" in r_unauth.json()["detail"]

        # Valid X-GigaLean-Key header -> forwarded to /api/v1/submissions -> 200 OK
        r_hdr = c.post(
            "/api/sessions/pub-key-01/publish-gigalean",
            json={"session_id": "pub-key-01", "title": "Add Zero", "author": "Tester"},
            headers={"X-GigaLean-Key": "valid-write-key"},
        )
        assert r_hdr.status_code == 200
        assert r_hdr.json()["submission_id"] == "sub-key-ok"

        # Server env GIGALEAN_API_KEY fallback -> 200 OK without header + reflected in /api/health
        monkeypatch.setenv("GIGALEAN_API_KEY", "valid-write-key")
        assert c.get("/api/health").json()["gigalean_write_key_configured"] is True
        r_env = c.post(
            "/api/sessions/pub-key-01/publish-gigalean",
            json={"session_id": "pub-key-01", "title": "Add Zero", "author": "Tester"},
        )
        assert r_env.status_code == 200
        assert r_env.json()["submission_id"] == "sub-key-ok"


def test_mega_demos_structure_run_and_surgical_cascade(tmp_path):
    import re
    from backend.paper_sandbox import SANDBOX_EQ_BLOCKS, get_scenario, list_scenarios

    scenarios = list_scenarios()
    mega = [sc for sc in scenarios if sc.category == "mega-demos"]
    assert [sc.id for sc in mega] == [
        "mega-lunar-lander-stack",
        "mega-frontier-blueprint-swarm",
    ]

    class TrapAwareVerifier(FakeVerifier):
        async def verify_theorem_async(self, ident, code, **kwargs):
            if not kwargs.get("emit", True) and "Trap" in ident:
                return VerifyOutcome(ok=False, stage="elab", ident=ident, error="omega could not prove the goal")
            return await super().verify_theorem_async(ident, code, **kwargs)

    expected = {
        "mega-lunar-lander-stack": (56, 53, 3, "Stored.Lunar_ThrustToWeight", 12, 41),
        "mega-frontier-blueprint-swarm": (62, 59, 3, "Stored.Math_SumsetDoublingBase", 12, 47),
    }

    settings = make_settings(tmp_path)
    bridge = GigaLeanBridge(
        settings,
        client=httpx.AsyncClient(
            transport=httpx.MockTransport(
                lambda request: httpx.Response(200, json={"results": [], "hits": [], "papers": []})
            )
        ),
    )
    app = create_app(settings, TrapAwareVerifier(), bridge, FakeLlm())
    with TestClient(app) as c:
        for sc_id, (total_steps, ok_steps, trap_steps, withdraw_const, exp_inv, exp_surv) in expected.items():
            spec = get_scenario(sc_id)
            assert len(spec.steps) == total_steps
            assert sum(1 for st in spec.steps if not st.expect_reject) == ok_steps
            assert sum(1 for st in spec.steps if st.expect_reject) == trap_steps
            assert spec.default_withdraw_const == withdraw_const
            assert sc_id in SANDBOX_EQ_BLOCKS and "$$" in SANDBOX_EQ_BLOCKS[sc_id]

            # Every Stored.* reference in lean_code must be authorized via depends_on
            seen_ok: set[str] = set()
            for idx, st in enumerate(spec.steps, 1):
                assert st.step_num == idx
                refs = set(re.findall(r"(?<![\w.])(Stored\.[A-Za-z0-9_]+)(?![\w.])", st.lean_code))
                refs.discard(st.const_name)
                assert refs <= set(st.depends_on), f"{sc_id} step {idx} missing deps: {refs - set(st.depends_on)}"
                for d in st.depends_on:
                    assert d in seen_ok, f"{sc_id} step {idx} dep {d} not stored before use"
                if not st.expect_reject:
                    seen_ok.add(st.const_name)

            # End-to-end SSE sandbox run + surgical cascade withdrawal
            sess_id = f"sess_{sc_id.replace('-', '_')}"
            r = c.post(
                "/api/sandbox/run",
                json={
                    "session_id": sess_id,
                    "scenario_id": sc_id,
                    "recipient_model": "neon",
                    "race_llm": False,
                },
            )
            assert r.status_code == 200
            evs = parse_sse(r.text)
            assert [ev for ev, _ in evs][-1] == "turn.done"
            dag_before = c.get(f"/api/sessions/{sess_id}/dag").json()
            assert dag_before["active_count"] == ok_steps

            w = c.post(
                f"/api/sessions/{sess_id}/withdraw",
                json={"const_name": withdraw_const},
            )
            assert w.status_code == 200
            wdata = w.json()
            assert len(wdata["retired_const_names"]) == exp_inv
            assert wdata["surviving_active_count"] == exp_surv
            assert wdata["dag"]["active_count"] == exp_surv
            assert wdata["dag"]["withdrawn_count"] == exp_inv


def test_cslib_demos_structure_run_prefer_cslib_and_surgical_cascade(tmp_path):
    import json as _json
    import re
    from backend.paper_sandbox import SANDBOX_EQ_BLOCKS, get_scenario, list_scenarios

    scenarios = list_scenarios()
    cslib_scs = [sc for sc in scenarios if sc.category == "cslib"]
    assert [sc.id for sc in cslib_scs] == [
        "cslib-auth-gate-dfa",
        "cslib-mutex-lts",
        "cslib-handshake-ccs",
        "cslib-verified-mergesort",
    ]
    # Ordered right between physics and pre-verified code demos
    ordered_cats = list(dict.fromkeys(sc.category for sc in scenarios))
    assert ordered_cats.index("physics") + 1 == ordered_cats.index("cslib")
    assert ordered_cats.index("cslib") + 1 == ordered_cats.index("code")

    class TrapAwareVerifier(FakeVerifier):
        def health(self) -> dict[str, Any]:
            return {
                "ok": True,
                "base_mods": ["Init", "Cslib"],
                "mathlib_loaded": False,
                "cslib_loaded": True,
                "cslib_overlay_ready": True,
            }

        async def verify_theorem_async(self, ident, code, **kwargs):
            if not kwargs.get("emit", True) and "Trap" in ident:
                return VerifyOutcome(ok=False, stage="elab", ident=ident, error="trap rejected by kernel")
            out = await super().verify_theorem_async(ident, code, **kwargs)
            if out.ok and code.lstrip().startswith("def "):
                out.verdict["decl_kind"] = "definition"
            return out

    expected = {
        "cslib-auth-gate-dfa": (9, 8, 1, "Stored.Cslib_AuthStepRevoke", 2, 6, "DA.FinAcc"),
        "cslib-mutex-lts": (9, 8, 1, "Stored.Cslib_MutexStepSafe", 3, 5, "Bisimilarity"),
        "cslib-handshake-ccs": (9, 8, 1, "Stored.Cslib_HandshakeStepReq", 2, 6, "CCS"),
        "cslib-verified-mergesort": (9, 8, 1, "Stored.Cslib_MergeSortWithinBudget", 2, 6, "TimeM.mergeSort"),
    }

    hybrid_payloads: list[dict] = []

    def _gl_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/search/hybrid" and request.method == "POST":
            body = _json.loads(request.content.decode("utf-8"))
            hybrid_payloads.append(body)
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "snapshot_id": "snap-cslib-1",
                    "declarations": [
                        {
                            "name": f"Cslib.Demo.{body.get('query', '')}",
                            "kind": "theorem",
                            "repo": "leanprover/cslib",
                            "path": "Cslib/Demo.lean",
                            "type_sig": "True",
                            "trust_level": "verified_core",
                            "sorry_free": True,
                        }
                    ],
                    "papers": [],
                },
            )
        return httpx.Response(200, json={"results": [], "hits": [], "papers": []})

    settings = make_settings(tmp_path, gigalean_offline=False, search_cache_ttl_s=0)
    bridge = GigaLeanBridge(settings, client=httpx.AsyncClient(base_url="https://api.gigalean.org", transport=httpx.MockTransport(_gl_handler)))
    app = create_app(settings, TrapAwareVerifier(), bridge, FakeLlm())
    with TestClient(app) as c:
        health = c.get("/api/health").json()
        assert health["cslib_loaded"] is True
        assert health["cslib_overlay_ready"] is True

        for sc_id, (total_steps, ok_steps, trap_steps, withdraw_const, exp_inv, exp_surv, gl_query) in expected.items():
            spec = get_scenario(sc_id)
            assert spec is not None
            assert spec.prefer_cslib is True
            assert spec.gigalean_query == gl_query
            assert len(spec.steps) == total_steps
            assert sum(1 for st in spec.steps if not st.expect_reject) == ok_steps
            assert sum(1 for st in spec.steps if st.expect_reject) == trap_steps
            assert spec.default_withdraw_const == withdraw_const
            assert sc_id in SANDBOX_EQ_BLOCKS and "$$" in SANDBOX_EQ_BLOCKS[sc_id]

            seen_ok: set[str] = set()
            for idx, st in enumerate(spec.steps, 1):
                assert st.step_num == idx
                refs = set(re.findall(r"(?<![\w.])(Stored\.[A-Za-z0-9_]+)(?![\w.])", st.lean_code))
                refs.discard(st.const_name)
                assert refs <= set(st.depends_on), f"{sc_id} step {idx} missing deps: {refs - set(st.depends_on)}"
                for d in st.depends_on:
                    assert d in seen_ok, f"{sc_id} step {idx} dep {d} not stored before use"
                if not st.expect_reject:
                    seen_ok.add(st.const_name)

            sess_id = f"sess_{sc_id.replace('-', '_')}"
            r = c.post(
                "/api/sandbox/run",
                json={
                    "session_id": sess_id,
                    "scenario_id": sc_id,
                    "recipient_model": "neon",
                    "race_llm": False,
                },
            )
            assert r.status_code == 200
            evs = parse_sse(r.text)
            assert [ev for ev, _ in evs][-1] == "turn.done"
            gl_ev = last(evs, "right.gigalean")
            assert gl_ev["hits"] and gl_ev["hits"][0]["repo"] == "leanprover/cslib"
            claim_evs = [d["claim"] for n, d in evs if n == "right.claim"]
            def_claims = [cl for cl in claim_evs if cl["lean_code"].lstrip().startswith("def ")]
            assert def_claims and all(cl["decl_kind"] == "definition" for cl in def_claims)
            dag_before = c.get(f"/api/sessions/{sess_id}/dag").json()
            assert dag_before["active_count"] == ok_steps

            w = c.post(
                f"/api/sessions/{sess_id}/withdraw",
                json={"const_name": withdraw_const},
            )
            assert w.status_code == 200
            wdata = w.json()
            assert len(wdata["retired_const_names"]) == exp_inv
            assert wdata["surviving_active_count"] == exp_surv
            assert wdata["dag"]["active_count"] == exp_surv
            assert wdata["dag"]["withdrawn_count"] == exp_inv

    assert len(hybrid_payloads) == 4
    assert all(p.get("prefer_cslib") is True for p in hybrid_payloads)

