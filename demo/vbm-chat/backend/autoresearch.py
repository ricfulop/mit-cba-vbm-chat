"""Self-Driving VBM Autoresearch Engine.

Unites VBM isolated kernel-verified ``.olean`` DAG stores + Lean 4.37.1 + live GigaLean
retrieval with Nonlinearity's Scaling Laws for Autoresearch Agents:
  - Law 1 (Depth): meter effective work ``W`` (newly generated tokens only).
  - Law 2 (Reach): diagnose ``SESSION`` / ``IDEA`` / ``EXECUTION`` stalls and apply
    Clean Refresh, Outside Whole-DAG Review (+ VBM withdrawal), or Escalation.
  - Law 3 (Width): run isolated small sharing teams rotating heterogeneous models
    for zero-audit cross-model ``.olean`` relay, alongside an optional Solo baseline.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
import re
import time
from typing import Any
import uuid

from .config import Settings
from .gigalean import GigaLeanBridgeError
from .llm import ApiKeys, LlmError, LlmUsage, ProviderNotConfiguredError, extract_json_object
from .models import (
    AutopilotChallenge,
    AutopilotContinueRequest,
    AutopilotEventLog,
    AutopilotExplainRequest,
    AutopilotMode,
    AutopilotStartRequest,
    AutopilotStatus,
    AutopilotSubgoal,
    AutopilotTeamSummary,
    AutopilotVerifyMode,
    AutopilotWorkPoint,
    BlockNode,
    DagSnapshot,
    GigaLeanHit,
    HistoryMessage,
    LeverAction,
    ModelId,
    StallFloor,
    SubgoalStatus,
    T4ScreenRequest,
    T4VariableDomain,
    VerifyOutcome,
)
from .orchestrator import (
    LeanState,
    MAX_CODE_CHARS,
    VerifierProtocol,
    _clip,
    _has_single_decl,
    _has_single_theorem,
    amplify_tactic_theorem_code,
    extract_speculative_bridges,
    extract_stuck_goal_via_verifier,
    keyword_query,
    rename_declared,
    v10_telemetry,
)
from .prompts import _LEAN_RULES, _block_lines, _extract_stuck_goal_block, _format_hits_section
from .t4_screener import screen_conjecture_t4
from .store_manager import (
    GlobalCacheConflict,
    SessionStoreManager,
    declared_ident,
    extract_statement,
    strip_comments,
)

Event = tuple[str, dict[str, Any]]
_DONE = object()
_STORED_REF_RE = re.compile(r"(?<![\w.])(Stored\.[A-Za-z0-9_]+)(?![\w.])")
_FAST_BAD_SORRY_RE = re.compile(r"\b(?:sorry|admit)\b")
_FAST_BAD_AXIOM_RE = re.compile(r"(?m)^\s*(?:private\s+|protected\s+)?axiom\b")

_MODEL_DISPLAY = {
    ModelId.NEON: "Gemini 4 Neon",
    ModelId.FABLE: "Claude Fable 5.2",
    ModelId.ASTRA: "GPT-6.3-Astra",
}

_ATTEMPT_SYSTEM_PROMPT = (
    "You are an autonomous Lean 4.37.1 prover inside a Verified Block Model (VBM) autoresearch team. "
    "Output ONE JSON object and nothing else: "
    '{"title": "...", "ident": "Stored.<CamelSlug>", "lean_code": "...", "notes": "one sentence"}'
)

_DECOMPOSE_SYSTEM_PROMPT = (
    "You decompose a mathematical or physics conjecture into a minimal dependency DAG of Lean 4.37.1 "
    "subgoals for parallel proof teams. Output ONE JSON object and nothing else: "
    '{"subgoals": [{"id": "s1", "title": "...", "statement": "...", "depends_on": []}], '
    '"basins": ["strategy A", "strategy B"]}'
)

_REVIEW_SYSTEM_PROMPT = (
    "You are a standalone outside whole-DAG reviewer (no edit-loop history). "
    "Inspect the active verified VBM frontier, dead ends, and GigaLean hits, then propose a structural "
    "pivot, any obsolete/dead-end Stored.* blocks to withdraw, and up to 2 bridge subgoals. "
    "Output ONE JSON object and nothing else: "
    '{"diagnosis": "...", "new_basin": "...", "withdraw_consts": ["Stored...."], '
    '"new_subgoals": [{"id": "b1", "title": "...", "statement": "...", "depends_on": []}]}'
)

_EXPLAIN_SYSTEM_PROMPT = """\
You are a lucid mathematics and formal-verification educator explaining a kernel-verified proof \
produced by a Self-Driving VBM Autoresearch run.
Write crisp Markdown with LaTeX ($...$ inline, $$...$$ display, multi-line derivations inside \
$$\\begin{aligned} ... \\end{aligned}$$). Never put LaTeX inside code fences.

Structure your explanation into exactly four sections:
1. ## Plain-English Intuition & Big Picture
2. ## Step-by-Step Mathematical Proof Walkthrough (cover every active `Stored.*` block in topological order and explain how each lemma enables the next)
3. ## How Self-Driving Found It (summarize stalls, clean refreshes, outside reviews, VBM withdrawals, escalations, and cross-model relays)
4. ## Formal Verification Receipt (list active block count, `scope_sha256`, axioms, and Lean 4.37.1 check status)

Do not invent block names, axioms, or theorems that are not in the prompt."""

MAX_CACHED_RUNS = 32


def _topo_sort_active_blocks(dag: DagSnapshot) -> list[BlockNode]:
    """Sort active DAG blocks topologically so dependencies precede dependents."""
    active = [n for n in dag.nodes if n.status == "active"]
    by_id = {n.block_id: n for n in active}
    indeg: dict[str, int] = {n.block_id: 0 for n in active}
    children: dict[str, list[str]] = {n.block_id: [] for n in active}
    for n in active:
        for dep_id in n.direct_dep_ids:
            if dep_id in by_id:
                children[dep_id].append(n.block_id)
                indeg[n.block_id] += 1
    ready = sorted((n.block_id for n in active if indeg[n.block_id] == 0), key=lambda bid: (by_id[bid].slot, bid))
    ordered: list[BlockNode] = []
    seen: set[str] = set()
    while ready:
        cur = ready.pop(0)
        if cur in seen:
            continue
        seen.add(cur)
        ordered.append(by_id[cur])
        for cid in children[cur]:
            indeg[cid] -= 1
            if indeg[cid] == 0:
                ready.append(cid)
                ready.sort(key=lambda bid: (by_id[bid].slot, bid))
    for n in sorted(active, key=lambda x: (x.slot, x.block_id)):
        if n.block_id not in seen:
            ordered.append(n)
    return ordered


def build_topological_lean_bundle(
    dag: DagSnapshot, *, title: str = "Verified Proof Library", problem: str = "",
) -> str:
    """Emit a single self-contained Lean 4.37.1 file with active blocks in topological order."""
    ordered = _topo_sort_active_blocks(dag)
    axioms = sorted({ax for n in ordered for ax in n.axioms})
    lines = [
        "/-!",
        f"# {title}",
        "",
        f"- Session: `{dag.session_id}`",
        f"- Active T0 blocks: {len(ordered)} (withdrawn: {dag.withdrawn_count})",
        f"- Scope SHA-256: `{dag.scope_sha256 or 'n/a'}`",
        f"- Axioms used: {', '.join(axioms) if axioms else 'none (pure kernel)'}",
    ]
    if problem.strip():
        lines.extend(["", problem.strip()])
    lines.extend(["-/", ""])
    for idx, node in enumerate(ordered, 1):
        deps = ", ".join(node.direct_dep_names) if node.direct_dep_names else "none"
        sha = node.olean_sha256[:12] if node.olean_sha256 else "n/a"
        kms = f"{node.kernel_ms:.1f} ms" if node.kernel_ms is not None else "n/a"
        lines.append(
            f"-- Block {idx}: {node.const_name} | model: {node.proved_by_model or 'kernel'} "
            f"| deps: {deps} | olean: {sha} | kernel: {kms}"
        )
        code = (node.lean_code or "").strip()
        if code:
            lines.append(code)
        elif node.statement:
            lines.append(f"-- {node.statement}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


# ------------------------------------------------------------------ bound extractors
def _collapse(text: str) -> str:
    return " ".join(str(text or "").split())


def extract_henon_bound(pretty_type: str) -> float | None:
    """Anti-cheat extractor for the Hénon escape radius R from Lean's pretty_type."""
    s = _collapse(pretty_type)
    if not s or "False" in s:
        return None
    if not re.search(r"b\.natAbs\s*(?:≤|<=)\s*4\b", s):
        return None
    if not re.search(r"c\.natAbs\s*(?:≤|<=)\s*12\b", s):
        return None
    if not re.search(r"y\.natAbs\s*(?:≤|<=)\s*x\.natAbs\b", s):
        return None
    has_conclusion = bool(
        re.search(r"x\.natAbs\s*<\s*\(\s*x\s*\*\s*x\s*\+\s*c\s*-\s*b\s*\*\s*y\s*\)\.natAbs", s)
        or re.search(r"\(\s*x\s*\*\s*x\s*\+\s*c\s*-\s*b\s*\*\s*y\s*\)\.natAbs\s*>\s*x\.natAbs", s)
    )
    if not has_conclusion:
        return None
    m_lt = re.search(r"\b(\d+)\s*<\s*x\.natAbs\b", s)
    if m_lt:
        r = int(m_lt.group(1))
        return float(r) if r >= 0 else None
    m_gt = re.search(r"x\.natAbs\s*>\s*(\d+)\b", s)
    if m_gt:
        r = int(m_gt.group(1))
        return float(r) if r >= 0 else None
    m_le = re.search(r"\b(\d+)\s*(?:≤|<=)\s*x\.natAbs\b", s)
    if m_le:
        r = int(m_le.group(1)) - 1
        return float(r) if r >= 0 else None
    return None


def extract_lyapunov_bound(pretty_type: str) -> float | None:
    """Anti-cheat extractor for the Lyapunov settling horizon T* from Lean's pretty_type."""
    s = _collapse(pretty_type)
    if not s or "False" in s:
        return None
    if not re.search(r"V\s+0\s*(?:≤|<=)\s*64\b", s):
        return None
    if not re.search(r"2\s*\*\s*V\s*\(\s*([A-Za-z_]\w*)\s*\+\s*1\s*\)\s*(?:≤|<=)\s*V\s*\1\b", s):
        return None
    m_end = re.search(r"\bV\s+(\d+)\s*=\s*0\s*$", s)
    if not m_end:
        return None
    t = int(m_end.group(1))
    return float(t) if t >= 0 else None


_BOUND_EXTRACTORS = {
    "henon-radius": extract_henon_bound,
    "lyapunov-horizon": extract_lyapunov_bound,
}


# ------------------------------------------------------------------ challenges
def _challenge_henon() -> AutopilotChallenge:
    return AutopilotChallenge(
        id="henon-radius",
        category="Dynamics · Quantitative Bound L",
        title="Hénon Escape Radius",
        subtitle="Tighten certified escape radius R from 20 down to optimal R* = 6",
        problem=(
            "For the Hénon map (x, y) ↦ (x² + c − b·y, x) over Int with |b| ≤ 4 and |c| ≤ 12, "
            "certify the sharpest integer escape radius R such that |x| > R and |y| ≤ |x| imply "
            "|x₁| > |x|. Exact floor is R* = 6 (7·(7−5) = 14 > 12; R = 5 fails at x=6, b=4, c=−12)."
        ),
        goal_kind="bound_tighten",
        metric_label="Escape radius R (lower is sharper)",
        metric_direction="lower",
        initial_metric=20.0,
        target_metric=6.0,
        needs_mathlib=False,
        recommended_teams=2,
        recommended_rounds=6,
        seed_subgoals=[
            AutopilotSubgoal(
                id="s1",
                title="Initial escape bound (R ≤ 20)",
                statement="Prove ∀ (b c x y : Int), b.natAbs ≤ 4 → c.natAbs ≤ 12 → 20 < x.natAbs → y.natAbs ≤ x.natAbs → x.natAbs < (x * x + c - b * y).natAbs.",
                target_ident="Stored.Henon_EscapeR20",
            ),
            AutopilotSubgoal(
                id="s2",
                title="Tighter escape bound (R ≤ 12)",
                statement="Reuse remainder bound to prove escape for 12 < x.natAbs.",
                target_ident="Stored.Henon_EscapeR12",
                depends_on=["s1"],
            ),
            AutopilotSubgoal(
                id="s3",
                title="Optimal escape radius (R* = 6)",
                statement="Prove escape for 6 < x.natAbs (sharpest integer bound).",
                target_ident="Stored.Henon_EscapeR6",
                depends_on=["s2"],
            ),
        ],
    )


def _challenge_lyapunov() -> AutopilotChallenge:
    return AutopilotChallenge(
        id="lyapunov-horizon",
        category="Math Physics · Settling Horizon L",
        title="Lyapunov Settling Horizon",
        subtitle="Tighten finite-time settling bound T from 64 steps down to exact T* = 7",
        problem=(
            "Given a discrete energy functional V : Nat → Nat with V(0) ≤ 64 and geometric "
            "contraction ∀ k, 2·V(k+1) ≤ V(k), certify the shortest horizon T* such that "
            "V(T*) = 0. Exact optimal floor is T* = 7 (since 2⁷·V(7) ≤ 64; T = 6 fails for V(k)=2⁶⁻ᵏ)."
        ),
        goal_kind="bound_tighten",
        metric_label="Settling time T* (lower is sharper)",
        metric_direction="lower",
        initial_metric=64.0,
        target_metric=7.0,
        needs_mathlib=False,
        recommended_teams=2,
        recommended_rounds=6,
        seed_subgoals=[
            AutopilotSubgoal(
                id="s1",
                title="Monotone decay & coarse horizon (T ≤ 32)",
                statement="Prove V(n+d) ≤ V(n) and V(32) = 0 under V 0 ≤ 64 and ∀ k, 2 * V (k + 1) ≤ V k.",
                target_ident="Stored.Lyap_Settle32",
            ),
            AutopilotSubgoal(
                id="s2",
                title="Intermediate horizon (T ≤ 10)",
                statement="Prove V(10) = 0 from contraction step bounds.",
                target_ident="Stored.Lyap_Settle10",
                depends_on=["s1"],
            ),
            AutopilotSubgoal(
                id="s3",
                title="Optimal settling horizon (T* = 7)",
                statement="Prove 2^n * V n ≤ V 0 and deduce V(7) = 0.",
                target_ident="Stored.Lyap_Settle7",
                depends_on=["s2"],
            ),
        ],
    )


def _challenge_nicomachus() -> AutopilotChallenge:
    return AutopilotChallenge(
        id="nicomachus-tower",
        category="Pure Math · Multi-Lemma Proof DAG",
        title="Nicomachus Sum of Cubes",
        subtitle="Decompose and prove 4·Σk³ = (2·Σk)² via cross-model .olean relay",
        problem=(
            "Prove Nicomachus's theorem in Lean 4.37.1 Core (Init): "
            "4 * (Nat.rec 0 (fun k acc => acc + (k + 1)^3) n) = "
            "(2 * (Nat.rec 0 (fun k acc => acc + (k + 1)) n))^2 "
            "by composing triangular sum, algebraic step identity, and cube sum."
        ),
        goal_kind="proof_dag",
        metric_label="Verified Subgoals",
        metric_direction="higher",
        initial_metric=0.0,
        target_metric=4.0,
        needs_mathlib=False,
        recommended_teams=2,
        recommended_rounds=6,
        seed_subgoals=[
            AutopilotSubgoal(
                id="s1",
                title="Triangular sum doubled",
                statement="2 * (Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (k + 1)) n) = n * (n + 1)",
                target_ident="Stored.Nico_TriDouble",
            ),
            AutopilotSubgoal(
                id="s2",
                title="Algebraic inductive step",
                statement="(k * (k + 1)) * (k * (k + 1)) + 4 * ((k + 1) * (k + 1) * (k + 1)) = ((k + 1) * (k + 2)) * ((k + 1) * (k + 2))",
                target_ident="Stored.Nico_StepAlg",
            ),
            AutopilotSubgoal(
                id="s3",
                title="Sum of cubes closed form",
                statement="4 * (Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (k + 1) * (k + 1) * (k + 1)) n) = (n * (n + 1)) * (n * (n + 1))",
                target_ident="Stored.Nico_CubeSum",
                depends_on=["s2"],
            ),
            AutopilotSubgoal(
                id="s4",
                title="Nicomachus identity (main)",
                statement="4 * (sum of cubes) = (2 * (sum of naturals)) * (2 * (sum of naturals))",
                target_ident="Stored.Nico_Main",
                depends_on=["s1", "s3"],
            ),
        ],
    )


def _challenge_custom() -> AutopilotChallenge:
    return AutopilotChallenge(
        id="custom",
        category="Open Problem · Custom Conjecture",
        title="Custom Problem",
        subtitle="Enter any math or physics conjecture for live multi-team proof search",
        problem="",
        goal_kind="proof_dag",
        metric_label="Verified Subgoals",
        metric_direction="higher",
        initial_metric=0.0,
        target_metric=3.0,
        needs_mathlib=False,
        recommended_teams=2,
        recommended_rounds=6,
        seed_subgoals=[],
    )


AUTOPILOT_CHALLENGES: dict[str, AutopilotChallenge] = {
    c.id: c
    for c in (
        _challenge_henon(),
        _challenge_lyapunov(),
        _challenge_nicomachus(),
        _challenge_custom(),
    )
}


def list_challenges() -> list[AutopilotChallenge]:
    return [c.model_copy(deep=True) for c in AUTOPILOT_CHALLENGES.values()]


# ------------------------------------------------------------------ Lean 4.37.1 Core snippets
def _henon_direct_code(ident: str, r: int, mult: int) -> str:
    return f"""theorem {ident} (b c x y : Int)
    (hb : b.natAbs ≤ 4) (hc : c.natAbs ≤ 12) (hx : {r} < x.natAbs) (hxy : y.natAbs ≤ x.natAbs) :
    x.natAbs < (x * x + c - b * y).natAbs := by
  have hsq : (x * x).natAbs = x.natAbs * x.natAbs := Int.natAbs_mul x x
  have hby : (b * y).natAbs ≤ 4 * x.natAbs := by
    rw [Int.natAbs_mul]
    exact Nat.le_trans (Nat.mul_le_mul_left b.natAbs hxy) (Nat.mul_le_mul_right x.natAbs hb)
  have hsub := Int.natAbs_sub_le c (b * y)
  have htri := Int.natAbs_sub_le (x * x + c - b * y) (c - b * y)
  have heq : (x * x + c - b * y) - (c - b * y) = x * x := by omega
  rw [heq, hsq] at htri
  have hmul : {mult} * x.natAbs ≤ x.natAbs * x.natAbs := Nat.mul_le_mul_right x.natAbs (by omega)
  omega"""


def _henon_via_code(ident: str, r: int, rem_name: str, quad_name: str) -> str:
    return f"""theorem {ident} (b c x y : Int)
    (hb : b.natAbs ≤ 4) (hc : c.natAbs ≤ 12) (hx : {r} < x.natAbs) (hxy : y.natAbs ≤ x.natAbs) :
    x.natAbs < (x * x + c - b * y).natAbs := by
  have hrem := {rem_name} b c x y hb hc hxy
  have hq := {quad_name} x.natAbs (by omega)
  omega"""


