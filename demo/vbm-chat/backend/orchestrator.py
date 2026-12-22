"""Split-screen turn orchestrator: plain LLM (left) vs. VBM + GigaLean pipeline (right)."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
import re
import time
from pathlib import Path
from typing import Any, Protocol
import uuid

from .config import Settings
from .gigalean import GigaLeanBridgeError
from .llm import ApiKeys, LlmError, LlmUsage, ProviderNotConfiguredError
from .models import (
    BlockNode,
    ChatRequest,
    ClaimRecord,
    DagSnapshot,
    GigaLeanHit,
    GigaLeanPaper,
    HistoryMessage,
    ModelId,
    StaticAuditResult,
    TrustLevel,
    VerifyClaimRequest,
    VerifyClaimResponse,
    VerifyMode,
    VerifyOutcome,
)
from .prompts import (
    LEFT_SYSTEM_PROMPT,
    PLANNER_SYSTEM_PROMPT,
    REPAIR_SYSTEM_PROMPT,
    RIGHT_SYSTEM_PROMPT,
    formalizer_system_prompt,
    repair_prompt,
)
from .store_manager import (
    GlobalCacheConflict,
    SessionStoreManager,
    declared_ident,
    extract_statement,
    strip_comments,
)

Event = tuple[str, dict[str, Any]]
_DONE = object()
MAX_CODE_CHARS = 16_000
_DECL_RE = re.compile(r"\b((?:noncomputable\s+)?(?:theorem|lemma|def|abbrev))\s+[A-Za-z_][\w'.]*")
_FENCE_RE = re.compile(r"```(?:lean4?|Lean4?)?[ \t]*\n(.*?)```", re.DOTALL)
_STORED_RE = re.compile(r"Stored(?:\.[A-Za-z_][A-Za-z0-9_]*)+")
_LEAN_START_RE = re.compile(r"^\s*((?:noncomputable\s+)?(?:theorem|lemma|def|abbrev)|open|universe|variable)\b")


class VerifierProtocol(Protocol):
    """Structural type of ``lean_daemon.ChatVerifierPool`` (so tests can fake it)."""

    def start(self) -> None: ...

    def close(self) -> None: ...

    def health(self) -> dict[str, Any]: ...

    async def verify_theorem_async(
        self,
        ident: str,
        code: str,
        *,
        mod_name: str = "",
        base_import: str = "",
        direct_stored_mods: Sequence[str] = (),
        out_olean: str | Path = "",
        authorized_stored: Sequence[Any] = (),
        retired: Sequence[str] = (),
        emit: bool = True,
        max_heartbeats: int | None = None,
        timeout_s: float | None = None,
    ) -> VerifyOutcome: ...


@dataclass
class LeanState:
    """Lean daemon readiness shared between the app lifespan and the orchestrator."""

    ready: bool = True
    starting: bool = False
    error: str | None = None


@dataclass
class _Turn:
    turn_id: str
    req: ChatRequest
    api_keys: ApiKeys
    queue: asyncio.Queue[Any]
    model_name: str
    claims: list[ClaimRecord] = field(default_factory=list)
    cache_hits: int = 0
    reused: set[str] = field(default_factory=set)
    tokens_in: int = 0
    tokens_out: int = 0
    llm_ok: bool = True

    async def put(self, name: str, payload: dict[str, Any]) -> None:
        await self.queue.put((name, payload))

    def add_usage(self, usage: LlmUsage) -> None:
        self.tokens_in += usage.input_tokens
        self.tokens_out += usage.output_tokens


def detect_raw_lean(message: str) -> str | None:
    """Return pasted Lean source (a single theorem) if the message is Lean, else ``None``."""
    m = _FENCE_RE.search(message)
    body = m.group(1) if m else (message if _LEAN_START_RE.match(message) else "")
    body = body.strip()
    if not body:
        return None
    clean = strip_comments(body)
    if ":=" in clean and len(_DECL_RE.findall(clean)) == 1:
        return body
    return None


def rename_declared(code: str, ident: str, *, allow_def: bool = False) -> str:
    """Comment-stripped ``code`` with its single declaration renamed to ``ident``.

    Preserves ``noncomputable def`` / ``def`` / ``abbrev`` when ``allow_def=True``.
    """
    clean = strip_comments(code).strip()

    def _repl(m: re.Match[str]) -> str:
        kw = m.group(1)
        if allow_def and kw in ("def", "abbrev", "noncomputable def"):
            return f"{kw} {ident}"
        if not allow_def and kw in ("def", "abbrev", "noncomputable def"):
            return f"{kw} {ident}"
        return f"theorem {ident}"

    return _DECL_RE.sub(_repl, clean, count=1)


def _has_single_theorem(code: str) -> bool:
    return len(_DECL_RE.findall(strip_comments(code))) == 1


def _has_single_decl(code: str) -> bool:
    return len(_DECL_RE.findall(strip_comments(code))) == 1


_BY_SPLIT_RE = re.compile(r":=\s*by\b")


def amplify_tactic_theorem_code(
    code: str,
    *,
    stored_names: Sequence[str] = (),
) -> list[str]:
    """P0 free Lean-side amplification for tactic proofs that left unsolved leaf goals.

    Appends bounded zero-leak `simp only [<Stored.*>]` / `rfl` / `omega` leaf finishers
    using Lean's `<;>` combinator without burning an extra LLM call.
    """
    m = _BY_SPLIT_RE.search(code)
    if not m:
        return []
    header = code[: m.end()]
    body = code[m.end() :].strip()
    if not body:
        return []
    indented = "\n".join(f"    {ln}" if ln.strip() else "" for ln in body.splitlines())
    variants: list[str] = []
    safe_stored = [n for n in stored_names if n and not n.endswith("_comm")][:12]
    if safe_stored:
        variants.append(
            f"{header}\n  (\n{indented}\n  ) <;> try simp only [{', '.join(safe_stored)}] <;> try rfl"
        )
    variants.append(
        f"{header}\n  (\n{indented}\n  ) <;> try rfl <;> try omega"
    )
    return variants


_STOPWORDS = frozenset(
    "a an and are as at be by can chat do does for from give how if in into is it its me my of on or our prove "
    "show that the their then there this to us we what when where which who why with you your please explain "
    "derive find tell write using use now about also each every all any has have formalized".split()
)


def keyword_query(message: str, max_terms: int = 4) -> str:
    """Short keyword query for the immediate GigaLean search (whole sentences match nothing)."""
    words = re.findall(r"[A-Za-z][A-Za-z0-9_.'-]{2,}", re.sub(r"```.*?```", " ", message, flags=re.DOTALL))
    seen: set[str] = set()
    out: list[str] = []
    for w in words:
        lw = w.lower()
        if lw not in _STOPWORDS and lw not in seen:
            seen.add(lw)
            out.append(w)
    return " ".join(out[:max_terms]) or " ".join(message.split())[:80]


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1] + "…"


class ChatOrchestrator:
    def __init__(
        self,
        settings: Settings,
        verifier: VerifierProtocol | None,
        gigalean: Any,
        llm: Any,
        stores: SessionStoreManager,
        *,
        lean_state: LeanState | None = None,
    ) -> None:
        self.settings = settings
        self.verifier = verifier
        self.gigalean = gigalean
        self.llm = llm
        self.stores = stores
        self.lean_state = lean_state or LeanState(ready=verifier is not None)
        self._session_locks: dict[str, asyncio.Lock] = defaultdict(asyncio.Lock)
        self._env_cache: tuple[float, bool, str] | None = None

    def forget_session(self, session_id: str) -> None:
        self._session_locks.pop(session_id, None)

    # ----------------------------------------------------------------- helpers
    async def _lean_env(self) -> tuple[bool, str]:
        """(mathlib_loaded, base_import) for the running daemon, cached briefly."""
        now = time.monotonic()
        if self._env_cache and now - self._env_cache[0] < 30.0:
            return self._env_cache[1], self._env_cache[2]
        mathlib = "Mathlib" in self.settings.base_mods
        base = self.settings.base_mods[0] if self.settings.base_mods else "Init"
        if self.verifier is not None and self.lean_state.ready:
            try:
                health = await asyncio.to_thread(self.verifier.health)
                mathlib = bool(health.get("mathlib_loaded", mathlib))
                mods = health.get("base_mods")
                if isinstance(mods, list) and mods:
                    base = str(mods[0])
            except Exception:  # health is advisory
                pass
        if mathlib:
            base = "Mathlib"
        self._env_cache = (now, mathlib, base)
        return mathlib, base

    def _verifier_problem(self) -> str | None:
        if self.verifier is None:
            return "Lean verifier is disabled on this server."
        if not self.lean_state.ready:
            return self.lean_state.error or "Lean verifier is still warming up; try again shortly."
        return None

    async def _step(
        self, t: _Turn, step_id: str, label: str, detail: str = "", status: str = "running",
        started: float | None = None,
    ) -> None:
        elapsed = round((time.perf_counter() - started) * 1000.0, 1) if started is not None else 0.0
        await t.put(
            "right.step",
            {"turn_id": t.turn_id, "step_id": step_id, "label": label, "detail": detail,
             "status": status, "elapsed_ms": elapsed},
        )

    async def _emit_claim(self, t: _Turn, claim: ClaimRecord) -> None:
        await t.put("right.claim", {"turn_id": t.turn_id, "claim": claim.model_dump(mode="json")})

    async def _emit_dag(self, t: _Turn) -> DagSnapshot:
        dag = await asyncio.to_thread(self.stores.get_dag, t.req.session_id)
        await t.put("dag.update", dag.model_dump(mode="json"))
        return dag

    # -------------------------------------------------------------------- turn
    async def stream_turn(self, req: ChatRequest, api_keys: ApiKeys) -> AsyncIterator[Event]:
        turn_id = uuid.uuid4().hex[:12]
        model_name = self.llm.resolve_model_name(req.model, req.model_override)
        queue: asyncio.Queue[Any] = asyncio.Queue()
        t = _Turn(turn_id, req, api_keys, queue, model_name)
        yield (
            "turn.start",
            {"turn_id": turn_id, "session_id": req.session_id, "model": req.model.value,
             "model_name": model_name, "verify_mode": req.verify_mode.value},
        )
        tasks = [
            asyncio.create_task(self._guard(self._run_left(t), queue)),
            asyncio.create_task(self._guard(self._run_right(t), queue)),
        ]
        finished = 0
        try:
            while finished < len(tasks):
                item = await queue.get()
                if item is _DONE:
                    finished += 1
                    continue
                yield item
            yield "turn.done", {"turn_id": turn_id, "session_id": req.session_id}
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    @staticmethod
    async def _guard(coro: Any, queue: asyncio.Queue[Any]) -> None:
        try:
            await coro
        finally:
            await queue.put(_DONE)

    # -------------------------------------------------------------------- left
    async def _run_left(self, t: _Turn) -> None:
        req = t.req
        t0 = time.perf_counter()
        parts: list[str] = []
        usage: list[LlmUsage] = []
        error: str | None = None
        messages = [*req.history_left, HistoryMessage(role="user", content=req.message)]
        try:
            async for delta in self.llm.stream_text(
                req.model, LEFT_SYSTEM_PROMPT, messages, api_keys=t.api_keys,
                model_override=req.model_override, max_tokens=3000, on_usage=usage.append,
            ):
                parts.append(delta)
                await t.put("left.delta", {"turn_id": t.turn_id, "text": delta})
        except ProviderNotConfiguredError as exc:
            note = f"**{exc}**\n\nThe right pane still searches GigaLean live without a language model."
            parts = [note]
            error = "provider_not_configured"
            await t.put("left.delta", {"turn_id": t.turn_id, "text": note})
        except LlmError as exc:
            error = str(exc)
        in_tok = usage[-1].input_tokens if usage else 0
        out_tok = usage[-1].output_tokens if usage else 0
        await t.put(
            "left.done",
            {"turn_id": t.turn_id, "text": "".join(parts),
             "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
             "input_tokens": in_tok, "output_tokens": out_tok, "model_name": t.model_name, "error": error},
        )

    # ------------------------------------------------------------------- right
    async def _run_right(self, t: _Turn) -> None:
        t0 = time.perf_counter()
        try:
            await self._right_pipeline(t, t0)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # surface instead of hanging the stream
            await t.put(
                "right.done",
                {"turn_id": t.turn_id, "text": "", "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                 "input_tokens": t.tokens_in, "output_tokens": t.tokens_out, "model_name": t.model_name,
                 "claims": [c.model_dump(mode="json") for c in t.claims], "cache_hits": t.cache_hits,
                 "verified_count": 0, "reused_count": len(t.reused), "error": f"{type(exc).__name__}: {exc}"[:300]},
            )

    async def _plan(self, t: _Turn) -> dict[str, Any]:
        started = time.perf_counter()
        await self._step(t, "plan", "Planning retrieval")
        try:
            data, usage = await self.llm.complete_json(
                t.req.model, PLANNER_SYSTEM_PROMPT, t.req.message, api_keys=t.api_keys,
                model_override=t.req.model_override, max_tokens=600,
            )
            t.add_usage(usage)
        except ProviderNotConfiguredError:
            t.llm_ok = False
            await self._step(t, "plan", "Planning retrieval", "No language model configured; searching with your text directly.",
                             "warn", started)
            return {}
        except LlmError as exc:
            await self._step(t, "plan", "Planning retrieval", f"Planner failed ({_clip(str(exc), 120)}); using direct search.",
                             "warn", started)
            return {}

        def qs(key: str, n: int) -> list[str]:
            raw = data.get(key)
            return [q.strip() for q in raw if isinstance(q, str) and q.strip()][:n] if isinstance(raw, list) else []

        plan = {
            "text_queries": qs("text_queries", 3),
            "type_queries": qs("type_queries", 3),
            "paper_queries": qs("paper_queries", 2),
            "domain": data["domain"].strip() if isinstance(data.get("domain"), str) and data["domain"].strip() else None,
            "has_formal_claims": data.get("has_formal_claims") is not False,
        }
        await self._step(t, "plan", "Planning retrieval",
                         f"{len(plan['text_queries'])} text, {len(plan['type_queries'])} type, "
                         f"{len(plan['paper_queries'])} paper queries", "done", started)
        return plan

    async def _search(self, t: _Turn, plan: dict[str, Any], first: Any) -> tuple[list[GigaLeanHit], list[GigaLeanPaper], str | None, float | None, str | None]:
        """Merge the immediate search with planner-driven follow-ups."""
        from .gigalean import merge_hits

        req = t.req
        domain = plan.get("domain")
        extra = []
        for q in plan.get("text_queries", [])[:2]:
            extra.append(self.gigalean.search(q, mode="search", domain=domain, verified_only=req.verified_only, limit=8))
        for q in plan.get("type_queries", [])[:2]:
            extra.append(self.gigalean.search(q, mode="typesearch", domain=domain, limit=8))
        for q in plan.get("paper_queries", [])[:1]:
            extra.append(self.gigalean.search(q, mode="papers", domain=domain, limit=5))
        results = [await first, *await asyncio.gather(*extra, return_exceptions=True)]
        groups: list[list[GigaLeanHit]] = []
        papers: list[GigaLeanPaper] = []
        seen_papers: set[tuple[str, str]] = set()
        snapshot: str | None = None
        db_ms: float | None = None
        error: str | None = None
        for r in results:
            if isinstance(r, BaseException):
                error = str(r)[:200]
                continue
            groups.append(r.hits)
            for p in r.papers:
                key = (p.repo, p.paper_id)
                if key not in seen_papers:
                    seen_papers.add(key)
                    papers.append(p)
            snapshot = snapshot or r.snapshot_id
            if r.server_db_ms is not None:
                db_ms = max(db_ms or 0.0, r.server_db_ms)
            error = error or r.error
        hits = merge_hits(groups, 12)
        return hits, papers[:6], snapshot, db_ms, (error if not hits and not papers else None)

    async def _right_pipeline(self, t: _Turn, t0: float) -> None:
        req = t.req
        mode = req.verify_mode
        raw_code = detect_raw_lean(req.message) if mode in (VerifyMode.VERIFY, VerifyMode.SCAN) else None

        # 1) retrieval: start the literal-text search immediately, plan concurrently.
        query = keyword_query((raw_code and declared_ident(raw_code)) or req.message)
        search_started = time.perf_counter()
        gl_label = f"Searching GigaLean ({getattr(self.gigalean, 'corpus_decl_label', 'live corpus')})"
        await self._step(t, "gigalean", gl_label)
        first = asyncio.ensure_future(
            self.gigalean.search(query, mode="hybrid", verified_only=req.verified_only, limit=10)
        )
        plan = {} if raw_code else await self._plan(t)
        if raw_code:
            t.llm_ok = True  # unknown until an LLM call is made; raw Lean needs none
        try:
            hits, papers, snapshot, db_ms, err = await self._search(t, plan, first)
        except GigaLeanBridgeError as exc:
            hits, papers, snapshot, db_ms, err = [], [], None, None, str(exc)
        search_ms = round((time.perf_counter() - search_started) * 1000.0, 1)
        await t.put(
            "right.gigalean",
            {"turn_id": t.turn_id, "hits": [h.model_dump(mode="json") for h in hits],
             "papers": [p.model_dump(mode="json") for p in papers], "snapshot_id": snapshot,
             "elapsed_ms": search_ms, "server_db_ms": db_ms},
        )
        await self._step(
            t, "gigalean", gl_label,
            f"{len(hits)} hits, {len(papers)} papers" + (f" (snapshot {snapshot})" if snapshot else "")
            if not err else f"unavailable: {_clip(err, 160)}",
            "done" if not err else "warn", search_started,
        )
        for hit in [h for h in hits if h.kind != "module"
                    and (h.sorry_free is True or h.trust_level in ("verified_core", "curated"))][:3]:
            claim = ClaimRecord(
                claim_id=f"{t.turn_id}-g{len(t.claims) + 1}", title=hit.name,
                summary=hit.source_header or hit.type_sig, const_name=hit.name,
                trust_level=TrustLevel.T5_GIGALEAN, pretty_type=hit.type_sig,
                gigalean_url=hit.url, gigalean_repo=hit.repo, gigalean_tier=hit.tier,
            )
            t.claims.append(claim)
            await self._emit_claim(t, claim)

        # 2) formalize + scan/verify
        if mode in (VerifyMode.SCAN, VerifyMode.VERIFY):
            await self._formal_claims(t, plan, hits, raw_code)

        # 3) grounded synthesis
        text = await self._synthesize(t, hits, papers, err)

        # 4) passive reuse: previously verified blocks the answer cites by exact name
        cited = set(_STORED_RE.findall(text))
        if cited:
            active = await asyncio.to_thread(self.stores.list_active_blocks, req.session_id)
            have = {c.const_name for c in t.claims}
            for blk in active:
                if blk.const_name in cited and blk.const_name not in have:
                    claim = self._claim_from_block(blk, f"{t.turn_id}-r{len(t.claims) + 1}", TrustLevel.T0_CACHED, "session")
                    t.claims.append(claim)
                    t.reused.add(blk.const_name)
                    await self._emit_claim(t, claim)

        verified = sum(1 for c in t.claims if c.trust_level in (TrustLevel.T0_KERNEL, TrustLevel.T0_CACHED)
                       and not c.claim_id.startswith(f"{t.turn_id}-r"))
        await t.put(
            "right.done",
            {"turn_id": t.turn_id, "text": text, "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
             "input_tokens": t.tokens_in, "output_tokens": t.tokens_out, "model_name": t.model_name,
             "claims": [c.model_dump(mode="json") for c in t.claims], "cache_hits": t.cache_hits,
             "verified_count": verified, "reused_count": len(t.reused),
             "error": None if t.llm_ok else "provider_not_configured"},
        )
        await self._emit_dag(t)

    # ----------------------------------------------------------------- claims
    @staticmethod
    def _claim_from_block(blk: BlockNode, claim_id: str, trust: TrustLevel, source: str) -> ClaimRecord:
        return ClaimRecord(
            claim_id=claim_id, title=blk.title or blk.const_name, const_name=blk.const_name,
            block_id=blk.block_id, mod_name=blk.mod_name, trust_level=trust, decl_kind=blk.decl_kind,
            lean_code=blk.lean_code, pretty_type=blk.pretty_type, olean_sha256=blk.olean_sha256,
            axioms=blk.axioms, direct_deps=blk.direct_dep_names, direct_dep_ids=blk.direct_dep_ids,
            kernel_ms=blk.kernel_ms, cache_source=source, proved_by_model=blk.proved_by_model,
            reused_blocks=list(blk.direct_dep_names),  # type: ignore[arg-type]
        )

    async def _formalize(
        self, t_model: ModelId, model_override: str | None, api_keys: ApiKeys, session_id: str,
        user_prompt: str, hits: Sequence[GigaLeanHit], max_claims: int, turn: _Turn | None,
    ) -> list[dict[str, str]]:
        mathlib, _ = await self._lean_env()
        active = await asyncio.to_thread(self.stores.list_active_blocks, session_id)
        retired = await asyncio.to_thread(self.stores.retired_names, session_id)
        system = formalizer_system_prompt(mathlib, active, retired, list(hits), max_claims)
        data, usage = await self.llm.complete_json(
            t_model, system, user_prompt, api_keys=api_keys, model_override=model_override, max_tokens=3000,
        )
        if turn is not None:
            turn.add_usage(usage)
        raw = data.get("claims")
        out: list[dict[str, str]] = []
        if isinstance(raw, list):
            for c in raw[:max_claims]:
                if not isinstance(c, dict):
                    continue
                code = c.get("lean_code")
                if not isinstance(code, str) or not code.strip() or len(code) > MAX_CODE_CHARS:
                    continue
                out.append({
                    "title": str(c.get("title") or "Claim")[:160],
                    "summary": str(c.get("summary") or "")[:400],
                    "ident": str(c.get("ident") or ""),
                    "lean_code": code,
                })
        return out

    async def _formal_claims(self, t: _Turn, plan: dict[str, Any], hits: list[GigaLeanHit], raw_code: str | None) -> None:
        req = t.req
        started = time.perf_counter()
        specs: list[dict[str, str]] = []
        if raw_code is not None:
            ident = declared_ident(raw_code) or "Pasted"
            specs = [{"title": f"Pasted theorem {ident}", "summary": "Lean 4 source pasted by the user.",
                      "ident": ident, "lean_code": raw_code}]
        elif plan.get("has_formal_claims", True) and t.llm_ok:
            await self._step(t, "formalize", "Formalizing claims in Lean 4")
            history = "\n".join(f"{m.role}: {_clip(m.content, 600)}" for m in req.history_right[-4:])
            prompt = (f"Conversation so far:\n{history}\n\n" if history else "") + f"User message:\n{req.message}"
            try:
                specs = await self._formalize(req.model, req.model_override, t.api_keys, req.session_id,
                                              prompt, hits, self.settings.max_claims_per_turn, t)
            except ProviderNotConfiguredError:
                t.llm_ok = False
            except LlmError as exc:
                await self._step(t, "formalize", "Formalizing claims in Lean 4", _clip(str(exc), 160), "warn", started)
                return
            await self._step(t, "formalize", "Formalizing claims in Lean 4",
                             f"{len(specs)} claim(s)" if t.llm_ok else "no language model configured",
                             "done" if t.llm_ok else "warn", started)
        if not specs:
            return

        async with self._session_locks[req.session_id]:
            for i, spec in enumerate(specs, 1):
                claim = ClaimRecord(
                    claim_id=f"{t.turn_id}-c{i}", title=spec["title"], summary=spec["summary"],
                    const_name=spec["ident"], lean_code=spec["lean_code"],
                )
                await self._emit_claim(t, claim)
                step_id = f"claim{i}"
                label = f"{'Verifying' if req.verify_mode == VerifyMode.VERIFY else 'Scanning'}: {_clip(claim.title, 60)}"
                cstart = time.perf_counter()
                await self._step(t, step_id, label)
                if req.verify_mode == VerifyMode.VERIFY:
                    claim = await self._verify_code(
                        req.session_id, claim, req.model, req.model_override, t.api_keys,
                        allow_repair=True, use_global=req.use_global_cache, turn=t,
                    )
                else:
                    claim = await self._scan_code(req.session_id, claim, req.use_global_cache, t)
                t.claims.append(claim)
                await self._emit_claim(t, claim)
                if claim.trust_level in (TrustLevel.T0_KERNEL, TrustLevel.T0_CACHED):
                    await self._emit_dag(t)
                ok = claim.trust_level in (TrustLevel.T0_KERNEL, TrustLevel.T0_CACHED, TrustLevel.T3_STATIC)
                detail = claim.trust_level.value + (f" ({claim.cache_source} cache)" if claim.cache_source != "none" else "")
                await self._step(t, step_id, label, detail if ok else _clip(claim.diagnostic or "unverified", 200),
                                 "done" if ok else "warn", cstart)

    async def _cache_check(
        self, session_id: str, claim: ClaimRecord, code: str, use_global: bool, turn: _Turn | None,
    ) -> ClaimRecord | None:
        found = await asyncio.to_thread(
            self.stores.lookup_cached, session_id, code=code, use_global=use_global
        )
        if found is None:
            return None
        node, source = found
        if source == "global":
            try:
                node = await asyncio.to_thread(self.stores.materialize_global_block, session_id, node)
            except GlobalCacheConflict:
                return None
        if turn is not None:
            turn.cache_hits += 1
            turn.reused.add(node.const_name)
        return self._claim_from_block(node, claim.claim_id, TrustLevel.T0_CACHED, source).model_copy(
            update={"title": claim.title or node.title, "summary": claim.summary, "attempts": 0}
        )

    async def _prepare_code(self, session_id: str, claim: ClaimRecord, code: str) -> tuple[str, str]:
        desired = declared_ident(code) or claim.const_name or claim.title
        ident = await asyncio.to_thread(self.stores.next_unique_ident, session_id, desired)
        return ident, rename_declared(code, ident, allow_def=True)

    async def _scan_code(self, session_id: str, claim: ClaimRecord, use_global: bool, turn: _Turn | None) -> ClaimRecord:
        code = claim.lean_code
        if not _has_single_theorem(code):
            return claim.model_copy(update={"diagnostic": "Lean source must contain exactly one theorem."})
        ident, code = await self._prepare_code(session_id, claim, code)
        cached = await self._cache_check(session_id, claim, code, use_global, turn)
        if cached is not None:
            return cached
        audit: StaticAuditResult = await self.gigalean.audit_lean(code)
        base = claim.model_copy(update={"const_name": ident, "lean_code": code, "static_audit": audit})
        if audit.ok and audit.sorry_free and audit.axiom_free:
            return base.model_copy(update={"trust_level": TrustLevel.T3_STATIC})
        why = audit.error or ("contains sorry" if not audit.sorry_free else "declares axioms")
        return base.model_copy(update={"diagnostic": f"Static scan did not pass: {why}"})

    async def _verify_code(
        self, session_id: str, claim: ClaimRecord, model: ModelId, model_override: str | None,
        api_keys: ApiKeys, *, allow_repair: bool, use_global: bool, turn: _Turn | None,
    ) -> ClaimRecord:
        started = time.perf_counter()
        code = claim.lean_code
        if not _has_single_theorem(code):
            return claim.model_copy(update={"diagnostic": "Lean source must contain exactly one theorem."})
        if len(code) > MAX_CODE_CHARS:
            return claim.model_copy(update={"diagnostic": "Lean source is too large."})
        ident, code = await self._prepare_code(session_id, claim, code)

        cached = await self._cache_check(session_id, claim, code, use_global, turn)
        if cached is not None:
            return cached.model_copy(update={"elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2)})

        problem = self._verifier_problem()
        claim = claim.model_copy(update={"const_name": ident, "lean_code": code})
        if problem:
            return claim.model_copy(update={"diagnostic": problem})

        mathlib, base_import = await self._lean_env()
        model_name = self.llm.resolve_model_name(model, model_override)
        assert self.verifier is not None
        max_rounds = self.settings.max_repair_rounds if allow_repair else 0
        diagnostic = ""
        stage = ""
        attempt = 0
        while True:
            attempt += 1
            statement = extract_statement(code)
            block_id, mod_name, out = await asyncio.to_thread(
                self.stores.prepare_emission_target, session_id, ident, statement, code
            )
            active = await asyncio.to_thread(self.stores.list_active_blocks, session_id)
            opens_stored = bool(re.search(r"\bopen\s+Stored\b", strip_comments(code)))
            mentioned = [
                b.const_name
                for b in active
                if re.search(r"(?<![\w.])" + re.escape(b.const_name) + r"(?![\w.])", code)
                or (
                    opens_stored
                    and b.const_name.startswith("Stored.")
                    and re.search(
                        r"(?<![\w.])" + re.escape(b.const_name.removeprefix("Stored.")) + r"(?![\w.])",
                        code,
                    )
                )
            ]
            refs = await asyncio.to_thread(self.stores.authorized_refs, session_id, mentioned) if mentioned else []
            retired = await asyncio.to_thread(self.stores.retired_names, session_id)
            try:
                outcome = await self.verifier.verify_theorem_async(
                    ident, code, mod_name=mod_name, base_import=base_import,
                    direct_stored_mods=[r.mod_name for r in refs if r.const_name in mentioned],
                    out_olean=out, authorized_stored=refs, retired=retired, emit=True,
                    timeout_s=self.settings.lean_rpc_timeout_s,
                )
            except Exception as exc:
                outcome = VerifyOutcome(ok=False, stage="infra", ident=ident, error=f"{type(exc).__name__}: {exc}"[:600])
            # P0 free Lean-side amplification: if the tactic structure succeeded and only left
            # unsolved leaf goals, try bounded leaf finishers (~15ms, 0 extra LLM tokens).
            if not outcome.ok and outcome.stage not in ("infra", "emit", "cache"):
                err_l = (outcome.error or "").lower()
                if ("unsolved goals" in err_l or "open goals" in err_l) and _BY_SPLIT_RE.search(code):
                    for amp_code in amplify_tactic_theorem_code(code, stored_names=mentioned):
                        try:
                            amp_out = await self.verifier.verify_theorem_async(
                                ident, amp_code, mod_name=mod_name, base_import=base_import,
                                direct_stored_mods=[r.mod_name for r in refs if r.const_name in mentioned],
                                out_olean=out, authorized_stored=refs, retired=retired, emit=True,
                                timeout_s=self.settings.lean_rpc_timeout_s,
                            )
                        except Exception:
                            continue
                        if amp_out.ok:
                            outcome = amp_out
                            code = amp_code
                            claim = claim.model_copy(update={"lean_code": code})
                            break
            if outcome.ok:
                try:
                    node = await asyncio.to_thread(
                        self.stores.admit_verified, session_id, block_id=block_id, mod_name=mod_name,
                        const_name=ident, statement=statement, lean_code=code, pretty_type=outcome.pretty_type,
                        title=claim.title, summary=claim.summary, verdict=outcome.verdict,
                        olean_path=Path(outcome.olean_path) if outcome.olean_path else out,
                        olean_sha256=outcome.olean_sha256, proved_by_model=model_name,
                        kernel_ms=outcome.kernel_ms, elab_ms=outcome.elab_ms, base_import=base_import,
                    )
                except Exception as exc:
                    return claim.model_copy(update={
                        "attempts": attempt, "diagnostic": f"Admission failed: {_clip(str(exc), 300)}"})
                if turn is not None:
                    turn.reused.update(node.direct_dep_names)
                rec = self._claim_from_block(node, claim.claim_id, TrustLevel.T0_KERNEL, "none")
                return rec.model_copy(update={
                    "title": claim.title, "summary": claim.summary, "attempts": attempt,
                    "elab_ms": outcome.elab_ms, "kernel_ms": outcome.kernel_ms,
                    "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
                })
            stage = outcome.stage
            diagnostic = outcome.error or "rejected"
            if stage in ("infra", "emit", "cache") or attempt > max_rounds or not turn_llm_ok(turn):
                break
            # P1: Mid-proof subgoal-triggered GigaLean retrieval for missing public lemmas.
            midproof_hits: list[GigaLeanHit] = []
            retriever = getattr(self.gigalean, "retrieve_subgoal_lemmas", None)
            if callable(retriever) and not getattr(self.gigalean, "offline", False):
                try:
                    midproof_hits = await retriever(statement, diagnostic, failed_code=code)
                except Exception:
                    midproof_hits = []
            try:
                data, usage = await self.llm.complete_json(
                    model, REPAIR_SYSTEM_PROMPT,
                    repair_prompt(
                        claim.title, ident, code, diagnostic, stage, mathlib, active,
                        midproof_hits=midproof_hits,
                        is_final_round=(attempt >= max_rounds),
                    ),
                    api_keys=api_keys, model_override=model_override, max_tokens=3000,
                )
            except (ProviderNotConfiguredError, LlmError):
                break
            if turn is not None:
                turn.add_usage(usage)
            fixed = data.get("lean_code")
            if not isinstance(fixed, str) or not fixed.strip() or not _has_single_theorem(fixed) \
                    or len(fixed) > MAX_CODE_CHARS:
                break
            code = rename_declared(fixed, ident, allow_def=True)
            claim = claim.model_copy(update={"lean_code": code})
        return claim.model_copy(update={
            "attempts": attempt, "diagnostic": f"[{stage}] {_clip(diagnostic, 1200)}",
            "elapsed_ms": round((time.perf_counter() - started) * 1000.0, 2),
        })

    # ---------------------------------------------------------------- synthesis
    def _context_block(self, t: _Turn, hits: Sequence[GigaLeanHit], papers: Sequence[GigaLeanPaper], err: str | None) -> str:
        lines = [f"Mode: {t.req.verify_mode.value} "
                 + {"fast": "(no formalization, no fresh Lean run)",
                    "scan": "(claims only statically scanned; none kernel-checked fresh)",
                    "verify": "(claims sent to the Lean 4 kernel)"}[t.req.verify_mode.value]]
        lines.append("\nGIGALEAN HITS:" + ("" if hits else " none" + (f" (search unavailable: {err})" if err else "")))
        for h in hits[:8]:
            lines.append(
                f"- {h.name} ({h.kind}) repo={h.repo} trust={h.trust_level or h.tier or 'unknown'} "
                f"sorry_free={h.sorry_free}" + (f" type={_clip(h.type_sig, 200)}" if h.type_sig else "")
                + (f" url={h.url}" if h.url else ""))
        if papers:
            lines.append("\nFORMALIZED PAPERS:")
            lines += [f"- {p.title} ({p.paper_id}) repo={p.repo} url={p.url}" for p in papers[:4]]
        lines.append("\nCLAIMS THIS TURN:" + ("" if t.claims else " none"))
        label = {TrustLevel.T0_KERNEL: "T0 Kernel Verified", TrustLevel.T0_CACHED: "T0 Cached",
                 TrustLevel.T3_STATIC: "T3 Static Scan", TrustLevel.T5_GIGALEAN: "T5 GigaLean Cited",
                 TrustLevel.UNVERIFIED: "Unverified", TrustLevel.WITHDRAWN: "Unverified"}
        for c in t.claims:
            lines.append(
                f"- [{label[c.trust_level]}] {c.const_name or c.title}: {_clip(c.pretty_type or c.summary, 240)}"
                + (f" | deps={', '.join(c.direct_deps)}" if c.direct_deps else "")
                + (f" | cache={c.cache_source}" if c.cache_source != "none" else "")
                + (f" | diagnostic={_clip(c.diagnostic, 160)}" if c.diagnostic else ""))
        return "\n".join(lines)

    async def _synthesize(self, t: _Turn, hits: Sequence[GigaLeanHit], papers: Sequence[GigaLeanPaper], err: str | None) -> str:
        req = t.req
        active = await asyncio.to_thread(self.stores.list_active_blocks, req.session_id)
        ctx = self._context_block(t, hits, papers, err)
        if active:
            ctx += "\n\nVERIFIED BLOCKS ACTIVE IN THIS SESSION:\n" + "\n".join(
                f"- {b.const_name}: {_clip(b.pretty_type or b.statement, 200)}" for b in active[:20])
        if req.instructions and req.instructions.strip():
            ctx += f"\n\nSHARED PROJECT INSTRUCTIONS:\n{req.instructions.strip()[:4000]}"
        if not t.llm_ok:
            return self._offline_text(t, hits, papers, err)
        messages = [*req.history_right, HistoryMessage(role="user", content=f"CONTEXT\n{ctx}\n\nQUESTION\n{req.message}")]
        usage: list[LlmUsage] = []
        parts: list[str] = []
        try:
            async for delta in self.llm.stream_text(
                req.model, RIGHT_SYSTEM_PROMPT, messages, api_keys=t.api_keys,
                model_override=req.model_override, max_tokens=3500, on_usage=usage.append,
            ):
                parts.append(delta)
                await t.put("right.delta", {"turn_id": t.turn_id, "text": delta})
        except ProviderNotConfiguredError:
            t.llm_ok = False
            return self._offline_text(t, hits, papers, err, emit_delta=True)
        except LlmError as exc:
            note = f"\n\n_Answer generation failed: {_clip(str(exc), 200)}_"
            parts.append(note)
            await t.put("right.delta", {"turn_id": t.turn_id, "text": note})
        if usage:
            t.tokens_in += usage[-1].input_tokens
            t.tokens_out += usage[-1].output_tokens
        return "".join(parts)

    def _offline_text(self, t: _Turn, hits: Sequence[GigaLeanHit], papers: Sequence[GigaLeanPaper], err: str | None,
                      *, emit_delta: bool = False) -> str:
        lines = ["**No language model is configured**, so no answer was written. Live GigaLean results:", ""]
        if not hits:
            lines.append(f"- No GigaLean hits{f' ({err})' if err else ''}.")
        for h in hits[:8]:
            link = f"[{h.name}]({h.url})" if h.url else f"`{h.name}`"
            lines.append(f"- {link} — {h.repo or 'unknown repo'} · T5 GigaLean Cited"
                         + (f" · `{_clip(h.type_sig, 120)}`" if h.type_sig else ""))
        for p in papers[:3]:
            lines.append(f"- Paper: {p.title} ({p.paper_id})")
        for c in t.claims:
            if c.trust_level in (TrustLevel.T0_KERNEL, TrustLevel.T0_CACHED, TrustLevel.T3_STATIC):
                lines.append(f"- `{c.const_name}` — {c.trust_level.value}")
        text = "\n".join(lines)
        if emit_delta:
            t.queue.put_nowait(("right.delta", {"turn_id": t.turn_id, "text": text}))
        return text

    # ------------------------------------------------------------ on-demand verify
    async def verify_single_claim(self, req: VerifyClaimRequest, api_keys: ApiKeys) -> VerifyClaimResponse:
        claim = ClaimRecord(
            claim_id=req.claim_id or uuid.uuid4().hex[:12], title=req.title, summary=req.summary,
            const_name=req.const_name, lean_code=req.lean_code,
        )
        async with self._session_locks[req.session_id]:
            code = req.lean_code
            stripped = strip_comments(code)
            has_proof_body = (":=" in stripped) and _has_single_decl(stripped)
            if not has_proof_body:
                prompt = f"Formalize exactly this claim as ONE Lean 4 theorem:\n{req.title}\n{req.summary}\n{code}"
                try:
                    specs = await self._formalize(req.model, req.model_override, api_keys, req.session_id,
                                                  prompt, [], 1, None)
                except ProviderNotConfiguredError as exc:
                    specs, claim = [], claim.model_copy(update={"diagnostic": str(exc)})
                except LlmError as exc:
                    specs, claim = [], claim.model_copy(update={"diagnostic": f"Formalization failed: {_clip(str(exc), 200)}"})
                if specs:
                    claim = claim.model_copy(update={
                        "lean_code": specs[0]["lean_code"], "const_name": specs[0]["ident"] or claim.const_name,
                        "title": claim.title if claim.title != "Claim" else specs[0]["title"],
                        "summary": claim.summary or specs[0]["summary"]})
                elif not claim.diagnostic:
                    claim = claim.model_copy(update={"diagnostic": "Could not formalize this claim as a Lean 4 theorem."})
            post_stripped = strip_comments(claim.lean_code)
            if (":=" in post_stripped) and _has_single_decl(post_stripped):
                claim = await self._verify_code(
                    req.session_id, claim, req.model, req.model_override, api_keys,
                    allow_repair=req.allow_repair, use_global=req.use_global_cache, turn=None,
                )
        dag = await asyncio.to_thread(self.stores.get_dag, req.session_id)
        return VerifyClaimResponse(claim=claim, dag=dag)


def turn_llm_ok(turn: _Turn | None) -> bool:
    return turn.llm_ok if turn is not None else True
