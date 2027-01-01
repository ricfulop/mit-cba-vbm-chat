"""Split-screen turn orchestrator: plain LLM (left) vs. VBM + GigaLean pipeline (right)."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
import re
import time
from pathlib import Path
import threading
from typing import Any, Protocol
import uuid

from vbm_v9.protocol import DEFAULT_LEAN_TOOLCHAIN
from vbm_v9.spec_alignment import audit_statement_alignment
from vbm_v9.v10 import pick_best_feedback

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
    HeadlessVerifyRequest,
    HeadlessVerifyResponse,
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
    _extract_stuck_goal_block,
    formalizer_system_prompt,
    repair_prompt,
)
from .store_manager import (
    GlobalCacheConflict,
    SessionStoreManager,
    declared_ident,
    extract_statement,
    slugify_ident,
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
_HAVE_BRIDGE_RE = re.compile(
    r"^[ \t]*have\s+([A-Za-z_][A-Za-z0-9_']*)\s*:\s*([^\n]+?)\s*:=\s*by\b(.*)$",
    re.MULTILINE,
)

_REPAIR_FANOUT_STRATEGIES: tuple[str, ...] = (
    "",
    (
        "ORTHOGONAL STRATEGY: Do NOT make a tiny edit to the failed tactic. Either isolate the tricky "
        "step with an explicit `have h_bridge : ... := by ...` or switch tactic family "
        "(algebraic normalization `ring`/`linarith`/`nlinarith`, `simp only [...]`, `induction`, or `cases`)."
    ),
    (
        "REWRITE-FIRST STRATEGY: Simplify goal and hypotheses step-by-step with explicit `rw [...]` and "
        "`simp only [...]` using the listed Mathlib 4 / Stored.* lemmas, then close with `omega`, `ring`, `linarith`, or `rfl`."
    ),
)


class V10Telemetry:
    """Thread-safe live counters for v10 proving & efficiency wins."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts: dict[str, int] = {
            "p0_saves": 0,
            "p1_midproof_queries": 0,
            "p2_prefix_traces": 0,
            "fanout_saves": 0,
            "bridge_promotions": 0,
            "wave_parallel_claims": 0,
        }

    def inc(self, key: str, delta: int = 1) -> None:
        with self._lock:
            self._counts[key] = self._counts.get(key, 0) + delta

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)


v10_telemetry = V10Telemetry()