_HENON_REM_BOUND = """theorem Stored.Henon_RemBound (b c x y : Int)
    (hb : b.natAbs ≤ 4) (hc : c.natAbs ≤ 12) (hxy : y.natAbs ≤ x.natAbs) :
    x.natAbs * x.natAbs ≤ (x * x + c - b * y).natAbs + 12 + 4 * x.natAbs := by
  have hsq : (x * x).natAbs = x.natAbs * x.natAbs := Int.natAbs_mul x x
  have hby : (b * y).natAbs ≤ 4 * x.natAbs := by
    rw [Int.natAbs_mul]
    exact Nat.le_trans (Nat.mul_le_mul_left b.natAbs hxy) (Nat.mul_le_mul_right x.natAbs hb)
  have hrem : (c - b * y).natAbs ≤ 12 + 4 * x.natAbs := by
    have hsub := Int.natAbs_sub_le c (b * y)
    omega
  have htri : x.natAbs * x.natAbs ≤ (x * x + c - b * y).natAbs + (c - b * y).natAbs := by
    have h := Int.natAbs_sub_le (x * x + c - b * y) (c - b * y)
    have heq : (x * x + c - b * y) - (c - b * y) = x * x := by omega
    rw [heq, hsq] at h
    exact h
  omega"""

_HENON_LOOSE_LINEAR = """theorem Stored.Henon_LooseLinear (n : Nat) (h : 21 ≤ n) :
    5 * n + 12 < n * n := by
  have h1 : 21 * n ≤ n * n := Nat.mul_le_mul_right n h
  omega"""

_HENON_QUAD_FACTOR_6 = """theorem Stored.Henon_QuadFactor6 (n : Nat) (h : 7 ≤ n) :
    5 * n + 12 < n * n := by
  have h1 : 7 * n ≤ n * n := Nat.mul_le_mul_right n h
  omega"""

_HENON_R12_VIA_REM = """theorem Stored.Henon_EscapeR12 (b c x y : Int)
    (hb : b.natAbs ≤ 4) (hc : c.natAbs ≤ 12) (hx : 12 < x.natAbs) (hxy : y.natAbs ≤ x.natAbs) :
    x.natAbs < (x * x + c - b * y).natAbs := by
  have hrem := Stored.Henon_RemBound b c x y hb hc hxy
  have hmul : 13 * x.natAbs ≤ x.natAbs * x.natAbs := Nat.mul_le_mul_right x.natAbs (by omega)
  omega"""

_HENON_R10_FAIL = """theorem Stored.Henon_EscapeR10 (b c x y : Int)
    (hb : b.natAbs ≤ 4) (hc : c.natAbs ≤ 12) (hx : 10 < x.natAbs) (hxy : y.natAbs ≤ x.natAbs) :
    x.natAbs < (x * x + c - b * y).natAbs := by
  have hrem := Stored.Henon_RemBound b c x y hb hc hxy
  omega"""

_HENON_R8_LINEAR_FAIL = """theorem Stored.Henon_EscapeR8 (b c x y : Int)
    (hb : b.natAbs ≤ 4) (hc : c.natAbs ≤ 12) (hx : 8 < x.natAbs) (hxy : y.natAbs ≤ x.natAbs) :
    x.natAbs < (x * x + c - b * y).natAbs := by
  have hrem := Stored.Henon_RemBound b c x y hb hc hxy
  have hq := Stored.Henon_LooseLinear x.natAbs (by omega)
  omega"""

_HENON_R7_LINEAR_FAIL = """theorem Stored.Henon_EscapeR7 (b c x y : Int)
    (hb : b.natAbs ≤ 4) (hc : c.natAbs ≤ 12) (hx : 7 < x.natAbs) (hxy : y.natAbs ≤ x.natAbs) :
    x.natAbs < (x * x + c - b * y).natAbs := by
  have hrem := Stored.Henon_RemBound b c x y hb hc hxy
  have hq := Stored.Henon_LooseLinear x.natAbs (by omega)
  omega"""

_LYAP_MONO = """theorem Stored.Lyap_Mono (V : Nat → Nat)
    (hstep : ∀ k, 2 * V (k + 1) ≤ V k) (n d : Nat) :
    V (n + d) ≤ V n := by
  induction d with
  | zero => simp
  | succ k ih =>
    have hs := hstep (n + k)
    change V (n + k + 1) ≤ V n
    omega"""

_LYAP_DROP2 = """theorem Stored.Lyap_Drop2 (V : Nat → Nat)
    (hstep : ∀ k, 2 * V (k + 1) ≤ V k) (k : Nat) :
    4 * V (k + 2) ≤ V k := by
  have h1 := hstep k
  have h2 : 2 * V (k + 2) ≤ V (k + 1) := by
    have h := hstep (k + 1)
    rw [show k + 1 + 1 = k + 2 from rfl] at h
    exact h
  omega"""

_LYAP_SETTLE8_DROP2 = """theorem Stored.Lyap_Settle8_Drop2 (V : Nat → Nat)
    (h0 : V 0 ≤ 64) (hstep : ∀ k, 2 * V (k + 1) ≤ V k) :
    V 8 = 0 := by
  have h2 : 4 * V 2 ≤ V 0 := Stored.Lyap_Drop2 V hstep 0
  have h4 : 4 * V 4 ≤ V 2 := Stored.Lyap_Drop2 V hstep 2
  have h6 : 4 * V 6 ≤ V 4 := Stored.Lyap_Drop2 V hstep 4
  have h8 : 4 * V 8 ≤ V 6 := Stored.Lyap_Drop2 V hstep 6
  omega"""


def _lyap_via_mono(ident: str, t: int) -> str:
    return f"""theorem {ident} (V : Nat → Nat)
    (h0 : V 0 ≤ 64) (hstep : ∀ k, 2 * V (k + 1) ≤ V k) :
    V {t} = 0 := by
  have h8 := Stored.Lyap_Settle8_Drop2 V h0 hstep
  have hm : V {t} ≤ V 8 := Stored.Lyap_Mono V hstep 8 {t - 8}
  omega"""


_LYAP_GEOM_BOUND = """theorem Stored.Lyap_GeomBound (V : Nat → Nat)
    (hstep : ∀ k, 2 * V (k + 1) ≤ V k) (n : Nat) :
    2 ^ n * V n ≤ V 0 := by
  induction n with
  | zero => simp
  | succ k ih =>
    have hs := hstep k
    have hmul : 2 ^ k * (2 * V (k + 1)) ≤ 2 ^ k * V k := Nat.mul_le_mul_left (2 ^ k) hs
    have hpow : 2 ^ (k + 1) * V (k + 1) = 2 ^ k * (2 * V (k + 1)) := by
      rw [Nat.pow_succ, Nat.mul_assoc]
    rw [hpow]
    exact Nat.le_trans hmul ih"""

_LYAP_SETTLE6_FAIL = """theorem Stored.Lyap_Settle6 (V : Nat → Nat)
    (h0 : V 0 ≤ 64) (hstep : ∀ k, 2 * V (k + 1) ≤ V k) :
    V 6 = 0 := by
  have hg := Stored.Lyap_GeomBound V hstep 6
  have hpow : (2 : Nat) ^ 6 = 64 := by decide
  rw [hpow] at hg
  omega"""

_LYAP_SETTLE7 = """theorem Stored.Lyap_Settle7 (V : Nat → Nat)
    (h0 : V 0 ≤ 64) (hstep : ∀ k, 2 * V (k + 1) ≤ V k) :
    V 7 = 0 := by
  have hg := Stored.Lyap_GeomBound V hstep 7
  have hpow : (2 : Nat) ^ 7 = 128 := by decide
  rw [hpow] at hg
  omega"""

_NICO_TRI_DOUBLE = """theorem Stored.Nico_TriDouble (n : Nat) :
    2 * (Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (k + 1)) n) = n * (n + 1) := by
  induction n with
  | zero => rfl
  | succ k ih =>
    change 2 * (Nat.rec (motive := fun _ => Nat) 0 (fun j acc => acc + (j + 1)) k + (k + 1)) = (k + 1) * (k + 2)
    rw [Nat.mul_add, ih]
    have h2 : k * (k + 1) + 2 * (k + 1) = (k + 2) * (k + 1) := (Nat.add_mul k 2 (k + 1)).symm
    rw [h2, Nat.mul_comm]"""

_NICO_WRONG_SCALE = """theorem Stored.Nico_WrongScale (n : Nat) :
    n * (n + 1) / 2 ≤ n * (n + 1) := Nat.div_le_self _ _"""

_NICO_CUBE_FAIL = """theorem Stored.Nico_CubeSum (n : Nat) :
    4 * (Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (k + 1) * (k + 1) * (k + 1)) n) =
    (n * (n + 1)) * (n * (n + 1)) := by
  have _ := Stored.Nico_WrongScale n
  omega"""

_NICO_CUBE_SOLO_FAIL = """theorem Stored.Nico_CubeSum (n : Nat) :
    4 * (Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (k + 1) * (k + 1) * (k + 1)) n) =
    (n * (n + 1)) * (n * (n + 1)) := by
  omega"""

_NICO_STEP_ALG = """theorem Stored.Nico_StepAlg (k : Nat) :
    (k * (k + 1)) * (k * (k + 1)) + 4 * ((k + 1) * (k + 1) * (k + 1)) =
    ((k + 1) * (k + 2)) * ((k + 1) * (k + 2)) := by
  have hL : (k * (k + 1)) * (k * (k + 1)) = k * k * ((k + 1) * (k + 1)) := by
    rw [Nat.mul_assoc, Nat.mul_left_comm (k + 1) k (k + 1), ← Nat.mul_assoc]
  have hC : 4 * ((k + 1) * (k + 1) * (k + 1)) = (4 * k + 4) * ((k + 1) * (k + 1)) := by
    rw [Nat.mul_assoc (k + 1) (k + 1) (k + 1), ← Nat.mul_assoc 4 (k + 1)]
    have h4 : 4 * (k + 1) = 4 * k + 4 := by omega
    rw [h4]
  have hR : ((k + 1) * (k + 2)) * ((k + 1) * (k + 2)) = (k + 2) * (k + 2) * ((k + 1) * (k + 1)) := by
    rw [Nat.mul_comm (k + 1) (k + 2), Nat.mul_assoc, Nat.mul_left_comm (k + 1) (k + 2) (k + 1), ← Nat.mul_assoc]
  have hsq : k * k + (4 * k + 4) = (k + 2) * (k + 2) := by
    rw [Nat.add_mul, Nat.mul_add, Nat.mul_add]
    omega
  rw [hL, hC, hR, ← Nat.add_mul, hsq]"""

_NICO_CUBE_SUM = """theorem Stored.Nico_CubeSum (n : Nat) :
    4 * (Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (k + 1) * (k + 1) * (k + 1)) n) =
    (n * (n + 1)) * (n * (n + 1)) := by
  induction n with
  | zero => rfl
  | succ k ih =>
    change 4 * (Nat.rec (motive := fun _ => Nat) 0 (fun j acc => acc + (j + 1) * (j + 1) * (j + 1)) k + (k + 1) * (k + 1) * (k + 1)) =
      ((k + 1) * (k + 2)) * ((k + 1) * (k + 2))
    rw [Nat.mul_add, ih]
    exact Stored.Nico_StepAlg k"""

_NICO_MAIN = """theorem Stored.Nico_Main (n : Nat) :
    4 * (Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (k + 1) * (k + 1) * (k + 1)) n) =
    (2 * (Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (k + 1)) n)) *
    (2 * (Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (k + 1)) n)) := by
  rw [Stored.Nico_TriDouble n, Stored.Nico_CubeSum n]"""


# ------------------------------------------------------------------ scripted kernel demo steps
@dataclass(frozen=True)
class _DemoAction:
    round_num: int
    kind: str  # "prove" | "fail" | "refresh" | "review" | "escalate" | "withdraw"
    model_idx: int
    title: str
    detail: str = ""
    ident: str = ""
    lean_code: str = ""
    w_tokens: int = 380
    in_tokens: int = 1800
    subgoal_id: str = ""
    stall_floor: StallFloor = StallFloor.NONE
    new_basin: str = ""
    withdraw_const: str = ""
    add_subgoal: AutopilotSubgoal | None = None


