"""Self-Driving VBM Autoresearch Engine.

Unites VBM v8 isolated kernel-verified ``.olean`` DAG stores + Lean 4.36 + GigaLean
131.4M retrieval with Nonlinearity's Scaling Laws for Autoresearch Agents:
  - Law 1 (Depth): meter effective work ``W`` (newly generated tokens only).
  - Law 2 (Reach): diagnose ``SESSION`` / ``IDEA`` / ``EXECUTION`` stalls and apply
    Clean Refresh, Outside Whole-DAG Review (+ VBM withdrawal), or Escalation.
  - Law 3 (Width): run isolated small sharing teams rotating heterogeneous models
    for zero-audit cross-model ``.olean`` relay, alongside an optional Solo baseline.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path
import re
import time
from typing import Any
import uuid

from .config import Settings
from .gigalean import GigaLeanBridgeError
from .llm import ApiKeys, LlmError, ProviderNotConfiguredError
from .models import (
    AutopilotChallenge,
    AutopilotEventLog,
    AutopilotMode,
    AutopilotStartRequest,
    AutopilotStatus,
    AutopilotSubgoal,
    AutopilotTeamSummary,
    AutopilotWorkPoint,
    BlockNode,
    GigaLeanHit,
    LeverAction,
    ModelId,
    StallFloor,
    SubgoalStatus,
    VerifyOutcome,
)
from .orchestrator import (
    LeanState,
    MAX_CODE_CHARS,
    VerifierProtocol,
    _clip,
    _has_single_theorem,
    keyword_query,
    rename_declared,
)
from .prompts import _LEAN_RULES
from .store_manager import (
    SessionStoreManager,
    declared_ident,
    extract_statement,
    strip_comments,
)

Event = tuple[str, dict[str, Any]]
_DONE = object()
_STORED_REF_RE = re.compile(r"(?<![\w.])(Stored\.[A-Za-z0-9_]+)(?![\w.])")

_MODEL_DISPLAY = {
    ModelId.NEON: "Gemini 4 Neon",
    ModelId.FABLE: "Claude Fable 5.2",
    ModelId.ASTRA: "GPT-6.3-Astra",
}

_ATTEMPT_SYSTEM_PROMPT = (
    "You are an autonomous Lean 4.36 prover inside a Verified Block Model (VBM) autoresearch team. "
    "Output ONE JSON object and nothing else: "
    '{"title": "...", "ident": "Stored.<CamelSlug>", "lean_code": "...", "notes": "one sentence"}'
)

_DECOMPOSE_SYSTEM_PROMPT = (
    "You decompose a mathematical or physics conjecture into a minimal dependency DAG of Lean 4.36 "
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
            "Prove Nicomachus's theorem in Lean 4.36 Core (Init): "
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


# ------------------------------------------------------------------ Lean 4.36 Core snippets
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
    model_by_const: dict[str, str] = field(default_factory=dict)
    verified_count: int = 0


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
            if bool(key_map.get(m)) or (st is not None and getattr(st, "ready", False)):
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
    ) -> tuple[VerifyOutcome, BlockNode | None, list[str]]:
        assert self.verifier is not None
        code = strip_comments(raw_code).strip()
        if not _has_single_theorem(code):
            return (
                VerifyOutcome(
                    ok=False, stage="syntax", ident=desired_ident,
                    error="Lean source must contain exactly one theorem declaration.",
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
        code = rename_declared(code, ident)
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

        v_err = self._verifier_problem()
        if v_err:
            yield ("error", {"message": v_err})
            return

        mathlib, base_import = await self._lean_env()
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
                            "No selected LLM is configured. Login on local CLI (VBM_CHAT_ALLOW_LOCAL_CLI=1), "
                            "add an API key in Settings, or switch to Zero-Key Kernel Demo."
                        )
                    },
                )
                return
            active_models = ready
            if reviewer_model not in ready:
                reviewer_model = ready[0]

        queue: asyncio.Queue[Any] = asyncio.Queue()
        seq_counter = 0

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
            metric_value: float | None = None,
            kernel_ms: float | None = None,
        ) -> None:
            nonlocal seq_counter
            seq_counter += 1
            ev = AutopilotEventLog(
                seq=seq_counter,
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
                metric_value=metric_value,
                effective_work_w=ts.effective_work_w,
                kernel_ms=kernel_ms,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 1),
            )
            await queue.put(("autopilot.event", ev.model_dump(mode="json")))

        async def emit_work_point(ts: _TeamState, kind: LeverAction) -> None:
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
        ]
        seed_subgoals = [sg.model_copy(deep=True) for sg in challenge.seed_subgoals]

        # Initial GigaLean grounding
        gl_hits = await self._search_gigalean(keyword_query(problem), mode="hybrid", verified_only=req.verified_only)

        # Optional custom decomposition in live mode
        if req.mode == AutopilotMode.LIVE and challenge.id == "custom":
            try:
                override = req.model_overrides.get(reviewer_model.value)
                data, usage = await self.llm.complete_json(
                    reviewer_model,
                    _DECOMPOSE_SYSTEM_PROMPT,
                    (
                        f"Problem:\n{problem}\n\n"
                        f"Environment: {'Mathlib 4' if mathlib else 'Lean 4.36 Core (Init only, no Mathlib)'}\n"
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
                    for idx, b in enumerate(raw_basins[:4]):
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
                )
            )

        yield (
            "autopilot.start",
            {
                "run_id": run_id,
                "mode": req.mode.value,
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
                        reviewer_model, gl_hits, cli_sem, emit_event, emit_work_point, emit_team,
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

        # Pick winner
        winner = self._pick_winner(challenge, teams)
        yield (
            "autopilot.done",
            {
                "run_id": run_id,
                "elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 1),
                "winner_team_id": winner.team_id if winner else None,
                "winner_label": winner.label if winner else None,
                "total_effective_work_w": sum(ts.effective_work_w for ts in teams),
                "total_input_tokens": sum(ts.input_tokens for ts in teams),
                "total_verified_blocks": sum(ts.verified_count for ts in teams),
                "teams": [_team_summary(ts).model_dump(mode="json") for ts in teams],
            },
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
            if not outcome.ok or node is None:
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

            await asyncio.to_thread(self._sync_store_counts, self.stores, ts)
            metric_val: float | None = None
            if challenge.goal_kind == "bound_tighten" and extractor is not None:
                metric_val = extractor(outcome.pretty_type)
                if _is_better_metric(challenge.metric_direction, metric_val, ts.best_metric):
                    ts.best_metric = metric_val
            if act.subgoal_id:
                for sg in ts.frontier:
                    if sg.id == act.subgoal_id:
                        sg.status = SubgoalStatus.VERIFIED
                        sg.verified_const_name = node.const_name
                        sg.proved_by_model = m_label
                        sg.metric_value = metric_val
                        sg.attempts += 1

            ts.last_stall_floor = StallFloor.NONE
            await emit_event(
                ts,
                action=LeverAction.VERIFIED,
                model=m_label,
                title=act.title,
                detail=act.detail + (f" · deps: {', '.join(node.direct_dep_names)}" if node.direct_dep_names else ""),
                const_name=node.const_name,
                lean_code=act.lean_code,
                metric_value=metric_val,
                kernel_ms=outcome.kernel_ms,
            )
            if relayed_from:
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
                await emit_event(
                    ts,
                    action=LeverAction.SOLVED,
                    model=m_label,
                    title=f"{ts.label} solved {challenge.title}",
                    detail=(
                        f"Certified {challenge.metric_label}: {ts.best_metric:g}"
                        if challenge.goal_kind == "bound_tighten" and ts.best_metric is not None
                        else f"All {len(ts.frontier)} subgoals verified in Lean 4.36."
                    ),
                    const_name=node.const_name,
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
    ) -> None:
        extractor = _BOUND_EXTRACTORS.get(challenge.id)
        per_team_budget = max(1000, req.max_work_tokens // max(1, req.team_count + (1 if req.include_solo_baseline else 0)))
        consecutive_fails = 0
        refreshes_since_progress = 0
        force_model: ModelId | None = None
        hits = list(initial_hits)

        await emit_event(
            ts,
            action=LeverAction.DECOMPOSE,
            title=f"Started {ts.label} (Live LLM)",
            detail=f"Basin: {ts.strategy_basin} · budget W ≤ {per_team_budget:,} tok",
            model=_MODEL_DISPLAY.get(ts.model_ids[0], ts.model_ids[0].value),
        )
        await emit_team(ts)

        while ts.rounds < req.max_rounds and ts.effective_work_w < per_team_budget and not ts.solved:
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

            try:
                if cli_sem is not None:
                    async with cli_sem:
                        data, usage = await self.llm.complete_json(
                            worker_model, _ATTEMPT_SYSTEM_PROMPT, prompt,
                            api_keys=api_keys, model_override=override, max_tokens=2600,
                        )
                else:
                    data, usage = await self.llm.complete_json(
                        worker_model, _ATTEMPT_SYSTEM_PROMPT, prompt,
                        api_keys=api_keys, model_override=override, max_tokens=2600,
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
                outcome, node, relayed_from = await self._verify_and_admit(
                    ts,
                    desired_ident=ident,
                    title=title,
                    summary=notes,
                    raw_code=lean_code,
                    proved_by_model=worker_label,
                    base_import=base_import,
                    emit_on_success=True,
                )
                if outcome.ok and node is not None:
                    await asyncio.to_thread(self._sync_store_counts, self.stores, ts)
                    consecutive_fails = 0
                    refreshes_since_progress = 0
                    ts.last_stall_floor = StallFloor.NONE

                    metric_val: float | None = None
                    if challenge.goal_kind == "bound_tighten" and extractor is not None:
                        metric_val = extractor(outcome.pretty_type)
                        if _is_better_metric(challenge.metric_direction, metric_val, ts.best_metric):
                            ts.best_metric = metric_val
                    if active_sg is not None:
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
                            active_sg.verified_const_name = node.const_name
                            active_sg.proved_by_model = worker_label
                            active_sg.metric_value = metric_val

                    await emit_event(
                        ts,
                        action=LeverAction.VERIFIED,
                        model=worker_label,
                        title=title,
                        detail=notes + (f" · deps: {', '.join(node.direct_dep_names)}" if node.direct_dep_names else ""),
                        const_name=node.const_name,
                        lean_code=node.lean_code,
                        metric_value=metric_val,
                        kernel_ms=outcome.kernel_ms,
                    )
                    if relayed_from:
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
                        await emit_event(
                            ts,
                            action=LeverAction.SOLVED,
                            model=worker_label,
                            title=f"{ts.label} solved {challenge.title}",
                            detail=(
                                f"Kernel-certified {challenge.metric_label}: {ts.best_metric:g}"
                                if challenge.goal_kind == "bound_tighten" and ts.best_metric is not None
                                else f"All {len(ts.frontier)} subgoals kernel-verified."
                            ),
                            const_name=node.const_name,
                            metric_value=ts.best_metric,
                        )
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
                            cli_sem, emit_event, emit_work_point,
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
    ) -> None:
        rev_label = _MODEL_DISPLAY.get(reviewer_model, reviewer_model.value)
        override = req.model_overrides.get(reviewer_model.value)
        block_lines = "\n".join(
            f"- {b.const_name} : {(b.pretty_type or b.statement)[:180]}" for b in active_blocks[:16]
        ) or "  (none)"
        sg_lines = "\n".join(
            f"- [{s.status.value}] {s.id}: {s.title} — {s.statement[:140]}" for s in ts.frontier
        ) or "  (none)"
        # Stateless outside review: zero worker_scratchpad included!
        review_prompt = (
            f"PROBLEM: {challenge.problem}\n"
            f"CURRENT BASIN: {ts.strategy_basin}\n"
            f"BEST METRIC: {ts.best_metric} (target: {challenge.target_metric})\n\n"
            f"ACTIVE VERIFIED BLOCKS:\n{block_lines}\n"
            f"RETIRED: {', '.join(retired[:20]) or '(none)'}\n\n"
            f"SUBGOAL FRONTIER:\n{sg_lines}\n\n"
            f"DEAD ENDS:\n" + ("\n".join(f"- {d}" for d in ts.dead_ends[-8:]) or "  (none)") + "\n\n"
            f"GIGALEAN HITS:\n" + ("\n".join(f"- {h.name} [{h.repo}]" for h in hits[:6]) or "  (none)")
        )
        try:
            if cli_sem is not None:
                async with cli_sem:
                    data, usage = await self.llm.complete_json(
                        reviewer_model, _REVIEW_SYSTEM_PROMPT, review_prompt,
                        api_keys=api_keys, model_override=override, max_tokens=1200,
                    )
            else:
                data, usage = await self.llm.complete_json(
                    reviewer_model, _REVIEW_SYSTEM_PROMPT, review_prompt,
                    api_keys=api_keys, model_override=override, max_tokens=1200,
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
            "ENVIRONMENT: Mathlib 4 is loaded."
            if mathlib
            else "ENVIRONMENT: Lean 4.36 Core (`Init`) ONLY — no Mathlib. Use Nat, Int, Bool, List, Prop and core tactics (`omega`, `simp`, `induction`, `exact`, `rw`, `have`)."
        )
        blocks_txt = "\n".join(
            f"- {b.const_name} : {(b.pretty_type or b.statement).replace(chr(10), ' ')[:200]}"
            for b in active_blocks[:16]
        ) or "  (none yet)"
        hits_txt = "\n".join(
            f"- {h.name} [{h.repo}]" for h in hits[:6] if h.kind != "module"
        ) or "  (none)"
        dead_txt = "\n".join(f"- {d}" for d in ts.dead_ends[-6:]) or "  (none)"
        scratch_txt = "\n".join(f"- {s}" for s in ts.scratchpad[-4:]) or "  (fresh context)"
        goal_txt = (
            f"TARGET SUBGOAL ({active_sg.id}): {active_sg.title}\nStatement: {active_sg.statement}"
            + (f"\nSuggested ident: {active_sg.target_ident}" if active_sg.target_ident else "")
            if active_sg is not None
            else f"GOAL: Improve {challenge.metric_label} (current best: {ts.best_metric}, target: {challenge.target_metric})."
        )
        return (
            f"PROBLEM: {challenge.problem}\n"
            f"STRATEGY BASIN: {ts.strategy_basin}\n"
            f"{goal_txt}\n\n"
            f"{_LEAN_RULES}\n{env}\n\n"
            f"ACTIVE VERIFIED BLOCKS (reusable by exact name):\n{blocks_txt}\n"
            f"RETIRED NAMES (forbidden): {', '.join(retired[:20]) or '(none)'}\n\n"
            f"GIGALEAN HITS (orientation only):\n{hits_txt}\n\n"
            f"DEAD ENDS (avoid repeating):\n{dead_txt}\n\n"
            f"RECENT WORKING NOTES:\n{scratch_txt}\n\n"
            'Reply with ONE JSON object: {"title": "...", "ident": "Stored.<Name>", "lean_code": "...", "notes": "..."}'
        )