def amplify_tactic_theorem_code(
    code: str,
    *,
    stored_names: Sequence[str] = (),
    mathlib_loaded: bool = False,
    error_text: str = "",
) -> list[str]:
    """P0 free Lean-side amplification for tactic proofs.

    Generates bounded zero-LLM-cost variants:
    1. Leaf finishers appended with `<;>` (safe `simp only [<Stored.*>]`, core `rfl`/`omega`/`decide`,
       and Mathlib `ring`/`linarith`/`nlinarith`/`norm_num`/`positivity`/`grind` when Mathlib is loaded).
    2. Failing-tail recovery: if a multi-line tactic block failed at a tactic (not just unsolved goals),
       drops the failing final tactic line and applies the finisher ladder to the valid prefix.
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
    err_l = (error_text or "").lower()
    is_unsolved = (not err_l) or ("unsolved goals" in err_l) or ("open goals" in err_l)

    mathlib_ladder = (
        "first | (rfl; done) | (omega; done) | (ring; done) | (linarith; done) "
        "| (nlinarith; done) | (norm_num; done) | (positivity; done) | (grind; done)"
    )
    core_ladder = "first | (rfl; done) | (omega; done) | (decide; done) | (grind; done)"

    if is_unsolved:
        if safe_stored:
            if mathlib_loaded:
                variants.append(
                    f"{header}\n  (\n{indented}\n  ) <;> (try simp only [{', '.join(safe_stored)}]) <;> ({mathlib_ladder})"
                )
            else:
                variants.append(
                    f"{header}\n  (\n{indented}\n  ) <;> (try simp only [{', '.join(safe_stored)}]) <;> ({core_ladder})"
                )
        if mathlib_loaded:
            variants.append(
                f"{header}\n  (\n{indented}\n  ) <;> ({mathlib_ladder})"
            )
        variants.append(
            f"{header}\n  (\n{indented}\n  ) <;> ({core_ladder})"
        )
    else:
        # Failing-tail recovery: strip the last non-empty tactic line and close with the finisher ladder.
        non_empty = [ln for ln in body.splitlines() if ln.strip()]
        if len(non_empty) >= 2:
            prefix_indented = "\n".join(f"    {ln}" for ln in non_empty[:-1])
            if mathlib_loaded:
                variants.append(
                    f"{header}\n  (\n{prefix_indented}\n  ) <;> ({mathlib_ladder})"
                )
            else:
                variants.append(
                    f"{header}\n  (\n{prefix_indented}\n  ) <;> ({core_ladder})"
                )
            if safe_stored:
                variants.append(
                    f"{header}\n  (\n{prefix_indented}\n  ) <;> (try simp only [{', '.join(safe_stored)}]) <;> ({core_ladder})"
                )
    return variants[:4]


async def extract_stuck_goal_via_verifier(
    verifier: Any,
    ident: str,
    code: str,
    *,
    base_import: str,
    direct_stored_mods: list[str],
    authorized_stored: list[Any],
    retired: list[str],
    diagnostic: str,
    timeout_s: float = 10.0,
) -> str:
    """P2: True prefix-goal extraction via <=3 check-only Lean probes when diagnostic lacks `⊢`."""
    direct = _extract_stuck_goal_block(diagnostic)
    if direct:
        return direct
    m = _BY_SPLIT_RE.search(code)
    if not m or verifier is None:
        return ""
    header = code[: m.end()]
    body_lines = [ln for ln in code[m.end() :].splitlines() if ln.strip()]
    if len(body_lines) < 2:
        return ""

    # Binary search for the longest prefix that reaches `unsolved goals` with a `⊢` goal state.
    lo, hi = 1, len(body_lines) - 1
    best_goal = ""
    probes = 0
    probe_timeout = min(timeout_s, 10.0)
    while lo <= hi and probes < 3:
        mid = (lo + hi) // 2
        probes += 1
        prefix_body = "\n".join(body_lines[:mid])
        probe_code = f"{header}\n{prefix_body}\n"
        try:
            res = await verifier.verify_theorem_async(
                ident,
                probe_code,
                mod_name=f"VbmProbe_{uuid.uuid4().hex[:8]}",
                base_import=base_import,
                direct_stored_mods=direct_stored_mods,
                out_olean=None,
                authorized_stored=authorized_stored,
                retired=retired,
                emit=False,
                timeout_s=probe_timeout,
            )
        except Exception:
            break
        err = res.error or ""
        goal_block = _extract_stuck_goal_block(err)
        if goal_block:
            best_goal = goal_block
            lo = mid + 1
        else:
            hi = mid - 1
    if best_goal:
        v10_telemetry.inc("p2_prefix_traces")
    return best_goal


def extract_speculative_bridges(code: str, *, base_ident: str) -> list[tuple[str, str]]:
    """Extract self-contained `have h_bridge : ∀ ... := by ...` sub-lemmas as standalone theorems.

    Only extracts closed propositions (starting with `∀` or containing no free local variables
    from an outer theorem binder) to keep speculative admission clean and high-signal.
    """
    m = _BY_SPLIT_RE.search(code)
    if not m:
        return []
    preamble_lines = [
        ln for ln in code[: m.start()].splitlines()
        if ln.strip().startswith(("open ", "set_option ", "universe ", "variable "))
    ]
    preamble = ("\n".join(preamble_lines) + "\n\n") if preamble_lines else ""
    body_lines = code[m.end() :].splitlines()
    bridges: list[tuple[str, str]] = []
    idx = 0
    while idx < len(body_lines) and len(bridges) < 2:
        ln = body_lines[idx]
        hm = _HAVE_BRIDGE_RE.match(ln)
        if hm:
            hname, htype, tail = hm.group(1), hm.group(2).strip(), hm.group(3).strip()
            # Require explicit universal quantification (closed standalone lemma) to avoid free local vars.
            if htype.startswith(("∀", "forall ")) and "sorry" not in tail.lower():
                base_indent = len(ln) - len(ln.lstrip(" "))
                proof_lines: list[str] = [tail] if tail else []
                j = idx + 1
                while j < len(body_lines):
                    nxt = body_lines[j]
                    if nxt.strip() and (len(nxt) - len(nxt.lstrip(" "))) <= base_indent:
                        break
                    proof_lines.append(nxt)
                    j += 1
                proof_text = "\n".join(proof_lines).strip()
                if proof_text and "sorry" not in proof_text.lower():
                    slug = re.sub(r"[^A-Za-z0-9_]", "", hname.title()) or f"Bridge{len(bridges)+1}"
                    bridge_ident = f"{base_ident}_{slug}"
                    indented_proof = "\n".join(f"  {pl.strip()}" for pl in proof_text.splitlines() if pl.strip())
                    bridge_code = f"{preamble}theorem {bridge_ident} : {htype} := by\n{indented_proof}"
                    bridges.append((bridge_ident, bridge_code))
                idx = j
                continue
        idx += 1
    return bridges


def _partition_claim_waves(specs: Sequence[dict[str, str]]) -> list[list[tuple[int, dict[str, str]]]]:
    """Group formalizer claims into dependency waves so independent claims verify in parallel."""
    waves: list[list[tuple[int, dict[str, str]]]] = []
    if not specs:
        return waves
    current_wave: list[tuple[int, dict[str, str]]] = []
    wave_idents: list[str] = []
    for idx, spec in enumerate(specs, 1):
        code = spec.get("lean_code") or ""
        depends_on_wave = False
        for prev_ident in wave_idents:
            if not prev_ident:
                continue
            bare = prev_ident.removeprefix("Stored.")
            if (
                re.search(r"(?<![\w.])" + re.escape(prev_ident) + r"(?![\w.])", code)
                or (bare and re.search(r"(?<![\w.])" + re.escape(bare) + r"(?![\w.])", code))
            ):
                depends_on_wave = True
                break
        if depends_on_wave and current_wave:
            waves.append(current_wave)
            current_wave = []
            wave_idents = []
        current_wave.append((idx, spec))
        ident = declared_ident(code) or spec.get("ident") or ""
        wave_idents.append(ident)
    if current_wave:
        waves.append(current_wave)
    return waves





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
        type_qs = plan.get("type_queries", [])[:2]
        if type_qs:
            batch_fn = getattr(self.gigalean, "search_types_batch", None)
            if callable(batch_fn) and len(type_qs) > 1:
                extra.append(batch_fn(type_qs, domain=domain, limit_per_query=6, merged_limit=10))
            else:
                for q in type_qs:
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
        mathlib, _ = await self._lean_env()
        hits = merge_hits(groups, 12, prefer_mathlib=mathlib)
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
            waves = _partition_claim_waves(specs)
            for wave in waves:
                # Only parallelize independent claims when there are >=2 with distinct desired idents.
                desired_idents = [
                    (declared_ident(spec["lean_code"]) or spec["ident"] or "").strip()
                    for _, spec in wave
                ]
                can_parallel = (
                    len(wave) > 1
                    and req.verify_mode == VerifyMode.VERIFY
                    and len(set(desired_idents)) == len(desired_idents)
                    and all(desired_idents)
                )
                if not can_parallel:
                    for i, spec in wave:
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
                else:
                    v10_telemetry.inc("wave_parallel_claims", len(wave))
                    wave_starts: list[tuple[int, str, str, float, ClaimRecord]] = []
                    for i, spec in wave:
                        claim = ClaimRecord(
                            claim_id=f"{t.turn_id}-c{i}", title=spec["title"], summary=spec["summary"],
                            const_name=spec["ident"], lean_code=spec["lean_code"],
                        )
                        await self._emit_claim(t, claim)
                        step_id = f"claim{i}"
                        label = f"Verifying: {_clip(claim.title, 60)}"
                        cstart = time.perf_counter()
                        await self._step(t, step_id, label)
                        wave_starts.append((i, step_id, label, cstart, claim))
                    verified_claims = await asyncio.gather(
                        *(
                            self._verify_code(
                                req.session_id, cl, req.model, req.model_override, t.api_keys,
                                allow_repair=True, use_global=req.use_global_cache, turn=t,
                            )
                            for _, _, _, _, cl in wave_starts
                        )
                    )
                    any_admitted = False
                    for (_, step_id, label, cstart, _), claim in zip(wave_starts, verified_claims, strict=True):
                        t.claims.append(claim)
                        await self._emit_claim(t, claim)
                        if claim.trust_level in (TrustLevel.T0_KERNEL, TrustLevel.T0_CACHED):
                            any_admitted = True
                        ok = claim.trust_level in (TrustLevel.T0_KERNEL, TrustLevel.T0_CACHED, TrustLevel.T3_STATIC)
                        detail = claim.trust_level.value + (f" ({claim.cache_source} cache)" if claim.cache_source != "none" else "")
                        await self._step(t, step_id, label, detail if ok else _clip(claim.diagnostic or "unverified", 200),
                                         "done" if ok else "warn", cstart)
                    if any_admitted:
                        await self._emit_dag(t)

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

    async def _verify_single_candidate(
        self,
        session_id: str,
        ident: str,
        cand_code: str,
        *,
        active: Sequence[BlockNode],
        retired: list[str],
        base_import: str,
        mathlib: bool,
        salt: str = "",
    ) -> tuple[VerifyOutcome, str, str, str, Path, str, list[str], list[Any], bool]:
        """Verify one candidate + run Mathlib-aware P0 amplification/tail-recovery on failure."""
        assert self.verifier is not None
        statement = extract_statement(cand_code)
        target_src = f"{cand_code}\n-- {salt}" if salt else cand_code
        block_id, mod_name, out = await asyncio.to_thread(
            self.stores.prepare_emission_target, session_id, ident, statement, target_src
        )
        opens_stored = bool(re.search(r"\bopen\s+Stored\b", strip_comments(cand_code)))
        mentioned = [
            b.const_name
            for b in active
            if re.search(r"(?<![\w.])" + re.escape(b.const_name) + r"(?![\w.])", cand_code)
            or (
                opens_stored
                and b.const_name.startswith("Stored.")
                and re.search(
                    r"(?<![\w.])" + re.escape(b.const_name.removeprefix("Stored.")) + r"(?![\w.])",
                    cand_code,
                )
            )
        ]
        refs = await asyncio.to_thread(self.stores.authorized_refs, session_id, mentioned) if mentioned else []
        direct_mods = [r.mod_name for r in refs if r.const_name in mentioned]
        try:
            outcome = await self.verifier.verify_theorem_async(
                ident, cand_code, mod_name=mod_name, base_import=base_import,
                direct_stored_mods=direct_mods,
                out_olean=out, authorized_stored=refs, retired=retired, emit=True,
                timeout_s=self.settings.lean_rpc_timeout_s,
            )
        except Exception as exc:
            outcome = VerifyOutcome(ok=False, stage="infra", ident=ident, error=f"{type(exc).__name__}: {exc}"[:600])

        p0_saved = False
        final_code = cand_code
        # P0 free Lean-side amplification: leaf finishers on unsolved goals + tail recovery on failing final tactic.
        if not outcome.ok and outcome.stage not in ("infra", "emit", "cache") and _BY_SPLIT_RE.search(cand_code):
            err_txt = outcome.error or ""
            for amp_code in amplify_tactic_theorem_code(
                cand_code,
                stored_names=mentioned,
                mathlib_loaded=mathlib,
                error_text=err_txt,
            ):
                try:
                    amp_out = await self.verifier.verify_theorem_async(
                        ident, amp_code, mod_name=mod_name, base_import=base_import,
                        direct_stored_mods=direct_mods,
                        out_olean=out, authorized_stored=refs, retired=retired, emit=True,
                        timeout_s=self.settings.lean_rpc_timeout_s,
                    )
                except Exception:
                    continue
                if amp_out.ok:
                    outcome = amp_out
                    final_code = amp_code
                    p0_saved = True
                    v10_telemetry.inc("p0_saves")
                    break
        return outcome, final_code, block_id, mod_name, out, statement, direct_mods, refs, p0_saved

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
        is_bridge = bool(api_keys.bridge_pair_id and api_keys.bridge_token)
        repair_fanout = 1 if is_bridge else max(1, min(3, int(getattr(self.settings, "repair_fanout", 2))))
        diagnostic = ""
        stage = ""
        attempt = 0

        # Round 1: single-shot verification (zero added cost/latency on easy theorems).
        pending_candidates: list[tuple[int, str]] = [(0, code)]

        while True:
            attempt += 1
            active = await asyncio.to_thread(self.stores.list_active_blocks, session_id)
            retired = await asyncio.to_thread(self.stores.retired_names, session_id)

            if len(pending_candidates) == 1:
                strat_idx, cand_code = pending_candidates[0]
                eval_results = [
                    (
                        strat_idx,
                        await self._verify_single_candidate(
                            session_id, ident, cand_code,
                            active=active, retired=retired, base_import=base_import, mathlib=mathlib,
                        ),
                    )
                ]
            else:
                raw_results = await asyncio.gather(
                    *(
                        self._verify_single_candidate(
                            session_id, ident, cand_code,
                            active=active, retired=retired, base_import=base_import, mathlib=mathlib,
                            salt=f"r{attempt}-s{strat_idx}",
                        )
                        for strat_idx, cand_code in pending_candidates
                    )
                )
                eval_results = [
                    (pending_candidates[idx][0], res)
                    for idx, res in enumerate(raw_results)
                ]

            winner: tuple[int, tuple[VerifyOutcome, str, str, str, Path, str, list[str], list[Any], bool]] | None = None
            for strat_idx, res in eval_results:
                if res[0].ok:
                    winner = (strat_idx, res)
                    break

            if winner is not None:
                strat_idx, (outcome, final_code, block_id, mod_name, out, statement, _, _, _) = winner
                if strat_idx > 0:
                    v10_telemetry.inc("fanout_saves")
                claim = claim.model_copy(update={"lean_code": final_code})
                try:
                    node = await asyncio.to_thread(
                        self.stores.admit_verified, session_id, block_id=block_id, mod_name=mod_name,
                        const_name=ident, statement=statement, lean_code=final_code, pretty_type=outcome.pretty_type,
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

            # All candidates in this round failed; select furthest-progress failure via v10 pick_best_feedback.
            if len(eval_results) == 1:
                best_res = eval_results[0][1]
            else:
                cand_scripts = [res[1] for _, res in eval_results]
                cand_fbs = [res[0].error or "" for _, res in eval_results]
                best_code, _ = pick_best_feedback(cand_scripts, cand_fbs)
                best_res = next((res for _, res in eval_results if res[1] == best_code), eval_results[0][1])

            outcome, code, _, _, _, statement, direct_mods, refs, _ = best_res
            claim = claim.model_copy(update={"lean_code": code})
            stage = outcome.stage
            diagnostic = outcome.error or "rejected"
            if stage in ("infra", "emit", "cache") or attempt > max_rounds or not turn_llm_ok(turn):
                break

            # P1 (mid-proof Mathlib-first retrieval) + P2 (true prefix-goal extraction) in parallel.
            async def _fetch_midproof() -> list[GigaLeanHit]:
                retriever = getattr(self.gigalean, "retrieve_subgoal_lemmas", None)
                if not callable(retriever) or getattr(self.gigalean, "offline", False):
                    return []
                v10_telemetry.inc("p1_midproof_queries")
                try:
                    return await retriever(statement, diagnostic, failed_code=code, prefer_mathlib=mathlib)
                except TypeError:
                    try:
                        return await retriever(statement, diagnostic, failed_code=code)
                    except Exception:
                        return []
                except Exception:
                    return []

            async def _extract_goal() -> str:
                try:
                    return await extract_stuck_goal_via_verifier(
                        self.verifier,
                        ident,
                        code,
                        base_import=base_import,
                        direct_stored_mods=direct_mods,
                        authorized_stored=refs,
                        retired=retired,
                        diagnostic=diagnostic,
                        timeout_s=self.settings.lean_rpc_timeout_s,
                    )
                except Exception:
                    return ""

            midproof_hits, stuck_goal = await asyncio.gather(_fetch_midproof(), _extract_goal())

            # Progressive adaptive repair fan-out:
            # - First repair round (attempt == 1, when >=2 rounds available): k=1 focused repair
            #   (zero token overhead on 1-shot solvable proofs).
            # - Escalation round (attempt >= 2, or single-round budget): k=repair_fanout orthogonal
            #   strategies sampled concurrently and deduplicated.
            round_fanout = 1 if (attempt == 1 and max_rounds >= 2) else repair_fanout
            strategies = _REPAIR_FANOUT_STRATEGIES[:round_fanout]
            prompts_list = [
                repair_prompt(
                    claim.title, ident, code, diagnostic, stage, mathlib, active,
                    midproof_hits=midproof_hits,
                    stuck_goal=stuck_goal,
                    strategy_hint=strat_hint,
                    is_final_round=(attempt >= max_rounds),
                )
                for strat_hint in strategies
            ]

            async def _call_repair(user_prompt: str) -> tuple[dict[str, Any], LlmUsage] | None:
                try:
                    return await self.llm.complete_json(
                        model, REPAIR_SYSTEM_PROMPT, user_prompt,
                        api_keys=api_keys, model_override=model_override, max_tokens=3000,
                    )
                except (ProviderNotConfiguredError, LlmError):
                    return None

            repair_outputs = await asyncio.gather(*(_call_repair(p) for p in prompts_list))
            next_candidates: list[tuple[int, str]] = []
            seen_codes: set[str] = set()
            for s_idx, item in enumerate(repair_outputs):
                if item is None:
                    continue
                data, usage = item
                if turn is not None:
                    turn.add_usage(usage)
                fixed = data.get("lean_code")
                if (
                    not isinstance(fixed, str)
                    or not fixed.strip()
                    or not _has_single_theorem(fixed)
                    or len(fixed) > MAX_CODE_CHARS
                ):
                    continue
                renamed = rename_declared(fixed, ident, allow_def=True)
                if renamed not in seen_codes:
                    seen_codes.add(renamed)
                    next_candidates.append((s_idx, renamed))
            if not next_candidates:
                break
            pending_candidates = next_candidates
            code = next_candidates[0][1]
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

    # ------------------------------------------------------------ headless v1 verify
    async def verify_headless(self, req: HeadlessVerifyRequest) -> HeadlessVerifyResponse:
        """Deterministic Lean 4.37.1 + Mathlib 4 kernel verification (stateless or DAG-admitted).

        Never calls an LLM. Supports:
        - ``admit=False`` (default): stateless kernel check (optionally scoped against an
          existing ``session_id``'s active/retired blocks without mutating disk state).
        - ``admit=True``: verifies and emits ``Stored.B_<id>.olean`` into ``session_id``'s
          ``IncrementalVbmStore`` and returns the updated ``dag``.
        """
        started = time.perf_counter()
        raw_code = (req.lean_code or "").strip()
        alignment = (
            audit_statement_alignment(raw_code, informal_statement=req.summary or None).to_dict()
            if req.run_spec_audit
            else None
        )
        if not raw_code or not _has_single_decl(raw_code) or ":=" not in strip_comments(raw_code):
            return HeadlessVerifyResponse(
                ok=False,
                admitted=False,
                trust_level=TrustLevel.UNVERIFIED,
                stage="syntax",
                statement_alignment=alignment,
                lean_toolchain=DEFAULT_LEAN_TOOLCHAIN,
                elapsed_ms=round((time.perf_counter() - started) * 1000.0, 2),
                error="lean_code must contain exactly one complete Lean 4 declaration (`theorem`/`lemma`/`def`/`abbrev` with `:=`).",
            )
        if len(raw_code) > MAX_CODE_CHARS:
            return HeadlessVerifyResponse(
                ok=False,
                admitted=False,
                trust_level=TrustLevel.UNVERIFIED,
                stage="syntax",
                statement_alignment=alignment,
                lean_toolchain=DEFAULT_LEAN_TOOLCHAIN,
                elapsed_ms=round((time.perf_counter() - started) * 1000.0, 2),
                error=f"lean_code exceeds {MAX_CODE_CHARS} characters.",
            )
        if req.admit and not req.session_id:
            return HeadlessVerifyResponse(
                ok=False,
                admitted=False,
                trust_level=TrustLevel.UNVERIFIED,
                stage="syntax",
                statement_alignment=alignment,
                lean_toolchain=DEFAULT_LEAN_TOOLCHAIN,
                elapsed_ms=round((time.perf_counter() - started) * 1000.0, 2),
                error="session_id is required when admit=true.",
            )

        desired = (req.ident or "").strip() or declared_ident(raw_code) or req.title or "Claim"

        async def _run_check() -> HeadlessVerifyResponse:
            session_id = req.session_id
            if req.admit and session_id:
                ident = await asyncio.to_thread(self.stores.next_unique_ident, session_id, desired)
            else:
                ident = f"Stored.{slugify_ident(desired)}"
            code = rename_declared(raw_code, ident, allow_def=True)

            if req.admit and session_id:
                found = await asyncio.to_thread(
                    self.stores.lookup_cached, session_id, code=code, use_global=req.use_global_cache
                )
                if found is not None:
                    node, cache_src = found
                    if cache_src == "global":
                        try:
                            node = await asyncio.to_thread(self.stores.materialize_global_block, session_id, node)
                        except GlobalCacheConflict:
                            found = None
                    if found is not None:
                        dag = await asyncio.to_thread(self.stores.get_dag, session_id)
                        return HeadlessVerifyResponse(
                            ok=True,
                            admitted=True,
                            trust_level=TrustLevel.T0_CACHED,
                            stage="cache",
                            ident=node.const_name,
                            block_id=node.block_id,
                            mod_name=node.mod_name,
                            pretty_type=node.pretty_type,
                            olean_sha256=node.olean_sha256,
                            axioms=list(node.axioms),
                            direct_deps=list(node.direct_dep_names),
                            statement_alignment=alignment,
                            cache_source=cache_src,
                            lean_toolchain=node.lean_toolchain or DEFAULT_LEAN_TOOLCHAIN,
                            kernel_ms=float(node.kernel_ms or 0.0),
                            elapsed_ms=round((time.perf_counter() - started) * 1000.0, 2),
                            dag=dag,
                        )

            problem = self._verifier_problem()
            if problem:
                return HeadlessVerifyResponse(
                    ok=False,
                    admitted=False,
                    trust_level=TrustLevel.UNVERIFIED,
                    stage="infra",
                    ident=ident,
                    statement_alignment=alignment,
                    lean_toolchain=DEFAULT_LEAN_TOOLCHAIN,
                    elapsed_ms=round((time.perf_counter() - started) * 1000.0, 2),
                    error=problem,
                )

            assert self.verifier is not None
            _, base_import = await self._lean_env()
            active: list[BlockNode] = []
            retired: list[str] = []
            if session_id and await asyncio.to_thread(self.stores.exists, session_id):
                active = await asyncio.to_thread(self.stores.list_active_blocks, session_id)
                retired = await asyncio.to_thread(self.stores.retired_names, session_id)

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
            refs = (
                await asyncio.to_thread(self.stores.authorized_refs, session_id, mentioned)
                if (session_id and mentioned)
                else []
            )
            direct_mods = [r.mod_name for r in refs if r.const_name in mentioned]

            statement = extract_statement(code)
            block_id = ""
            mod_name = ""
            out_path: str | Path = ""
            if req.admit and session_id:
                block_id, mod_name, out_path = await asyncio.to_thread(
                    self.stores.prepare_emission_target, session_id, ident, statement, code
                )

            try:
                outcome = await self.verifier.verify_theorem_async(
                    ident,
                    code,
                    mod_name=mod_name,
                    base_import=base_import,
                    direct_stored_mods=direct_mods,
                    out_olean=out_path,
                    authorized_stored=refs,
                    retired=retired,
                    emit=bool(req.admit and session_id),
                    max_heartbeats=req.max_heartbeats,
                    timeout_s=self.settings.lean_rpc_timeout_s,
                )
            except Exception as exc:
                return HeadlessVerifyResponse(
                    ok=False,
                    admitted=False,
                    trust_level=TrustLevel.UNVERIFIED,
                    stage="infra",
                    ident=ident,
                    statement_alignment=alignment,
                    lean_toolchain=DEFAULT_LEAN_TOOLCHAIN,
                    elapsed_ms=round((time.perf_counter() - started) * 1000.0, 2),
                    error=f"{type(exc).__name__}: {exc}"[:600],
                )

            if not outcome.ok:
                dag = (
                    await asyncio.to_thread(self.stores.get_dag, session_id)
                    if (req.admit and session_id and await asyncio.to_thread(self.stores.exists, session_id))
                    else None
                )
                return HeadlessVerifyResponse(
                    ok=False,
                    admitted=False,
                    trust_level=TrustLevel.UNVERIFIED,
                    stage=outcome.stage,
                    ident=ident,
                    pretty_type=outcome.pretty_type,
                    verdict=outcome.verdict,
                    statement_alignment=alignment,
                    lean_toolchain=DEFAULT_LEAN_TOOLCHAIN,
                    elab_ms=outcome.elab_ms,
                    kernel_ms=outcome.kernel_ms,
                    elapsed_ms=round((time.perf_counter() - started) * 1000.0, 2),
                    error=_clip(outcome.error or "verification rejected", 1600),
                    dag=dag,
                )

            if req.admit and session_id:
                try:
                    node = await asyncio.to_thread(
                        self.stores.admit_verified,
                        session_id,
                        block_id=block_id,
                        mod_name=mod_name,
                        const_name=ident,
                        statement=statement,
                        lean_code=code,
                        pretty_type=outcome.pretty_type,
                        title=req.title or ident.removeprefix("Stored."),
                        summary=req.summary,
                        verdict=outcome.verdict,
                        olean_path=Path(outcome.olean_path) if outcome.olean_path else Path(out_path),
                        olean_sha256=outcome.olean_sha256,
                        proved_by_model=req.source or "headless",
                        kernel_ms=outcome.kernel_ms,
                        elab_ms=outcome.elab_ms,
                        base_import=base_import,
                    )
                except Exception as exc:
                    return HeadlessVerifyResponse(
                        ok=False,
                        admitted=False,
                        trust_level=TrustLevel.UNVERIFIED,
                        stage="emit",
                        ident=ident,
                        statement_alignment=alignment,
                        lean_toolchain=DEFAULT_LEAN_TOOLCHAIN,
                        elapsed_ms=round((time.perf_counter() - started) * 1000.0, 2),
                        error=f"Admission failed: {_clip(str(exc), 400)}",
                    )
                dag = await asyncio.to_thread(self.stores.get_dag, session_id)
                return HeadlessVerifyResponse(
                    ok=True,
                    admitted=True,
                    trust_level=TrustLevel.T0_KERNEL,
                    stage="done",
                    ident=node.const_name,
                    block_id=node.block_id,
                    mod_name=node.mod_name,
                    pretty_type=node.pretty_type,
                    olean_sha256=node.olean_sha256,
                    axioms=list(node.axioms),
                    direct_deps=list(node.direct_dep_names),
                    verdict=outcome.verdict,
                    statement_alignment=alignment,
                    cache_source="none",
                    lean_toolchain=node.lean_toolchain or DEFAULT_LEAN_TOOLCHAIN,
                    elab_ms=outcome.elab_ms,
                    kernel_ms=outcome.kernel_ms,
                    elapsed_ms=round((time.perf_counter() - started) * 1000.0, 2),
                    dag=dag,
                )

            verdict_axioms = list(outcome.verdict.get("axioms") or [])
            verdict_deps = list(outcome.verdict.get("direct") or outcome.verdict.get("deps") or [])
            return HeadlessVerifyResponse(
                ok=True,
                admitted=False,
                trust_level=TrustLevel.T0_KERNEL,
                stage="done",
                ident=ident,
                pretty_type=outcome.pretty_type,
                olean_sha256=outcome.olean_sha256,
                axioms=[str(a) for a in verdict_axioms],
                direct_deps=[str(d) for d in verdict_deps],
                verdict=outcome.verdict,
                statement_alignment=alignment,
                cache_source="none",
                lean_toolchain=DEFAULT_LEAN_TOOLCHAIN,
                elab_ms=outcome.elab_ms,
                kernel_ms=outcome.kernel_ms,
                elapsed_ms=round((time.perf_counter() - started) * 1000.0, 2),
                dag=None,
            )

        if req.admit and req.session_id:
            async with self._session_locks[req.session_id]:
                return await _run_check()
        return await _run_check()


def turn_llm_ok(turn: _Turn | None) -> bool:
    return turn.llm_ok if turn is not None else True