def _build_kernel_demo_plan(
    challenge_id: str, team_idx: int, is_solo: bool,
) -> tuple[str, list[_DemoAction]]:
    if challenge_id == "henon-radius":
        if is_solo:
            return "Monolithic linear omega search", [
                _DemoAction(1, "prove", 0, "Initial bound R = 20", "Direct expansion over Int",
                            "Stored.Henon_EscapeR20", _henon_direct_code("Stored.Henon_EscapeR20", 20, 21),
                            w_tokens=520, in_tokens=3200, subgoal_id="s1"),
                _DemoAction(2, "prove", 0, "Tighter bound R = 14", "Linear factor 15x ≤ x²",
                            "Stored.Henon_EscapeR14", _henon_direct_code("Stored.Henon_EscapeR14", 14, 15),
                            w_tokens=430, in_tokens=6900),
                _DemoAction(3, "fail", 0, "Attempt R = 10 (linear)", "No quadratic factoring lemma",
                            "Stored.Henon_EscapeR10", _henon_direct_code("Stored.Henon_EscapeR10", 10, 11).replace(
                                "  have hmul : 11 * x.natAbs ≤ x.natAbs * x.natAbs := Nat.mul_le_mul_right x.natAbs (by omega)\n", ""),
                            w_tokens=210, in_tokens=11400, stall_floor=StallFloor.SESSION),
                _DemoAction(4, "fail", 0, "Attempt R = 5 (unprovable)", "Counterexample: x=6, b=4, c=−12 ⇒ x₁=0",
                            "Stored.Henon_EscapeR5", _henon_direct_code("Stored.Henon_EscapeR5", 5, 6),
                            w_tokens=110, in_tokens=15800, stall_floor=StallFloor.SESSION),
            ]
        if team_idx == 0:
            return "Quadratic Factoring Basin", [
                _DemoAction(1, "prove", 0, "Remainder triangle bound", "Shared core lemma |x|² ≤ |x₁| + 12 + 4|x|",
                            "Stored.Henon_RemBound", _HENON_REM_BOUND, w_tokens=420, in_tokens=2100),
                _DemoAction(1, "prove", 0, "Loose linear helper (n ≥ 21)", "Temporary scaffold to unblock R = 20",
                            "Stored.Henon_LooseLinear", _HENON_LOOSE_LINEAR, w_tokens=240, in_tokens=2400),
                _DemoAction(1, "prove", 0, "Certified bound R = 20", "Composes RemBound + LooseLinear",
                            "Stored.Henon_EscapeR20",
                            _henon_via_code("Stored.Henon_EscapeR20", 20, "Stored.Henon_RemBound", "Stored.Henon_LooseLinear"),
                            w_tokens=310, in_tokens=2800, subgoal_id="s1"),
                _DemoAction(2, "prove", 1, "Certified bound R = 12", "Cross-model relay reuses RemBound .olean",
                            "Stored.Henon_EscapeR12", _HENON_R12_VIA_REM, w_tokens=360, in_tokens=3100, subgoal_id="s2"),
                _DemoAction(3, "fail", 2, "Attempt R = 5 (impossible)", "False target hits real Lean elab failure",
                            "Stored.Henon_EscapeR5", _henon_direct_code("Stored.Henon_EscapeR5", 5, 6),
                            w_tokens=260, in_tokens=6200),
                _DemoAction(3, "fail", 2, "Attempt R = 8 via LooseLinear", "Wrong prerequisite n ≥ 21 breaks omega",
                            "Stored.Henon_EscapeR8", _HENON_R8_LINEAR_FAIL,
                            w_tokens=190, in_tokens=9400, stall_floor=StallFloor.SESSION),
                _DemoAction(3, "refresh", 2, "Clean Context Refresh",
                            "Discarded worn edit chat (no /compact); reseeded from active Stored.* frontier + dead-end log.",
                            w_tokens=0, in_tokens=0, stall_floor=StallFloor.SESSION),
                _DemoAction(4, "fail", 0, "Still anchored on LooseLinear (R = 7)", "Repeated linear-scaffold failure triggers Idea floor",
                            "Stored.Henon_EscapeR7", _HENON_R7_LINEAR_FAIL,
                            w_tokens=240, in_tokens=2900, stall_floor=StallFloor.IDEA),
                _DemoAction(4, "review", 0, "Outside Whole-DAG Review",
                            "Stateless reviewer identifies LooseLinear (n ≥ 21) as dead anchor; withdraws obsolete cone and inserts quadratic factoring bridge (n ≥ 7).",
                            w_tokens=340, in_tokens=2200, stall_floor=StallFloor.IDEA,
                            new_basin="Optimal Quadratic Bridge (n ≥ 7)",
                            withdraw_const="Stored.Henon_LooseLinear",
                            add_subgoal=AutopilotSubgoal(
                                id="b1",
                                title="Quadratic factoring bridge (n ≥ 7)",
                                statement="∀ (n : Nat), 7 ≤ n → 5 * n + 12 < n * n",
                                target_ident="Stored.Henon_QuadFactor6",
                            )),
                _DemoAction(5, "prove", 1, "Quadratic factoring bridge (n ≥ 7)", "7n ≤ n² closes 5n + 12 < n²",
                            "Stored.Henon_QuadFactor6", _HENON_QUAD_FACTOR_6,
                            w_tokens=290, in_tokens=2300, subgoal_id="b1"),
                _DemoAction(6, "escalate", 2, "Execution Escalation",
                            "Selected strongest prover + verified .olean deps {Henon_RemBound, Henon_QuadFactor6}.",
                            w_tokens=0, in_tokens=0, stall_floor=StallFloor.EXECUTION),
                _DemoAction(6, "prove", 2, "Optimal escape radius R* = 6", "Cross-model relay solves exact floor",
                            "Stored.Henon_EscapeR6",
                            _henon_via_code("Stored.Henon_EscapeR6", 6, "Stored.Henon_RemBound", "Stored.Henon_QuadFactor6"),
                            w_tokens=330, in_tokens=2600, subgoal_id="s3"),
            ]
        if team_idx == 1:
            return "Direct Margin Basin", [
                _DemoAction(1, "prove", 1, "Direct bound R = 18", "Independent basin skips LooseLinear",
                            "Stored.Henon_Margin18", _henon_direct_code("Stored.Henon_Margin18", 18, 19),
                            w_tokens=440, in_tokens=2200, subgoal_id="s1"),
                _DemoAction(2, "prove", 2, "Direct bound R = 10", "Tightens margin multiplier to 11",
                            "Stored.Henon_Margin10", _henon_direct_code("Stored.Henon_Margin10", 10, 11),
                            w_tokens=390, in_tokens=2400, subgoal_id="s2"),
                _DemoAction(3, "fail", 0, "Attempt R = 10 without mul hint", "Lean elab rejects missing Nat.mul_le_mul_right",
                            "Stored.Henon_MarginFail", _henon_direct_code("Stored.Henon_MarginFail", 10, 11).replace(
                                "  have hmul : 11 * x.natAbs ≤ x.natAbs * x.natAbs := Nat.mul_le_mul_right x.natAbs (by omega)\n", ""),
                            w_tokens=250, in_tokens=4800, stall_floor=StallFloor.EXECUTION),
                _DemoAction(3, "prove", 0, "Direct bound R = 8", "Restores margin multiplier = 9",
                            "Stored.Henon_Margin8", _henon_direct_code("Stored.Henon_Margin8", 8, 9),
                            w_tokens=380, in_tokens=2600),
                _DemoAction(4, "prove", 1, "Optimal escape radius R* = 6", "Independent basin reaches exact R* = 6",
                            "Stored.Henon_Margin6", _henon_direct_code("Stored.Henon_Margin6", 6, 7),
                            w_tokens=350, in_tokens=2500, subgoal_id="s3"),
            ]
        r_mid = 16 if team_idx == 2 else 11
        r_low = 9 if team_idx == 2 else 7
        return f"Multiplier Sweep Basin #{team_idx + 1}", [
            _DemoAction(1, "prove", team_idx % 3, f"Bound R = {r_mid}", "Direct multiplier sweep",
                        f"Stored.Henon_Margin{r_mid}", _henon_direct_code(f"Stored.Henon_Margin{r_mid}", r_mid, r_mid + 1),
                        w_tokens=460, in_tokens=2500, subgoal_id="s1"),
            _DemoAction(2, "prove", (team_idx + 1) % 3, f"Bound R = {r_low}", "Refined sweep step",
                        f"Stored.Henon_Margin{r_low}", _henon_direct_code(f"Stored.Henon_Margin{r_low}", r_low, r_low + 1),
                        w_tokens=410, in_tokens=2700, subgoal_id="s2"),
            _DemoAction(3, "refresh", (team_idx + 2) % 3, "Clean Context Refresh",
                        "Cleared scratchpad before final exact bound push.",
                        w_tokens=0, in_tokens=0, stall_floor=StallFloor.SESSION),
            _DemoAction(4, "prove", (team_idx + 2) % 3, "Optimal escape radius R* = 6", "Matches exact floor R* = 6",
                        "Stored.Henon_Margin6", _henon_direct_code("Stored.Henon_Margin6", 6, 7),
                        w_tokens=390, in_tokens=2600, subgoal_id="s3"),
        ]

    if challenge_id == "lyapunov-horizon":
        if is_solo:
            return "Two-step unrolling (no induction)", [
                _DemoAction(1, "prove", 0, "Monotonicity lemma", "V(n+d) ≤ V(n)",
                            "Stored.Lyap_Mono", _LYAP_MONO, w_tokens=380, in_tokens=2400),
                _DemoAction(1, "prove", 0, "2-step drop helper", "4·V(k+2) ≤ V(k)",
                            "Stored.Lyap_Drop2", _LYAP_DROP2, w_tokens=290, in_tokens=3900),
                _DemoAction(1, "prove", 0, "Base settling T = 8", "Unrolls Drop2 four times (V(8) = 0)",
                            "Stored.Lyap_Settle8_Drop2", _LYAP_SETTLE8_DROP2, w_tokens=320, in_tokens=5600),
                _DemoAction(2, "prove", 0, "Monotonicity T = 64", "Follows from V(8) = 0 via Mono",
                            "Stored.Lyap_Settle64", _lyap_via_mono("Stored.Lyap_Settle64", 64),
                            w_tokens=280, in_tokens=8200),
                _DemoAction(3, "prove", 0, "Monotonicity T = 32", "Still stuck at T = 8 ceiling without 2ⁿ lemma",
                            "Stored.Lyap_Settle32", _lyap_via_mono("Stored.Lyap_Settle32", 32),
                            w_tokens=230, in_tokens=11800, subgoal_id="s1"),
                _DemoAction(4, "fail", 0, "Attempt T = 6 (impossible)", "False: V(k) = 2⁶⁻ᵏ has V(6) = 1 > 0",
                            "Stored.Lyap_Settle6", _LYAP_SETTLE6_FAIL,
                            w_tokens=120, in_tokens=15900, stall_floor=StallFloor.SESSION),
            ]
        if team_idx == 0:
            return "Geometric Induction Basin", [
                _DemoAction(1, "prove", 0, "Monotonicity lemma", "V(n+d) ≤ V(n)",
                            "Stored.Lyap_Mono", _LYAP_MONO, w_tokens=340, in_tokens=2000),
                _DemoAction(1, "prove", 0, "2-step drop helper", "Temporary unrolled bound 4·V(k+2) ≤ V(k)",
                            "Stored.Lyap_Drop2", _LYAP_DROP2, w_tokens=250, in_tokens=2200),
                _DemoAction(1, "prove", 0, "Base settling T = 8", "Composes Drop2 four times",
                            "Stored.Lyap_Settle8_Drop2", _LYAP_SETTLE8_DROP2, w_tokens=280, in_tokens=2500),
                _DemoAction(1, "prove", 0, "Horizon T = 32", "Composes Settle8 + Mono",
                            "Stored.Lyap_Settle32", _lyap_via_mono("Stored.Lyap_Settle32", 32),
                            w_tokens=240, in_tokens=2600, subgoal_id="s1"),
                _DemoAction(2, "prove", 1, "Horizon T = 10", "Cross-model relay reuses Settle8 + Mono",
                            "Stored.Lyap_Settle10", _lyap_via_mono("Stored.Lyap_Settle10", 10),
                            w_tokens=260, in_tokens=2700, subgoal_id="s2"),
                _DemoAction(3, "fail", 2, "Attempt T = 6 (impossible)", "False target hits Lean elab failure",
                            "Stored.Lyap_Settle6", _LYAP_SETTLE6_FAIL,
                            w_tokens=210, in_tokens=5100),
                _DemoAction(3, "fail", 2, "Attempt T = 7 without 2ⁿ bound", "Missing exponential contraction lemma",
                            "Stored.Lyap_Settle7", _LYAP_SETTLE7,
                            w_tokens=180, in_tokens=7900, stall_floor=StallFloor.SESSION),
                _DemoAction(3, "refresh", 2, "Clean Context Refresh",
                            "Dropped worn scratchpad; reseeded from active Stored.* frontier.",
                            w_tokens=0, in_tokens=0, stall_floor=StallFloor.SESSION),
                _DemoAction(4, "review", 0, "Outside Whole-DAG Review",
                            "Retires coarse unrolled Drop2 cone and inserts general induction lemma Stored.Lyap_GeomBound (2ⁿ·V(n) ≤ V(0)).",
                            w_tokens=320, in_tokens=2100, stall_floor=StallFloor.IDEA,
                            new_basin="Exact Exponential Decay (2ⁿ·V(n) ≤ V(0))",
                            withdraw_const="Stored.Lyap_Drop2",
                            add_subgoal=AutopilotSubgoal(
                                id="b1",
                                title="Geometric decay invariant (2ⁿ)",
                                statement="∀ n, 2 ^ n * V n ≤ V 0",
                                target_ident="Stored.Lyap_GeomBound",
                            )),
                _DemoAction(5, "prove", 1, "Geometric decay invariant", "Induction on n closes 2ⁿ·V(n) ≤ V(0)",
                            "Stored.Lyap_GeomBound", _LYAP_GEOM_BOUND,
                            w_tokens=310, in_tokens=2200, subgoal_id="b1"),
                _DemoAction(6, "prove", 2, "Optimal settling horizon T* = 7", "Cross-model relay applies 2⁷ = 128 > 64",
                            "Stored.Lyap_Settle7", _LYAP_SETTLE7,
                            w_tokens=270, in_tokens=2300, subgoal_id="s3"),
            ]
        t_mid = 24 if team_idx == 1 else (16 if team_idx == 2 else 12)
        return f"Step-Contraction Basin #{team_idx + 1}", [
            _DemoAction(1, "prove", 1, "Monotonicity lemma", "V(n+d) ≤ V(n)",
                        "Stored.Lyap_Mono", _LYAP_MONO, w_tokens=330, in_tokens=2000),
            _DemoAction(1, "prove", 1, "2-step drop helper", "4·V(k+2) ≤ V(k)",
                        "Stored.Lyap_Drop2", _LYAP_DROP2, w_tokens=250, in_tokens=2100),
            _DemoAction(1, "prove", 1, "Base settling T = 8", "Composes Drop2 four times",
                        "Stored.Lyap_Settle8_Drop2", _LYAP_SETTLE8_DROP2, w_tokens=260, in_tokens=2300),
            _DemoAction(2, "prove", 2, f"Horizon T = {t_mid}", "Composes Settle8 + Mono",
                        f"Stored.Lyap_Settle{t_mid}", _lyap_via_mono(f"Stored.Lyap_Settle{t_mid}", t_mid),
                        w_tokens=260, in_tokens=2500, subgoal_id="s1"),
            _DemoAction(3, "prove", 0, "Geometric decay invariant", "Direct induction 2ⁿ·V(n) ≤ V(0)",
                        "Stored.Lyap_GeomBound", _LYAP_GEOM_BOUND, w_tokens=330, in_tokens=2600, subgoal_id="s2"),
            _DemoAction(4, "prove", 1, "Optimal settling horizon T* = 7", "Cross-model relay solves T* = 7",
                        "Stored.Lyap_Settle7", _LYAP_SETTLE7, w_tokens=280, in_tokens=2400, subgoal_id="s3"),
        ]

    # nicomachus-tower
    if is_solo:
        return "Single-context induction", [
            _DemoAction(1, "prove", 0, "Triangular sum doubled", "2·Σk = n(n+1)",
                        "Stored.Nico_TriDouble", _NICO_TRI_DOUBLE, w_tokens=450, in_tokens=2800, subgoal_id="s1"),
            _DemoAction(2, "fail", 0, "Cube sum via omega", "Nonlinear polynomial defeats omega",
                        "Stored.Nico_CubeSum", _NICO_CUBE_SOLO_FAIL,
                        w_tokens=280, in_tokens=6400, stall_floor=StallFloor.IDEA),
            _DemoAction(3, "fail", 0, "Retry cube sum in worn chat", "Anchored without algebraic step lemma",
                        "Stored.Nico_CubeSum", _NICO_CUBE_SOLO_FAIL,
                        w_tokens=150, in_tokens=10800, stall_floor=StallFloor.SESSION),
        ]
    if team_idx == 0:
        return "Top-Down Induction Basin", [
            _DemoAction(1, "prove", 0, "Triangular sum doubled", "2·Σk = n(n+1)",
                        "Stored.Nico_TriDouble", _NICO_TRI_DOUBLE, w_tokens=390, in_tokens=2200, subgoal_id="s1"),
            _DemoAction(1, "prove", 0, "Dead-end scaling lemma", "Too weak for inductive step",
                        "Stored.Nico_WrongScale", _NICO_WRONG_SCALE, w_tokens=220, in_tokens=2300),
            _DemoAction(2, "fail", 1, "Cube sum citing WrongScale", "Real Lean elab failure",
                        "Stored.Nico_CubeSum", _NICO_CUBE_FAIL, w_tokens=290, in_tokens=4900),
            _DemoAction(3, "fail", 2, "Retry cube sum in same chat", "Consecutive failures hit Session floor",
                        "Stored.Nico_CubeSum", _NICO_CUBE_FAIL, w_tokens=210, in_tokens=7700,
                        stall_floor=StallFloor.SESSION),
            _DemoAction(3, "refresh", 2, "Clean Context Refresh",
                        "Cleared worn chat scratchpad; retained Nico_TriDouble .olean.",
                        w_tokens=0, in_tokens=0, stall_floor=StallFloor.SESSION),
            _DemoAction(4, "fail", 0, "Still anchored on WrongScale", "Triggers Outside Whole-DAG Review",
                        "Stored.Nico_CubeSum", _NICO_CUBE_FAIL, w_tokens=230, in_tokens=2600,
                        stall_floor=StallFloor.IDEA),
            _DemoAction(4, "review", 0, "Outside Whole-DAG Review",
                        "Retires dead-end Nico_WrongScale via VBM withdrawal and prioritizes algebraic bridge Nico_StepAlg.",
                        w_tokens=340, in_tokens=2200, stall_floor=StallFloor.IDEA,
                        new_basin="Factor (k+1)² Bridge",
                        withdraw_const="Stored.Nico_WrongScale"),
            _DemoAction(5, "prove", 0, "Algebraic inductive step", "Factors out (k+1)² cleanly",
                        "Stored.Nico_StepAlg", _NICO_STEP_ALG, w_tokens=420, in_tokens=2500, subgoal_id="s2"),
            _DemoAction(5, "prove", 1, "Sum of cubes closed form", "Cross-model relay applies Nico_StepAlg",
                        "Stored.Nico_CubeSum", _NICO_CUBE_SUM, w_tokens=310, in_tokens=2400, subgoal_id="s3"),
            _DemoAction(6, "prove", 2, "Nicomachus identity (main)", "Cross-model relay composes TriDouble + CubeSum",
                        "Stored.Nico_Main", _NICO_MAIN, w_tokens=250, in_tokens=2200, subgoal_id="s4"),
        ]
    return f"Bottom-Up Algebraic Basin #{team_idx + 1}", [
        _DemoAction(1, "prove", 1, "Algebraic inductive step", "Proves factoring bridge first",
                    "Stored.Nico_StepAlg", _NICO_STEP_ALG, w_tokens=430, in_tokens=2300, subgoal_id="s2"),
        _DemoAction(2, "prove", 2, "Sum of cubes closed form", "Cross-model relay reuses Nico_StepAlg",
                    "Stored.Nico_CubeSum", _NICO_CUBE_SUM, w_tokens=310, in_tokens=2200, subgoal_id="s3"),
        _DemoAction(3, "prove", 0, "Triangular sum doubled", "2·Σk = n(n+1)",
                    "Stored.Nico_TriDouble", _NICO_TRI_DOUBLE, w_tokens=380, in_tokens=2400, subgoal_id="s1"),
        _DemoAction(4, "prove", 1, "Nicomachus identity (main)", "Cross-model relay closes DAG",
                    "Stored.Nico_Main", _NICO_MAIN, w_tokens=260, in_tokens=2100, subgoal_id="s4"),
    ]


# ------------------------------------------------------------------ engine state
@dataclass
class _TeamState:
    team_id: str
    label: str
    session_id: str
    is_solo: bool
    strategy_basin: str
    model_ids: list[ModelId]
    frontier: list[AutopilotSubgoal]
    best_metric: float | None
    status: AutopilotStatus = AutopilotStatus.RUNNING
    effective_work_w: int = 0
    input_tokens: int = 0
    rounds: int = 0
    withdrawn_count: int = 0
    cross_model_relays: int = 0
    solved: bool = False
    refreshes: int = 0
    outside_reviews: int = 0
    escalations: int = 0
    withdrawals: int = 0
    last_stall_floor: StallFloor = StallFloor.NONE
    dead_ends: list[str] = field(default_factory=list)
    scratchpad: list[str] = field(default_factory=list)
    steering_notes: list[str] = field(default_factory=list)
    model_by_const: dict[str, str] = field(default_factory=dict)
    verified_count: int = 0
    fast_checked_count: int = 0
    cache_hits: int = 0
    verification_mode: AutopilotVerifyMode = AutopilotVerifyMode.VERIFY
    last_stuck_goal: str = ""
    midproof_hits: list[GigaLeanHit] = field(default_factory=list)


@dataclass
class _RunState:
    run_id: str
    challenge: AutopilotChallenge
    mode: AutopilotMode
    last_req: AutopilotStartRequest
    mathlib: bool
    base_import: str
    gl_hits: list[GigaLeanHit]
    teams: list[_TeamState]
    verification_mode: AutopilotVerifyMode = AutopilotVerifyMode.VERIFY
    seq_counter: int = 0
    elapsed_offset_ms: float = 0.0
    events: list[AutopilotEventLog] = field(default_factory=list)
    work_points: list[AutopilotWorkPoint] = field(default_factory=list)


def _team_summary(ts: _TeamState) -> AutopilotTeamSummary:
    return AutopilotTeamSummary(
        team_id=ts.team_id,
        label=ts.label,
        session_id=ts.session_id,
        is_solo=ts.is_solo,
        strategy_basin=ts.strategy_basin,
        models=[_MODEL_DISPLAY.get(m, m.value) for m in ts.model_ids],
        status=ts.status,
        effective_work_w=ts.effective_work_w,
        input_tokens=ts.input_tokens,
        rounds=ts.rounds,
        verified_count=ts.verified_count,
        fast_checked_count=ts.fast_checked_count,
        cache_hits=ts.cache_hits,
        verification_mode=ts.verification_mode,
        withdrawn_count=ts.withdrawn_count,
        cross_model_relays=ts.cross_model_relays,
        best_metric=ts.best_metric,
        solved=ts.solved,
        refreshes=ts.refreshes,
        outside_reviews=ts.outside_reviews,
        escalations=ts.escalations,
        withdrawals=ts.withdrawals,
        last_stall_floor=ts.last_stall_floor,
        frontier=[sg.model_copy(deep=True) for sg in ts.frontier],
        dead_ends=list(ts.dead_ends[-12:]),
    )


def _is_better_metric(
    direction: str, candidate: float | None, incumbent: float | None,
) -> bool:
    if candidate is None:
        return False
    if incumbent is None:
        return True
    return candidate < incumbent if direction == "lower" else candidate > incumbent


def _reached_target(
    direction: str, value: float | None, target: float | None,
) -> bool:
    if value is None or target is None:
        return False
    return value <= target if direction == "lower" else value >= target


class AutopilotEngine:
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
        self._env_cache: tuple[float, bool, str] | None = None
        self._runs: OrderedDict[str, _RunState] = OrderedDict()

    def _store_run(self, run: _RunState) -> None:
        self._runs[run.run_id] = run
        self._runs.move_to_end(run.run_id)
        while len(self._runs) > MAX_CACHED_RUNS:
            self._runs.popitem(last=False)

    async def _complete_json_with_progress(
        self,
        model: ModelId,
        system_prompt: str,
        user_prompt: str,
        *,
        api_keys: ApiKeys,
        model_override: str | None,
        max_tokens: int,
        on_progress: Callable[[int, float, str], Awaitable[None]] | None = None,
    ) -> tuple[dict[str, Any], LlmUsage]:
        """Prefer ``stream_text`` so UI receives live token/wire progress; fall back to ``complete_json``."""
        t0 = time.perf_counter()
        stream_fn = getattr(self.llm, "stream_text", None)
        if callable(stream_fn):
            chunks: list[str] = []
            chars = 0
            last_emit = 0.0
            usages: list[LlmUsage] = []
            if on_progress is not None:
                await on_progress(0, 0.0, "")
            async for delta in stream_fn(
                model,
                system_prompt,
                [HistoryMessage(role="user", content=user_prompt)],
                api_keys=api_keys,
                model_override=model_override,
                max_tokens=max_tokens,
                on_usage=usages.append,
            ):
                chunks.append(delta)
                chars += len(delta)
                now = time.monotonic()
                if on_progress is not None and (last_emit == 0.0 or (now - last_emit) >= 0.45):
                    last_emit = now
                    tail = " ".join("".join(chunks)[-160:].split())
                    await on_progress(chars, (time.perf_counter() - t0) * 1000.0, tail)
            full_text = "".join(chunks)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            if on_progress is not None:
                await on_progress(chars, elapsed_ms, " ".join(full_text[-160:].split()))
            data = extract_json_object(full_text)
            if usages:
                usage = usages[-1]
            else:
                usage = LlmUsage(
                    input_tokens=0,
                    output_tokens=max(1, len(full_text) // 4),
                    model_name=self.llm.resolve_model_name(model, model_override),
                    elapsed_ms=elapsed_ms,
                )
            return data, usage
        if on_progress is not None:
            await on_progress(0, 0.0, "")
        data, usage = await self.llm.complete_json(
            model, system_prompt, user_prompt,
            api_keys=api_keys, model_override=model_override, max_tokens=max_tokens,
        )
        if on_progress is not None:
            await on_progress(len(str(data)), usage.elapsed_ms, "")
        return data, usage

    async def _lean_env(self) -> tuple[bool, str]:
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
            except Exception:
                pass
        if mathlib:
            base = "Mathlib"
        self._env_cache = (now, mathlib, base)
        return mathlib, base

    def _verifier_problem(self) -> str | None:
        if self.verifier is None:
            return "Lean 4 verifier is disabled on this server."
        if not self.lean_state.ready:
            return self.lean_state.error or "Lean 4 verifier is still warming up."
        return None

    def _ready_models(self, requested: Sequence[ModelId], api_keys: ApiKeys) -> list[ModelId]:
        statuses = self.llm.model_status() if self.llm is not None else {}
        key_map = {
            ModelId.NEON: api_keys.gemini,
            ModelId.FABLE: api_keys.anthropic,
            ModelId.ASTRA: api_keys.openai,
        }
        ready: list[ModelId] = []
        for m in requested:
            st = statuses.get(m.value)
            is_cfg = bool(
                self.llm is not None
                and hasattr(self.llm, "is_configured")
                and self.llm.is_configured(m, api_keys)
            )
            if is_cfg or bool(key_map.get(m)) or (st is not None and getattr(st, "ready", False)):
                ready.append(m)
        return ready

    def _uses_local_cli(self, models: Sequence[ModelId], api_keys: ApiKeys) -> bool:
        statuses = self.llm.model_status() if self.llm is not None else {}
        key_map = {
            ModelId.NEON: api_keys.gemini,
            ModelId.FABLE: api_keys.anthropic,
            ModelId.ASTRA: api_keys.openai,
        }
        for m in models:
            st = statuses.get(m.value)
            has_api = bool(key_map.get(m)) or (st is not None and getattr(st, "api_configured", False))
            if not has_api and st is not None and getattr(st, "cli_available", False):
                return True
        return False

    async def _search_gigalean(
        self, query: str, *, mode: str = "hybrid", verified_only: bool = False, limit: int = 6,
    ) -> list[GigaLeanHit]:
        if self.gigalean is None:
            return []
        try:
            res = await self.gigalean.search(
                query, mode=mode, verified_only=verified_only, limit=limit,
            )
            return list(res.hits[:limit])
        except (GigaLeanBridgeError, Exception):
            return []

    async def _verify_and_admit(
        self,
        ts: _TeamState,
        *,
        desired_ident: str,
        title: str,
        summary: str,
        raw_code: str,
        proved_by_model: str,
        base_import: str,
        emit_on_success: bool = True,
        allow_def: bool = False,
        on_verify_start: Callable[[str, int], Awaitable[None]] | None = None,
    ) -> tuple[VerifyOutcome, BlockNode | None, list[str]]:
        assert self.verifier is not None
        code = strip_comments(raw_code).strip()
        ok_decl = _has_single_decl(code) if allow_def else _has_single_theorem(code)
        if not ok_decl:
            return (
                VerifyOutcome(
                    ok=False, stage="syntax", ident=desired_ident,
                    error=(
                        "Lean source must contain exactly one theorem, def, or abbrev declaration."
                        if allow_def
                        else "Lean source must contain exactly one theorem declaration."
                    ),
                ),
                None,
                [],
            )
        if len(code) > MAX_CODE_CHARS:
            return (
                VerifyOutcome(
                    ok=False, stage="syntax", ident=desired_ident,
                    error="Lean source exceeds maximum allowed size.",
                ),
                None,
                [],
            )
        base_ident = desired_ident or declared_ident(code) or title or "Lemma"
        ident = await asyncio.to_thread(self.stores.next_unique_ident, ts.session_id, base_ident)
        code = rename_declared(code, ident, allow_def=allow_def)
        statement = extract_statement(code)

        # Salt emission target with session_id so independent teams never collide in OleanCache.
        block_id, mod_name, out = await asyncio.to_thread(
            self.stores.prepare_emission_target, ts.session_id, ident, statement, f"{code}\n-- {ts.session_id}",
        )
        active = await asyncio.to_thread(self.stores.list_active_blocks, ts.session_id)
        opens_stored = bool(re.search(r"\bopen\s+Stored\b", code))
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
            await asyncio.to_thread(self.stores.authorized_refs, ts.session_id, mentioned)
            if mentioned else []
        )
        retired = await asyncio.to_thread(self.stores.retired_names, ts.session_id)
        if on_verify_start is not None:
            await on_verify_start(ident, len(refs))
        try:
            outcome = await self.verifier.verify_theorem_async(
                ident,
                code,
                mod_name=mod_name,
                base_import=base_import,
                direct_stored_mods=[r.mod_name for r in refs if r.const_name in mentioned],
                out_olean=out,
                authorized_stored=refs,
                retired=retired,
                emit=emit_on_success,
                timeout_s=self.settings.lean_rpc_timeout_s,
            )
        except Exception as exc:
            outcome = VerifyOutcome(
                ok=False, stage="infra", ident=ident, error=f"{type(exc).__name__}: {exc}"[:400],
            )
        # P0 free Lean-side amplification (Mathlib leaf finishers + failing-tail recovery).
        if not outcome.ok and outcome.stage not in ("infra", "emit", "cache"):
            err_txt = outcome.error or ""
            for amp_code in amplify_tactic_theorem_code(
                code,
                stored_names=mentioned,
                mathlib_loaded=(base_import == "Mathlib"),
                error_text=err_txt,
            ):
                try:
                    amp_out = await self.verifier.verify_theorem_async(
                        ident,
                        amp_code,
                        mod_name=mod_name,
                        base_import=base_import,
                        direct_stored_mods=[r.mod_name for r in refs if r.const_name in mentioned],
                        out_olean=out,
                        authorized_stored=refs,
                        retired=retired,
                        emit=emit_on_success,
                        timeout_s=self.settings.lean_rpc_timeout_s,
                    )
                except Exception:
                    continue
                if amp_out.ok:
                    outcome = amp_out
                    code = amp_code
                    v10_telemetry.inc("p0_saves")
                    break
        if not outcome.ok or not emit_on_success:
            return outcome, None, []

        node = await asyncio.to_thread(
            self.stores.admit_verified,
            ts.session_id,
            block_id=block_id,
            mod_name=mod_name,
            const_name=ident,
            statement=statement,
            lean_code=code,
            pretty_type=outcome.pretty_type,
            title=title,
            summary=summary,
            verdict=outcome.verdict,
            olean_path=Path(outcome.olean_path) if outcome.olean_path else out,
            olean_sha256=outcome.olean_sha256,
            proved_by_model=proved_by_model,
            kernel_ms=outcome.kernel_ms,
            elab_ms=outcome.elab_ms,
            base_import=base_import,
            promote_global=False,  # strict team-basin isolation
        )
        relayed_from = [
            dep for dep in node.direct_dep_names
            if ts.model_by_const.get(dep) and ts.model_by_const[dep] != proved_by_model
        ]
        ts.model_by_const[node.const_name] = proved_by_model
        return outcome, node, relayed_from

    async def _fast_check_and_reuse(
        self,
        ts: _TeamState,
        *,
        desired_ident: str,
        title: str,
        summary: str,
        raw_code: str,
        proved_by_model: str,
        on_fast_start: Callable[[str], Awaitable[None]] | None = None,
    ) -> tuple[VerifyOutcome, BlockNode | None, list[str], str]:
        """Fast mode: reuse cached T0 blocks or run GigaLean T3 static scan with zero fresh Lean kernel wait."""
        code = strip_comments(raw_code).strip()
        if not _has_single_theorem(code):
            return (
                VerifyOutcome(
                    ok=False, stage="syntax", ident=desired_ident,
                    error="Lean source must contain exactly one theorem declaration.",
                ),
                None,
                [],
                "UNVERIFIED",
            )
        if len(code) > MAX_CODE_CHARS:
            return (
                VerifyOutcome(
                    ok=False, stage="syntax", ident=desired_ident,
                    error="Lean source exceeds maximum allowed size.",
                ),
                None,
                [],
                "UNVERIFIED",
            )
        base_ident = desired_ident or declared_ident(code) or title or "Lemma"
        ident = await asyncio.to_thread(self.stores.next_unique_ident, ts.session_id, base_ident)
        code = rename_declared(code, ident)
        statement = extract_statement(code)

        # Check VBM T0 cache first (session + global zero-dep store).
        found = await asyncio.to_thread(
            self.stores.lookup_cached, ts.session_id, code=code, use_global=True
        )
        if found is not None:
            node, source = found
            materialized = node
            if source == "global":
                try:
                    materialized = await asyncio.to_thread(
                        self.stores.materialize_global_block, ts.session_id, node
                    )
                except GlobalCacheConflict:
                    materialized = None
            if materialized is not None:
                ts.cache_hits += 1
                ts.model_by_const[materialized.const_name] = proved_by_model
                return (
                    VerifyOutcome(
                        ok=True,
                        stage="cache",
                        ident=materialized.const_name,
                        pretty_type=materialized.pretty_type or materialized.statement or statement,
                        kernel_ms=0.0,
                        elapsed_ms=0.0,
                    ),
                    materialized,
                    [],
                    "T0_CACHED",
                )

        if on_fast_start is not None:
            await on_fast_start(ident)

        # Static scan via GigaLean (T3) when available, with local regex fallback.
        t_scan = time.perf_counter()
        audited_by_gigalean = False
        if self.gigalean is not None and callable(getattr(self.gigalean, "audit_lean", None)):
            try:
                audit = await self.gigalean.audit_lean(code)
                if audit is not None and (audit.ok or audit.sorry_lines or audit.axioms):
                    audited_by_gigalean = bool(audit.ok)
                    if not audit.sorry_free or audit.sorry_lines:
                        return (
                            VerifyOutcome(
                                ok=False, stage="static_scan", ident=ident,
                                error="Static scan rejected proof: contains sorry.",
                                elapsed_ms=round((time.perf_counter() - t_scan) * 1000.0, 2),
                            ),
                            None,
                            [],
                            "UNVERIFIED",
                        )
                    if not audit.axiom_free or audit.axioms:
                        return (
                            VerifyOutcome(
                                ok=False, stage="static_scan", ident=ident,
                                error="Static scan rejected proof: declares custom axioms.",
                                elapsed_ms=round((time.perf_counter() - t_scan) * 1000.0, 2),
                            ),
                            None,
                            [],
                            "UNVERIFIED",
                        )
            except (GigaLeanBridgeError, Exception):
                audited_by_gigalean = False

        if _FAST_BAD_SORRY_RE.search(code):
            return (
                VerifyOutcome(
                    ok=False, stage="static_scan", ident=ident,
                    error="Fast scan rejected proof: contains sorry/admit.",
                    elapsed_ms=round((time.perf_counter() - t_scan) * 1000.0, 2),
                ),
                None,
                [],
                "UNVERIFIED",
            )
        if _FAST_BAD_AXIOM_RE.search(code):
            return (
                VerifyOutcome(
                    ok=False, stage="static_scan", ident=ident,
                    error="Fast scan rejected proof: declares custom axiom.",
                    elapsed_ms=round((time.perf_counter() - t_scan) * 1000.0, 2),
                ),
                None,
                [],
                "UNVERIFIED",
            )

        ts.fast_checked_count += 1
        trust_lvl = "T3_STATIC" if audited_by_gigalean else "UNVERIFIED"
        return (
            VerifyOutcome(
                ok=True,
                stage="static_scan",
                ident=ident,
                pretty_type=statement,
                kernel_ms=0.0,
                elapsed_ms=round((time.perf_counter() - t_scan) * 1000.0, 2),
            ),
            None,
            [],
            trust_lvl,
        )

    @staticmethod
    def _sync_store_counts(stores: SessionStoreManager, ts: _TeamState) -> None:
        dag = stores.get_dag(ts.session_id)
        ts.verified_count = dag.active_count
        ts.withdrawn_count = dag.withdrawn_count

    async def stream_run(
        self, req: AutopilotStartRequest, api_keys: ApiKeys,
    ) -> AsyncIterator[Event]:
        challenge_base = AUTOPILOT_CHALLENGES.get(req.challenge_id)
        if challenge_base is None:
            yield ("error", {"message": f"Unknown challenge_id: {req.challenge_id}"})
            return
        if challenge_base.id == "custom" and req.mode == AutopilotMode.KERNEL_DEMO:
            yield ("error", {"message": "Custom problem requires Live LLM Agents mode."})
            return
        if challenge_base.id == "custom" and not req.custom_problem.strip():
            yield ("error", {"message": "Enter a math or physics problem for Custom mode."})
            return

        problem = req.custom_problem.strip() or challenge_base.problem
        challenge = challenge_base.model_copy(update={"problem": problem})

        v_mode = req.verification_mode
        if v_mode == AutopilotVerifyMode.VERIFY:
            v_err = self._verifier_problem()
            if v_err:
                yield ("error", {"message": v_err})
                return
            mathlib, base_import = await self._lean_env()
        else:
            try:
                mathlib, base_import = await self._lean_env()
            except Exception:
                mathlib, base_import = False, "Init"
        run_id = uuid.uuid4().hex[:8]
        t0 = time.perf_counter()

        active_models = list(req.models)
        reviewer_model = req.reviewer_model
        if req.mode == AutopilotMode.LIVE:
            ready = self._ready_models(req.models, api_keys)
            if not ready:
                yield (
                    "error",
                    {
                        "message": (
                            "No selected LLM is configured. Connect Local Bridge (paired relay), "
                            "login on local CLI (VBM_CHAT_ALLOW_LOCAL_CLI=1), add an API key in Settings, "
                            "or switch to Zero-Key Kernel Demo."
                        )
                    },
                )
                return
            active_models = ready
            if reviewer_model not in ready:
                reviewer_model = ready[0]

        queue: asyncio.Queue[Any] = asyncio.Queue()
        run_state: _RunState | None = None

        async def emit_activity(
            ts: _TeamState | None,
            *,
            phase: str,
            model: str = "",
            detail: str = "",
            chars_generated: int = 0,
            elapsed_ms: float = 0.0,
            preview: str = "",
        ) -> None:
            await queue.put((
                "autopilot.activity",
                {
                    "team_id": ts.team_id if ts else "system",
                    "team_label": ts.label if ts else "Orchestrator",
                    "round": ts.rounds if ts else 0,
                    "phase": phase,
                    "model": model,
                    "detail": detail,
                    "chars_generated": chars_generated,
                    "elapsed_ms": round(elapsed_ms, 1),
                    "preview": preview[:200],
                },
            ))

        async def emit_event(
            ts: _TeamState,
            *,
            action: LeverAction,
            title: str,
            detail: str = "",
            model: str = "",
            stall_floor: StallFloor = StallFloor.NONE,
            const_name: str = "",
            lean_code: str = "",
            trust_level: str = "",
            metric_value: float | None = None,
            kernel_ms: float | None = None,
        ) -> None:
            assert run_state is not None
            run_state.seq_counter += 1
            ev = AutopilotEventLog(
                seq=run_state.seq_counter,
                team_id=ts.team_id,
                team_label=ts.label,
                round=ts.rounds,
                action=action,
                stall_floor=stall_floor,
                model=model,
                title=title,
                detail=detail,
                const_name=const_name,
                lean_code=lean_code,
                trust_level=trust_level,
                metric_value=metric_value,
                effective_work_w=ts.effective_work_w,
                kernel_ms=kernel_ms,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )
            run_state.events.append(ev)
            if len(run_state.events) > 200:
                run_state.events = run_state.events[-200:]
            await queue.put(("autopilot.event", ev.model_dump(mode="json")))

        async def emit_work_point(ts: _TeamState, kind: LeverAction) -> None:
            assert run_state is not None
            total_sg = max(len(ts.frontier), 1)
            verified_sg = sum(1 for s in ts.frontier if s.status == SubgoalStatus.VERIFIED)
            metric = (
                ts.best_metric
                if challenge.goal_kind == "bound_tighten"
                else float(verified_sg)
            )
            wp = AutopilotWorkPoint(
                team_id=ts.team_id,
                round=ts.rounds,
                effective_work_w=ts.effective_work_w,
                input_tokens=ts.input_tokens,
                verified_count=verified_sg if challenge.goal_kind == "proof_dag" else ts.verified_count,
                total_subgoals=total_sg,
                best_metric=metric,
                event_kind=kind,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )
            run_state.work_points.append(wp)
            if len(run_state.work_points) > 400:
                run_state.work_points = run_state.work_points[-400:]
            await queue.put(("autopilot.work_point", wp.model_dump(mode="json")))

        async def emit_team(ts: _TeamState) -> None:
            await queue.put(("autopilot.team", _team_summary(ts).model_dump(mode="json")))

        # Build isolated team states
        teams: list[_TeamState] = []
        basins = [
            "Decomposition Basin A",
            "Alternative Bridge Basin B",
            "Direct Proof Basin C",
            "Minimal Lemma Basin D",
            "Structural Rewrite Basin E",
            "Bound-Tightening Basin F",
            "Dual Estimate Basin G",
            "Minimal-Axiom Basin H",
            "Inductive Core Basin I",
            "Invariant Sweep Basin J",
        ]
        seed_subgoals = [sg.model_copy(deep=True) for sg in challenge.seed_subgoals]

        # Initial GigaLean grounding (emit live activity before network call)
        yield (
            "autopilot.activity",
            {
                "team_id": "system",
                "team_label": "Orchestrator",
                "round": 0,
                "phase": "gigalean_search",
                "model": "GigaLean",
                "detail": f"Searching {getattr(self.gigalean, 'corpus_decl_label', 'live corpus')}…",
                "chars_generated": 0,
                "elapsed_ms": 0.0,
                "preview": "",
            },
        )
        gl_hits = await self._search_gigalean(keyword_query(problem), mode="hybrid", verified_only=req.verified_only)

        # Optional custom decomposition in live mode
        if req.mode == AutopilotMode.LIVE and challenge.id == "custom":
            yield (
                "autopilot.activity",
                {
                    "team_id": "system",
                    "team_label": "Orchestrator",
                    "round": 0,
                    "phase": "decomposing",
                    "model": _MODEL_DISPLAY.get(reviewer_model, reviewer_model.value),
                    "detail": "Decomposing custom problem into Lean 4 subgoals & strategy basins…",
                    "chars_generated": 0,
                    "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                    "preview": "",
                },
            )
            try:
                override = req.model_overrides.get(reviewer_model.value)
                data, usage = await self._complete_json_with_progress(
                    reviewer_model,
                    _DECOMPOSE_SYSTEM_PROMPT,
                    (
                        f"Problem:\n{problem}\n\n"
                        f"Environment: {'Mathlib 4' if mathlib else 'Lean 4.37.1 Core (Init only, no Mathlib)'}\n"
                        f"GigaLean hits: {', '.join(h.name for h in gl_hits[:6]) or 'none'}\n"
                        f"Create 3 to 4 small Lean 4 subgoals and {req.team_count} distinct proof strategies."
                    ),
                    api_keys=api_keys,
                    model_override=override,
                    max_tokens=1400,
                )
                raw_sgs = data.get("subgoals")
                if isinstance(raw_sgs, list) and raw_sgs:
                    seed_subgoals = [
                        AutopilotSubgoal(
                            id=str(s.get("id") or f"s{i}"),
                            title=_clip(str(s.get("title") or f"Subgoal {i}"), 120),
                            statement=_clip(str(s.get("statement") or problem), 500),
                            depends_on=[str(d) for d in (s.get("depends_on") or []) if isinstance(d, str)][:4],
                        )
                        for i, s in enumerate(raw_sgs[:5], 1)
                        if isinstance(s, dict)
                    ]
                raw_basins = data.get("basins")
                if isinstance(raw_basins, list):
                    for idx, b in enumerate(raw_basins[:10]):
                        if isinstance(b, str) and b.strip():
                            basins[idx] = _clip(b.strip(), 80)
                _ = usage
            except (ProviderNotConfiguredError, LlmError):
                seed_subgoals = [
                    AutopilotSubgoal(id="s1", title="Base lemma", statement=f"Helpful helper lemma for: {problem}"),
                    AutopilotSubgoal(id="s2", title="Bridge step", statement=f"Main structural step for: {problem}", depends_on=["s1"]),
                    AutopilotSubgoal(id="s3", title="Target theorem", statement=problem, depends_on=["s2"]),
                ]
            if not seed_subgoals:
                seed_subgoals = [
                    AutopilotSubgoal(id="s1", title="Base lemma", statement=f"Helpful helper lemma for: {problem}"),
                    AutopilotSubgoal(id="s2", title="Target theorem", statement=problem, depends_on=["s1"]),
                ]
            challenge = challenge.model_copy(update={"target_metric": float(len(seed_subgoals))})

        for idx in range(req.team_count):
            rotated = active_models[idx % len(active_models):] + active_models[: idx % len(active_models)]
            if req.mode == AutopilotMode.KERNEL_DEMO:
                plan_basin, _ = _build_kernel_demo_plan(challenge.id, idx, False)
                basin = plan_basin
            else:
                basin = basins[idx % len(basins)]
            teams.append(
                _TeamState(
                    team_id=f"t{idx + 1}",
                    label=f"Team {idx + 1}",
                    session_id=f"ar_{run_id}_t{idx + 1}",
                    is_solo=False,
                    strategy_basin=basin,
                    model_ids=rotated,
                    frontier=[sg.model_copy(deep=True) for sg in seed_subgoals],
                    best_metric=None,
                    verification_mode=v_mode,
                )
            )
        if req.include_solo_baseline:
            solo_model = active_models[0]
            solo_basin = (
                _build_kernel_demo_plan(challenge.id, 0, True)[0]
                if req.mode == AutopilotMode.KERNEL_DEMO
                else "Single-session baseline (no refresh, no review, no relay)"
            )
            teams.append(
                _TeamState(
                    team_id="solo",
                    label="Solo Baseline",
                    session_id=f"ar_{run_id}_solo",
                    is_solo=True,
                    strategy_basin=solo_basin,
                    model_ids=[solo_model],
                    frontier=[sg.model_copy(deep=True) for sg in seed_subgoals],
                    best_metric=None,
                    verification_mode=v_mode,
                )
            )

        run_state = _RunState(
            run_id=run_id,
            challenge=challenge,
            mode=req.mode,
            last_req=req.model_copy(update={"models": active_models, "reviewer_model": reviewer_model}),
            mathlib=mathlib,
            base_import=base_import,
            gl_hits=list(gl_hits),
            teams=teams,
            verification_mode=v_mode,
        )
        self._store_run(run_state)

        yield (
            "autopilot.start",
            {
                "run_id": run_id,
                "mode": req.mode.value,
                "verification_mode": v_mode.value,
                "challenge": challenge.model_dump(mode="json"),
                "mathlib_loaded": mathlib,
                "gigalean_hits": [h.model_dump(mode="json") for h in gl_hits],
                "teams": [_team_summary(ts).model_dump(mode="json") for ts in teams],
            },
        )

        # Cap concurrent local CLI spawns so laptops stay responsive
        cli_sem = asyncio.Semaphore(2) if (
            req.mode == AutopilotMode.LIVE and self._uses_local_cli(active_models, api_keys)
        ) else None
        per_team_budget = max(
            1000,
            req.max_work_tokens // max(1, req.team_count + (1 if req.include_solo_baseline else 0)),
        )

        async def _guard(coro: Any) -> None:
            try:
                await coro
            finally:
                await queue.put(_DONE)

        tasks = [
            asyncio.create_task(
                _guard(
                    self._run_kernel_demo_team(
                        ts, challenge, req, base_import, emit_event, emit_work_point, emit_team,
                    )
                    if req.mode == AutopilotMode.KERNEL_DEMO
                    else self._run_live_team(
                        ts, challenge, req, api_keys, mathlib, base_import,
                        reviewer_model, gl_hits, cli_sem,
                        emit_event, emit_work_point, emit_team, emit_activity,
                        round_limit=req.max_rounds,
                        work_limit=per_team_budget,
                    )
                )
            )
            for ts in teams
        ]

        finished = 0
        try:
            while finished < len(tasks):
                item = await queue.get()
                if item is _DONE:
                    finished += 1
                    continue
                yield item
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
        run_state.elapsed_offset_ms = elapsed_ms
        # Pick winner
        winner = self._pick_winner(challenge, teams)
        yield (
            "autopilot.done",
            {
                "run_id": run_id,
                "verification_mode": v_mode.value,
                "elapsed_ms": elapsed_ms,
                "winner_team_id": winner.team_id if winner else None,
                "winner_label": winner.label if winner else None,
                "total_effective_work_w": sum(ts.effective_work_w for ts in teams),
                "total_input_tokens": sum(ts.input_tokens for ts in teams),
                "total_verified_blocks": sum(ts.verified_count for ts in teams),
                "teams": [_team_summary(ts).model_dump(mode="json") for ts in teams],
            },
        )

    async def stream_continue(
        self, req: AutopilotContinueRequest, api_keys: ApiKeys,
    ) -> AsyncIterator[Event]:
        """Resume an existing run's isolated VBM ``.olean`` stores with more budget & user steering."""
        run = self._runs.get(req.run_id)
        if run is None:
            yield ("error", {"message": "Run session expired or not found; start a new run."})
            return
        v_mode = req.verification_mode or run.verification_mode
        if v_mode == AutopilotVerifyMode.VERIFY:
            v_err = self._verifier_problem()
            if v_err:
                yield ("error", {"message": v_err})
                return
        run.verification_mode = v_mode

        candidate_models = list(req.models or run.last_req.models)
        ready = self._ready_models(candidate_models, api_keys)
        if not ready:
            yield (
                "error",
                {
                    "message": (
                        "Continuing with additional autonomous rounds requires a configured LLM "
                        "(login on local CLI with VBM_CHAT_ALLOW_LOCAL_CLI=1, or add an API key in Settings)."
                    )
                },
            )
            return
        reviewer_model = req.reviewer_model or run.last_req.reviewer_model
        if reviewer_model not in ready:
            reviewer_model = ready[0]

        merged_overrides = {**run.last_req.model_overrides, **req.model_overrides}
        eff_req = run.last_req.model_copy(
            update={
                "models": ready,
                "reviewer_model": reviewer_model,
                "model_overrides": merged_overrides,
                "mode": AutopilotMode.LIVE,
                "verification_mode": v_mode,
            }
        )
        run.last_req = eff_req

        note = req.steering_note.strip()
        sg_title = req.add_subgoal_title.strip()
        sg_stmt = req.add_subgoal_statement.strip()

        # Pick target teams
        if req.target_team_ids:
            wanted = set(req.target_team_ids)
            selected = [t for t in run.teams if t.team_id in wanted]
        elif note or sg_title or sg_stmt:
            # Explicit user steering or bridge subgoal should steer non-solo teams (plus any unsolved teams)
            non_solo = [t for t in run.teams if not t.is_solo]
            selected = list(non_solo)
            for t in run.teams:
                if not t.solved and t not in selected:
                    selected.append(t)
            if not selected:
                selected = list(run.teams)
        else:
            selected = [t for t in run.teams if not t.solved]
            if not selected:
                selected = [t for t in run.teams if not t.is_solo] or list(run.teams)
        if not selected:
            yield ("error", {"message": "No teams available to continue."})
            return

        t0 = time.perf_counter()
        base_elapsed = run.elapsed_offset_ms
        queue: asyncio.Queue[Any] = asyncio.Queue()

        async def emit_activity(
            ts: _TeamState | None,
            *,
            phase: str,
            model: str = "",
            detail: str = "",
            chars_generated: int = 0,
            elapsed_ms: float = 0.0,
            preview: str = "",
        ) -> None:
            await queue.put((
                "autopilot.activity",
                {
                    "team_id": ts.team_id if ts else "system",
                    "team_label": ts.label if ts else "Orchestrator",
                    "round": ts.rounds if ts else 0,
                    "phase": phase,
                    "model": model,
                    "detail": detail,
                    "chars_generated": chars_generated,
                    "elapsed_ms": round(elapsed_ms, 1),
                    "preview": preview[:200],
                },
            ))

        async def emit_event(
            ts: _TeamState,
            *,
            action: LeverAction,
            title: str,
            detail: str = "",
            model: str = "",
            stall_floor: StallFloor = StallFloor.NONE,
            const_name: str = "",
            lean_code: str = "",
            trust_level: str = "",
            metric_value: float | None = None,
            kernel_ms: float | None = None,
        ) -> None:
            run.seq_counter += 1
            ev = AutopilotEventLog(
                seq=run.seq_counter,
                team_id=ts.team_id,
                team_label=ts.label,
                round=ts.rounds,
                action=action,
                stall_floor=stall_floor,
                model=model,
                title=title,
                detail=detail,
                const_name=const_name,
                lean_code=lean_code,
                trust_level=trust_level,
                metric_value=metric_value,
                effective_work_w=ts.effective_work_w,
                kernel_ms=kernel_ms,
                elapsed_ms=round(base_elapsed + (time.perf_counter() - t0) * 1000.0, 1),
            )
            run.events.append(ev)
            if len(run.events) > 200:
                run.events = run.events[-200:]
            await queue.put(("autopilot.event", ev.model_dump(mode="json")))

        async def emit_work_point(ts: _TeamState, kind: LeverAction) -> None:
            total_sg = max(len(ts.frontier), 1)
            verified_sg = sum(1 for s in ts.frontier if s.status == SubgoalStatus.VERIFIED)
            metric = (
                ts.best_metric
                if run.challenge.goal_kind == "bound_tighten"
                else float(verified_sg)
            )
            wp = AutopilotWorkPoint(
                team_id=ts.team_id,
                round=ts.rounds,
                effective_work_w=ts.effective_work_w,
                input_tokens=ts.input_tokens,
                verified_count=verified_sg if run.challenge.goal_kind == "proof_dag" else ts.verified_count,
                total_subgoals=total_sg,
                best_metric=metric,
                event_kind=kind,
                elapsed_ms=round(base_elapsed + (time.perf_counter() - t0) * 1000.0, 1),
            )
            run.work_points.append(wp)
            if len(run.work_points) > 400:
                run.work_points = run.work_points[-400:]
            await queue.put(("autopilot.work_point", wp.model_dump(mode="json")))

        async def emit_team(ts: _TeamState) -> None:
            await queue.put(("autopilot.team", _team_summary(ts).model_dump(mode="json")))

        per_team_extra_w = max(1000, req.extra_work_tokens // max(1, len(selected)))

        for idx, ts in enumerate(selected):
            if req.models and not ts.is_solo:
                ts.model_ids = ready[idx % len(ready):] + ready[: idx % len(ready)]
            elif req.models and ts.is_solo:
                ts.model_ids = [ready[0]]
            ts.status = AutopilotStatus.RUNNING
            ts.verification_mode = v_mode
            # User explicitly authorized more rounds on this team -> reopen even if previously solved
            ts.solved = False
            if note:
                ts.steering_notes.append(note)
                ts.steering_notes = ts.steering_notes[-6:]
            if sg_title or sg_stmt:
                uid = f"u{sum(1 for s in ts.frontier if s.id.startswith('u')) + 1}"
                ts.frontier.append(
                    AutopilotSubgoal(
                        id=uid,
                        title=_clip(sg_title or "User-directed bridge lemma", 120),
                        statement=_clip(sg_stmt or sg_title, 500),
                    )
                )
            elif run.challenge.goal_kind == "proof_dag" and self._next_subgoal(ts) is None:
                # All prior proof_dag subgoals are already verified; add a follow-up extension subgoal
                # so the authorized rounds execute new proofs instead of exiting immediately on Round 1.
                uid = f"u{sum(1 for s in ts.frontier if s.id.startswith('u')) + 1}"
                ext_title = _clip(note if note else "Follow-up extension / stronger corollary", 120)
                ext_stmt = _clip(
                    note
                    if note
                    else f"Prove a new non-trivial extension, sharper corollary, or helper lemma building on the verified Stored.* blocks for: {run.challenge.problem}",
                    500,
                )
                ts.frontier.append(
                    AutopilotSubgoal(
                        id=uid,
                        title=ext_title,
                        statement=ext_stmt,
                    )
                )

        yield (
            "autopilot.resumed",
            {
                "run_id": run.run_id,
                "verification_mode": v_mode.value,
                "extra_rounds": req.extra_rounds,
                "extra_work_tokens": req.extra_work_tokens,
                "steering_note": note,
                "teams": [_team_summary(ts).model_dump(mode="json") for ts in run.teams],
            },
        )

        # Emit initial steering/refresh/activity events cleanly before spawning tasks
        for ts in selected:
            parts: list[str] = []
            if note:
                parts.append(note)
            if sg_title or sg_stmt:
                parts.append(f"Added subgoal: {sg_title or sg_stmt}")
            if not parts:
                parts.append(f"Resuming {ts.label} on existing verified .olean store")
            await emit_event(
                ts,
                action=LeverAction.STEER,
                model="User",
                title=f"Authorized +{req.extra_rounds} rounds (+{per_team_extra_w:,} W)",
                detail=" · ".join(parts),
            )
            if req.force_refresh and not ts.is_solo:
                ts.scratchpad.clear()
                ts.refreshes += 1
                ts.last_stall_floor = StallFloor.SESSION
                await emit_event(
                    ts,
                    action=LeverAction.REFRESH,
                    stall_floor=StallFloor.SESSION,
                    model="User",
                    title="Forced Clean Context Refresh",
                    detail="Cleared worn scratchpad while keeping all active Stored.* .olean blocks.",
                )
            first_model = _MODEL_DISPLAY.get(ts.model_ids[0], ts.model_ids[0].value) if ts.model_ids else ""
            await emit_activity(
                ts,
                phase="starting",
                model=first_model,
                detail=f"Resuming {ts.label} (+{req.extra_rounds} rounds, +{per_team_extra_w:,} W)…",
                elapsed_ms=0.0,
            )
            await emit_team(ts)

        cli_sem = asyncio.Semaphore(2) if self._uses_local_cli(ready, api_keys) else None

        async def _guard(coro: Any) -> None:
            try:
                await coro
            finally:
                await queue.put(_DONE)

        tasks = [
            asyncio.create_task(
                _guard(
                    self._run_live_team(
                        ts,
                        run.challenge,
                        eff_req,
                        api_keys,
                        run.mathlib,
                        run.base_import,
                        reviewer_model,
                        run.gl_hits,
                        cli_sem,
                        emit_event,
                        emit_work_point,
                        emit_team,
                        emit_activity,
                        round_limit=ts.rounds + req.extra_rounds,
                        work_limit=ts.effective_work_w + per_team_extra_w,
                        initial_review=bool(req.force_outside_review and not ts.is_solo),
                    )
                )
            )
            for ts in selected
        ]

        finished = 0
        try:
            while finished < len(tasks):
                item = await queue.get()
                if item is _DONE:
                    finished += 1
                    continue
                yield item
        finally:
            for task in tasks:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

        total_elapsed = round(base_elapsed + (time.perf_counter() - t0) * 1000.0, 1)
        run.elapsed_offset_ms = total_elapsed
        winner = self._pick_winner(run.challenge, run.teams)
        yield (
            "autopilot.done",
            {
                "run_id": run.run_id,
                "verification_mode": v_mode.value,
                "elapsed_ms": total_elapsed,
                "winner_team_id": winner.team_id if winner else None,
                "winner_label": winner.label if winner else None,
                "total_effective_work_w": sum(ts.effective_work_w for ts in run.teams),
                "total_input_tokens": sum(ts.input_tokens for ts in run.teams),
                "total_verified_blocks": sum(ts.verified_count for ts in run.teams),
                "teams": [_team_summary(ts).model_dump(mode="json") for ts in run.teams],
            },
        )

    async def stream_explain(
        self, req: AutopilotExplainRequest, api_keys: ApiKeys,
    ) -> AsyncIterator[Event]:
        """Stream a start-to-finish KaTeX explanation of a team's verified DAG (LLM or zero-key fallback)."""
        dag = await asyncio.to_thread(self.stores.get_dag, req.session_id)
        if dag.active_count == 0 and dag.withdrawn_count == 0:
            yield ("error", {"message": "No verified blocks exist in this session yet."})
            return

        run = self._runs.get(req.run_id) if req.run_id else None
        team = (
            next((t for t in run.teams if t.session_id == req.session_id or (req.team_id and t.team_id == req.team_id)), None)
            if run is not None else None
        )
        ordered = _topo_sort_active_blocks(dag)
        withdrawn = [n for n in dag.nodes if n.status != "active"]
        problem = run.challenge.problem if run is not None else ""
        challenge_id = run.challenge.id if run is not None else ""
        title = run.challenge.title if run is not None else "Verified Proof DAG"

        # Try live LLM streaming first when a model is configured
        candidates = list(dict.fromkeys([req.model, ModelId.FABLE, ModelId.NEON, ModelId.ASTRA]))
        ready = self._ready_models(candidates, api_keys)
        if ready and callable(getattr(self.llm, "stream_text", None)):
            chosen = ready[0]
            block_summary = "\n\n".join(
                f"Block {i}: `{b.const_name}` (by {b.proved_by_model or 'kernel'}, deps={b.direct_dep_names or ['none']}, "
                f"kernel={f'{b.kernel_ms:.1f}ms' if b.kernel_ms is not None else 'n/a'}, olean={b.olean_sha256[:12]})\n"
                f"Statement: {b.pretty_type or b.statement}\n"
                f"```lean\n{(b.lean_code or '')[:1200]}\n```"
                for i, b in enumerate(ordered, 1)
            )
            wd_summary = ", ".join(b.const_name for b in withdrawn) or "none"
            run_stats = (
                f"Team: {team.label} | Basin: {team.strategy_basin} | Rounds: {team.rounds} | "
                f"Effective work W: {team.effective_work_w} tok | Refreshes: {team.refreshes} | "
                f"Outside reviews: {team.outside_reviews} | Withdrawals: {team.withdrawals} | "
                f"Cross-model relays: {team.cross_model_relays} | Best metric: {team.best_metric} | Solved: {team.solved}"
                if team is not None else f"Session: {req.session_id}"
            )
            user_prompt = (
                f"CHALLENGE: {title}\nPROBLEM: {problem or 'Derived from verified session blocks.'}\n"
                f"RUN STATS: {run_stats}\n"
                f"SCOPE SHA-256: {dag.scope_sha256}\n"
                f"WITHDRAWN BLOCKS: {wd_summary}\n\n"
                f"ACTIVE T0 VERIFIED BLOCKS (topological order):\n{block_summary}"
            )
            parts: list[str] = []
            try:
                async for chunk in self.llm.stream_text(
                    chosen,
                    _EXPLAIN_SYSTEM_PROMPT,
                    [HistoryMessage(role="user", content=user_prompt)],
                    api_keys=api_keys,
                    model_override=req.model_override if chosen == req.model else None,
                    max_tokens=2800,
                ):
                    parts.append(chunk)
                    yield ("explain.delta", {"text": chunk})
                full = "".join(parts)
                if full.strip():
                    yield (
                        "explain.done",
                        {
                            "text": full,
                            "source": "llm",
                            "model": _MODEL_DISPLAY.get(chosen, chosen.value),
                            "session_id": req.session_id,
                            "scope_sha256": dag.scope_sha256,
                            "active_count": dag.active_count,
                        },
                    )
                    return
            except (ProviderNotConfiguredError, LlmError):
                pass  # fall through cleanly to deterministic explainer

        md = self._build_deterministic_explanation(
            title=title,
            challenge_id=challenge_id,
            problem=problem,
            dag=dag,
            ordered=ordered,
            withdrawn=withdrawn,
            team=team,
        )
        yield ("explain.delta", {"text": md})
        yield (
            "explain.done",
            {
                "text": md,
                "source": "deterministic",
                "model": "Kernel Walkthrough",
                "session_id": req.session_id,
                "scope_sha256": dag.scope_sha256,
                "active_count": dag.active_count,
            },
        )

    @staticmethod
    def _build_deterministic_explanation(
        *,
        title: str,
        challenge_id: str,
        problem: str,
        dag: DagSnapshot,
        ordered: list[BlockNode],
        withdrawn: list[BlockNode],
        team: _TeamState | None,
    ) -> str:
        intuition_map = {
            "henon-radius": (
                "For the Hénon map $(x, y) \\mapsto (x^2 + c - b y, x)$ with $|b| \\le 4$, $|c| \\le 12$, "
                "and $|y| \\le |x|$, the triangle inequality isolates the quadratic core:\n\n"
                "$$\\begin{aligned} |x_1| = |x^2 + c - b y| &\\ge |x|^2 - |b||y| - |c| \\\\ "
                "&\\ge |x|^2 - 4|x| - 12 \\end{aligned}$$\n\n"
                "Escape $|x_1| > |x|$ holds whenever $|x|^2 > 5|x| + 12$. Checking integer thresholds gives "
                "$7^2 = 49 > 5(7) + 12 = 47$, so **$R^* = 6$** ($|x| > 6$) is tight; at $x=6, b=4, c=-12$, "
                "$x_1 = 36 - 12 - 24 = 0 \\not> 6$."
            ),
            "lyapunov-horizon": (
                "For $V : \\mathbb{N} \\to \\mathbb{N}$ with $V(0) \\le 64$ and $2 V(k+1) \\le V(k)$, "
                "unrolling two steps at a time gives $4 V(k+2) \\le V(k)$, which reaches $V(8) = 0$ but misses "
                "the exact odd step. Induction yields the sharp geometric law:\n\n"
                "$$2^n V(n) \\le V(0) \\le 64$$\n\n"
                "At $n = 7$, $128 \\cdot V(7) \\le 64$ forces **$V(7) = 0$** over $\\mathbb{N}$, whereas "
                "$n = 6$ allows $V(k) = 2^{6-k}$ with $V(6) = 1 > 0$."
            ),
            "nicomachus-tower": (
                "Nicomachus's identity states that the sum of the first $n$ cubes equals the square of the "
                "sum of the first $n$ integers. Clearing denominators avoids integer division completely:\n\n"
                "$$\\begin{aligned} 2\\sum_{k=1}^n k &= n(n+1) \\\\ "
                "4\\sum_{k=1}^n k^3 &= \\bigl(n(n+1)\\bigr)^2 = \\left(2\\sum_{k=1}^n k\\right)^2 \\end{aligned}$$\n\n"
                "In the inductive step, factoring out $(k+1)^2$ reduces the algebra to $k^2 + 4(k+1) = (k+2)^2$."
            ),
        }
        intuition = intuition_map.get(
            challenge_id,
            problem or "Each verified theorem below builds cumulatively on earlier kernel-checked `.olean` blocks.",
        )

        steps_md = []
        for idx, b in enumerate(ordered, 1):
            deps = ", ".join(f"`{d}`" for d in b.direct_dep_names) if b.direct_dep_names else "none (base lemma)"
            stmt = (b.pretty_type or b.statement).replace("\n", " ")
            kms = f"{b.kernel_ms:.1f} ms" if b.kernel_ms is not None else "n/a"
            steps_md.append(
                f"### {idx}. `{b.const_name}`\n"
                f"- **Author model:** {b.proved_by_model or 'Lean 4.37.1'} · **Deps:** {deps} · **Kernel:** `{kms}` · **Receipt:** `{b.olean_sha256[:12]}`\n"
                f"- **Formal type:** `{stmt[:320]}`"
            )

        if team is not None:
            how_md = (
                f"- **Team / Basin:** {team.label} — *{team.strategy_basin}*\n"
                f"- **Progress:** {team.rounds} round(s), effective work `W = {team.effective_work_w:,}` generated tokens, "
                f"prompt tokens `{team.input_tokens:,}`, best metric `{team.best_metric if team.best_metric is not None else 'n/a'}` "
                f"({'solved' if team.solved else 'in progress'}).\n"
                f"- **Scaling levers fired:** {team.refreshes} Clean Refresh(es), {team.outside_reviews} Outside Review(s), "
                f"{team.withdrawals} VBM Withdrawal(s), {team.escalations} Escalation(s), {team.cross_model_relays} Cross-Model Relay(s).\n"
                f"- **Withdrawn dead ends:** {', '.join(f'`{w.const_name}`' for w in withdrawn) or 'none'}."
            )
        else:
            how_md = (
                f"- **Active T0 blocks:** {len(ordered)} · **Withdrawn:** {len(withdrawn)} · "
                f"**Withdrawn names:** {', '.join(f'`{w.const_name}`' for w in withdrawn) or 'none'}."
            )

        axioms = sorted({ax for n in ordered for ax in n.axioms})
        receipt_md = (
            f"- **Session:** `{dag.session_id}`\n"
            f"- **Active T0 blocks:** {dag.active_count} (verified receipts: {dag.receipt_verified_count})\n"
            f"- **Scope SHA-256:** `{dag.scope_sha256 or 'n/a'}`\n"
            f"- **Axioms:** {', '.join(f'`{a}`' for a in axioms) if axioms else 'none (pure Lean 4.37.1 kernel)'}\n\n"
            "_Note: generated deterministically from the kernel-verified DAG (no LLM key required). "
            "Configure an LLM CLI/API key for a prose essay walkthrough._"
        )

        return (
            f"## Plain-English Intuition & Big Picture\n\n{intuition}\n\n"
            f"## Step-by-Step Mathematical Proof Walkthrough\n\n" + "\n\n".join(steps_md) + "\n\n"
            f"## How Self-Driving Found It\n\n{how_md}\n\n"
            f"## Formal Verification Receipt\n\n{receipt_md}"
        )

    @staticmethod
    def _pick_winner(challenge: AutopilotChallenge, teams: Sequence[_TeamState]) -> _TeamState | None:
        if not teams:
            return None
        if challenge.goal_kind == "bound_tighten":
            candidates = [t for t in teams if t.best_metric is not None]
            if not candidates:
                return None
            return min(
                candidates,
                key=lambda t: (
                    t.best_metric if challenge.metric_direction == "lower" else -float(t.best_metric or 0),
                    t.effective_work_w,
                ),
            )
        return max(
            teams,
            key=lambda t: (
                1 if t.solved else 0,
                sum(1 for s in t.frontier if s.status == SubgoalStatus.VERIFIED),
                -t.effective_work_w,
            ),
        )

    # ------------------------------------------------------------------ kernel demo runner
    async def _run_kernel_demo_team(
        self,
        ts: _TeamState,
        challenge: AutopilotChallenge,
        req: AutopilotStartRequest,
        base_import: str,
        emit_event: Any,
        emit_work_point: Any,
        emit_team: Any,
    ) -> None:
        team_idx = 0 if ts.is_solo else max(0, int(ts.team_id.removeprefix("t")) - 1)
        _, actions = _build_kernel_demo_plan(challenge.id, team_idx, ts.is_solo)
        extractor = _BOUND_EXTRACTORS.get(challenge.id)

        await emit_event(
            ts,
            action=LeverAction.DECOMPOSE,
            title=f"Initialized {ts.label}",
            detail=f"Basin: {ts.strategy_basin}",
            model=_MODEL_DISPLAY.get(ts.model_ids[0], ts.model_ids[0].value),
        )
        await emit_team(ts)

        for act in actions:
            ts.rounds = max(ts.rounds, act.round_num)
            m_id = ts.model_ids[act.model_idx % len(ts.model_ids)]
            m_label = _MODEL_DISPLAY.get(m_id, m_id.value)

            if act.kind == "refresh":
                if not req.enable_refresh:
                    continue
                ts.scratchpad.clear()
                ts.refreshes += 1
                ts.last_stall_floor = StallFloor.SESSION
                await emit_event(
                    ts, action=LeverAction.REFRESH, stall_floor=StallFloor.SESSION,
                    model=m_label, title=act.title, detail=act.detail,
                )
                await emit_work_point(ts, LeverAction.REFRESH)
                await emit_team(ts)
                continue

            if act.kind == "escalate":
                if not req.enable_escalation:
                    continue
                ts.escalations += 1
                ts.last_stall_floor = StallFloor.EXECUTION
                await emit_event(
                    ts, action=LeverAction.ESCALATE, stall_floor=StallFloor.EXECUTION,
                    model=m_label, title=act.title, detail=act.detail,
                )
                await emit_work_point(ts, LeverAction.ESCALATE)
                await emit_team(ts)
                continue

            if act.kind == "review":
                if not req.enable_outside_review:
                    continue
                ts.effective_work_w += act.w_tokens
                ts.input_tokens += act.in_tokens
                ts.outside_reviews += 1
                ts.last_stall_floor = StallFloor.IDEA
                if act.new_basin:
                    ts.strategy_basin = act.new_basin
                if act.add_subgoal and not any(s.id == act.add_subgoal.id for s in ts.frontier):
                    ts.frontier.append(act.add_subgoal.model_copy(deep=True))
                await emit_event(
                    ts, action=LeverAction.OUTSIDE_REVIEW, stall_floor=StallFloor.IDEA,
                    model=_MODEL_DISPLAY.get(req.reviewer_model, req.reviewer_model.value),
                    title=act.title, detail=act.detail,
                )
                if act.withdraw_const:
                    try:
                        report = await asyncio.to_thread(
                            self.stores.withdraw, ts.session_id, const_name=act.withdraw_const,
                        )
                        ts.withdrawals += 1
                        ts.verified_count = report.dag.active_count
                        ts.withdrawn_count = report.dag.withdrawn_count
                        await emit_event(
                            ts,
                            action=LeverAction.WITHDRAW,
                            stall_floor=StallFloor.IDEA,
                            model="VBM Kernel",
                            title=f"Withdrew {act.withdraw_const}",
                            detail=(
                                f"Retired {len(report.retired_const_names)} block(s) in "
                                f"{report.elapsed_ms:.2f} ms; {report.surviving_active_count} active survive."
                            ),
                            const_name=act.withdraw_const,
                        )
                    except KeyError:
                        pass
                ts.scratchpad.clear()
                await emit_work_point(ts, LeverAction.OUTSIDE_REVIEW)
                await emit_team(ts)
                continue

            if act.kind == "fail":
                ts.effective_work_w += act.w_tokens
                ts.input_tokens += act.in_tokens
                if ts.verification_mode == AutopilotVerifyMode.FAST:
                    outcome, _, _, _ = await self._fast_check_and_reuse(
                        ts,
                        desired_ident=act.ident,
                        title=act.title,
                        summary=act.detail,
                        raw_code=act.lean_code,
                        proved_by_model=m_label,
                    )
                    if outcome.ok:
                        outcome = VerifyOutcome(
                            ok=False, stage="static_scan", ident=act.ident,
                            error=act.detail or "Known dead end skipped in Fast mode (run Verify for Lean kernel diagnostic).",
                        )
                else:
                    outcome, _, _ = await self._verify_and_admit(
                        ts,
                        desired_ident=act.ident,
                        title=act.title,
                        summary=act.detail,
                        raw_code=act.lean_code,
                        proved_by_model=m_label,
                        base_import=base_import,
                        emit_on_success=False,
                    )
                diag = _clip(outcome.error or act.detail, 260)
                ts.dead_ends.append(f"R{act.round_num} {act.ident}: [{outcome.stage}] {diag}")
                ts.scratchpad.append(diag)
                if act.stall_floor != StallFloor.NONE:
                    ts.last_stall_floor = act.stall_floor
                await emit_event(
                    ts,
                    action=LeverAction.REJECTED,
                    stall_floor=act.stall_floor,
                    model=m_label,
                    title=act.title,
                    detail=f"[{outcome.stage}] {diag}",
                    const_name=act.ident,
                    lean_code=act.lean_code,
                    kernel_ms=outcome.elapsed_ms or None,
                )
                await emit_work_point(ts, LeverAction.REJECTED)
                await emit_team(ts)
                continue

            # prove
            ts.effective_work_w += act.w_tokens
            ts.input_tokens += act.in_tokens
            if ts.verification_mode == AutopilotVerifyMode.FAST:
                outcome, node, relayed_from, trust_lvl = await self._fast_check_and_reuse(
                    ts,
                    desired_ident=act.ident,
                    title=act.title,
                    summary=act.detail,
                    raw_code=act.lean_code,
                    proved_by_model=m_label,
                )
            else:
                outcome, node, relayed_from = await self._verify_and_admit(
                    ts,
                    desired_ident=act.ident,
                    title=act.title,
                    summary=act.detail,
                    raw_code=act.lean_code,
                    proved_by_model=m_label,
                    base_import=base_import,
                    emit_on_success=True,
                )
                trust_lvl = "T0_KERNEL"
            if not outcome.ok or (ts.verification_mode == AutopilotVerifyMode.VERIFY and node is None):
                diag = _clip(outcome.error or "kernel rejected theorem", 260)
                ts.dead_ends.append(f"R{act.round_num} {act.ident}: [{outcome.stage}] {diag}")
                await emit_event(
                    ts, action=LeverAction.REJECTED, model=m_label,
                    title=f"{act.title} (rejected)", detail=f"[{outcome.stage}] {diag}",
                    const_name=act.ident, lean_code=act.lean_code,
                )
                await emit_work_point(ts, LeverAction.REJECTED)
                await emit_team(ts)
                continue

            if node is not None:
                await asyncio.to_thread(self._sync_store_counts, self.stores, ts)
            ev_const = node.const_name if node is not None else outcome.ident
            metric_val: float | None = None
            if challenge.goal_kind == "bound_tighten" and extractor is not None:
                metric_val = extractor(outcome.pretty_type)
                if _is_better_metric(challenge.metric_direction, metric_val, ts.best_metric):
                    ts.best_metric = metric_val
            if act.subgoal_id:
                for sg in ts.frontier:
                    if sg.id == act.subgoal_id:
                        sg.status = SubgoalStatus.VERIFIED
                        sg.verified_const_name = ev_const
                        sg.proved_by_model = m_label
                        sg.metric_value = metric_val
                        sg.attempts += 1

            ts.last_stall_floor = StallFloor.NONE
            if node is not None:
                ev_detail = act.detail + (f" · deps: {', '.join(node.direct_dep_names)}" if node.direct_dep_names else "")
                if trust_lvl == "T0_CACHED":
                    ev_detail = f"T0 VBM cache hit · {ev_detail}"
            else:
                ev_detail = (
                    f"Fast scan (T3 · no fresh Lean kernel wait) · {act.detail}"
                    if trust_lvl == "T3_STATIC"
                    else f"Fast draft (unverified · no fresh Lean kernel wait) · {act.detail}"
                )
            await emit_event(
                ts,
                action=LeverAction.VERIFIED,
                model=m_label,
                title=act.title,
                detail=ev_detail,
                const_name=ev_const,
                lean_code=act.lean_code,
                trust_level=trust_lvl,
                metric_value=metric_val,
                kernel_ms=outcome.kernel_ms,
            )
            if relayed_from and node is not None:
                ts.cross_model_relays += len(relayed_from)
                await emit_event(
                    ts,
                    action=LeverAction.RELAY,
                    model=m_label,
                    title=f"Cross-model relay → {node.const_name}",
                    detail=f"Zero-audit .olean reuse of {', '.join(relayed_from)}",
                    const_name=node.const_name,
                )

            if challenge.goal_kind == "bound_tighten":
                if _reached_target(challenge.metric_direction, ts.best_metric, challenge.target_metric):
                    ts.solved = True
            elif all(sg.status == SubgoalStatus.VERIFIED for sg in ts.frontier) and ts.frontier:
                ts.solved = True

            await emit_work_point(ts, LeverAction.SOLVED if ts.solved else LeverAction.VERIFIED)
            if ts.solved:
                ts.status = AutopilotStatus.SOLVED
                solved_detail = (
                    (
                        f"Certified {challenge.metric_label}: {ts.best_metric:g}"
                        if challenge.goal_kind == "bound_tighten" and ts.best_metric is not None
                        else f"All {len(ts.frontier)} subgoals verified in Lean 4.37.1."
                    )
                    if node is not None
                    else (
                        f"Fast-checked {challenge.metric_label}: {ts.best_metric:g} (no fresh Lean kernel wait)"
                        if challenge.goal_kind == "bound_tighten" and ts.best_metric is not None
                        else f"All {len(ts.frontier)} subgoals fast-checked (no fresh Lean kernel wait)."
                    )
                )
                await emit_event(
                    ts,
                    action=LeverAction.SOLVED,
                    model=m_label,
                    title=f"{ts.label} solved {challenge.title}",
                    detail=solved_detail,
                    const_name=ev_const,
                    trust_level=trust_lvl,
                    metric_value=ts.best_metric,
                )
                await emit_team(ts)
                break
            await emit_team(ts)

        if not ts.solved:
            ts.status = AutopilotStatus.BUDGET_EXHAUSTED
            await emit_team(ts)

    # ------------------------------------------------------------------ live LLM runner
    async def _run_live_team(
        self,
        ts: _TeamState,
        challenge: AutopilotChallenge,
        req: AutopilotStartRequest,
        api_keys: ApiKeys,
        mathlib: bool,
        base_import: str,
        reviewer_model: ModelId,
        initial_hits: list[GigaLeanHit],
        cli_sem: asyncio.Semaphore | None,
        emit_event: Any,
        emit_work_point: Any,
        emit_team: Any,
        emit_activity: Any,
        *,
        round_limit: int,
        work_limit: int,
        initial_review: bool = False,
    ) -> None:
        extractor = _BOUND_EXTRACTORS.get(challenge.id)
        consecutive_fails = 0
        refreshes_since_progress = 0
        force_model: ModelId | None = None
        hits = list(initial_hits)

        if ts.rounds == 0:
            await emit_event(
                ts,
                action=LeverAction.DECOMPOSE,
                title=f"Started {ts.label} (Live LLM)",
                detail=f"Basin: {ts.strategy_basin} · budget W ≤ {work_limit:,} tok",
                model=_MODEL_DISPLAY.get(ts.model_ids[0], ts.model_ids[0].value),
            )
            await emit_team(ts)

        if initial_review and not ts.is_solo:
            active_blocks = await asyncio.to_thread(self.stores.list_active_blocks, ts.session_id)
            retired = await asyncio.to_thread(self.stores.retired_names, ts.session_id)
            await self._run_outside_review(
                ts, challenge, req, api_keys, reviewer_model, active_blocks, retired, hits,
                cli_sem, emit_event, emit_work_point, emit_activity,
            )
            await emit_team(ts)

        while ts.rounds < round_limit and ts.effective_work_w < work_limit and not ts.solved:
            ts.rounds += 1
            active_sg = self._next_subgoal(ts)
            if challenge.goal_kind == "proof_dag" and active_sg is None:
                ts.solved = True
                break

            worker_model = force_model or ts.model_ids[(ts.rounds - 1) % len(ts.model_ids)]
            force_model = None
            worker_label = _MODEL_DISPLAY.get(worker_model, worker_model.value)
            override = req.model_overrides.get(worker_model.value)

            active_blocks = await asyncio.to_thread(self.stores.list_active_blocks, ts.session_id)
            retired = await asyncio.to_thread(self.stores.retired_names, ts.session_id)
            prompt = self._build_attempt_prompt(challenge, ts, active_sg, active_blocks, retired, hits, mathlib)

            async def _on_gen_progress(chars: int, elapsed_ms: float, preview: str) -> None:
                await emit_activity(
                    ts,
                    phase="llm_generating",
                    model=worker_label,
                    detail=f"Round {ts.rounds} generating Lean 4 proof ({active_sg.title if active_sg else challenge.title})…",
                    chars_generated=chars,
                    elapsed_ms=elapsed_ms,
                    preview=preview,
                )

            try:
                if cli_sem is not None:
                    async with cli_sem:
                        data, usage = await self._complete_json_with_progress(
                            worker_model, _ATTEMPT_SYSTEM_PROMPT, prompt,
                            api_keys=api_keys, model_override=override, max_tokens=2600,
                            on_progress=_on_gen_progress,
                        )
                else:
                    data, usage = await self._complete_json_with_progress(
                        worker_model, _ATTEMPT_SYSTEM_PROMPT, prompt,
                        api_keys=api_keys, model_override=override, max_tokens=2600,
                        on_progress=_on_gen_progress,
                    )
            except (ProviderNotConfiguredError, LlmError) as exc:
                msg = _clip(str(exc), 240)
                ts.dead_ends.append(f"R{ts.rounds}: LLM error: {msg}")
                ts.scratchpad.append(msg)
                ts.scratchpad = ts.scratchpad[-4:]
                consecutive_fails += 1
                await emit_event(
                    ts, action=LeverAction.REJECTED, model=worker_label,
                    title=f"Round {ts.rounds} LLM call failed", detail=msg,
                )
                await emit_work_point(ts, LeverAction.REJECTED)
                if consecutive_fails >= 3:
                    ts.status = AutopilotStatus.ERROR
                    await emit_activity(ts, phase="idle", model=worker_label, detail="Stopped after repeated errors")
                    await emit_team(ts)
                    return
                await emit_team(ts)
                continue

            w_delta = usage.output_tokens if usage.output_tokens > 0 else max(1, len(str(data)) // 4)
            ts.effective_work_w += w_delta
            ts.input_tokens += usage.input_tokens

            lean_code = str(data.get("lean_code") or "").strip()
            ident = str(data.get("ident") or (active_sg.target_ident if active_sg else "") or "Stored.Lemma")
            title = _clip(str(data.get("title") or (active_sg.title if active_sg else f"Round {ts.rounds} attempt")), 140)
            notes = _clip(str(data.get("notes") or ""), 280)

            async def _on_verify(v_ident: str, ref_count: int) -> None:
                await emit_activity(
                    ts,
                    phase="lean_verifying",
                    model="Lean 4.37.1",
                    detail=f"Checking {v_ident} ({ref_count} .olean dep(s))",
                )

            async def _on_fast(v_ident: str) -> None:
                await emit_activity(
                    ts,
                    phase="fast_scanning",
                    model="GigaLean",
                    detail=f"Fast checking {v_ident} (VBM cache + static scan)",
                )

            if not lean_code:
                consecutive_fails += 1
                ts.dead_ends.append(f"R{ts.rounds}: empty lean_code")
                ts.scratchpad.append("Model returned empty lean_code.")
                ts.scratchpad = ts.scratchpad[-4:]
                await emit_event(
                    ts, action=LeverAction.REJECTED, model=worker_label,
                    title=f"{title} (empty output)", detail=notes or "No lean_code returned.",
                )
                await emit_work_point(ts, LeverAction.REJECTED)
            else:
                if ts.verification_mode == AutopilotVerifyMode.FAST:
                    outcome, node, relayed_from, trust_lvl = await self._fast_check_and_reuse(
                        ts,
                        desired_ident=ident,
                        title=title,
                        summary=notes,
                        raw_code=lean_code,
                        proved_by_model=worker_label,
                        on_fast_start=_on_fast,
                    )
                else:
                    outcome, node, relayed_from = await self._verify_and_admit(
                        ts,
                        desired_ident=ident,
                        title=title,
                        summary=notes,
                        raw_code=lean_code,
                        proved_by_model=worker_label,
                        base_import=base_import,
                        emit_on_success=True,
                        on_verify_start=_on_verify,
                    )
                    trust_lvl = "T0_KERNEL"
                if outcome.ok and (ts.verification_mode == AutopilotVerifyMode.FAST or node is not None):
                    if node is not None:
                        await asyncio.to_thread(self._sync_store_counts, self.stores, ts)
                    ev_const = node.const_name if node is not None else outcome.ident
                    ev_lean = node.lean_code if node is not None else lean_code
                    consecutive_fails = 0
                    refreshes_since_progress = 0
                    ts.last_stall_floor = StallFloor.NONE
                    ts.last_stuck_goal = ""
                    ts.midproof_hits.clear()

                    metric_val: float | None = None
                    is_def = node is not None and getattr(node, "decl_kind", "theorem") == "definition"
                    if not is_def and challenge.goal_kind == "bound_tighten" and extractor is not None:
                        metric_val = extractor(outcome.pretty_type)
                        if _is_better_metric(challenge.metric_direction, metric_val, ts.best_metric):
                            ts.best_metric = metric_val
                    if not is_def and active_sg is not None:
                        active_sg.attempts += 1
                        if challenge.goal_kind == "proof_dag" or (
                            metric_val is not None
                            and (
                                _reached_target(challenge.metric_direction, metric_val, challenge.target_metric)
                                or (active_sg.id == "s1" and metric_val <= 20)
                                or (active_sg.id == "s2" and metric_val <= 12)
                            )
                        ):
                            active_sg.status = SubgoalStatus.VERIFIED
                            active_sg.verified_const_name = ev_const
                            active_sg.proved_by_model = worker_label
                            active_sg.metric_value = metric_val

                    if node is not None:
                        ev_detail = notes + (f" · deps: {', '.join(node.direct_dep_names)}" if node.direct_dep_names else "")
                        if trust_lvl == "T0_CACHED":
                            ev_detail = f"T0 VBM cache hit · {ev_detail}" if notes else "T0 VBM cache hit"
                    else:
                        tag = "Fast scan (T3 · no fresh Lean kernel wait)" if trust_lvl == "T3_STATIC" else "Fast draft (unverified · no fresh Lean kernel wait)"
                        ev_detail = f"{tag} · {notes}" if notes else tag
                    await emit_event(
                        ts,
                        action=LeverAction.VERIFIED,
                        model=worker_label,
                        title=title,
                        detail=ev_detail,
                        const_name=ev_const,
                        lean_code=ev_lean,
                        trust_level=trust_lvl,
                        metric_value=metric_val,
                        kernel_ms=outcome.kernel_ms,
                    )
                    if relayed_from and node is not None:
                        ts.cross_model_relays += len(relayed_from)
                        await emit_event(
                            ts,
                            action=LeverAction.RELAY,
                            model=worker_label,
                            title=f"Cross-model relay → {node.const_name}",
                            detail=f"Zero-audit .olean reuse of {', '.join(relayed_from)}",
                            const_name=node.const_name,
                        )
                    if challenge.goal_kind == "bound_tighten":
                        if _reached_target(challenge.metric_direction, ts.best_metric, challenge.target_metric):
                            ts.solved = True
                    elif ts.frontier and all(s.status == SubgoalStatus.VERIFIED for s in ts.frontier):
                        ts.solved = True

                    await emit_work_point(ts, LeverAction.SOLVED if ts.solved else LeverAction.VERIFIED)
                    if ts.solved:
                        ts.status = AutopilotStatus.SOLVED
                        solved_detail = (
                            (
                                f"Kernel-certified {challenge.metric_label}: {ts.best_metric:g}"
                                if challenge.goal_kind == "bound_tighten" and ts.best_metric is not None
                                else f"All {len(ts.frontier)} subgoals kernel-verified."
                            )
                            if node is not None
                            else (
                                f"Fast-checked {challenge.metric_label}: {ts.best_metric:g} (no fresh Lean kernel wait)"
                                if challenge.goal_kind == "bound_tighten" and ts.best_metric is not None
                                else f"All {len(ts.frontier)} subgoals fast-checked (no fresh Lean kernel wait)."
                            )
                        )
                        await emit_event(
                            ts,
                            action=LeverAction.SOLVED,
                            model=worker_label,
                            title=f"{ts.label} solved {challenge.title}",
                            detail=solved_detail,
                            const_name=ev_const,
                            trust_level=trust_lvl,
                            metric_value=ts.best_metric,
                        )
                        await emit_activity(ts, phase="idle", model=worker_label, detail="Solved")
                        await emit_team(ts)
                        return
                    await emit_team(ts)
                    continue

                # Rejection path
                consecutive_fails += 1
                diag = _clip(outcome.error or "kernel rejected proof", 260)
                ts.dead_ends.append(f"R{ts.rounds} {ident}: [{outcome.stage}] {diag}")
                ts.scratchpad.append(f"Attempt {ident} failed at {outcome.stage}: {diag}")
                ts.scratchpad = ts.scratchpad[-4:]
                if active_sg is not None:
                    active_sg.attempts += 1
                    active_sg.last_error = diag

                # P2 stuck-subgoal extraction + P1 mid-proof Mathlib-first GigaLean retrieval.
                full_err = outcome.error or ""
                stuck_goal = _extract_stuck_goal_block(full_err)
                if (
                    not stuck_goal
                    and ts.verification_mode != AutopilotVerifyMode.FAST
                    and self.verifier is not None
                    and outcome.stage not in ("infra", "emit", "cache", "syntax")
                ):
                    try:
                        stuck_goal = await extract_stuck_goal_via_verifier(
                            self.verifier,
                            ident,
                            lean_code,
                            base_import=base_import,
                            direct_stored_mods=[],
                            authorized_stored=[],
                            retired=retired,
                            diagnostic=full_err,
                            timeout_s=self.settings.lean_rpc_timeout_s,
                        )
                    except Exception:
                        stuck_goal = ""
                ts.last_stuck_goal = stuck_goal

                retriever = getattr(self.gigalean, "retrieve_subgoal_lemmas", None)
                if callable(retriever) and not getattr(self.gigalean, "offline", False):
                    v10_telemetry.inc("p1_midproof_queries")
                    try:
                        goal_stmt = (active_sg.statement if active_sg else "") or extract_statement(lean_code)
                        mp_hits = await retriever(
                            goal_stmt,
                            stuck_goal or full_err,
                            failed_code=lean_code,
                            prefer_mathlib=mathlib,
                        )
                        if mp_hits:
                            ts.midproof_hits = list(mp_hits)[:6]
                    except Exception:
                        pass

                # Speculative Bridge promotion: salvage any closed `have h_bridge : ∀ ... := by ...`
                # sub-lemma as a real verified Stored.* block even when the outer theorem failed.
                if (
                    ts.verification_mode != AutopilotVerifyMode.FAST
                    and self.verifier is not None
                    and outcome.stage not in ("infra", "emit", "cache", "syntax")
                ):
                    for br_ident, br_code in extract_speculative_bridges(lean_code, base_ident=ident)[:1]:
                        try:
                            br_out, br_node, _ = await self._verify_and_admit(
                                ts,
                                desired_ident=br_ident,
                                title=f"Bridge lemma for {title}",
                                summary="Speculatively promoted intermediate bridge lemma from failed proof attempt.",
                                raw_code=br_code,
                                proved_by_model=worker_label,
                                base_import=base_import,
                                emit_on_success=True,
                            )
                            if br_out.ok and br_node is not None:
                                v10_telemetry.inc("bridge_promotions")
                                await asyncio.to_thread(self._sync_store_counts, self.stores, ts)
                                ts.scratchpad.append(
                                    f"Promoted verified bridge lemma `{br_node.const_name}` into DAG — reuse it directly!"
                                )
                                ts.scratchpad = ts.scratchpad[-4:]
                                await emit_event(
                                    ts,
                                    action=LeverAction.VERIFIED,
                                    model=worker_label,
                                    title=f"Promoted bridge {br_node.const_name}",
                                    detail="Speculative helper verified and admitted to VBM DAG",
                                    const_name=br_node.const_name,
                                    lean_code=br_node.lean_code,
                                    trust_level="T0_KERNEL",
                                    kernel_ms=br_out.kernel_ms,
                                )
                        except Exception:
                            pass

                await emit_event(
                    ts,
                    action=LeverAction.REJECTED,
                    model=worker_label,
                    title=f"{title} (rejected)",
                    detail=f"[{outcome.stage}] {diag}",
                    const_name=ident,
                    lean_code=lean_code,
                    kernel_ms=outcome.elapsed_ms or None,
                )
                await emit_work_point(ts, LeverAction.REJECTED)

                # Reach levers (only for teams, never for solo baseline)
                if not ts.is_solo:
                    if req.enable_refresh and consecutive_fails == 2 and refreshes_since_progress == 0:
                        ts.scratchpad.clear()
                        ts.refreshes += 1
                        refreshes_since_progress += 1
                        ts.last_stall_floor = StallFloor.SESSION
                        await emit_event(
                            ts,
                            action=LeverAction.REFRESH,
                            stall_floor=StallFloor.SESSION,
                            model=worker_label,
                            title="Clean Context Refresh",
                            detail="Discarded worn scratchpad; reseeded solely from active Stored.* frontier + dead-end log.",
                        )
                        await emit_work_point(ts, LeverAction.REFRESH)
                    elif req.enable_outside_review and consecutive_fails >= 3 and (
                        refreshes_since_progress >= 1 or not req.enable_refresh
                    ):
                        rev_hits = await self._search_gigalean(
                            keyword_query((active_sg.title if active_sg else challenge.title) + " " + challenge.problem),
                            mode="typesearch", verified_only=req.verified_only, limit=6,
                        )
                        if rev_hits:
                            hits = rev_hits
                        await self._run_outside_review(
                            ts, challenge, req, api_keys, reviewer_model, active_blocks, retired, hits,
                            cli_sem, emit_event, emit_work_point, emit_activity,
                        )
                        consecutive_fails = 0
                        refreshes_since_progress = 0
                    elif req.enable_escalation and active_sg is not None and active_sg.attempts >= 2:
                        esc_hits = await self._search_gigalean(
                            keyword_query(active_sg.title + " " + active_sg.statement),
                            mode="typesearch", verified_only=req.verified_only, limit=6,
                        )
                        if esc_hits:
                            hits = esc_hits
                        force_model = reviewer_model
                        ts.scratchpad.clear()
                        ts.escalations += 1
                        ts.last_stall_floor = StallFloor.EXECUTION
                        await emit_event(
                            ts,
                            action=LeverAction.ESCALATE,
                            stall_floor=StallFloor.EXECUTION,
                            model=_MODEL_DISPLAY.get(reviewer_model, reviewer_model.value),
                            title="Execution Escalation",
                            detail=(
                                f"Upgraded next round to {_MODEL_DISPLAY.get(reviewer_model, reviewer_model.value)} "
                                f"with {len(esc_hits)} GigaLean type-search hits."
                            ),
                        )
                        await emit_work_point(ts, LeverAction.ESCALATE)

            await emit_team(ts)

        await emit_activity(ts, phase="idle", detail="Budget reached" if not ts.solved else "Solved")
        if not ts.solved and ts.status == AutopilotStatus.RUNNING:
            ts.status = AutopilotStatus.BUDGET_EXHAUSTED
            await emit_team(ts)

    async def _run_outside_review(
        self,
        ts: _TeamState,
        challenge: AutopilotChallenge,
        req: AutopilotStartRequest,
        api_keys: ApiKeys,
        reviewer_model: ModelId,
        active_blocks: Sequence[BlockNode],
        retired: Sequence[str],
        hits: Sequence[GigaLeanHit],
        cli_sem: asyncio.Semaphore | None,
        emit_event: Any,
        emit_work_point: Any,
        emit_activity: Any = None,
    ) -> None:
        rev_label = _MODEL_DISPLAY.get(reviewer_model, reviewer_model.value)
        override = req.model_overrides.get(reviewer_model.value)
        block_lines = "\n".join(
            f"- {b.const_name} : {(b.pretty_type or b.statement)[:180]}" for b in active_blocks[:16]
        ) or "  (none)"
        sg_lines = "\n".join(
            f"- [{s.status.value}] {s.id}: {s.title} — {s.statement[:140]}" for s in ts.frontier
        ) or "  (none)"
        steering_txt = (
            "\nUSER STEERING GUIDANCE:\n" + "\n".join(f"- {n}" for n in ts.steering_notes[-4:]) + "\n"
            if ts.steering_notes else ""
        )
        # Stateless outside review: zero worker_scratchpad included!
        review_prompt = (
            f"PROBLEM: {challenge.problem}\n"
            f"CURRENT BASIN: {ts.strategy_basin}\n"
            f"BEST METRIC: {ts.best_metric} (target: {challenge.target_metric})\n"
            f"{steering_txt}\n"
            f"ACTIVE VERIFIED BLOCKS:\n{block_lines}\n"
            f"RETIRED: {', '.join(retired[:20]) or '(none)'}\n\n"
            f"SUBGOAL FRONTIER:\n{sg_lines}\n\n"
            f"DEAD ENDS:\n" + ("\n".join(f"- {d}" for d in ts.dead_ends[-8:]) or "  (none)") + "\n\n"
            f"GIGALEAN HITS:\n" + ("\n".join(f"- {h.name} [{h.repo}]" for h in hits[:6]) or "  (none)")
        )

        async def _on_rev_progress(chars: int, elapsed_ms: float, preview: str) -> None:
            if emit_activity is not None:
                await emit_activity(
                    ts,
                    phase="outside_reviewing",
                    model=rev_label,
                    detail="Stateless outside whole-DAG review…",
                    chars_generated=chars,
                    elapsed_ms=elapsed_ms,
                    preview=preview,
                )

        try:
            if cli_sem is not None:
                async with cli_sem:
                    data, usage = await self._complete_json_with_progress(
                        reviewer_model, _REVIEW_SYSTEM_PROMPT, review_prompt,
                        api_keys=api_keys, model_override=override, max_tokens=1200,
                        on_progress=_on_rev_progress,
                    )
            else:
                data, usage = await self._complete_json_with_progress(
                    reviewer_model, _REVIEW_SYSTEM_PROMPT, review_prompt,
                    api_keys=api_keys, model_override=override, max_tokens=1200,
                    on_progress=_on_rev_progress,
                )
        except (ProviderNotConfiguredError, LlmError) as exc:
            await emit_event(
                ts, action=LeverAction.OUTSIDE_REVIEW, stall_floor=StallFloor.IDEA,
                model=rev_label, title="Outside review unavailable", detail=_clip(str(exc), 200),
            )
            return

        w_delta = usage.output_tokens if usage.output_tokens > 0 else max(1, len(str(data)) // 4)
        ts.effective_work_w += w_delta
        ts.input_tokens += usage.input_tokens
        ts.outside_reviews += 1
        ts.last_stall_floor = StallFloor.IDEA
        ts.scratchpad.clear()

        diagnosis = _clip(str(data.get("diagnosis") or "Pivoting proof decomposition."), 280)
        new_basin = _clip(str(data.get("new_basin") or "").strip(), 80)
        if new_basin:
            ts.strategy_basin = new_basin

        # Append up to 2 valid bridge subgoals (capped at 8 total)
        raw_sgs = data.get("new_subgoals")
        added = 0
        if isinstance(raw_sgs, list):
            for s in raw_sgs[:2]:
                if len(ts.frontier) >= 8 or not isinstance(s, dict):
                    break
                sid = str(s.get("id") or f"b{len(ts.frontier) + 1}")
                if any(existing.id == sid for existing in ts.frontier):
                    sid = f"b{len(ts.frontier) + 1}"
                ts.frontier.append(
                    AutopilotSubgoal(
                        id=sid,
                        title=_clip(str(s.get("title") or "Bridge lemma"), 120),
                        statement=_clip(str(s.get("statement") or ""), 400),
                        depends_on=[str(d) for d in (s.get("depends_on") or []) if isinstance(d, str)][:4],
                    )
                )
                added += 1

        await emit_event(
            ts,
            action=LeverAction.OUTSIDE_REVIEW,
            stall_floor=StallFloor.IDEA,
            model=rev_label,
            title="Outside Whole-DAG Review",
            detail=diagnosis + (f" (+{added} bridge subgoal(s))" if added else ""),
        )

        # Execute real VBM withdrawals on dead-end Stored.* names
        active_names = {b.const_name for b in active_blocks}
        raw_wd = data.get("withdraw_consts")
        if isinstance(raw_wd, list):
            for name in raw_wd[:2]:
                if not isinstance(name, str) or name not in active_names:
                    continue
                try:
                    report = await asyncio.to_thread(self.stores.withdraw, ts.session_id, const_name=name)
                    ts.withdrawals += 1
                    ts.verified_count = report.dag.active_count
                    ts.withdrawn_count = report.dag.withdrawn_count
                    await emit_event(
                        ts,
                        action=LeverAction.WITHDRAW,
                        stall_floor=StallFloor.IDEA,
                        model="VBM Kernel",
                        title=f"Withdrew {name}",
                        detail=f"Retired {len(report.retired_const_names)} block(s) in {report.elapsed_ms:.2f} ms.",
                        const_name=name,
                    )
                except KeyError:
                    continue

        await emit_work_point(ts, LeverAction.OUTSIDE_REVIEW)

    @staticmethod
    def _next_subgoal(ts: _TeamState) -> AutopilotSubgoal | None:
        verified_ids = {s.id for s in ts.frontier if s.status == SubgoalStatus.VERIFIED}
        for sg in ts.frontier:
            if sg.status == SubgoalStatus.OPEN and all(d in verified_ids for d in sg.depends_on):
                return sg
        for sg in ts.frontier:
            if sg.status == SubgoalStatus.OPEN:
                return sg
        return None

    @staticmethod
    def _build_attempt_prompt(
        challenge: AutopilotChallenge,
        ts: _TeamState,
        active_sg: AutopilotSubgoal | None,
        active_blocks: Sequence[BlockNode],
        retired: Sequence[str],
        hits: Sequence[GigaLeanHit],
        mathlib: bool,
    ) -> str:
        env = (
            "ENVIRONMENT: Mathlib 4 is loaded. You may use Mathlib lemmas and tactics (`ring`, `linarith`, `nlinarith`, `norm_num`, `positivity`, `field_simp`, `gcongr`, `grind`, `simp only [...]`)."
            if mathlib
            else "ENVIRONMENT: Lean 4.37.1 Core (`Init`) ONLY — no Mathlib. Use Nat, Int, Bool, List, Prop and core tactics (`omega`, `simp only`, `induction`, `exact`, `rw`, `have`, `decide`)."
        )
        goal_hint = (
            f"{active_sg.title} {active_sg.statement} {active_sg.last_error}"
            if active_sg is not None
            else f"{challenge.title} {challenge.problem}"
        )
        # P3: Rank active verified blocks by rewrite-symbol overlap with the current subgoal.
        blocks_txt = _block_lines(active_blocks[:24], goal_text=f"{goal_hint}\n{ts.last_stuck_goal}")
        # Combine initial GigaLean hits with P1 mid-proof retrieved hits, prioritizing Mathlib 4.
        combined_hits: list[GigaLeanHit] = []
        seen_hit_keys: set[tuple[str, str]] = set()
        for h in (*ts.midproof_hits, *hits):
            k = (h.repo, h.name)
            if k not in seen_hit_keys:
                seen_hit_keys.add(k)
                combined_hits.append(h)
        hits_block = _format_hits_section(combined_hits, mathlib_loaded=mathlib, max_mathlib=5, max_external=3)
        dead_txt = "\n".join(f"- {d}" for d in ts.dead_ends[-6:]) or "  (none)"
        scratch_txt = "\n".join(f"- {s}" for s in ts.scratchpad[-4:]) or "  (fresh context)"
        stuck_sec = (
            f"\nEXACT STUCK LEAN SUBGOAL FROM LAST REJECTION:\n{ts.last_stuck_goal}\n"
            if ts.last_stuck_goal
            else ""
        )
        goal_txt = (
            f"TARGET SUBGOAL ({active_sg.id}): {active_sg.title}\nStatement: {active_sg.statement}"
            + (f"\nSuggested ident: {active_sg.target_ident}" if active_sg.target_ident else "")
            if active_sg is not None
            else f"GOAL: Improve {challenge.metric_label} (current best: {ts.best_metric}, target: {challenge.target_metric})."
        )
        steering_txt = (
            "\nUSER STEERING GUIDANCE:\n" + "\n".join(f"- {n}" for n in ts.steering_notes[-4:]) + "\n"
            if ts.steering_notes else ""
        )
        return (
            f"PROBLEM: {challenge.problem}\n"
            f"STRATEGY BASIN: {ts.strategy_basin}\n"
            f"{goal_txt}\n"
            f"{steering_txt}\n"
            f"{_LEAN_RULES}\n{env}\n\n"
            f"ACTIVE VERIFIED BLOCKS (reusable by exact name, ranked by rewrite-symbol overlap):\n{blocks_txt}\n"
            f"RETIRED NAMES (forbidden): {', '.join(retired[:20]) or '(none)'}\n\n"
            f"{hits_block}\n"
            f"{stuck_sec}\n"
            f"DEAD ENDS (avoid repeating):\n{dead_txt}\n\n"
            f"RECENT WORKING NOTES:\n{scratch_txt}\n\n"
            "TIP: Prefer targeted `rw [...]` and `simp only [...]` over bare `simp`. For tricky steps, introduce a standalone `have h_bridge : ∀ ..., ... := by ...` lemma.\n"
            'Reply with ONE JSON object: {"title": "...", "ident": "Stored.<Name>", "lean_code": "...", "notes": "..."}'
        )

    async def _run_t4_synthesis_step(
        self,
        ts: _TeamState,
        challenge: AutopilotChallenge,
        req: AutopilotStartRequest,
        api_keys: ApiKeys,
        mathlib: bool,
        base_import: str,
        hits: Sequence[GigaLeanHit],
        emit_event: Any,
        emit_work_point: Any,
        emit_team: Any,
        emit_activity: Any,
    ) -> None:
        """Phase 2: Propose new definitions / Lyapunov functionals, screen at T4, formalize survivors."""
        await emit_activity(
            ts,
            phase="synthesizing",
            model="T4 Screener",
            detail="Screening candidate definitions & invariants numerically before Lean elaboration…",
        )
        proposals: list[dict[str, Any]] = []
        if req.mode == AutopilotMode.KERNEL_DEMO:
            if challenge.id == "henon-radius":
                proposals = [
                    {
                        "title": "Flawed linear escape candidate",
                        "ident": "Stored.Synth_HenonLinearBad",
                        "lean_def": "",
                        "conjecture_stmt": "|x*x + c - b*y| > |x| for |x| > 5",
                        "t4_spec": {
                            "title": "Henon linear R=5",
                            "variables": [
                                {"name": "x", "low": 6, "high": 10, "integer": True},
                                {"name": "y", "low": 4, "high": 6, "integer": True},
                                {"name": "b", "low": 3, "high": 4, "integer": True},
                                {"name": "c", "low": -12, "high": -6, "integer": True},
                            ],
                            "precondition_expr": "abs(x) > 5 and abs(y) <= abs(x)",
                            "candidate_expr": "abs(x*x + c - b*y) - abs(x)",
                            "property_expr": "V > 0",
                            "num_samples": 1200,
                            "seed": 7,
                        },
                    },
                    {
                        "title": "Henon quadratic escape margin",
                        "ident": "Stored.Synth_HenonMargin",
                        "lean_def": "def Stored.Synth_HenonMargin (n : Nat) : Int := (n : Int) * (n : Int) - 5 * (n : Int) - 12",
                        "conjecture_stmt": "∀ n : Nat, 7 ≤ n → 0 < Stored.Synth_HenonMargin n",
                        "t4_spec": {
                            "title": "Henon quadratic margin n >= 7",
                            "variables": [{"name": "n", "low": 7, "high": 60, "integer": True}],
                            "precondition_expr": "n >= 7",
                            "candidate_expr": "n * n - 5 * n - 12",
                            "property_expr": "V > 0",
                            "num_samples": 600,
                            "seed": 11,
                        },
                    },
                ]
            elif challenge.id == "lyapunov-horizon":
                proposals = [
                    {
                        "title": "Flawed horizon T=6 candidate",
                        "ident": "Stored.Synth_LyapBad6",
                        "lean_def": "",
                        "conjecture_stmt": "V(0) <= 64 and 2*V(k+1) <= V(k) implies V(6) = 0",
                        "t4_spec": {
                            "title": "Lyapunov T=6",
                            "variables": [{"name": "v0", "low": 0, "high": 64, "integer": True}],
                            "precondition_expr": "v0 == 64",
                            "candidate_expr": "v0 // 64",
                            "property_expr": "V == 0",
                            "num_samples": 200,
                            "seed": 3,
                        },
                    },
                    {
                        "title": "Geometric decay Lyapunov bound",
                        "ident": "Stored.Synth_LyapDecay",
                        "lean_def": "def Stored.Synth_LyapDecay (v0 : Nat) : Nat := v0 / 128",
                        "conjecture_stmt": "∀ v0 : Nat, v0 ≤ 64 → Stored.Synth_LyapDecay v0 = 0",
                        "t4_spec": {
                            "title": "Lyapunov T=7 decay",
                            "variables": [{"name": "v0", "low": 0, "high": 64, "integer": True}],
                            "precondition_expr": "v0 >= 0 and v0 <= 64",
                            "candidate_expr": "v0 // 128",
                            "property_expr": "V == 0",
                            "num_samples": 300,
                            "seed": 5,
                        },
                    },
                ]
            else:
                return
        else:
            synth_model = req.reviewer_model
            synth_label = _MODEL_DISPLAY.get(synth_model, synth_model.value)
            override = req.model_overrides.get(synth_model.value)
            prompt = (
                f"PROBLEM: {challenge.problem}\n"
                f"ENV: {'Mathlib 4' if mathlib else 'Lean 4.37.1 Core (Init)'}\n"
                f"DEAD ENDS: {'; '.join(ts.dead_ends[-6:]) or '(none)'}\n"
                f"GIGALEAN HITS: {', '.join(h.name for h in hits[:6]) or '(none)'}\n\n"
                "Propose up to 2 NEW definitions / candidate Lyapunov or entropy functionals with a pure Python T4 "
                "numerical pre-screen spec. Return ONE JSON object:\n"
                '{"proposals": [{"title": "...", "ident": "Stored.Synth_...", "lean_def": "def Stored.Synth_... := ...", '
                '"conjecture_stmt": "...", "t4_spec": {"title": "...", "variables": [{"name": "x", "low": -10, "high": 10, "integer": true}], '
                '"precondition_expr": "True", "candidate_expr": "...", "property_expr": "V >= 0", "num_samples": 2000}}]}'
            )
            try:
                data, usage = await self._complete_json_with_progress(
                    synth_model,
                    "You synthesize new Lean 4 definitions and candidate invariants/Lyapunov functionals screened at T4.",
                    prompt,
                    api_keys=api_keys,
                    model_override=override,
                    max_tokens=1600,
                )
                ts.effective_work_w += usage.output_tokens
                ts.input_tokens += usage.input_tokens
                raw_props = data.get("proposals")
                if isinstance(raw_props, list):
                    proposals = [p for p in raw_props[:2] if isinstance(p, dict)]
            except Exception:
                return
            await emit_event(
                ts,
                action=LeverAction.SYNTHESIZE,
                model=synth_label,
                title=f"Synthesized {len(proposals)} candidate definition(s)",
                detail="Screening numerically at T4 before invoking Lean 4 kernel.",
            )

        for prop in proposals:
            raw_t4 = prop.get("t4_spec")
            if not isinstance(raw_t4, dict):
                continue
            try:
                t4_req = T4ScreenRequest(
                    title=str(raw_t4.get("title") or prop.get("title") or "Candidate"),
                    variables=[T4VariableDomain.model_validate(v) for v in (raw_t4.get("variables") or [])],
                    precondition_expr=str(raw_t4.get("precondition_expr") or "True"),
                    candidate_expr=str(raw_t4.get("candidate_expr") or ""),
                    property_expr=str(raw_t4.get("property_expr") or ""),
                    num_samples=min(6000, max(50, int(raw_t4.get("num_samples", 1500)))),
                    seed=int(raw_t4.get("seed", 42)),
                )
            except Exception:
                continue
            res = await asyncio.to_thread(screen_conjecture_t4, t4_req)
            title = _clip(str(prop.get("title") or t4_req.title), 140)
            if not res.passed and res.trust_level == "T4_FALSIFIED":
                ts.dead_ends.append(f"T4 falsified '{title}': {res.summary}")
                await emit_event(
                    ts,
                    action=LeverAction.T4_FALSIFIED,
                    model="T4 Screener",
                    title=f"T4 falsified: {title}",
                    detail=res.summary,
                    trust_level="T4_FALSIFIED",
                    kernel_ms=res.elapsed_ms,
                )
                continue
            if res.passed:
                await emit_event(
                    ts,
                    action=LeverAction.T4_PASSED,
                    model="T4 Screener",
                    title=f"T4 survived: {title}",
                    detail=res.summary,
                    trust_level="T4_NUMERIC",
                    kernel_ms=res.elapsed_ms,
                )
                lean_def = str(prop.get("lean_def") or "").strip()
                if (
                    lean_def
                    and ts.verification_mode == AutopilotVerifyMode.VERIFY
                    and self.verifier is not None
                    and self.lean_state.ready
                ):
                    outcome, node, _ = await self._verify_and_admit(
                        ts,
                        desired_ident=str(prop.get("ident") or "Stored.Synth_Def"),
                        title=title,
                        summary=f"T4-screened definition ({res.precondition_hits} probes)",
                        raw_code=lean_def,
                        proved_by_model="T4→T0 Synthesizer",
                        base_import=base_import,
                        emit_on_success=True,
                        allow_def=True,
                    )
                    if outcome.ok and node is not None:
                        await asyncio.to_thread(self._sync_store_counts, self.stores, ts)
                        await emit_event(
                            ts,
                            action=LeverAction.SYNTHESIZE,
                            model="Lean 4.37.1",
                            title=f"Admitted definition {node.const_name}",
                            detail="Safe total definition compiled to .olean (does not score target until used in a theorem).",
                            const_name=node.const_name,
                            lean_code=node.lean_code,
                            trust_level="T0_KERNEL",
                            kernel_ms=outcome.kernel_ms,
                        )
                        conj = str(prop.get("conjecture_stmt") or "").strip()
                        if conj and len(ts.frontier) < 8:
                            cid = f"synth_{sum(1 for s in ts.frontier if s.id.startswith('synth_')) + 1}"
                            ts.frontier.append(
                                AutopilotSubgoal(
                                    id=cid,
                                    title=_clip(f"Prove {title}", 120),
                                    statement=_clip(conj, 500),
                                    target_ident=f"{node.const_name}_Spec",
                                )
                            )
                        await emit_team(ts)
        await emit_work_point(ts, LeverAction.SYNTHESIZE)

    async def _auto_promote_run(
        self,
        run: _RunState,
        job_store: Any,
        *,
        gigalean_key: str | None = None,
        owner_handle: str = "",
        owner_display_name: str = "",
        owner_affiliation: str = "",
        auth_token: str | None = None,
        emit_event: Any = None,
        dry_run: bool = False,
    ) -> list[Any]:
        from .promotion import promote_job_blocks

        return await promote_job_blocks(
            run,
            stores=self.stores,
            gigalean=self.gigalean,
            job_store=job_store,
            gigalean_key=gigalean_key,
            owner_handle=owner_handle,
            owner_display_name=owner_display_name,
            owner_affiliation=owner_affiliation,
            auth_token=auth_token,
            emit_event=emit_event,
            dry_run=dry_run,
        )
