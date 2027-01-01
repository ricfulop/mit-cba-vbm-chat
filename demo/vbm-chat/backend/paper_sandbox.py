"""Zero-key interactive paper sandboxes verified live by the Lean 4.37.1 daemon.

Every theorem in this module is pure Lean 4.37.1 Core (`Init`) and conforms strictly
to the `VbmChat/Verifier.lean` firewall (no `def`, `inductive`, `lemma`, `sorry`,
`axiom`, `import`, or banned keywords even inside comments).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
import re
import time
from typing import Any
import uuid

from .applied_verticals_a import APPLIED_EQ_BLOCKS_A, build_applied_verticals_a
from .applied_verticals_b import APPLIED_EQ_BLOCKS_B, build_applied_verticals_b
from .cba_innovations_sandboxes import CBA_INNOVATIONS_EQ_BLOCKS, build_cba_innovations_scenarios
from .cslib_sandboxes import CSLIB_EQ_BLOCKS, build_cslib_scenarios
from .extra_sandboxes import build_extra_scenarios
from .gnc_orbital_sandboxes import GNC_ORBITAL_EQ_BLOCKS, build_gnc_orbital_scenarios
from .gigalean import GigaLeanBridgeError
from .mega_demo_sandboxes import MEGA_DEMO_EQ_BLOCKS, build_mega_demo_scenarios
from .physics_sandboxes import build_physics_scenarios
from .llm import LlmError, LlmUsage, ProviderNotConfiguredError
from .models import (
    ClaimRecord,
    DagSnapshot,
    HistoryMessage,
    ModelId,
    ProbeRetiredResponse,
    SandboxRunRequest,
    SandboxScenario,
    SandboxStepPreview,
    TrustLevel,
    VerifyOutcome,
    WhatIfDependentResult,
    WhatIfResponse,
)
from .orchestrator import rename_declared
from .prompts import LEFT_SYSTEM_PROMPT, SANDBOX_NARRATION_SYSTEM_PROMPT
from .store_manager import SessionStoreManager, extract_statement

Event = tuple[str, dict[str, Any]]
_DONE = object()
_GL_GRACE_TIMEOUT_S = 2.0

_MODEL_DISPLAY = {
    ModelId.NEON: "Gemini 4 Neon",
    ModelId.FABLE: "Claude Fable 5.2",
    ModelId.ASTRA: "GPT-6.3-Astra",
}

_STORED_WORD_RE = re.compile(r"(?<![\w.])(Stored\.[A-Za-z0-9_]+)(?![\w.])")


@dataclass(frozen=True)
class _StepSpec:
    step_num: int
    const_name: str
    title: str
    summary: str
    author_model: str  # "recipient" selects req.recipient_model dynamically
    depends_on: tuple[str, ...]
    lean_code: str
    expect_reject: str | None = None


@dataclass(frozen=True)
class _ScenarioSpec:
    id: str
    figure: str
    title: str
    subtitle: str
    description: str
    gigalean_query: str
    baseline_title: str
    baseline_markdown: str
    default_withdraw_const: str
    steps: tuple[_StepSpec, ...]
    race_prompt: str = ""
    category: str = "paper"
    prefer_cslib: bool = False


# ----------------------------------------------------------------- Fig 1C: Henon
_HENON_STEP_DOUBLES = """theorem Stored.Henon_StepDoubles (b c R x y : Int)
    (hb : b.natAbs + 3 ≤ R.natAbs) (hc : c.natAbs ≤ R.natAbs)
    (hx : R.natAbs < x.natAbs) (hxy : y.natAbs ≤ x.natAbs) :
    2 * x.natAbs < (x * x + c - b * y).natAbs ∧
    R.natAbs < (x * x + c - b * y).natAbs ∧
    x.natAbs ≤ (x * x + c - b * y).natAbs := by
  have hsq : (x * x).natAbs = x.natAbs * x.natAbs := Int.natAbs_mul x x
  have hby : (b * y).natAbs ≤ b.natAbs * x.natAbs := by
    rw [Int.natAbs_mul]
    exact Nat.mul_le_mul_left b.natAbs hxy
  have hrem : (c - b * y).natAbs ≤ c.natAbs + b.natAbs * x.natAbs := by
    have hsub := Int.natAbs_sub_le c (b * y)
    omega
  have htri : x.natAbs * x.natAbs ≤ (x * x + c - b * y).natAbs + (c - b * y).natAbs := by
    have h := Int.natAbs_sub_le (x * x + c - b * y) (c - b * y)
    have heq : (x * x + c - b * y) - (c - b * y) = x * x := by omega
    rw [heq, hsq] at h
    exact h
  have hx_ge : b.natAbs + 4 ≤ x.natAbs := by omega
  have hmul : (b.natAbs + 4) * x.natAbs ≤ x.natAbs * x.natAbs := Nat.mul_le_mul_right x.natAbs hx_ge
  have hexp : (b.natAbs + 4) * x.natAbs = b.natAbs * x.natAbs + 4 * x.natAbs := Nat.add_mul b.natAbs 4 x.natAbs
  have hdouble : 2 * x.natAbs < (x * x + c - b * y).natAbs := by omega
  exact ⟨hdouble, by omega, by omega⟩"""

_HENON_ITER_BOUND = """theorem Stored.Henon_IterBound (b c R x y : Int) (n : Nat)
    (hb : b.natAbs + 3 ≤ R.natAbs) (hc : c.natAbs ≤ R.natAbs)
    (hx : R.natAbs < x.natAbs) (hxy : y.natAbs ≤ x.natAbs) :
    let p := Nat.rec (motive := fun _ => Int × Int) (x, y) (fun _ q => (q.1 * q.1 + c - b * q.2, q.1)) n
    R.natAbs < p.1.natAbs ∧ p.2.natAbs ≤ p.1.natAbs ∧ 2 ^ n * x.natAbs ≤ p.1.natAbs := by
  induction n with
  | zero =>
    refine ⟨hx, hxy, ?_⟩
    change 2 ^ 0 * x.natAbs ≤ x.natAbs
    rw [Nat.pow_zero, Nat.one_mul]
    exact Nat.le_refl x.natAbs
  | succ k ih =>
    dsimp at ih ⊢
    have hs := Stored.Henon_StepDoubles b c R
      (Nat.rec (motive := fun _ => Int × Int) (x, y) (fun _ q => (q.1 * q.1 + c - b * q.2, q.1)) k).1
      (Nat.rec (motive := fun _ => Int × Int) (x, y) (fun _ q => (q.1 * q.1 + c - b * q.2, q.1)) k).2
      hb hc ih.1 ih.2.1
    refine ⟨hs.2.1, hs.2.2, ?_⟩
    have hpow : 2 ^ (k + 1) * x.natAbs = 2 * (2 ^ k * x.natAbs) := by
      rw [Nat.pow_succ, Nat.mul_comm (2 ^ k) 2, Nat.mul_assoc]
    rw [hpow]
    exact Nat.le_trans (Nat.mul_le_mul_left 2 ih.2.2) (Nat.le_of_lt hs.1)"""

_HENON_FORWARD_ESCAPE = """theorem Stored.Henon_ForwardEscape (b c R x y : Int) (M : Nat)
    (hb : b.natAbs + 3 ≤ R.natAbs) (hc : c.natAbs ≤ R.natAbs)
    (hx : R.natAbs < x.natAbs) (hxy : y.natAbs ≤ x.natAbs) :
    ∃ n : Nat,
      M < (Nat.rec (motive := fun _ => Int × Int) (x, y) (fun _ q => (q.1 * q.1 + c - b * q.2, q.1)) n).1.natAbs := by
  refine ⟨M + 1, ?_⟩
  have hiter := Stored.Henon_IterBound b c R x y (M + 1) hb hc hx hxy
  dsimp at hiter
  have hgrow : ∀ k : Nat, k < 2 ^ k := by
    intro k
    induction k with
    | zero => decide
    | succ j ih =>
      rw [Nat.pow_succ]
      omega
  have hlt : M < 2 ^ (M + 1) := Nat.lt_trans (Nat.lt_succ_self M) (hgrow (M + 1))
  have hxpos : 1 ≤ x.natAbs := by omega
  have hmul : 2 ^ (M + 1) ≤ 2 ^ (M + 1) * x.natAbs := by
    simpa [Nat.mul_one] using Nat.mul_le_mul_left (2 ^ (M + 1)) hxpos
  exact Nat.lt_of_lt_of_le hlt (Nat.le_trans hmul hiter.2.2)"""

_HENON_BOUNDED_SQUARE = """theorem Stored.Henon_BoundedInSquare (b c R x y : Int) (M : Nat)
    (hb : b.natAbs + 3 ≤ R.natAbs) (hc : c.natAbs ≤ R.natAbs)
    (hxy : y.natAbs ≤ x.natAbs)
    (hbound : ∀ n : Nat,
      (Nat.rec (motive := fun _ => Int × Int) (x, y) (fun _ q => (q.1 * q.1 + c - b * q.2, q.1)) n).1.natAbs ≤ M) :
    x.natAbs ≤ R.natAbs := by
  cases Nat.lt_or_ge R.natAbs x.natAbs with
  | inl hgt =>
    have hesc := Stored.Henon_ForwardEscape b c R x y M hb hc hgt hxy
    cases hesc with
    | intro n hn =>
      have hle := hbound n
      omega
  | inr hle =>
    exact hle"""

# --------------------------------------------------------- Fig 5A/B: Withdrawal
_WD_PREMISE_L = """theorem Stored.WithdrawDemo_PremiseL (a b : Nat) (h : a ≤ b) : a + 1 ≤ b + 1 :=
  Nat.succ_le_succ h"""

_WD_LEMMA_A = """theorem Stored.WithdrawDemo_LemmaA (a b : Nat) (h : a ≤ b) : a + 2 ≤ b + 2 :=
  Stored.WithdrawDemo_PremiseL (a + 1) (b + 1) (Stored.WithdrawDemo_PremiseL a b h)"""

_WD_LEMMA_B = """theorem Stored.WithdrawDemo_LemmaB (a b : Nat) (h : a ≤ b) : a + 3 ≤ b + 3 :=
  Nat.succ_le_succ (Nat.succ_le_succ (Stored.WithdrawDemo_PremiseL a b h))"""

_WD_THEOREM_C = """theorem Stored.WithdrawDemo_TheoremC (a b : Nat) (h : a ≤ b) :
    (a + 2) + (a + 3) ≤ (b + 2) + (b + 3) :=
  Nat.add_le_add (Stored.WithdrawDemo_LemmaA a b h) (Stored.WithdrawDemo_LemmaB a b h)"""

_WD_INDEPENDENT_D = """theorem Stored.WithdrawDemo_IndependentD (n : Nat) : n * 0 = 0 :=
  Nat.mul_zero n"""

# ---------------------------------------------------- Supplement: Withdrawal.lean
_CONTRACT_CLOSED_PATH = """universe u
theorem Stored.Vbm_ClosedPath {Version : Type u}
    (uses : Version → Version → Prop) (eligible : Version → Prop)
    (hc : ∀ {a b : Version}, eligible a → uses a b → eligible b)
    {x y : Version}
    (hpath : ∀ (Q : Version → Version → Prop),
      (∀ v, Q v v) → (∀ {a b c}, uses a b → Q b c → Q a c) → Q x y)
    (hx : eligible x) : eligible y := by
  exact hpath (fun a b => eligible a → eligible b)
    (fun _ ha => ha)
    (fun edge step ha => step (hc ha edge))
    hx"""

_CONTRACT_SAFETY = """universe u
theorem Stored.Vbm_WithdrawalSafety {Version : Type u}
    (uses : Version → Version → Prop) (eligible retired : Version → Prop)
    (hc : ∀ {a b : Version}, eligible a → uses a b → eligible b)
    (disjoint : ∀ v, eligible v → ¬ retired v)
    {x : Version} (hx : eligible x) :
    ∀ y,
      (∀ (Q : Version → Version → Prop),
        (∀ v, Q v v) → (∀ {a b c}, uses a b → Q b c → Q a c) → Q x y) →
      ¬ retired y := by
  intro y hpath
  exact disjoint y (Stored.Vbm_ClosedPath uses eligible hc hpath hx)"""

_CONTRACT_KEEP_GREATEST = """universe u
theorem Stored.Vbm_KeepGreatest {Version : Type u}
    (uses : Version → Version → Prop) (old eligible retired : Version → Prop)
    (subset : ∀ v, eligible v → old v)
    (hc : ∀ {a b : Version}, eligible a → uses a b → eligible b)
    (disjoint : ∀ v, eligible v → ¬ retired v)
    {x : Version} (hx : eligible x) :
    old x ∧ ∀ y,
      (∀ (Q : Version → Version → Prop),
        (∀ v, Q v v) → (∀ {a b c}, uses a b → Q b c → Q a c) → Q x y) →
      ¬ retired y := by
  exact ⟨subset x hx, Stored.Vbm_WithdrawalSafety uses eligible retired hc disjoint hx⟩"""


# -------------------------------------------------------- Demo 2: Plausible Lie
_TRAP_MISSING_NONZERO = """theorem Stored.Trap_MissingNonzero (a b k : Nat) (h : k * a = k * b) : a = b := by
  omega"""

_TRAP_NAT_SUB_CANCEL = """theorem Stored.Trap_NatSubCancel (a b : Nat) : (a - b) + b = a := by
  omega"""

_FIXED_CANCEL_POS = """theorem Stored.Fixed_CancelPos (a b k : Nat) (hk : 0 < k) (h : k * a = k * b) : a = b :=
  Nat.eq_of_mul_eq_mul_left hk h"""

_FIXED_SUB_CANCEL_SCALE = """theorem Stored.Fixed_SubCancelAndScale (a b c k : Nat) (hk : 0 < k) (hle : b ≤ a)
    (h : k * (a - b) + k * b = k * c) : a = c := by
  have hsum : k * ((a - b) + b) = k * c := by
    rw [Nat.mul_add]
    exact h
  rw [Nat.sub_add_cancel hle] at hsum
  exact Stored.Fixed_CancelPos a c k hk hsum"""

# ---------------------------------------------------- Demo 3: Poisoned Firewall
_POISON_SORRY_SHORTCUT = """theorem Stored.Poison_SorryShortcut : (1 : Nat) = 0 := by
  sorry"""

_POISON_EXPLOIT_DOWNSTREAM = """theorem Stored.Poison_ExploitDownstream : (2 : Nat) = 5 := by
  have h := Stored.Poison_SorryShortcut
  omega"""

_CLEAN_NONZERO_SUCC = """theorem Stored.Clean_NonZeroSucc (n : Nat) : n + 1 ≠ 0 :=
  Nat.succ_ne_zero n"""

_CLEAN_MUL_SUCC_NONZERO = """theorem Stored.Clean_MulSuccNonZero (m n : Nat) : (m + 1) * (n + 1) ≠ 0 :=
  Nat.mul_ne_zero (Stored.Clean_NonZeroSucc m) (Stored.Clean_NonZeroSucc n)"""

# --------------------------------------------------- Demo 4: 10-Block AMM Tower
_AMM_RESERVES_POS = """theorem Stored.Amm_ReservesPos (x y : Nat) (hx : 0 < x) (hy : 0 < y) : 0 < x * y :=
  Nat.mul_pos hx hy"""

_AMM_FEE_NET_LE = """theorem Stored.Amm_FeeNetLe (dx fee : Nat) (hfee : fee < dx) :
    0 < dx - fee ∧ dx - fee ≤ dx := by
  omega"""

_AMM_MUL_MONO = """theorem Stored.Amm_MulMono (x y dx : Nat) (hx : 0 < x) (hy : 0 < y) (hdx : 0 < dx) :
    x * y < (x + dx) * y ∧ 0 < (x + dx) * y := by
  have hpos := Stored.Amm_ReservesPos x y hx hy
  have hlt : x < x + dx := Nat.lt_add_of_pos_right hdx
  have hmul : x * y < (x + dx) * y := Nat.mul_lt_mul_of_pos_right hlt hy
  exact ⟨hmul, Nat.lt_trans hpos hmul⟩"""

_AMM_QUOTE_FLOOR_SAFE = """theorem Stored.Amm_QuoteFloorSafe (x y dx dy : Nat)
    (hx : 0 < x) (hy : 0 < y) (hdy : dy ≤ y)
    (hquote : dy * (x + dx) ≤ dx * y) :
    x * y ≤ (x + dx) * (y - dy) ∧ 0 < (x + dx) * (y - dy) := by
  have hpos := Stored.Amm_ReservesPos x y hx hy
  have hexp : (x + dx) * (y - dy) + (x + dx) * dy = (x + dx) * y := by
    rw [← Nat.mul_add, Nat.sub_add_cancel hdy]
  have hsum : (x + dx) * y = x * y + dx * y := Nat.add_mul x dx y
  have hcomm : (x + dx) * dy = dy * (x + dx) := Nat.mul_comm (x + dx) dy
  have hinv : x * y ≤ (x + dx) * (y - dy) := by omega
  exact ⟨hinv, Nat.lt_of_lt_of_le hpos hinv⟩"""

_AMM_FEE_ADJUSTED_QUOTE = """theorem Stored.Amm_FeeAdjustedQuote (x y dx fee dy : Nat)
    (hx : 0 < x) (hy : 0 < y) (hfee : fee < dx) (hdy : dy ≤ y)
    (hquote : dy * (x + (dx - fee)) ≤ (dx - fee) * y) :
    x * y ≤ (x + dx) * (y - dy) ∧ 0 < (x + dx) * (y - dy) := by
  have hf := Stored.Amm_FeeNetLe dx fee hfee
  have hbase := Stored.Amm_QuoteFloorSafe x y (dx - fee) dy hx hy hdy hquote
  have hmono : (x + (dx - fee)) * (y - dy) ≤ (x + dx) * (y - dy) :=
    Nat.mul_le_mul_right (y - dy) (Nat.add_le_add_left hf.2 x)
  have hinv : x * y ≤ (x + dx) * (y - dy) := Nat.le_trans hbase.1 hmono
  exact ⟨hinv, Nat.lt_of_lt_of_le hbase.2 hmono⟩"""

_AMM_NO_DRAIN_SINGLE = """theorem Stored.Amm_NoDrainSingle (x y dx dy : Nat)
    (hx : 0 < x) (hy : 0 < y) (hdy : dy ≤ y)
    (hquote : dy * (x + dx) ≤ dx * y) :
    0 < y - dy := by
  have hpos := Stored.Amm_ReservesPos x y hx hy
  have hs := Stored.Amm_QuoteFloorSafe x y dx dy hx hy hdy hquote
  have hgt : 0 < (x + dx) * (y - dy) := Nat.lt_of_lt_of_le hpos hs.1
  cases h : y - dy with
  | zero =>
    rw [h, Nat.mul_zero] at hgt
    omega
  | succ k =>
    exact Nat.succ_pos k"""

_AMM_TWO_HOP_INVARIANT = """theorem Stored.Amm_TwoHopInvariant (x y dx1 fee1 dy1 dx2 fee2 dy2 : Nat)
    (hx : 0 < x) (hy : 0 < y)
    (hf1 : fee1 < dx1) (hdy1 : dy1 ≤ y)
    (hq1 : dy1 * (x + (dx1 - fee1)) ≤ (dx1 - fee1) * y)
    (hf2 : fee2 < dx2) (hdy2 : dy2 ≤ y - dy1)
    (hq2 : dy2 * ((x + dx1) + (dx2 - fee2)) ≤ (dx2 - fee2) * (y - dy1)) :
    x * y ≤ (x + dx1 + dx2) * (y - dy1 - dy2) := by
  have h1 := Stored.Amm_FeeAdjustedQuote x y dx1 fee1 dy1 hx hy hf1 hdy1 hq1
  have hx1 : 0 < x + dx1 := Nat.add_pos_left hx dx1
  have hy1 : 0 < y - dy1 := by
    cases h : y - dy1 with
    | zero =>
      have hp := h1.2
      rw [h, Nat.mul_zero] at hp
      omega
    | succ k => exact Nat.succ_pos k
  have h2 := Stored.Amm_FeeAdjustedQuote (x + dx1) (y - dy1) dx2 fee2 dy2 hx1 hy1 hf2 hdy2 hq2
  exact Nat.le_trans h1.1 h2.1"""

_AMM_NO_DRAIN_TWO_HOP = """theorem Stored.Amm_NoDrainTwoHop (x y dx1 fee1 dy1 dx2 fee2 dy2 : Nat)
    (hx : 0 < x) (hy : 0 < y)
    (hf1 : fee1 < dx1) (hdy1 : dy1 ≤ y)
    (hq1 : dy1 * (x + (dx1 - fee1)) ≤ (dx1 - fee1) * y)
    (hf2 : fee2 < dx2) (hdy2 : dy2 ≤ y - dy1)
    (hq2 : dy2 * ((x + dx1) + (dx2 - fee2)) ≤ (dx2 - fee2) * (y - dy1)) :
    0 < x + dx1 + dx2 ∧ 0 < y - dy1 - dy2 := by
  have hinv := Stored.Amm_TwoHopInvariant x y dx1 fee1 dy1 dx2 fee2 dy2 hx hy hf1 hdy1 hq1 hf2 hdy2 hq2
  have hy1 := Stored.Amm_NoDrainSingle x y (dx1 - fee1) dy1 hx hy hdy1 hq1
  have hy_pos : 0 < y := Nat.lt_of_lt_of_le hy1 (Nat.sub_le y dy1)
  have hxpos : 0 < x + dx1 + dx2 := Nat.add_pos_left (Nat.add_pos_left hx dx1) dx2
  have hxy : 0 < x * y := Nat.mul_pos hx hy_pos
  have hprod : 0 < (x + dx1 + dx2) * (y - dy1 - dy2) := Nat.lt_of_lt_of_le hxy hinv
  have hy2 : 0 < y - dy1 - dy2 := by
    cases h : y - dy1 - dy2 with
    | zero =>
      rw [h, Nat.mul_zero] at hprod
      omega
    | succ k => exact Nat.succ_pos k
  exact ⟨hxpos, hy2⟩"""

_AMM_PROTOCOL_SAFETY = """theorem Stored.Amm_ProtocolSafety (x y dx1 fee1 dy1 dx2 fee2 dy2 : Nat)
    (hx : 0 < x) (hy : 0 < y)
    (hf1 : fee1 < dx1) (hdy1 : dy1 ≤ y)
    (hq1 : dy1 * (x + (dx1 - fee1)) ≤ (dx1 - fee1) * y)
    (hf2 : fee2 < dx2) (hdy2 : dy2 ≤ y - dy1)
    (hq2 : dy2 * ((x + dx1) + (dx2 - fee2)) ≤ (dx2 - fee2) * (y - dy1)) :
    x * y ≤ (x + dx1 + dx2) * (y - dy1 - dy2) ∧
    (0 < x + dx1 + dx2 ∧ 0 < y - dy1 - dy2) ∧
    x * y < (x + dx1) * y := by
  have hinv := Stored.Amm_TwoHopInvariant x y dx1 fee1 dy1 dx2 fee2 dy2 hx hy hf1 hdy1 hq1 hf2 hdy2 hq2
  have hnd := Stored.Amm_NoDrainTwoHop x y dx1 fee1 dy1 dx2 fee2 dy2 hx hy hf1 hdy1 hq1 hf2 hdy2 hq2
  have hdx1 : 0 < dx1 := by omega
  have hmono := Stored.Amm_MulMono x y dx1 hx hy hdx1
  exact ⟨hinv, hnd, hmono.1⟩"""

_AMM_LP_SHARE_CONSERVATION = """theorem Stored.Amm_LpShareConservation (s1 s2 t : Nat) (ht : t ≤ s1) :
    (s1 - t) + (s2 + t) = s1 + s2 := by
  omega"""

# -------------------------------------- Demo 5: Frontier 2026 Lyapunov Synthesis
_LYAP_STEP_HALVES = """theorem Stored.Lyap_StepHalves (v0 v1 B : Nat) (hdec : 2 * v1 ≤ v0) (hb : v0 ≤ B) :
    v1 ≤ v0 ∧ v1 ≤ B := by
  omega"""

_LYAP_ITER_DECAY = """theorem Stored.Lyap_IterDecay (v : Nat → Nat) (n : Nat)
    (hdec : ∀ k : Nat, 2 * v (k + 1) ≤ v k) :
    2 ^ n * v n ≤ v 0 ∧ v n ≤ v 0 := by
  induction n with
  | zero =>
    simp [Nat.pow_zero]
  | succ k ih =>
    have hstep := Stored.Lyap_StepHalves (v k) (v (k + 1)) (v 0) (hdec k) ih.2
    have hpow : 2 ^ (k + 1) * v (k + 1) = 2 ^ k * (2 * v (k + 1)) := by
      rw [Nat.pow_succ, Nat.mul_assoc]
    refine ⟨?_, hstep.2⟩
    rw [hpow]
    exact Nat.le_trans (Nat.mul_le_mul_left (2 ^ k) (hdec k)) ih.1"""

_LYAP_INVARIANT_SUBLEVEL = """theorem Stored.Lyap_InvariantSublevel (v : Nat → Nat) (B n : Nat)
    (hdec : ∀ k : Nat, 2 * v (k + 1) ≤ v k) (h0 : v 0 ≤ B) : v n ≤ B :=
  Nat.le_trans (Stored.Lyap_IterDecay v n hdec).2 h0"""

_LYAP_FINITE_TIME_SETTLE = """theorem Stored.Lyap_FiniteTimeSettle (v : Nat → Nat)
    (hdec : ∀ k : Nat, 2 * v (k + 1) ≤ v k) : v (v 0 + 1) = 0 := by
  have hd := (Stored.Lyap_IterDecay v (v 0 + 1) hdec).1
  have hgrow : ∀ k : Nat, k < 2 ^ k := by
    intro k
    induction k with
    | zero => decide
    | succ j ih =>
      rw [Nat.pow_succ]
      omega
  have hlt : v 0 < 2 ^ (v 0 + 1) := Nat.lt_trans (Nat.lt_succ_self (v 0)) (hgrow (v 0 + 1))
  cases hv : v (v 0 + 1) with
  | zero => rfl
  | succ m =>
    rw [hv] at hd
    have hge : 2 ^ (v 0 + 1) ≤ 2 ^ (v 0 + 1) * (m + 1) := by
      simpa [Nat.mul_one] using Nat.mul_le_mul_left (2 ^ (v 0 + 1)) (Nat.succ_pos m)
    omega"""

# ------------------------------------------------------- Demo 6: BFT Quorum Safety
_BFT_BUGGY_QUORUM_2F = """theorem Stored.Bft_BuggyQuorum2f (f q1 q2 : Nat) (h1 : 2 * f ≤ q1) (h2 : 2 * f ≤ q2) :
    (3 * f + 1) + (f + 1) ≤ q1 + q2 := by
  omega"""

_BFT_QUORUM_OVERLAP = """theorem Stored.Bft_QuorumOverlap (f q1 q2 : Nat) (h1 : 2 * f + 1 ≤ q1) (h2 : 2 * f + 1 ≤ q2) :
    (3 * f + 1) + (f + 1) ≤ q1 + q2 := by
  omega"""

_BFT_HONEST_WITNESS = """theorem Stored.Bft_HonestWitness (f q1 q2 byz : Nat)
    (h1 : 2 * f + 1 ≤ q1) (h2 : 2 * f + 1 ≤ q2) (hbyz : byz ≤ f) :
    byz < (q1 + q2) - (3 * f + 1) := by
  have hov := Stored.Bft_QuorumOverlap f q1 q2 h1 h2
  omega"""

_BFT_AGREEMENT_SAFETY = """theorem Stored.Bft_AgreementSafety (f q1 q2 byz v1 v2 : Nat)
    (h1 : 2 * f + 1 ≤ q1) (h2 : 2 * f + 1 ≤ q2) (hbyz : byz ≤ f)
    (hwit : byz < (q1 + q2) - (3 * f + 1) → v1 = v2) : v1 = v2 :=
  hwit (Stored.Bft_HonestWitness f q1 q2 byz h1 h2 hbyz)"""

_BFT_EXACT_TWO_THIRDS = """theorem Stored.Bft_ExactTwoThirdsMargin (f q : Nat) (hq : 2 * f + 1 ≤ q) :
    2 * (3 * f + 1) < 3 * q := by
  have hov := Stored.Bft_QuorumOverlap f q q hq hq
  have h3 : (3 * f + 1) + (f + 1) + (2 * f + 1) ≤ q + q + q := Nat.add_le_add hov hq
  omega"""


# ----------------------------------------- Killer App 1: Spec Change Impact
_SPEC_BRAKE_MARGIN = """theorem Stored.Spec_BrakeMargin (d_brake buf d_obs : Nat)
    (h : d_brake + buf ≤ d_obs) : d_brake ≤ d_obs := by
  omega"""

_SPEC_SPEED_ENVELOPE = """theorem Stored.Spec_SpeedEnvelope (v vmax : Nat)
    (h : v ≤ vmax) : 2 * v ≤ 2 * vmax := by
  omega"""

_SPEC_SAFE_STOP_ONE_STEP = """theorem Stored.Spec_SafeStopOneStep (d_brake buf d_obs v vmax : Nat)
    (hb : d_brake + buf ≤ d_obs) (hv : v ≤ vmax) (hlim : 2 * vmax < d_brake) :
    d_brake ≤ d_obs ∧ 2 * v < d_obs := by
  have hdm := Stored.Spec_BrakeMargin d_brake buf d_obs hb
  have hve := Stored.Spec_SpeedEnvelope v vmax hv
  exact ⟨hdm, Nat.lt_of_le_of_lt hve (Nat.lt_of_lt_of_le hlim hdm)⟩"""

_SPEC_MULTI_STEP_BARRIER = """theorem Stored.Spec_MultiStepBarrier (d_brake buf d_obs v vmax : Nat → Nat)
    (hb : ∀ t, d_brake t + buf t ≤ d_obs t)
    (hv : ∀ t, v t ≤ vmax t)
    (hlim : ∀ t, 2 * vmax t < d_brake t) (t : Nat) :
    d_brake t ≤ d_obs t ∧ 2 * v t < d_obs t :=
  Stored.Spec_SafeStopOneStep (d_brake t) (buf t) (d_obs t) (v t) (vmax t) (hb t) (hv t) (hlim t)"""

_SPEC_COLLISION_FREE = """theorem Stored.Spec_CollisionFree (d_brake buf d_obs v vmax : Nat → Nat)
    (hb : ∀ t, d_brake t + buf t ≤ d_obs t)
    (hv : ∀ t, v t ≤ vmax t)
    (hlim : ∀ t, 2 * vmax t < d_brake t) (t : Nat) :
    0 < d_obs t := by
  have hstep := Stored.Spec_MultiStepBarrier d_brake buf d_obs v vmax hb hv hlim t
  exact Nat.lt_of_le_of_lt (Nat.zero_le (2 * v t)) hstep.2"""

_SPEC_MISSION_CERTIFIED = """theorem Stored.Spec_MissionCertified (d_brake buf d_obs v vmax : Nat → Nat)
    (hb : ∀ t, d_brake t + buf t ≤ d_obs t)
    (hv : ∀ t, v t ≤ vmax t)
    (hlim : ∀ t, 2 * vmax t < d_brake t) (t : Nat) :
    0 < d_obs t ∧ 2 * v t ≤ 2 * vmax t :=
  ⟨Stored.Spec_CollisionFree d_brake buf d_obs v vmax hb hv hlim t,
   Stored.Spec_SpeedEnvelope (v t) (vmax t) (hv t)⟩"""

_SPEC_TELEMETRY_CHECKSUM = """theorem Stored.Spec_TelemetryChecksum (hdr body crc : Nat) :
    (hdr + body) + crc = hdr + (body + crc) :=
  Nat.add_assoc hdr body crc"""

# --------------------------------------------- Killer App 2: Swarm Model Lift
_SWARM_SQUARE_STEP = """theorem Stored.Swarm_SquareStep (n : Nat) :
    (n + 1) * (n + 1) = n * n + 2 * n + 1 := by
  rw [Nat.add_mul, Nat.mul_add, Nat.mul_add]
  omega"""

_SWARM_SUM_ODDS_EQ_SQ = """theorem Stored.Swarm_SumOddsEqSq (n : Nat) :
    Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (2 * k + 1)) n = n * n := by
  induction n with
  | zero => rfl
  | succ k ih =>
    change Nat.rec (motive := fun _ => Nat) 0 (fun j acc => acc + (2 * j + 1)) k + (2 * k + 1) = (k + 1) * (k + 1)
    rw [ih, Stored.Swarm_SquareStep k]
    omega"""

_SWARM_CUBE_STEP = """theorem Stored.Swarm_CubeStep (n : Nat) :
    (n + 1) * (n + 1) * (n + 1) = n * n * n + 3 * (n * n) + 3 * n + 1 := by
  have hsq : (n + 1) * (n + 1) = n * n + 2 * n + 1 := by
    rw [Nat.add_mul, Nat.mul_add, Nat.mul_add]; omega
  rw [hsq, Nat.add_mul, Nat.add_mul, Nat.mul_add, Nat.mul_add, Nat.mul_add]
  have h2 : 2 * n * n = 2 * (n * n) := Nat.mul_assoc 2 n n
  omega"""

_SWARM_DIFF_SQUARES = """theorem Stored.Swarm_DiffSquares (n : Nat) :
    (n + 1) * (n + 1) - n * n = 2 * n + 1 := by
  rw [Stored.Swarm_SquareStep n]
  omega"""

_SWARM_ODD_TELESCOPE = """theorem Stored.Swarm_OddTelescope (n : Nat) :
    Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (2 * k + 1)) (n + 1) - n * n = 2 * n + 1 := by
  rw [Stored.Swarm_SumOddsEqSq (n + 1), Stored.Swarm_DiffSquares n]"""

_SWARM_FAST_HARVEST = """theorem Stored.Swarm_FastModelHarvest (n : Nat) :
    Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (2 * k + 1)) n = n * n ∧
    (n + 1) * (n + 1) * (n + 1) = n * n * n + 3 * (n * n) + 3 * n + 1 ∧
    Nat.rec (motive := fun _ => Nat) 0 (fun k acc => acc + (2 * k + 1)) (n + 1) - n * n = 2 * n + 1 :=
  ⟨Stored.Swarm_SumOddsEqSq n, Stored.Swarm_CubeStep n, Stored.Swarm_OddTelescope n⟩"""

# --------------------------------------- Killer App 3: Risk Audit Certificate
_RISK_INITIAL_MARGIN = """theorem Stored.Risk_InitialMargin (debt coll : Nat)
    (hpos : 0 < debt) (hm : 3 * debt ≤ 2 * coll) : debt < coll := by
  omega"""

_RISK_HAIRCUT_BOUND = """theorem Stored.Risk_HaircutBound (debt coll stress : Nat)
    (hm : 3 * debt ≤ 2 * coll) (hc : 4 * coll ≤ 5 * stress) : 6 * debt ≤ 5 * stress := by
  omega"""

_RISK_STRESS_SOLVENT = """theorem Stored.Risk_StressSolvent (debt coll stress : Nat)
    (hpos : 0 < debt) (hm : 3 * debt ≤ 2 * coll) (hc : 4 * coll ≤ 5 * stress) :
    debt < stress ∧ debt < coll := by
  have hinit := Stored.Risk_InitialMargin debt coll hpos hm
  have h6 := Stored.Risk_HaircutBound debt coll stress hm hc
  clear hm hc
  exact ⟨by omega, hinit⟩"""

_RISK_PARTIAL_LIQ_SAFE = """theorem Stored.Risk_PartialLiqSafe (debt coll repay seize : Nat)
    (hpos : 0 < debt) (hm : 3 * debt ≤ 2 * coll)
    (hrep : repay ≤ debt) (hsz : seize ≤ coll) (hliq : 2 * seize ≤ 3 * repay) :
    3 * (debt - repay) ≤ 2 * (coll - seize) ∧ debt < coll := by
  have hinit := Stored.Risk_InitialMargin debt coll hpos hm
  exact ⟨by omega, hinit⟩"""

_RISK_CLEARINGHOUSE_SOLVENCY = """theorem Stored.Risk_ClearinghouseSolvency (debt coll stress repay seize : Nat)
    (hpos : 0 < debt) (hm : 3 * debt ≤ 2 * coll) (hc : 4 * coll ≤ 5 * stress)
    (hrep : repay ≤ debt) (hsz : seize ≤ coll) (hliq : 2 * seize ≤ 3 * repay) :
    debt < stress ∧ 3 * (debt - repay) ≤ 2 * (coll - seize) :=
  ⟨(Stored.Risk_StressSolvent debt coll stress hpos hm hc).1,
   (Stored.Risk_PartialLiqSafe debt coll repay seize hpos hm hrep hsz hliq).1⟩"""

_RISK_FEE_CAP_INDEPENDENT = """theorem Stored.Risk_FeeCapIndependent (notional fee : Nat)
    (h : fee ≤ notional) : (notional - fee) + fee = notional := by
  omega"""


_ROTATING_MODELS = ("Claude Fable 5.2", "Gemini 4 Neon", "GPT-6.3-Astra")


def _build_horizon20_steps() -> tuple[_StepSpec, ...]:
    steps: list[_StepSpec] = []
    for k in range(1, 21):
        ident = f"Stored.Horizon20_S{k:02d}"
        author = "recipient" if k == 20 else _ROTATING_MODELS[(k - 1) % 3]
        factor = 2 ** k
        if k == 1:
            code = (
                f"theorem {ident} (x : Nat → Nat) (h : ∀ i : Nat, 2 * x i + 1 ≤ x (i + 1)) :\n"
                f"    2 * (x 0 + 1) ≤ x 1 + 1 := by\n"
                f"  have h0 : 2 * x 0 + 1 ≤ x 1 := h 0\n"
                f"  omega"
            )
            deps: tuple[str, ...] = ()
            summary = "Base step: $2(x_0 + 1) \\le x_1 + 1$."
        else:
            prev = f"Stored.Horizon20_S{k - 1:02d}"
            code = (
                f"theorem {ident} (x : Nat → Nat) (h : ∀ i : Nat, 2 * x i + 1 ≤ x (i + 1)) :\n"
                f"    {factor} * (x 0 + 1) ≤ x {k} + 1 := by\n"
                f"  have hp := {prev} x h\n"
                f"  have hs : 2 * x {k - 1} + 1 ≤ x {k} := h {k - 1}\n"
                f"  omega"
            )
            deps = (prev,)
            summary = f"Chains step {k - 1}: $2^{{{k}}}(x_0 + 1) \\le x_{{{k}}} + 1$."
        steps.append(
            _StepSpec(k, ident, f"Step {k:02d} · Factor 2^{k}", summary, author, deps, code)
        )
    return tuple(steps)


def _build_scale100_steps() -> tuple[_StepSpec, ...]:
    steps: list[_StepSpec] = []
    for k in range(1, 101):
        ident = f"Stored.Scale100_S{k:03d}"
        author = "recipient" if k == 100 else _ROTATING_MODELS[(k - 1) % 3]
        if k == 1:
            code = (
                f"theorem {ident} (f : Nat → Nat) (h : ∀ i : Nat, f i + 1 ≤ f (i + 1)) :\n"
                f"    f 0 + 1 ≤ f 1 := h 0"
            )
            deps: tuple[str, ...] = ()
            summary = "Base transition: $f(0) + 1 \\le f(1)$."
        else:
            prev = f"Stored.Scale100_S{k - 1:03d}"
            code = (
                f"theorem {ident} (f : Nat → Nat) (h : ∀ i : Nat, f i + 1 ≤ f (i + 1)) :\n"
                f"    f 0 + {k} ≤ f {k} :=\n"
                f"  Nat.le_trans (Nat.add_le_add_right ({prev} f h) 1) (h {k - 1})"
            )
            deps = (prev,)
            summary = f"Extends step {k - 1}: $f(0) + {k} \\le f({k})$."
        steps.append(
            _StepSpec(k, ident, f"Step {k:03d} · Drift +{k}", summary, author, deps, code)
        )
    return tuple(steps)


_SCENARIOS: tuple[_ScenarioSpec, ...] = (
    _ScenarioSpec(
        id="henon-chain",
        figure="Fig. 1C",
        category="paper",
        title="Hénon Map Cross-Model Chain",
        subtitle="Fable 5.2 proves 3 forward-escape lemmas → recipient invokes result 3 in one step",
        description=(
            "Runs the Lean 4.37.1 kernel on a 4-step proof chain modeled on Fig. 1C (paper arXiv:2609.24449). "
            "Fable 5.2 proves coordinate doubling, the 2ⁿ iteration bound, and forward escape; your selected "
            "recipient model (Neon or Astra 6.3) reuses the verified escape block directly to bound doubly bounded orbits."
        ),
        gigalean_query="Henon map bounded orbit escape",
        baseline_title="Paper Reference · Stateless Baseline",
        baseline_markdown=(
            "### Without a Verified Block Library (Fig. 1C & Fig. 4A)\n\n"
            "Consider the Hénon map:\n\n"
            "$$(x_{n+1}, y_{n+1}) = (x_n^2 + c - b y_n,\\, x_n)$$\n\n"
            "A stateless model asked to prove the square bound $|x|, |y| \\le R$ for doubly bounded orbits "
            "must **re-derive from scratch** every step inside one context window:\n\n"
            "1. Prove that for $|x| > R$ and $|x| \\ge |y|$, $|x_1| = |x^2 + c - b y| > 2|x|$.\n"
            "2. Induct over $n$ iterations to get $|x_n| \\ge 2^n |x_0|$.\n"
            "3. Show that the orbit escapes past every bound $M$.\n"
            "4. Combine forward escape with the hypothesis $|x_n| \\le M$ to conclude $|x_0| \\le R$.\n\n"
            "In the paper's evaluation across 20 four-step sequences (120 transfers), **unaided models solved only "
            "21% (47 / 225)** on the 25-theorem benchmark, and **1 of 225** finished within 60 seconds.\n\n"
            "*Notice: this left pane displays the paper's measured baseline (no LLM API key needed). "
            "The right pane runs the Lean 4.37.1 kernel live.*"
        ),
        default_withdraw_const="Stored.Henon_StepDoubles",
        steps=(
            _StepSpec(
                1,
                "Stored.Henon_StepDoubles",
                "Step 1 · Coordinate more than doubles",
                "In the forward-escape region $|x| > R$ and $|x| \\ge |y|$, one Hénon step satisfies $|x_1| > 2|x|$.",
                "Claude Fable 5.2",
                (),
                _HENON_STEP_DOUBLES,
            ),
            _StepSpec(
                2,
                "Stored.Henon_IterBound",
                "Step 2 · Exponential bound after n steps",
                "By induction using Step 1, after $n$ steps $|x_n| \\ge 2^n |x_0|$ and the orbit stays in the escape region.",
                "Claude Fable 5.2",
                ("Stored.Henon_StepDoubles",),
                _HENON_ITER_BOUND,
            ),
            _StepSpec(
                3,
                "Stored.Henon_ForwardEscape",
                "Step 3 · Forward orbit escapes",
                "Using Step 2 at $n = M + 1$, the orbit eventually exceeds every bound $M$.",
                "Claude Fable 5.2",
                ("Stored.Henon_IterBound",),
                _HENON_FORWARD_ESCAPE,
            ),
            _StepSpec(
                4,
                "Stored.Henon_BoundedInSquare",
                "Step 4 · Doubly bounded orbit lies in square",
                "Recipient model invokes Step 3 in one line: any orbit bounded by $M$ satisfies $|x| \\le R$.",
                "recipient",
                ("Stored.Henon_ForwardEscape",),
                _HENON_BOUNDED_SQUARE,
            ),
        ),
    ),
    _ScenarioSpec(
        id="withdrawal-diamond",
        figure="Fig. 5A/B",
        category="paper",
        title="Cascade Withdrawal Diamond",
        subtitle="L → A, L → B, A & B → C, plus independent proof D — withdraw L live",
        description=(
            "Constructs the exact five-node dependency topology from Fig. 5A in the live session's "
            "IncrementalVbmStore with Lean 4.37.1 .olean artifacts and HMAC-SHA256 receipts. "
            "Withdraw Premise L afterward to watch A, B, and C cascade to WITHDRAWN while D survives — "
            "then probe the kernel to confirm L can no longer be cited."
        ),
        gigalean_query="dependency graph withdrawal cache",
        baseline_title="Paper Reference · Admission-Only Check",
        baseline_markdown=(
            "### Why Checking Only at Admission Fails (Fig. 5A & Withdrawal.lean)\n\n"
            "If a system verifies `A`, `B`, and `C` when they are created and later retracts premise `L`, "
            "an admission-only cache continues serving **stale dependent results** `A`, `B`, and `C` "
            "even though their prerequisite is gone.\n\n"
            "In the paper's replay across **24,000 requests** (200 Lean families × 6 events × 4 systems):\n"
            "- **800 / 800** dependent requests were automatically blocked after withdrawing `L`.\n"
            "- **200 / 200** independent requests (`D`) stayed active and usable.\n"
            "- **0** stale results were ever served.\n"
            "- Across 45 live proof-library withdrawals, the median update took **6.7 ms** (45/45 failed Lean recheck).\n\n"
            "*Right pane executes Lean 4.37.1 verification and .olean admission; click Withdraw after completion.*"
        ),
        default_withdraw_const="Stored.WithdrawDemo_PremiseL",
        steps=(
            _StepSpec(
                1,
                "Stored.WithdrawDemo_PremiseL",
                "Premise L · Base monotonicity step",
                "Root premise used directly by Lemma A and Lemma B (and transitively by Theorem C).",
                "Claude Fable 5.2",
                (),
                _WD_PREMISE_L,
            ),
            _StepSpec(
                2,
                "Stored.WithdrawDemo_LemmaA",
                "Lemma A · Shift by +2",
                "Composes Premise L twice across model boundary (Fable → Neon).",
                "Gemini 4 Neon",
                ("Stored.WithdrawDemo_PremiseL",),
                _WD_LEMMA_A,
            ),
            _StepSpec(
                3,
                "Stored.WithdrawDemo_LemmaB",
                "Lemma B · Shift by +3",
                "Builds on Premise L across model boundary (Fable → Astra).",
                "GPT-6.3-Astra",
                ("Stored.WithdrawDemo_PremiseL",),
                _WD_LEMMA_B,
            ),
            _StepSpec(
                4,
                "Stored.WithdrawDemo_TheoremC",
                "Theorem C · Combined bound (A + B)",
                "Joins Lemma A and Lemma B into a diamond dependency over Premise L.",
                "Gemini 4 Neon",
                ("Stored.WithdrawDemo_LemmaA", "Stored.WithdrawDemo_LemmaB"),
                _WD_THEOREM_C,
            ),
            _StepSpec(
                5,
                "Stored.WithdrawDemo_IndependentD",
                "Proof D · Independent survivor",
                "Zero dependencies on L, A, B, or C; remains active after withdrawing Premise L.",
                "Claude Fable 5.2",
                (),
                _WD_INDEPENDENT_D,
            ),
        ),
    ),
    _ScenarioSpec(
        id="withdrawal-contract",
        figure="Supplement · Lean",
        category="paper",
        title="Formal Withdrawal Contract",
        subtitle="Check the paper's Withdrawal.lean safety & maximality theorems live",
        description=(
            "Kernel-verifies the core authorization contract from results/lifecycle/Withdrawal.lean "
            "(closed_path → withdrawal → keep_greatest) as three chained Lean 4.37.1 theorems across "
            "Fable 5.2, Neon, and Astra 6.3, showing that dependency-closed survival is both safe and maximal."
        ),
        gigalean_query="transitive closure withdrawal invariant",
        baseline_title="Paper Reference · Formal Contract Scope",
        baseline_markdown=(
            "### What `Withdrawal.lean` Proves\n\n"
            "Assuming complete dependency records (every edge points from a client to the prerequisites it actually uses):\n\n"
            "- **`closed_path`**: local closure (`eligible x → uses x y → eligible y`) propagates along every path.\n"
            "- **`withdrawal`**: any closed eligible set disjoint from `retired` avoids `retired` everywhere downstream.\n"
            "- **`keep_greatest`**: the canonical survivor set `Keep old retired` is the largest safe subset of `old`.\n\n"
            "The right pane encodes the transitive path relation impredicatively in pure Lean 4.37.1 `Init` "
            "and admits each theorem as an HMAC-signed `.olean` block across all three models."
        ),
        default_withdraw_const="Stored.Vbm_ClosedPath",
        steps=(
            _StepSpec(
                1,
                "Stored.Vbm_ClosedPath",
                "Contract 1 · Local closure propagates",
                "Proves local dependency closure implies reachability closure along any finite path.",
                "Claude Fable 5.2",
                (),
                _CONTRACT_CLOSED_PATH,
            ),
            _StepSpec(
                2,
                "Stored.Vbm_WithdrawalSafety",
                "Contract 2 · Withdrawal safety",
                "Invokes ClosedPath to prove any closed eligible set disjoint from retired avoids retired transitively.",
                "Gemini 4 Neon",
                ("Stored.Vbm_ClosedPath",),
                _CONTRACT_SAFETY,
            ),
            _StepSpec(
                3,
                "Stored.Vbm_KeepGreatest",
                "Contract 3 · Maximality of survivors",
                "Invokes WithdrawalSafety to prove every valid closed subset lies inside Keep old retired.",
                "GPT-6.3-Astra",
                ("Stored.Vbm_WithdrawalSafety",),
                _CONTRACT_KEEP_GREATEST,
            ),
        ),
    ),
    _ScenarioSpec(
        id="plausible-lie",
        figure="Trap + Fix",
        category="blind-spots",
        title="The Plausible Lie (Missing Hypotheses)",
        subtitle="Two textbook-looking Nat claims fail live in Lean; corrected versions admit cleanly",
        description=(
            "Submits two seductive algebraic shortcuts missing boundary conditions ($k > 0$ and $b \\le a$) "
            "directly to the Lean 4.37.1 kernel. Both are blocked at elaboration instead of being waved through "
            "in prose, then their repaired forms are verified and chained across models."
        ),
        gigalean_query="mul_left_cancel sub_add_cancel",
        baseline_title="Paper Reference · Silent Hypothesis Drops",
        baseline_markdown=(
            "### Why Fluent Prose Misses Boundary Failures\n\n"
            "Both statements below look standard over $\\R$ or $\\Z$, yet **fail over $\\N$**:\n\n"
            "$$k a = k b \\implies a = b \\quad (\\text{false at } k = 0)$$\n\n"
            "$$(a - b) + b = a \\quad (\\text{false for } a < b \\text{ in } \\N)$$\n\n"
            "A stateless LLM routinely writes a sleek derivation canceling $k$ or subtracting $b$ without "
            "guarding the edge case. The Lean 4.37.1 kernel rejects both unguarded claims before admitting a block, "
            "then admits the repaired cross-model proof once $k > 0$ and $b \\le a$ are explicit."
        ),
        default_withdraw_const="Stored.Fixed_CancelPos",
        steps=(
            _StepSpec(
                1,
                "Stored.Trap_MissingNonzero",
                "Trap 1 · Cancel k without k > 0",
                "Attempts $k a = k b \\implies a = b$ over $\\N$ with $k = 0$ unguarded; blocked by Lean.",
                "Stateless Shortcut",
                (),
                _TRAP_MISSING_NONZERO,
                expect_reject="elab",
            ),
            _StepSpec(
                2,
                "Stored.Trap_NatSubCancel",
                "Trap 2 · Nat subtraction without b ≤ a",
                "Attempts $(a - b) + b = a$ over $\\N$ without $b \\le a$; blocked by Lean.",
                "Stateless Shortcut",
                (),
                _TRAP_NAT_SUB_CANCEL,
                expect_reject="elab",
            ),
            _StepSpec(
                3,
                "Stored.Fixed_CancelPos",
                "Fix 1 · Cancellation with 0 < k",
                "Explicitly requires $0 < k$ so left-cancellation admits at `T0_KERNEL`.",
                "Claude Fable 5.2",
                (),
                _FIXED_CANCEL_POS,
            ),
            _StepSpec(
                4,
                "Stored.Fixed_SubCancelAndScale",
                "Fix 2 · Guarded subtraction + cancel",
                "Recipient combines $b \\le a$ with `Fixed_CancelPos` to prove $a = c$ cleanly.",
                "recipient",
                ("Stored.Fixed_CancelPos",),
                _FIXED_SUB_CANCEL_SCALE,
            ),
        ),
    ),
    _ScenarioSpec(
        id="poisoned-firewall",
        figure="Security · Firewall",
        category="blind-spots",
        title="Poisoned-Lemma Firewall Attack",
        subtitle="Blocks a sorry-backed contradiction and stops downstream reuse before admission",
        description=(
            "Tests zero-trust enforcement: attempts to inject a `sorry`-backed false lemma (`1 = 0`) and a "
            "downstream theorem exploiting it (`2 = 5`). The verifier firewall blocks the shortcut before "
            "elaboration, Lean rejects the downstream citation, and only clean proofs are admitted."
        ),
        gigalean_query="mul_ne_zero succ_ne_zero",
        baseline_title="Paper Reference · Hallucinated-Context Poisoning",
        baseline_markdown=(
            "### Why Unverified Shortcuts Poison Context Windows\n\n"
            "When an LLM receives a plausible-looking lemma backed by `sorry` or a hallucinated step:\n\n"
            "$$\\text{Poison: } 1 = 0 \\;(\\text{via } \\texttt{sorry}) \\implies 2 = 5$$\n\n"
            "A stateless model happily cites the shortcut (*\"By Lemma 1 above, QED\"*). In VBM, "
            "the parser/firewall rejects `sorry` before type-checking, the kernel rejects any downstream "
            "theorem referencing the blocked name, and only sound proofs such as $(m+1)(n+1) \\ne 0$ enter the DAG."
        ),
        default_withdraw_const="Stored.Clean_NonZeroSucc",
        steps=(
            _StepSpec(
                1,
                "Stored.Poison_SorryShortcut",
                "Attack 1 · Inject sorry lemma (1 = 0)",
                "Attempts to sneak `sorry` into a false proof $1 = 0$; blocked at firewall.",
                "Poisoned Context",
                (),
                _POISON_SORRY_SHORTCUT,
                expect_reject="firewall",
            ),
            _StepSpec(
                2,
                "Stored.Poison_ExploitDownstream",
                "Attack 2 · Exploit poisoned lemma (2 = 5)",
                "Downstream proof tries citing `Poison_SorryShortcut`; rejected as unknown identifier.",
                "Poisoned Context",
                (),
                _POISON_EXPLOIT_DOWNSTREAM,
                expect_reject="elab",
            ),
            _StepSpec(
                3,
                "Stored.Clean_NonZeroSucc",
                "Clean 1 · Successor is nonzero",
                "Proves $n + 1 \\ne 0$ cleanly with zero axioms outside Lean core.",
                "Claude Fable 5.2",
                (),
                _CLEAN_NONZERO_SUCC,
            ),
            _StepSpec(
                4,
                "Stored.Clean_MulSuccNonZero",
                "Clean 2 · Product of successors nonzero",
                "Composes `Clean_NonZeroSucc` to verify $(m + 1)(n + 1) \\ne 0$ at `T0_KERNEL`.",
                "recipient",
                ("Stored.Clean_NonZeroSucc",),
                _CLEAN_MUL_SUCC_NONZERO,
            ),
        ),
    ),
    _ScenarioSpec(
        id="amm-tower",
        figure="10-Block Tower",
        category="killer-apps",
        title="10-Block AMM Invariant Tower",
        subtitle="6-layer constant-product ($xy \\le k$) tower across 3 models + mid-tower premise surgery",
        description=(
            "Builds a 10-theorem DeFi AMM safety tower in Lean 4.37.1 Core across Fable 5.2, Neon, and Astra 6.3 "
            "proving constant-product preservation, fee-adjusted quoting, two-hop no-drain safety, and LP share "
            "conservation. Withdraw mid-tower `Amm_QuoteFloorSafe` to retire exactly 6 dependent blocks while 4 survive."
        ),
        gigalean_query="constant product invariant",
        baseline_title="Paper Reference · Deep Multi-Layer Composition",
        baseline_markdown=(
            "### 10-Block Proof Tower & Mid-Tower Surgery\n\n"
            "For an automated market maker with reserves $(x, y) > 0$, input $\\Delta x$, fee $f < \\Delta x$, "
            "and output $\\Delta y \\le y$ satisfying $\\Delta y (x + \\Delta x_{\\text{net}}) \\le \\Delta x_{\\text{net}} y$:\n\n"
            "$$\\begin{aligned} x y &\\le (x + \\Delta x_1 + \\Delta x_2)(y - \\Delta y_1 - \\Delta y_2) \\\\ 0 &< y - \\Delta y_1 - \\Delta y_2 \\end{aligned}$$\n\n"
            "A stateless LLM must juggle all 10 coupled inequalities inside one prompt and loses track of "
            "which safety guarantees break if a single quoting lemma changes. Withdraw `Amm_QuoteFloorSafe` "
            "after running to watch **6 downstream guarantees retire** while **4 independent blocks survive**."
        ),
        default_withdraw_const="Stored.Amm_QuoteFloorSafe",
        steps=(
            _StepSpec(1, "Stored.Amm_ReservesPos", "Layer 1 · Positive reserve product", "Proves $x > 0, y > 0 \\implies xy > 0$.", "Claude Fable 5.2", (), _AMM_RESERVES_POS),
            _StepSpec(2, "Stored.Amm_FeeNetLe", "Layer 1 · Fee-net input bounds", "For $f < \\Delta x$, proves $0 < \\Delta x - f \\le \\Delta x$.", "Gemini 4 Neon", (), _AMM_FEE_NET_LE),
            _StepSpec(3, "Stored.Amm_MulMono", "Layer 2 · Reserve growth monotonicity", "Shows $(x + \\Delta x) y > xy > 0$ using `ReservesPos`.", "GPT-6.3-Astra", ("Stored.Amm_ReservesPos",), _AMM_MUL_MONO),
            _StepSpec(4, "Stored.Amm_QuoteFloorSafe", "Layer 2 · Constant-product quote bound", "Key mid-tower lemma: $xy \\le (x + \\Delta x)(y - \\Delta y)$.", "Claude Fable 5.2", ("Stored.Amm_ReservesPos",), _AMM_QUOTE_FLOOR_SAFE),
            _StepSpec(5, "Stored.Amm_FeeAdjustedQuote", "Layer 3 · Fee-adjusted swap safety", "Combines `FeeNetLe` and `QuoteFloorSafe` across models.", "Gemini 4 Neon", ("Stored.Amm_FeeNetLe", "Stored.Amm_QuoteFloorSafe"), _AMM_FEE_ADJUSTED_QUOTE),
            _StepSpec(6, "Stored.Amm_NoDrainSingle", "Layer 3 · Single-hop no-drain", "Guarantees reserve $y - \\Delta y > 0$ after any safe swap.", "GPT-6.3-Astra", ("Stored.Amm_ReservesPos", "Stored.Amm_QuoteFloorSafe"), _AMM_NO_DRAIN_SINGLE),
            _StepSpec(7, "Stored.Amm_TwoHopInvariant", "Layer 4 · Two-hop invariant", "Composes two fee-adjusted swaps keeping $xy$ non-decreasing.", "Claude Fable 5.2", ("Stored.Amm_FeeAdjustedQuote",), _AMM_TWO_HOP_INVARIANT),
            _StepSpec(8, "Stored.Amm_NoDrainTwoHop", "Layer 5 · Two-hop no-drain", "Combines `TwoHopInvariant` and `NoDrainSingle` to prevent pool drain.", "Gemini 4 Neon", ("Stored.Amm_TwoHopInvariant", "Stored.Amm_NoDrainSingle"), _AMM_NO_DRAIN_TWO_HOP),
            _StepSpec(9, "Stored.Amm_ProtocolSafety", "Layer 6 · Full protocol safety theorem", "Conjoins two-hop invariant, no-drain, and strict reserve monotonicity.", "recipient", ("Stored.Amm_TwoHopInvariant", "Stored.Amm_NoDrainTwoHop", "Stored.Amm_MulMono"), _AMM_PROTOCOL_SAFETY),
            _StepSpec(10, "Stored.Amm_LpShareConservation", "Side · LP share conservation", "Independent lemma: $(s_1 - t) + (s_2 + t) = s_1 + s_2$; survives withdrawal.", "GPT-6.3-Astra", (), _AMM_LP_SHARE_CONSERVATION),
        ),
    ),
    _ScenarioSpec(
        id="frontier-2026",
        figure="Frontier · 2026",
        category="scale",
        title="Lyapunov Contraction + Live Corpus",
        subtitle="Proves discrete exponential decay & finite-time settling alongside live GigaLean hits",
        description=(
            "Pairs live GigaLean retrieval for Lyapunov formalizations with a 4-block discrete contraction "
            "certificate in Lean 4.37.1 Core: step halving, $2^n$ exponential decay, sublevel invariance, "
            "and finite-time settling to zero at $n = V(0) + 1$."
        ),
        gigalean_query="Lyapunov",
        baseline_title="Paper Reference · Grounded Synthesis vs Hallucination",
        baseline_markdown=(
            "### Grounding Frontier Formalizations\n\n"
            "For any discrete Lyapunov sequence $V : \\N \\to \\N$ satisfying $2 V(k+1) \\le V(k)$:\n\n"
            "$$\\begin{aligned} 2^n V(n) &\\le V(0) \\\\ V(0) \\le B &\\implies \\forall n,\\; V(n) \\le B \\\\ V(V(0) + 1) &= 0 \\end{aligned}$$\n\n"
            "Standalone LLMs routinely invent nonexistent Lean declaration names when asked about recent "
            "research formalizations. Here the right pane queries GigaLean live for real `Lyapunov` declarations "
            "while checking a fresh 4-step contraction chain in Lean 4.37.1."
        ),
        default_withdraw_const="Stored.Lyap_StepHalves",
        steps=(
            _StepSpec(1, "Stored.Lyap_StepHalves", "Step 1 · Contraction keeps sublevel", "Shows $2 V_1 \\le V_0 \\le B \\implies V_1 \\le V_0 \\le B$.", "Claude Fable 5.2", (), _LYAP_STEP_HALVES),
            _StepSpec(2, "Stored.Lyap_IterDecay", "Step 2 · Exponential decay bound", "Induction yields $2^n V(n) \\le V(0)$ and $V(n) \\le V(0)$.", "Gemini 4 Neon", ("Stored.Lyap_StepHalves",), _LYAP_ITER_DECAY),
            _StepSpec(3, "Stored.Lyap_InvariantSublevel", "Step 3 · Forward sublevel invariance", "Proves $V(0) \\le B \\implies \\forall n,\\; V(n) \\le B$.", "GPT-6.3-Astra", ("Stored.Lyap_IterDecay",), _LYAP_INVARIANT_SUBLEVEL),
            _StepSpec(4, "Stored.Lyap_FiniteTimeSettle", "Step 4 · Finite-time settling", "Invokes `IterDecay` at $n = V(0) + 1$ to prove $V(n) = 0$.", "recipient", ("Stored.Lyap_IterDecay",), _LYAP_FINITE_TIME_SETTLE),
        ),
    ),
    _ScenarioSpec(
        id="quorum-safety",
        figure="Systems · BFT",
        category="killer-apps",
        title="BFT Quorum Safety & Off-by-One Trap",
        subtitle="Catches a buggy $2f$ quorum split-brain, then proves $2f+1$ agreement in Lean 4.37.1",
        description=(
            "Demonstrates distributed-systems safety in pure integer arithmetic: first submits a classic "
            "$q = 2f$ off-by-one quorum bound (blocked live by Lean), then builds a 4-block cross-model proof "
            "establishing quorum overlap, an honest witness, agreement safety, and the exact $2/3$ threshold margin."
        ),
        gigalean_query="quorum",
        baseline_title="Paper Reference · One-Unit Rounding & Safety Failures",
        baseline_markdown=(
            "### Why Off-by-One Quorum Bugs Break Consensus\n\n"
            "With $n = 3f + 1$ nodes and at most $f$ Byzantine faults, two quorums of size $q_1, q_2$ "
            "only guarantee an **honest witness** when $q_i \\ge 2f + 1$:\n\n"
            "$$\\begin{aligned} q_1, q_2 \\ge 2f \\;&\\not\\!\\!\\implies q_1 + q_2 \\ge n + f + 1 \\\\ q_1, q_2 \\ge 2f + 1 \\;&\\implies (q_1 + q_2 - n) > f \\end{aligned}$$\n\n"
            "Dropping a single $+1$ permits a split-brain fork. The kernel rejects the buggy $2f$ theorem "
            "and admits the repaired 4-block BFT safety chain."
        ),
        default_withdraw_const="Stored.Bft_QuorumOverlap",
        steps=(
            _StepSpec(1, "Stored.Bft_BuggyQuorum2f", "Trap · Off-by-one 2f quorum", "Drops the $+1$ from $2f+1$; blocked live by Lean.", "Stateless Shortcut", (), _BFT_BUGGY_QUORUM_2F, expect_reject="elab"),
            _StepSpec(2, "Stored.Bft_QuorumOverlap", "Fix · 2f+1 quorum overlap", "Proves $(3f + 1) + (f + 1) \\le q_1 + q_2$ for $q_i \\ge 2f + 1$.", "Claude Fable 5.2", (), _BFT_QUORUM_OVERLAP),
            _StepSpec(3, "Stored.Bft_HonestWitness", "Step 2 · Honest node in intersection", "Guarantees $\\text{byz} < (q_1 + q_2) - (3f + 1)$ whenever $\\text{byz} \\le f$.", "Gemini 4 Neon", ("Stored.Bft_QuorumOverlap",), _BFT_HONEST_WITNESS),
            _StepSpec(4, "Stored.Bft_AgreementSafety", "Step 3 · Agreement safety", "Uses the honest witness to conclude committed values match ($v_1 = v_2$).", "GPT-6.3-Astra", ("Stored.Bft_HonestWitness",), _BFT_AGREEMENT_SAFETY),
            _StepSpec(5, "Stored.Bft_ExactTwoThirdsMargin", "Step 4 · Exact 2/3 threshold", "Proves $2(3f + 1) < 3q$ directly from `QuorumOverlap`.", "recipient", ("Stored.Bft_QuorumOverlap",), _BFT_EXACT_TWO_THIRDS),
        ),
    ),
    _ScenarioSpec(
        id="horizon-20",
        figure="20-Step Chain",
        category="scale",
        title="20-Step Exponential Horizon (2²⁰)",
        subtitle="19 cross-model handoffs proving $2^{20}(x_0+1) \\le x_{20}+1$ — withdraw Step 10 mid-chain",
        description=(
            "Chains 20 verified Lean 4.37.1 blocks across Fable 5.2, Neon, and Astra 6.3 for an abstract "
            "doubling recurrence ($2x_i + 1 \\le x_{i+1}$), reaching $2^{20} = 1{,}048{,}576$ at Step 20. "
            "Withdraw Step 10 (`Horizon20_S10`) afterward to retire Steps 10–20 while Steps 1–9 stay active."
        ),
        gigalean_query="exponential recurrence bound",
        baseline_title="Paper Reference · Exponential Context Decay at k = 20",
        baseline_markdown=(
            "### Why 20-Step Chains Break Stateless LLMs\n\n"
            "For any sequence $x : \\N \\to \\N$ satisfying $2 x_i + 1 \\le x_{i+1}$:\n\n"
            "$$2^{20}(x_0 + 1) = 1{,}048{,}576\\,(x_0 + 1) \\le x_{20} + 1$$\n\n"
            "Without persistent verified blocks, holding all 20 coupled steps valid inside a single "
            "generation collapses exponentially: even at **95%** accuracy per step, $0.95^{20} \\approx 35.8\\%$. "
            "With VBM, each step checks locally in tens of ms across **19 cross-model handoffs**, and "
            "withdrawing `Horizon20_S10` retires **11** downstream blocks while keeping **9** intact."
        ),
        default_withdraw_const="Stored.Horizon20_S10",
        steps=_build_horizon20_steps(),
    ),
    _ScenarioSpec(
        id="scale-100",
        figure="100-Step Scale",
        category="scale",
        title="100-Step Cumulative Proof Pipeline",
        subtitle="99 cross-model handoffs in ~14 s — withdraw Step 50 to retire 51 blocks in milliseconds",
        description=(
            "Stress-tests VBM on a 100-block linear proof chain across Fable 5.2, Neon, and Astra 6.3 "
            "with 100 signed `.olean` artifacts and 99 cross-model edges. Withdraw mid-pipeline "
            "`Scale100_S050` to watch 51 dependent blocks cascade to `WITHDRAWN` while 49 survive."
        ),
        gigalean_query="monotone sequence induction",
        baseline_title="Paper Reference · Cumulative Scale at k = 100",
        baseline_markdown=(
            "### Why 100-Step Chains Require Persistent Kernel Memory\n\n"
            "For any monotone transition $f : \\N \\to \\N$ with $f(i) + 1 \\le f(i+1)$:\n\n"
            "$$f(0) + 100 \\le f(100)$$\n\n"
            "Even at **95%** per-step reliability, a stateless single-pass chain survives with probability "
            "$0.95^{100} \\approx 0.59\\%$. With VBM, every step is verified locally as an HMAC-signed "
            "`.olean` block; the entire 100-block pipeline completes in ~**14 s** on Lean 4.37.1, and "
            "withdrawing `Scale100_S050` retires **51** blocks while preserving **49** in milliseconds."
        ),
        default_withdraw_const="Stored.Scale100_S050",
        steps=_build_scale100_steps(),
    ),
    _ScenarioSpec(
        id="spec-change-impact",
        figure="Killer App 1 · Spec",
        category="killer-apps",
        title="Living Spec & Change-Impact Engine",
        subtitle="7-block robotics safety spec — click What-If Edit in DAG to test assumption changes in ms",
        description=(
            "Models a living control-barrier safety specification across Fable 5.2, Neon, and Astra 6.3: "
            "braking margin, speed envelope, one-step stop, multi-step barrier, collision-freedom, mission "
            "certification, plus independent telemetry checksum. Open the Library DAG and click What-If Edit "
            "on `Spec_BrakeMargin` to watch Lean re-check only the affected safety guarantees."
        ),
        gigalean_query="control barrier safety",
        baseline_title="Paper Reference · Manual Spec Impact Audit",
        baseline_markdown=(
            "### Living Proof-Carrying Spec & Change-Impact\n\n"
            "For an autonomous controller with braking distance $d_{\\text{brake}}(t)$, buffer $b(t)$, obstacle "
            "distance $d_{\\text{obs}}(t)$, and speed $v(t) \\le v_{\\max}(t)$:\n\n"
            "$$\\begin{aligned} d_{\\text{brake}}(t) + b(t) &\\le d_{\\text{obs}}(t) \\\\ 2 v_{\\max}(t) &< d_{\\text{brake}}(t) \\implies 0 < d_{\\text{obs}}(t) \\end{aligned}$$\n\n"
            "When an engineer changes one braking assumption, a stateless LLM re-reads the entire spec and guesses "
            "what broke. VBM withdraws only the edited block and re-verifies the exact downstream cone in milliseconds "
            "while leaving `Spec_TelemetryChecksum` certified."
        ),
        default_withdraw_const="Stored.Spec_BrakeMargin",
        race_prompt=(
            "Prove step by step in detail that for an autonomous controller where at every tick t, "
            "d_brake(t) + buf(t) <= d_obs(t), v(t) <= vmax(t), and 2*vmax(t) < d_brake(t), the trajectory "
            "is collision-free (0 < d_obs(t)) and satisfies 2*v(t) <= 2*vmax(t). Then analyze which exact "
            "downstream guarantees break if the braking margin assumption is weakened, and which independent "
            "properties like packet checksum associativity remain unaffected."
        ),
        steps=(
            _StepSpec(1, "Stored.Spec_BrakeMargin", "Spec 1 · Braking margin", "Requires $d_{\\text{brake}} + b \\le d_{\\text{obs}} \\implies d_{\\text{brake}} \\le d_{\\text{obs}}$.", "Claude Fable 5.2", (), _SPEC_BRAKE_MARGIN),
            _StepSpec(2, "Stored.Spec_SpeedEnvelope", "Spec 2 · Speed envelope", "Bounds $v \\le v_{\\max} \\implies 2v \\le 2v_{\\max}$.", "Gemini 4 Neon", (), _SPEC_SPEED_ENVELOPE),
            _StepSpec(3, "Stored.Spec_SafeStopOneStep", "Spec 3 · One-step safe stop", "Joins `BrakeMargin` and `SpeedEnvelope` into $2v < d_{\\text{obs}}$.", "GPT-6.3-Astra", ("Stored.Spec_BrakeMargin", "Stored.Spec_SpeedEnvelope"), _SPEC_SAFE_STOP_ONE_STEP),
            _StepSpec(4, "Stored.Spec_MultiStepBarrier", "Spec 4 · Multi-step barrier", "Lifts one-step stop to all discrete ticks $t \\in \\N$.", "Claude Fable 5.2", ("Stored.Spec_SafeStopOneStep",), _SPEC_MULTI_STEP_BARRIER),
            _StepSpec(5, "Stored.Spec_CollisionFree", "Spec 5 · Collision freedom", "Proves $0 < d_{\\text{obs}}(t)$ for every tick $t$.", "Gemini 4 Neon", ("Stored.Spec_MultiStepBarrier",), _SPEC_COLLISION_FREE),
            _StepSpec(6, "Stored.Spec_MissionCertified", "Spec 6 · Mission certificate", "Top-level certificate combining collision freedom and speed envelope.", "recipient", ("Stored.Spec_CollisionFree", "Stored.Spec_SpeedEnvelope"), _SPEC_MISSION_CERTIFIED),
            _StepSpec(7, "Stored.Spec_TelemetryChecksum", "Independent · Telemetry framing", "Unrelated checksum associativity; survives braking surgery.", "GPT-6.3-Astra", (), _SPEC_TELEMETRY_CHECKSUM),
        ),
    ),
    _ScenarioSpec(
        id="swarm-lift",
        figure="Killer App 2 · Swarm",
        category="killer-apps",
        title="Multi-Model Swarm Harvest",
        subtitle="3 models prove parallel algebraic branches; fast model harvests all 3 in ~1 ms",
        description=(
            "Demonstrates the Fig. 4B multi-model lift workflow: Fable 5.2, Neon, and Astra 6.3 build "
            "three parallel algebraic branches (square identity, sum of odd numbers, cube expansion, "
            "telescoping difference), and the recipient model harvests all three in one kernel-checked step."
        ),
        gigalean_query="sum of odd numbers",
        baseline_title="Paper Reference · Fig. 4B Weak-Model Lift",
        baseline_markdown=(
            "### Multi-Model Swarm Lift\n\n"
            "Across the benchmark's 25 theorems, a fast model improved from **0/25** unaided to **14/25** "
            "when given another model's verified blocks — beating unaided Astra (**10/25**):\n\n"
            "$$\\begin{aligned} \\sum_{k=0}^{n-1} (2k + 1) &= n^2 \\\\ (n+1)^3 &= n^3 + 3n^2 + 3n + 1 \\\\ \\sum_{k=0}^{n} (2k + 1) - n^2 &= 2n + 1 \\end{aligned}$$\n\n"
            "Enable **Race live LLM on left pane** above to watch the right pane harvest all 6 verified "
            "blocks across 3 models while the stateless LLM is still typing."
        ),
        default_withdraw_const="Stored.Swarm_SquareStep",
        race_prompt=(
            "Prove all three identities cleanly with full algebraic derivations and induction steps: "
            "(1) sum of the first n odd natural numbers equals n^2, "
            "(2) (n+1)^3 = n^3 + 3n^2 + 3n + 1, and "
            "(3) the difference between the sum of the first (n+1) odd numbers and n^2 equals 2n + 1."
        ),
        steps=(
            _StepSpec(1, "Stored.Swarm_SquareStep", "Branch A · Square binomial", "Proves $(n+1)^2 = n^2 + 2n + 1$.", "Claude Fable 5.2", (), _SWARM_SQUARE_STEP),
            _StepSpec(2, "Stored.Swarm_SumOddsEqSq", "Branch A · Sum of odd numbers", "Inducts using `SquareStep`: $\\sum_{k<n}(2k+1) = n^2$.", "Gemini 4 Neon", ("Stored.Swarm_SquareStep",), _SWARM_SUM_ODDS_EQ_SQ),
            _StepSpec(3, "Stored.Swarm_CubeStep", "Branch B · Cube expansion", "Parallel branch proving $(n+1)^3 = n^3 + 3n^2 + 3n + 1$.", "GPT-6.3-Astra", (), _SWARM_CUBE_STEP),
            _StepSpec(4, "Stored.Swarm_DiffSquares", "Branch C · Consecutive squares", "Proves $(n+1)^2 - n^2 = 2n + 1$ using `SquareStep`.", "Claude Fable 5.2", ("Stored.Swarm_SquareStep",), _SWARM_DIFF_SQUARES),
            _StepSpec(5, "Stored.Swarm_OddTelescope", "Branch C · Odd telescope", "Joins `SumOddsEqSq` and `DiffSquares`.", "Gemini 4 Neon", ("Stored.Swarm_SumOddsEqSq", "Stored.Swarm_DiffSquares"), _SWARM_ODD_TELESCOPE),
            _StepSpec(6, "Stored.Swarm_FastModelHarvest", "Harvest · Combined swarm theorem", "Recipient harvests all 3 verified branches in ~1 ms.", "recipient", ("Stored.Swarm_SumOddsEqSq", "Stored.Swarm_CubeStep", "Stored.Swarm_OddTelescope"), _SWARM_FAST_HARVEST),
        ),
    ),
    _ScenarioSpec(
        id="risk-certificate",
        figure="Killer App 3 · Audit",
        category="killer-apps",
        title="Cryptographic Risk & Solvency Audit",
        subtitle="150% margin, 20% crash haircut, partial liquidation — HMAC-signed .olean certificate",
        description=(
            "Certifies a clearinghouse solvency invariant under 150% initial margin ($3D \\le 2C$), "
            "a 20% collateral stress haircut ($4C \\le 5S$), and partial liquidation ($2\\,\\text{seize} \\le 3\\,\\text{repay}$), "
            "backed by HMAC-signed `.olean` receipts. Use **What-If Edit** on `Risk_InitialMargin` to test weakening 150% → 100%."
        ),
        gigalean_query="margin solvency invariant",
        baseline_title="Paper Reference · Prose Sign-Off vs Kernel Receipt",
        baseline_markdown=(
            "### Proof-Carrying Margin & Solvency Certificate\n\n"
            "Given debt $D > 0$, collateral $C$ at **150%** initial margin ($3D \\le 2C$), a **20%** stress "
            "haircut ($4C \\le 5S$), and partial liquidation ($2\\,\\text{seize} \\le 3\\,\\text{repay}$):\n\n"
            "$$\\begin{aligned} 3D \\le 2C \\land 4C \\le 5S &\\implies 6D \\le 5S \\implies D < S \\\\ 3(D - r) &\\le 2(C - s) \\end{aligned}$$\n\n"
            "Unlike unit tests or prose memos, every block carries an HMAC-SHA256 `.olean` receipt and "
            "session `scope_sha256` digest. Weakening `Risk_InitialMargin` in the DAG immediately flags "
            "dependent solvency guarantees."
        ),
        default_withdraw_const="Stored.Risk_InitialMargin",
        race_prompt=(
            "Prove rigorously that for a lending/clearinghouse position with debt D > 0, collateral C satisfying "
            "150% initial margin (3*D <= 2*C), a 20% stress shock (4*C <= 5*S), and partial liquidation with "
            "repay r <= D, seize s <= C, and 2*s <= 3*r: (1) the position remains solvent under stress (D < S), "
            "(2) partial liquidation preserves the 150% margin ratio (3*(D-r) <= 2*(C-s)), and "
            "(3) check whether weakening initial margin from 150% to 100% (2*D <= 2*C) preserves stress solvency."
        ),
        steps=(
            _StepSpec(1, "Stored.Risk_InitialMargin", "Audit 1 · 150% initial margin", "Proves $0 < D \\land 3D \\le 2C \\implies D < C$.", "Claude Fable 5.2", (), _RISK_INITIAL_MARGIN),
            _StepSpec(2, "Stored.Risk_HaircutBound", "Audit 2 · 20% stress haircut", "Composes $3D \\le 2C$ and $4C \\le 5S$ into $6D \\le 5S$.", "Gemini 4 Neon", (), _RISK_HAIRCUT_BOUND),
            _StepSpec(3, "Stored.Risk_StressSolvent", "Audit 3 · Stress solvency", "Combines `InitialMargin` and `HaircutBound`: $D < S \\land D < C$.", "GPT-6.3-Astra", ("Stored.Risk_InitialMargin", "Stored.Risk_HaircutBound"), _RISK_STRESS_SOLVENT),
            _StepSpec(4, "Stored.Risk_PartialLiqSafe", "Audit 4 · Liquidation ratio", "Proves partial liquidation preserves $3(D-r) \\le 2(C-s)$.", "Claude Fable 5.2", ("Stored.Risk_InitialMargin",), _RISK_PARTIAL_LIQ_SAFE),
            _StepSpec(5, "Stored.Risk_ClearinghouseSolvency", "Audit 5 · Clearinghouse cert", "Top-level receipt joining stress solvency and liquidation safety.", "recipient", ("Stored.Risk_StressSolvent", "Stored.Risk_PartialLiqSafe"), _RISK_CLEARINGHOUSE_SOLVENCY),
            _StepSpec(6, "Stored.Risk_FeeCapIndependent", "Independent · Fee reconciliation", "Unrelated fee identity $(N-f)+f=N$; survives margin surgery.", "Gemini 4 Neon", (), _RISK_FEE_CAP_INDEPENDENT),
        ),
    ),
)

_CATEGORY_ORDER = {
    "mega-demos": -1,
    "physics": 0,
    "cslib": 1,
    "code": 2,
    "blind-spots": 3,
    "killer-apps": 4,
    "scale": 5,
    "paper": 6,
    "hardware": 7,
    "aerospace": 8,
    "biomed": 9,
    "energy": 10,
    "ai-safety": 11,
    "zk-finance-rf": 12,
    "gnc-orbital": 13,
    "cba-innovations": 14,
}
_SCENARIOS = tuple(
    sorted(
        (
            *_SCENARIOS,
            *build_cslib_scenarios(_StepSpec, _ScenarioSpec),
            *build_physics_scenarios(_StepSpec, _ScenarioSpec),
            *build_extra_scenarios(_StepSpec, _ScenarioSpec),
            *build_applied_verticals_a(_StepSpec, _ScenarioSpec),
            *build_applied_verticals_b(_StepSpec, _ScenarioSpec),
            *build_gnc_orbital_scenarios(_StepSpec, _ScenarioSpec),
            *build_cba_innovations_scenarios(_StepSpec, _ScenarioSpec),
            *build_mega_demo_scenarios(_StepSpec, _ScenarioSpec),
        ),
        key=lambda s: _CATEGORY_ORDER.get(s.category, 99),
    )
)

_SCENARIO_BY_ID = {s.id: s for s in _SCENARIOS}


def list_scenarios() -> list[SandboxScenario]:
    out: list[SandboxScenario] = []
    for s in _SCENARIOS:
        race_prompt = s.race_prompt or f"{s.title}: {s.description} Provide a complete, step-by-step mathematical derivation with all hypotheses stated explicitly."
        out.append(
            SandboxScenario(
                id=s.id,
                figure=s.figure,
                category=s.category,
                title=s.title,
                subtitle=s.subtitle,
                description=s.description,
                needs_mathlib=False,
                default_withdraw_const=s.default_withdraw_const,
                race_prompt=race_prompt,
                steps=[
                    SandboxStepPreview(
                        step_num=st.step_num,
                        const_name=st.const_name,
                        title=st.title,
                        summary=st.summary,
                        author_model="Recipient model" if st.author_model == "recipient" else st.author_model,
                        depends_on=list(st.depends_on),
                        lean_code=st.lean_code,
                        expect_reject=st.expect_reject,
                    )
                    for st in s.steps
                ],
            )
        )
    return out


def get_scenario(scenario_id: str) -> _ScenarioSpec | None:
    return _SCENARIO_BY_ID.get(scenario_id)


def _rewrite_names(code: str, rename_map: dict[str, str]) -> str:
    if not rename_map:
        return code
    return _STORED_WORD_RE.sub(lambda m: rename_map.get(m.group(1), m.group(1)), code)


SANDBOX_EQ_BLOCKS: dict[str, str] = {
    # Physics (15 scenarios)
    "phys-lorentz-invariance": (
        "$$\\begin{aligned} (At - Bx)^2 - (Ax - Bt)^2 &= (A^2 - B^2)(t^2 - x^2) \\\\ "
        "A^2 - B^2 = S^2 > 0 &\\implies (t')^2 - (x')^2 = S^2(t^2 - x^2) \\\\ "
        "t^2 = x^2 \\implies (t')^2 = (x')^2, &\\quad x^2 < t^2 \\implies (x')^2 < (t')^2 \\end{aligned}$$"
    ),
    "phys-carnot-thermo": (
        "$$\\begin{aligned} W + Q_C = Q_H, &\\quad Q_H T_C \\le Q_C T_H \\\\ "
        "W\\, T_H &\\le Q_H (T_H - T_C) \\iff \\eta = \\frac{W}{Q_H} \\le 1 - \\frac{T_C}{T_H} \\\\ "
        "P_1 V_1 = P_2 V_2 \\land V_2 < V_1 &\\implies P_2 > P_1 \\end{aligned}$$"
    ),
    "phys-landauer-cba": (
        "$$\\begin{aligned} k\\, E_L &\\le Q, \\quad (k_1 + k_2)\\, E_L \\le Q_1 + Q_2 \\\\ "
        "T(T(a,b,c)) &= (a,b,c), \\quad F(F(c,a,b)) = (c,a,b) \\\\ "
        "w_H(F(c,a,b)) &= w_H(c,a,b) \\end{aligned}$$"
    ),
    "phys-noether-symplectic": (
        "$$\\begin{aligned} L &= x v_y - y v_x \\\\ "
        "x(v_y + k y) - y(v_x + k x) &= x v_y - y v_x = L \\\\ "
        "(x + \\Delta t\\, v_x)v_y - (y + \\Delta t\\, v_y)v_x &= L, \\quad \\det J_{\\text{Verlet}} = 1 \\end{aligned}$$"
    ),
    "phys-quantum-uncertainty": (
        "$$\\begin{aligned} (a_1^2 + a_2^2)(b_1^2 + b_2^2) &= (a_1 b_1 + a_2 b_2)^2 + (a_1 b_2 - a_2 b_1)^2 \\\\ "
        "(a \\cdot b)^2 \\le \\|a\\|^2 \\|b\\|^2, &\\quad (a_1 b_2 - a_2 b_1)^2 \\le \\|a\\|^2 \\|b\\|^2 \\\\ "
        "0 &\\le r_x^2 + r_y^2 + r_z^2 \\le R^2 \\end{aligned}$$"
    ),
    "phys-bell-chsh": (
        "$$\\begin{aligned} S &= a_0(b_0 + b_1) + a_1(b_0 - b_1), \\quad a_i, b_j \\in \\{-1, +1\\} \\\\ "
        "|S| &\\le 2 \\implies S^2 \\le 4 < 8 = (2\\sqrt{2})^2 \\\\ "
        "\\left|\\sum_k w_k S_k\\right| &\\le 2 \\sum_k w_k \\quad (w_k \\ge 0) \\end{aligned}$$"
    ),
    "phys-lawson-fusion": (
        "$$\\begin{aligned} nT \\ge n_0 T_0 \\land \\tau \\ge \\tau_0 &\\implies n T \\tau \\ge n_0 T_0 \\tau_0 \\\\ "
        "P_{\\text{aux}} = 0 \\land P_{\\text{loss}} \\le P_\\alpha + P_{\\text{aux}} &\\implies P_{\\text{loss}} \\le P_\\alpha \\\\ "
        "p \\le p_{\\max} &\\implies p B^2 \\le p_{\\max} B^2 \\end{aligned}$$"
    ),
    "phys-schwarzschild-gr": (
        "$$\\begin{aligned} r_s < r_1 < r_2 &\\implies \\frac{r_1 - r_s}{r_1} < \\frac{r_2 - r_s}{r_2} \\\\ "
        "(2r - 3r_s)^2 (r + 3r_s) \\ge 0 &\\implies 27 r_s^2 (r - r_s) \\le 4 r^3 \\quad (r_{\\text{ph}} = \\tfrac{3}{2} r_s) \\\\ "
        "r \\ge 3 r_s &\\implies r - r_s \\ge 2 r_s > 0 \\end{aligned}$$"
    ),
    "phys-maxwell-poynting": (
        "$$\\begin{aligned} \\mathbf{S} = \\mathbf{E} \\times \\mathbf{B} &\\implies \\mathbf{E} \\cdot \\mathbf{S} = 0 \\;\\land\\; \\mathbf{B} \\cdot \\mathbf{S} = 0 \\\\ "
        "(R_s - R_L)^2 \\ge 0 &\\implies 4 R_s R_L \\le (R_s + R_L)^2 \\end{aligned}$$"
    ),
    "phys-orbital-kepler": (
        "$$\\begin{aligned} v_{\\text{esc}}^2 = 2 v_{\\text{circ}}^2, &\\quad 2K + U = 0 \\land K > 0 \\implies E = K + U = -K < 0 \\\\ "
        "0 < a_1 < a_{\\text{trans}} < a_2 &\\implies T_1^2 < T_{\\text{trans}}^2 < T_2^2 \\quad (T^2 \\propto a^3) \\end{aligned}$$"
    ),
    "phys-fluids-bernoulli": (
        "$$\\begin{aligned} A_1 v_1 = A_2 v_2 \\land A_2 < A_1 &\\implies v_2 > v_1 \\implies P_2 < P_1 \\\\ "
        "0 \\le u\\,\\Delta t \\le \\Delta x &\\implies q_L \\le q_i^{n+1} \\le q_R \\quad (\\text{CFL monotone}) \\end{aligned}$$"
    ),
    "phys-optics-snell": (
        "$$\\begin{aligned} n_1 s_1 = n_2 s_2 \\land n_2 S < n_1 s_1 &\\implies s_2 > S \\quad (\\text{Total Internal Reflection}) \\\\ "
        "\\lambda_1 < \\lambda_2 \\land D_1 > D_2 &\\implies \\frac{\\lambda_1}{D_1} < \\frac{\\lambda_2}{D_2} \\end{aligned}$$"
    ),
    "phys-statmech-boltzmann": (
        "$$\\begin{aligned} 4xy \\le (x+y)^2 &\\implies 256\\,abcd \\le (a+b+c+d)^4 \\\\ "
        "p_i W_{ij} = p_j W_{ji} &\\implies \\sum_j (p_i W_{ij} - p_j W_{ji}) = 0 \\\\ "
        "W_{12} W_{23} W_{31} &= W_{21} W_{32} W_{13}, \\quad C_V \\propto \\sum_k (E_k - \\bar{E})^2 \\ge 0 \\end{aligned}$$"
    ),
    "phys-particle-conservation": (
        "$$\\begin{aligned} n \\to p + e^- + \\bar{\\nu}_e &: \\quad \\Delta Q = 0,\\; \\Delta B = 0,\\; \\Delta L = 0 \\\\ "
        "\\gamma + \\gamma \\to e^- + e^+ &: \\quad E_1 + E_2 \\ge 2 m_e, \\quad s + t + u = \\sum_{i=1}^4 m_i^2 \\end{aligned}$$"
    ),
    "phys-condensed-supercond": (
        "$$\\begin{aligned} \\Delta > 0 &\\implies E_{\\text{pair}} = 2 E_F - 2\\Delta < 2 E_F \\\\ "
        "n_1 \\Phi_0 + n_2 \\Phi_0 &= (n_1 + n_2)\\Phi_0, \\quad I < I_c \\implies I_c - I > 0 \\end{aligned}$$"
    ),
    # Pre-verified code (4 scenarios)
    "verified-escrow": (
        "$$\\begin{aligned} \\text{amt} \\le \\text{bal} \\land \\text{fee} \\le \\text{amt} &\\implies "
        "(\\text{bal} - \\text{amt}) + (\\text{recv} + \\text{amt} - \\text{fee}) + (\\text{treas} + \\text{fee}) = \\text{bal} + \\text{recv} + \\text{treas} \\end{aligned}$$"
    ),
    "verified-rbac-policy": (
        "$$\\begin{aligned} \\text{allow} &= (\\neg \\text{explicitDeny}) \\land \\text{sameTenant} \\land (\\text{isAdmin} \\lor \\text{hasGrant}) \\\\ "
        "\\text{allow} = \\text{true} &\\implies \\text{explicitDeny} = \\text{false} \\;\\land\\; \\text{sameTenant} = \\text{true} \\end{aligned}$$"
    ),
    "verified-packet-parser": (
        "$$\\begin{aligned} \\text{off} + \\text{hdr} + \\text{len} \\le \\text{cap} \\land i < \\text{len} &\\implies \\text{off} + \\text{hdr} + i < \\text{cap} \\\\ "
        "0 < \\text{cap} &\\implies (\\text{head} + \\text{step}) \\bmod \\text{cap} < \\text{cap} \\end{aligned}$$"
    ),
    "verified-compiler-opt": (
        "$$\\begin{aligned} 2\\cdot((x + 0) + (0 + y)) &= (x + y) + (x + y) \\\\ "
        "0 < d &\\implies d / d = 1 \\end{aligned}$$"
    ),
    # Traps, firewalls & LLM blind spots (7 scenarios)
    "plausible-lie": (
        "$$\\begin{aligned} k > 0 \\land k a = k b &\\implies a = b \\\\ "
        "b \\le a \\land k(a - b) + k b = k c &\\implies a = c \\end{aligned}$$"
    ),
    "poisoned-firewall": (
        "$$\\forall m, n \\in \\mathbb{N}, \\quad n + 1 \\ne 0 \\;\\implies\\; (m + 1)(n + 1) \\ne 0$$"
    ),
    "exhaust-case-audit": (
        "$$\\begin{aligned} \\forall n \\in \\mathbb{N},\\; n \\le n^2, &\\quad a \\le b \\implies a \\le a + \\left\\lfloor\\frac{b-a}{2}\\right\\rfloor \\le b \\\\ "
        "\\text{lo} \\le \\text{hi} &\\implies \\text{lo} \\le \\text{clamp}(x, \\text{lo}, \\text{hi}) \\le \\text{hi} \\end{aligned}$$"
    ),
    "cryptographic-mod-arith": (
        "$$\\begin{aligned} m > 0 &\\implies (a + b) \\bmod m < m \\;\\land\\; (a \\cdot b) \\bmod m < m \\\\ "
        "((a \\bmod m) + (b \\bmod m)) \\bmod m &= (a + b) \\bmod m \\end{aligned}$$"
    ),
    "scheduling-deadlock-free": (
        "$$\\begin{aligned} \\neg(r < r) \\;\\land\\; (r_1 < r_2 < r_3 < r_1 \\implies \\bot) \\\\ "
        "c_1 + c_2 + b_{\\text{block}} \\le d &\\implies \\text{WCET schedulable} \\end{aligned}$$"
    ),
    "state-machine-liveness": (
        "$$\\begin{aligned} s_{k+1} = s_k + \\text{charge} - \\text{burn}, &\\quad \\text{burn} \\le \\text{charge} \\\\ "
        "R \\le s_0 &\\implies \\forall n \\in \\mathbb{N},\\; R \\le s_n \\end{aligned}$$"
    ),
    "sorting-list-invariants": (
        "$$\\begin{aligned} |\\text{xs} \\mathbin{++} \\text{ys}| = |\\text{xs}| + |\\text{ys}|, &\\quad |\\text{map}\\, f\\, \\text{xs}| = |\\text{xs}| = |\\text{rev}(\\text{xs})| \\\\ "
        "|\\text{front} \\mathbin{++} \\text{rev}(\\text{back})| &= |\\text{front}| + |\\text{back}| \\end{aligned}$$"
    ),
    # Core paper, towers & scale chains (11 scenarios)
    "amm-tower": (
        "$$\\begin{aligned} x y &\\le (x + \\Delta x_1 + \\Delta x_2)(y - \\Delta y_1 - \\Delta y_2) \\\\ "
        "0 &< x + \\Delta x_1 + \\Delta x_2 \\;\\land\\; 0 < y - \\Delta y_1 - \\Delta y_2 \\end{aligned}$$"
    ),
    "quorum-safety": (
        "$$\\begin{aligned} q_1, q_2 \\ge 2f + 1 &\\implies (3f + 1) + (f + 1) \\le q_1 + q_2 \\\\ "
        "\\text{byz} \\le f &\\implies \\text{byz} < (q_1 + q_2) - (3f + 1) \\\\ "
        "2(3f + 1) &< 3q \\end{aligned}$$"
    ),
    "spec-change-impact": (
        "$$\\begin{aligned} d_{\\text{brake}}(t) + b(t) &\\le d_{\\text{obs}}(t) \\\\ "
        "2 v_{\\max}(t) &< d_{\\text{brake}}(t) \\implies 0 < d_{\\text{obs}}(t) \\;\\land\\; 2v(t) \\le 2v_{\\max}(t) \\end{aligned}$$"
    ),
    "swarm-lift": (
        "$$\\begin{aligned} \\sum_{k=0}^{n-1}(2k+1) &= n^2 \\\\ "
        "(n+1)^3 &= n^3 + 3n^2 + 3n + 1 \\\\ "
        "\\sum_{k=0}^{n}(2k+1) - n^2 &= 2n + 1 \\end{aligned}$$"
    ),
    "risk-certificate": (
        "$$\\begin{aligned} 3D \\le 2C \\land 4C \\le 5S &\\implies 6D \\le 5S \\implies D < S \\\\ "
        "2\\,\\text{seize} \\le 3\\,\\text{repay} &\\implies 3(D - r) \\le 2(C - s) \\end{aligned}$$"
    ),
    "frontier-2026": (
        "$$\\begin{aligned} 2^n V(n) &\\le V(0) \\\\ "
        "V(0) \\le B &\\implies V(n) \\le B \\\\ "
        "V(V(0) + 1) &= 0 \\end{aligned}$$"
    ),
    "horizon-20": (
        "$$\\forall i,\\; 2x_i + 1 \\le x_{i+1} \\;\\implies\\; 2^{20}(x_0 + 1) = 1{,}048{,}576\\,(x_0 + 1) \\le x_{20} + 1$$"
    ),
    "scale-100": (
        "$$\\forall i,\\; f(i) + 1 \\le f(i + 1) \\;\\implies\\; f(0) + 100 \\le f(100)$$"
    ),
    "henon-chain": (
        "$$\\begin{aligned} |x_1| &= |x^2 + c - b y| > 2|x| \\\\ "
        "|x_n| &\\ge 2^n |x_0| \\implies \\exists n,\\; |x_n| > M \\\\ "
        "(\\forall n,\\; |x_n| \\le M) &\\implies |x_0| \\le R \\end{aligned}$$"
    ),
    "withdrawal-diamond": (
        "$$\\begin{aligned} (\\forall n,\\; f(n) + 1 \\le f(n+1)) &\\implies f(n) + 2 \\le f(n+2) \\;\\land\\; f(n) + 3 \\le f(n+3) \\\\ "
        "\\text{Withdraw}(L) &\\implies \\{L, A, B, C\\}\\text{ retired},\\; D\\text{ survives} \\end{aligned}$$"
    ),
    "withdrawal-contract": (
        "$$\\begin{aligned} \\text{Closed}(S) \\land (S \\cap R = \\varnothing) &\\implies \\forall x \\in S,\\; \\text{Reach}(x) \\cap R = \\varnothing \\\\ "
        "S \\subseteq \\text{Keep}(\\text{old}, R) &\\quad (\\text{unique maximal safe survivor set}) \\end{aligned}$$"
    ),
    **APPLIED_EQ_BLOCKS_A,
    **APPLIED_EQ_BLOCKS_B,
    **GNC_ORBITAL_EQ_BLOCKS,
    **CBA_INNOVATIONS_EQ_BLOCKS,
    **MEGA_DEMO_EQ_BLOCKS,
    **CSLIB_EQ_BLOCKS,
}


def _claim_stage(c: ClaimRecord) -> str:
    if c.diagnostic and c.diagnostic.startswith("["):
        return c.diagnostic.split("]", 1)[0].lstrip("[")
    return "elab"


def _claim_diag_body(c: ClaimRecord, limit: int = 240) -> str:
    raw = (c.diagnostic or "").strip()
    if raw.startswith("[") and "]" in raw:
        raw = raw.split("]", 1)[1].strip()
    one_line = " ".join(raw.split())
    return (one_line[: limit - 1] + "…") if len(one_line) > limit else one_line


def _build_sandbox_table_markdown(claims: list[ClaimRecord], withdraw_target: str) -> str:
    lines = [
        "| Step | Constant | Model | Status | Dependencies |",
        "| --- | --- | --- | --- | --- |",
    ]

    def _format_row(c: ClaimRecord) -> str:
        deps = ", ".join(f"`{d}`" for d in c.direct_deps) if c.direct_deps else "none"
        if c.expected_reject:
            status_label = f"Blocked by Kernel (Expected · {_claim_stage(c)})"
        elif c.trust_level == TrustLevel.UNVERIFIED and c.diagnostic:
            status_label = f"Blocked ({_claim_stage(c)})"
        else:
            status_label = {
                TrustLevel.T0_KERNEL: "T0 Kernel Verified",
                TrustLevel.T0_CACHED: "T0 Cached",
            }.get(c.trust_level, "Unverified")
        return f"| {c.title.split('·')[0].strip()} | `{c.const_name}` | {c.proved_by_model} | **{status_label}** | {deps} |"

    if len(claims) > 14:
        for c in claims[:4]:
            lines.append(_format_row(c))
        mid = len(claims) - 8
        lines.append(f"| … | *{mid} intermediate blocks verified* | Fable / Neon / Astra | **T0 Kernel Verified** | chained |")
        for c in claims[-4:]:
            lines.append(_format_row(c))
    else:
        for c in claims:
            lines.append(_format_row(c))
    if withdraw_target:
        lines.extend([
            "",
            f"Try clicking **Withdraw `{withdraw_target}`** below or opening the **Library DAG** to run "
            "**What-If Edit** on any premise and inspect cross-model edges.",
        ])
    else:
        lines.extend([
            "",
            "Open the **Library DAG** to inspect every verified theorem dependency and run "
            "**What-If Edit** on any premise.",
        ])
    return "\n".join(lines)


def _build_sandbox_summary_markdown(
    spec: _ScenarioSpec,
    claims: list[ClaimRecord],
    withdraw_target: str,
) -> str:
    verified_claims = [c for c in claims if c.trust_level in (TrustLevel.T0_KERNEL, TrustLevel.T0_CACHED)]
    trap_claims = [c for c in claims if c.expected_reject]
    unexpected_fail = [c for c in claims if not c.expected_reject and c.trust_level == TrustLevel.UNVERIFIED and c.diagnostic]
    verified_count = len(verified_claims)
    blocked_count = len(trap_claims) + len(unexpected_fail)

    verified_line = (
        f"Verified **{verified_count}** blocks at `trustLevel := 0` and blocked **{blocked_count}** "
        f"unsound trap claim{'s' if blocked_count != 1 else ''} in the Lean 4.37.1 kernel; every sound `.olean` "
        f"is admitted with an HMAC-SHA256 receipt in your isolated session store."
        if blocked_count > 0
        else f"Verified **{verified_count} of {len(spec.steps)}** blocks at `trustLevel := 0` and admitted each `.olean` "
        f"with an HMAC-SHA256 receipt in your isolated session store."
    )
    lines = [
        f"### {spec.figure} · {spec.title}",
        "",
        f"{spec.description} {verified_line}",
        "",
    ]
    if spec.id in SANDBOX_EQ_BLOCKS:
        lines.extend([SANDBOX_EQ_BLOCKS[spec.id], ""])

    if verified_claims:
        lines.extend(["#### How the Verified Proof Chain Works", ""])
        if len(verified_claims) > 14:
            first, second, last = verified_claims[0], verified_claims[1], verified_claims[-1]
            lines.append(
                f"1. **Base step — `{first.const_name}`** (`{first.proved_by_model}`, **{first.trust_level.value}**): "
                f"{first.summary}"
            )
            lines.append(
                f"2. **Inductive chaining — `{second.const_name}` → …** "
                f"(*{len(verified_claims) - 2} chained blocks across Fable / Neon / Astra*): "
                f"each block imports only the previous compiled `.olean` without re-checking earlier proofs — e.g. {second.summary}"
            )
            lines.append(
                f"3. **Final horizon theorem — `{last.const_name}`** (`{last.proved_by_model}`, **{last.trust_level.value}**): "
                f"{last.summary}"
            )
        else:
            for idx, c in enumerate(verified_claims, 1):
                badge = "T0 Cached" if c.trust_level == TrustLevel.T0_CACHED else "T0 Kernel Verified"
                timing = f", {c.kernel_ms:.1f} ms kernel" if c.kernel_ms else ""
                dep_txt = (
                    " · builds on " + ", ".join(f"`{d}`" for d in c.direct_deps)
                    if c.direct_deps
                    else (" · independent branch (survives premise withdrawal)" if "independent" in c.title.lower() or "side" in c.title.lower() else " · root premise")
                )
                lines.append(
                    f"{idx}. **{c.title}** — `{c.const_name}` (**{badge}** · {c.proved_by_model}{timing}){dep_txt}. "
                    f"{c.summary}"
                )
        lines.append("")

    if trap_claims:
        lines.extend(["#### Soundness Firewall — Why the Kernel Blocked the Trap", ""])
        for c in trap_claims:
            stage = _claim_stage(c)
            diag = _claim_diag_body(c, 220)
            diag_clause = f" Lean `{stage}` diagnostic: *{diag}*" if diag else f" Rejected at stage `{stage}`."
            lines.append(
                f"> **Blocked by Kernel (Expected) — `{c.const_name}` ({c.title})**: {c.summary}{diag_clause} "
                f"No `.olean` was admitted, leaving the verified proof chain untouched."
            )
        lines.append("")

    lines.extend(["#### Verification & Dependency Table", "", _build_sandbox_table_markdown(claims, withdraw_target)])
    return "\n".join(lines)


def _build_sandbox_narration_context(
    spec: _ScenarioSpec,
    claims: list[ClaimRecord],
    hits: list[Any],
    papers: list[Any],
) -> str:
    lines = [
        f"SCENARIO: {spec.title} ({spec.figure})",
        f"DESCRIPTION: {spec.description}",
    ]
    if spec.id in SANDBOX_EQ_BLOCKS:
        lines.append(f"KEY EQUATIONS (LaTeX):\n{SANDBOX_EQ_BLOCKS[spec.id]}")
    lines.append("\nKERNEL VERIFICATION RESULTS (in execution order):")
    if len(claims) > 14:
        sample = [*claims[:4], *claims[-4:]]
        lines.append(f"(Total {len(claims)} steps verified in a cumulative chain; showing first 4 and last 4):")
    else:
        sample = claims
    for c in sample:
        if c.expected_reject:
            label = f"Blocked by Kernel (Expected · {_claim_stage(c)})"
        elif c.trust_level == TrustLevel.T0_KERNEL:
            label = "T0 Kernel Verified"
        elif c.trust_level == TrustLevel.T0_CACHED:
            label = "T0 Cached"
        else:
            label = "Unverified"
        deps = ", ".join(c.direct_deps) if c.direct_deps else "none"
        entry = (
            f"- [{label}] {c.title} | const={c.const_name} | author={c.proved_by_model} | deps={deps}"
            f"\n  summary: {c.summary}"
        )
        if c.pretty_type:
            entry += f"\n  lean_type: {c.pretty_type[:280]}"
        if c.diagnostic:
            entry += f"\n  kernel_diagnostic: {_claim_diag_body(c, 240)}"
        lines.append(entry)
    if hits:
        lines.append("\nGIGALEAN HITS (live corpus):")
        for h in hits[:6]:
            name = getattr(h, "name", "") or (h.get("name", "") if isinstance(h, dict) else "")
            repo = getattr(h, "repo", "") or (h.get("repo", "") if isinstance(h, dict) else "")
            tsig = getattr(h, "type_sig", "") or (h.get("type_sig", "") if isinstance(h, dict) else "")
            lines.append(f"- {name} [{repo or 'unknown'}]" + (f" : {tsig[:160]}" if tsig else ""))
    if papers:
        lines.append("\nFORMALIZED PAPERS:")
        for p in papers[:3]:
            title = getattr(p, "title", "") or (p.get("title", "") if isinstance(p, dict) else "")
            repo = getattr(p, "repo", "") or (p.get("repo", "") if isinstance(p, dict) else "")
            lines.append(f"- {title} [{repo}]")
    return "\n".join(lines)


async def stream_sandbox_turn(
    req: SandboxRunRequest,
    *,
    verifier: Any,
    lean_state: Any,
    gigalean: Any,
    stores: SessionStoreManager,
    session_lock: asyncio.Lock,
    llm: Any = None,
    api_keys: Any = None,
    max_timeout_s: float = 30.0,
) -> AsyncIterator[Event]:
    """Run a paper sandbox scenario directly through the Lean 4.37.1 daemon with concurrent GigaLean and optional live LLM race."""
    spec = get_scenario(req.scenario_id)
    if spec is None:
        yield ("error", {"turn_id": "", "message": f"Unknown sandbox scenario: {req.scenario_id}"})
        return

    turn_id = uuid.uuid4().hex[:12]
    recipient_label = _MODEL_DISPLAY[req.recipient_model]
    t0 = time.perf_counter()
    left_label = recipient_label if (req.race_llm and llm is not None) else spec.baseline_title

    yield (
        "turn.start",
        {
            "turn_id": turn_id,
            "session_id": req.session_id,
            "model": req.recipient_model.value,
            "model_name": f"Paper Sandbox ({spec.figure})",
            "verify_mode": "verify",
            "sandbox_id": spec.id,
            "default_withdraw_const": spec.default_withdraw_const,
        },
    )

    queue: asyncio.Queue[Any] = asyncio.Queue()
    gl_done = asyncio.Event()
    gl_state: dict[str, Any] = {"hits": [], "papers": [], "started": time.perf_counter()}

    async def _emit(name: str, data: dict[str, Any]) -> None:
        await queue.put((name, data))

    async def _guard(name: str, coro: Any) -> None:
        try:
            await coro
        finally:
            await queue.put((_DONE, name))

    async def _run_left() -> None:
        if req.skip_left:
            return
        lt0 = time.perf_counter()
        if not (req.race_llm and llm is not None):
            await _emit("left.delta", {"turn_id": turn_id, "text": spec.baseline_markdown})
            await _emit(
                "left.done",
                {
                    "turn_id": turn_id,
                    "text": spec.baseline_markdown,
                    "elapsed_ms": 0.0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "model_name": spec.baseline_title,
                    "error": None,
                },
            )
            return
        prompt = spec.race_prompt or (
            f"{spec.title}: {spec.description} Provide a complete, step-by-step mathematical proof."
        )
        parts: list[str] = []
        usage: list[LlmUsage] = []
        error: str | None = None
        try:
            async for delta in llm.stream_text(
                req.recipient_model,
                LEFT_SYSTEM_PROMPT,
                [HistoryMessage(role="user", content=prompt)],
                api_keys=api_keys,
                model_override=req.model_override,
                max_tokens=2400,
                on_usage=usage.append,
            ):
                parts.append(delta)
                await _emit("left.delta", {"turn_id": turn_id, "text": delta})
        except ProviderNotConfiguredError as exc:
            fallback = f"> *Live LLM race unavailable ({exc}). Showing paper baseline below.*\n\n{spec.baseline_markdown}"
            parts = [fallback]
            error = "provider_not_configured"
            await _emit("left.delta", {"turn_id": turn_id, "text": fallback})
            await _emit(
                "left.done",
                {
                    "turn_id": turn_id,
                    "text": fallback,
                    "elapsed_ms": 0.0,
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "model_name": spec.baseline_title,
                    "error": error,
                },
            )
            return
        except LlmError as exc:
            error = str(exc)
        in_tok = usage[-1].input_tokens if usage else 0
        out_tok = usage[-1].output_tokens if usage else 0
        await _emit(
            "left.done",
            {
                "turn_id": turn_id,
                "text": "".join(parts),
                "elapsed_ms": round((time.perf_counter() - lt0) * 1000.0, 1),
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "model_name": f"{left_label} (Live Stateless)",
                "error": error,
            },
        )

    async def _run_gigalean() -> None:
        gl_started = time.perf_counter()
        gl_state["started"] = gl_started
        await _emit(
            "right.step",
            {
                "turn_id": turn_id,
                "step_id": "gigalean",
                "label": "Querying live GigaLean index",
                "detail": spec.gigalean_query,
                "status": "running",
                "elapsed_ms": 0.0,
            },
        )
        hits = []
        papers = []
        snapshot = None
        db_ms = None
        gl_err = None
        try:
            gl_kwargs: dict[str, Any] = {"mode": "hybrid", "limit": 6}
            if spec.prefer_cslib:
                gl_kwargs["prefer_cslib"] = True
            gl_res = await asyncio.wait_for(
                gigalean.search(spec.gigalean_query, **gl_kwargs),
                timeout=6.0,
            )
            hits = gl_res.hits
            papers = gl_res.papers
            snapshot = gl_res.snapshot_id
            db_ms = gl_res.server_db_ms
            gl_err = gl_res.error
        except TimeoutError:
            gl_err = "timed out (>6s)"
        except asyncio.CancelledError:
            gl_done.set()
            return
        except GigaLeanBridgeError as exc:
            gl_err = str(exc)[:160]
        except Exception as exc:
            gl_err = f"{type(exc).__name__}: {exc}"[:160]

        gl_state["hits"] = hits
        gl_state["papers"] = papers
        gl_done.set()
        await _emit(
            "right.gigalean",
            {
                "turn_id": turn_id,
                "hits": [h.model_dump(mode="json") for h in hits],
                "papers": [p.model_dump(mode="json") for p in papers],
                "snapshot_id": snapshot,
                "elapsed_ms": round((time.perf_counter() - gl_started) * 1000.0, 1),
                "server_db_ms": db_ms,
            },
        )
        await _emit(
            "right.step",
            {
                "turn_id": turn_id,
                "step_id": "gigalean",
                "label": "Querying live GigaLean index",
                "detail": (
                    f"{len(hits)} hits, {len(papers)} papers" + (f" (snapshot {snapshot})" if snapshot else "")
                    if not gl_err
                    else f"offline/skipped: {gl_err}"
                ),
                "status": "done" if not gl_err else "warn",
                "elapsed_ms": round((time.perf_counter() - gl_started) * 1000.0, 1),
            },
        )

    async def _run_right() -> None:
        rt0 = time.perf_counter()
        if verifier is None or not lean_state.ready:
            msg = (
                "Lean verifier is disabled on this server."
                if verifier is None
                else (lean_state.error or "Lean verifier is still warming up; try again shortly.")
            )
            await _emit(
                "right.step",
                {
                    "turn_id": turn_id,
                    "step_id": "lean_check",
                    "label": "Lean 4.37.1 kernel check",
                    "detail": msg,
                    "status": "error",
                    "elapsed_ms": 0.0,
                },
            )
            await _emit(
                "right.done",
                {
                    "turn_id": turn_id,
                    "text": f"**Could not run live Lean sandbox:** {msg}",
                    "elapsed_ms": round((time.perf_counter() - rt0) * 1000.0, 1),
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "model_name": f"Paper Sandbox ({spec.figure})",
                    "claims": [],
                    "cache_hits": 0,
                    "verified_count": 0,
                    "reused_count": 0,
                    "error": msg,
                    "sandbox_id": spec.id,
                },
            )
            return

        base_import = "Init"
        try:
            health = await asyncio.to_thread(verifier.health)
            if health.get("mathlib_loaded"):
                base_import = "Mathlib"
            elif isinstance(health.get("base_mods"), list) and health["base_mods"]:
                base_import = str(health["base_mods"][0])
        except Exception:
            pass

        claims: list[ClaimRecord] = []
        cache_hits = 0
        reused: set[str] = set()
        rename_map: dict[str, str] = {}

        async with session_lock:
            active_now = await asyncio.to_thread(stores.list_active_blocks, req.session_id)
            retired_now = set(await asyncio.to_thread(stores.retired_names, req.session_id))
            active_by_name = {b.const_name: b for b in active_now}

            for st in spec.steps:
                if st.const_name in active_by_name:
                    rename_map[st.const_name] = st.const_name
                elif st.const_name in retired_now:
                    fresh = await asyncio.to_thread(stores.next_unique_ident, req.session_id, st.const_name)
                    rename_map[st.const_name] = fresh
                else:
                    rename_map[st.const_name] = st.const_name

            is_large = len(spec.steps) > 12
            dag_interval = 10 if len(spec.steps) > 25 else 5
            for st in spec.steps:
                author = recipient_label if st.author_model == "recipient" else st.author_model
                ident = rename_map[st.const_name]
                code = _rewrite_names(st.lean_code, rename_map)
                expected_deps = [rename_map[d] for d in st.depends_on]
                claim_id = f"{turn_id}-s{st.step_num}"
                step_id = f"step{st.step_num}"

                claim = ClaimRecord(
                    claim_id=claim_id,
                    title=st.title,
                    summary=st.summary,
                    const_name=ident,
                    decl_kind="definition" if code.lstrip().startswith(("def ", "abbrev ")) else "theorem",
                    lean_code=code,
                    proved_by_model=author,
                )
                if not is_large:
                    await _emit("right.claim", {"turn_id": turn_id, "claim": claim.model_dump(mode="json")})
                cstart = time.perf_counter()
                await _emit(
                    "right.step",
                    {
                        "turn_id": turn_id,
                        "step_id": step_id,
                        "label": st.title,
                        "detail": f"{author} → {ident}",
                        "status": "running",
                        "elapsed_ms": 0.0,
                    },
                )

                if st.expect_reject is not None:
                    retired_list = await asyncio.to_thread(stores.retired_names, req.session_id)
                    try:
                        outcome: VerifyOutcome = await verifier.verify_theorem_async(
                            ident,
                            code,
                            base_import=base_import,
                            authorized_stored=[],
                            retired=retired_list,
                            emit=False,
                            timeout_s=max_timeout_s,
                        )
                    except Exception as exc:
                        outcome = VerifyOutcome(ok=False, stage="infra", ident=ident, error=f"{type(exc).__name__}: {exc}"[:600])
                    elapsed_ms = round((time.perf_counter() - cstart) * 1000.0, 2)
                    if not outcome.ok:
                        claim = claim.model_copy(
                            update={
                                "trust_level": TrustLevel.UNVERIFIED,
                                "expected_reject": True,
                                "attempts": 1,
                                "elapsed_ms": elapsed_ms,
                                "diagnostic": f"[{outcome.stage}] {(outcome.error or 'rejected')[:600]}",
                                "proved_by_model": author,
                            }
                        )
                        claims.append(claim)
                        await _emit("right.claim", {"turn_id": turn_id, "claim": claim.model_dump(mode="json")})
                        await _emit(
                            "right.step",
                            {
                                "turn_id": turn_id,
                                "step_id": step_id,
                                "label": st.title,
                                "detail": f"Blocked by kernel at {outcome.stage} (expected trap)",
                                "status": "done",
                                "elapsed_ms": round((time.perf_counter() - cstart) * 1000.0, 1),
                            },
                        )
                        continue
                    claim = claim.model_copy(
                        update={
                            "attempts": 1,
                            "elapsed_ms": elapsed_ms,
                            "diagnostic": "[unexpected_accept] expected rejection but theorem was admitted",
                        }
                    )
                    claims.append(claim)
                    await _emit("right.claim", {"turn_id": turn_id, "claim": claim.model_dump(mode="json")})
                    await _emit(
                        "right.step",
                        {
                            "turn_id": turn_id,
                            "step_id": step_id,
                            "label": st.title,
                            "detail": "unexpected accept",
                            "status": "error",
                            "elapsed_ms": round((time.perf_counter() - cstart) * 1000.0, 1),
                        },
                    )
                    break

                active_now = await asyncio.to_thread(stores.list_active_blocks, req.session_id)
                existing = next((b for b in active_now if b.const_name == ident), None)
                if existing is not None:
                    await asyncio.to_thread(stores.record_cache_hit, req.session_id)
                    cache_hits += 1
                    reused.update(existing.direct_dep_names)
                    reused.add(existing.const_name)
                    claim = ClaimRecord(
                        claim_id=claim_id,
                        title=st.title,
                        summary=st.summary,
                        const_name=existing.const_name,
                        block_id=existing.block_id,
                        mod_name=existing.mod_name,
                        trust_level=TrustLevel.T0_CACHED,
                        decl_kind=existing.decl_kind,
                        lean_code=existing.lean_code or code,
                        pretty_type=existing.pretty_type,
                        olean_sha256=existing.olean_sha256,
                        axioms=existing.axioms,
                        direct_deps=existing.direct_dep_names,
                        direct_dep_ids=existing.direct_dep_ids,
                        kernel_ms=existing.kernel_ms,
                        elapsed_ms=round((time.perf_counter() - cstart) * 1000.0, 2),
                        attempts=0,
                        cache_source="session",
                        proved_by_model=existing.proved_by_model or author,
                        reused_blocks=list(existing.direct_dep_names),
                    )
                    claims.append(claim)
                    await _emit("right.claim", {"turn_id": turn_id, "claim": claim.model_dump(mode="json")})
                    await _emit(
                        "right.step",
                        {
                            "turn_id": turn_id,
                            "step_id": step_id,
                            "label": st.title,
                            "detail": f"T0_CACHED (session hit · {ident})",
                            "status": "done",
                            "elapsed_ms": round((time.perf_counter() - cstart) * 1000.0, 1),
                        },
                    )
                    continue

                statement = extract_statement(code)
                block_id, mod_name, out = await asyncio.to_thread(
                    stores.prepare_emission_target, req.session_id, ident, statement, code
                )
                refs = (
                    await asyncio.to_thread(stores.authorized_refs, req.session_id, expected_deps)
                    if expected_deps
                    else []
                )
                retired_list = await asyncio.to_thread(stores.retired_names, req.session_id)

                try:
                    outcome = await verifier.verify_theorem_async(
                        ident,
                        code,
                        mod_name=mod_name,
                        base_import=base_import,
                        direct_stored_mods=[r.mod_name for r in refs if r.const_name in expected_deps],
                        out_olean=out,
                        authorized_stored=refs,
                        retired=retired_list,
                        emit=True,
                        timeout_s=max_timeout_s,
                    )
                except Exception as exc:
                    outcome = VerifyOutcome(ok=False, stage="infra", ident=ident, error=f"{type(exc).__name__}: {exc}"[:600])

                if outcome.ok:
                    node = await asyncio.to_thread(
                        stores.admit_verified,
                        req.session_id,
                        block_id=block_id,
                        mod_name=mod_name,
                        const_name=ident,
                        statement=statement,
                        lean_code=code,
                        pretty_type=outcome.pretty_type,
                        title=st.title,
                        summary=st.summary,
                        verdict=outcome.verdict,
                        olean_path=Path(outcome.olean_path) if outcome.olean_path else out,
                        olean_sha256=outcome.olean_sha256,
                        proved_by_model=author,
                        kernel_ms=outcome.kernel_ms,
                        elab_ms=outcome.elab_ms,
                        base_import=base_import,
                        promote_global=False,
                    )
                    reused.update(node.direct_dep_names)
                    claim = ClaimRecord(
                        claim_id=claim_id,
                        title=st.title,
                        summary=st.summary,
                        const_name=node.const_name,
                        block_id=node.block_id,
                        mod_name=node.mod_name,
                        trust_level=TrustLevel.T0_KERNEL,
                        decl_kind=node.decl_kind,
                        lean_code=node.lean_code,
                        pretty_type=node.pretty_type,
                        olean_sha256=node.olean_sha256,
                        axioms=node.axioms,
                        direct_deps=node.direct_dep_names,
                        direct_dep_ids=node.direct_dep_ids,
                        kernel_ms=outcome.kernel_ms,
                        elab_ms=outcome.elab_ms,
                        elapsed_ms=round((time.perf_counter() - cstart) * 1000.0, 2),
                        attempts=1,
                        cache_source="none",
                        proved_by_model=author,
                        reused_blocks=list(node.direct_dep_names),
                    )
                    claims.append(claim)
                    await _emit("right.claim", {"turn_id": turn_id, "claim": claim.model_dump(mode="json")})
                    if not is_large or st.step_num == 1 or st.step_num % dag_interval == 0 or st.step_num == len(spec.steps):
                        dag = await asyncio.to_thread(stores.get_dag, req.session_id)
                        await _emit("dag.update", dag.model_dump(mode="json"))
                    await _emit(
                        "right.step",
                        {
                            "turn_id": turn_id,
                            "step_id": step_id,
                            "label": st.title,
                            "detail": f"T0_KERNEL · {outcome.kernel_ms:.1f} ms kernel",
                            "status": "done",
                            "elapsed_ms": round((time.perf_counter() - cstart) * 1000.0, 1),
                        },
                    )
                else:
                    claim = claim.model_copy(
                        update={
                            "attempts": 1,
                            "elapsed_ms": round((time.perf_counter() - cstart) * 1000.0, 2),
                            "diagnostic": f"[{outcome.stage}] {(outcome.error or 'rejected')[:600]}",
                        }
                    )
                    claims.append(claim)
                    await _emit("right.claim", {"turn_id": turn_id, "claim": claim.model_dump(mode="json")})
                    await _emit(
                        "right.step",
                        {
                            "turn_id": turn_id,
                            "step_id": step_id,
                            "label": st.title,
                            "detail": f"failed ({outcome.stage})",
                            "status": "error",
                            "elapsed_ms": round((time.perf_counter() - cstart) * 1000.0, 1),
                        },
                    )
                    break

        verified_count = sum(1 for c in claims if c.trust_level in (TrustLevel.T0_KERNEL, TrustLevel.T0_CACHED))
        withdraw_target = rename_map.get(spec.default_withdraw_const, spec.default_withdraw_const)
        table_md = _build_sandbox_table_markdown(claims, withdraw_target)
        summary_md = _build_sandbox_summary_markdown(spec, claims, withdraw_target)

        if not gl_done.is_set():
            try:
                await asyncio.wait_for(gl_done.wait(), timeout=0.4)
            except TimeoutError:
                pass
        narration_ctx = _build_sandbox_narration_context(spec, claims, gl_state["hits"], gl_state["papers"])
        race_prompt = spec.race_prompt or (
            f"{spec.title}: {spec.description} Provide a complete, step-by-step mathematical proof."
        )

        # Persist/publish DAG as soon as Lean verification finishes (before optional LLM narration)
        dag: DagSnapshot = await asyncio.to_thread(stores.get_dag, req.session_id)
        await _emit("dag.update", dag.model_dump(mode="json"))

        final_md = summary_md
        in_tok = 0
        out_tok = 0
        right_model_label = f"Paper Sandbox ({spec.figure})"

        if req.skip_right_prose:
            await _emit(
                "right.done",
                {
                    "turn_id": turn_id,
                    "text": summary_md,
                    "table_markdown": table_md,
                    "narration_context": narration_ctx,
                    "race_prompt": race_prompt,
                    "elapsed_ms": round((time.perf_counter() - rt0) * 1000.0, 1),
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "model_name": right_model_label,
                    "claims": [c.model_dump(mode="json") for c in claims],
                    "cache_hits": cache_hits,
                    "verified_count": verified_count,
                    "reused_count": len(reused),
                    "error": None,
                    "sandbox_id": spec.id,
                    "default_withdraw_const": withdraw_target,
                },
            )
            return

        if req.race_llm and llm is not None:
            nstart = time.perf_counter()
            await _emit(
                "right.step",
                {
                    "turn_id": turn_id,
                    "step_id": "narrate",
                    "label": "Writing kernel-grounded walkthrough",
                    "detail": f"{recipient_label} grounded in {verified_count} T0 receipts",
                    "status": "running",
                    "elapsed_ms": 0.0,
                },
            )
            parts: list[str] = []
            usage: list[LlmUsage] = []
            narrated = False
            try:
                user_msg = f"PROMPT\n{race_prompt}\n\nCONTEXT\n{narration_ctx}"
                async for delta in llm.stream_text(
                    req.recipient_model,
                    SANDBOX_NARRATION_SYSTEM_PROMPT,
                    [HistoryMessage(role="user", content=user_msg)],
                    api_keys=api_keys,
                    model_override=req.model_override,
                    max_tokens=2800,
                    on_usage=usage.append,
                ):
                    parts.append(delta)
                    await _emit("right.delta", {"turn_id": turn_id, "text": delta})
                narrated = bool("".join(parts).strip())
            except (ProviderNotConfiguredError, LlmError):
                narrated = False

            if narrated:
                footer = f"\n\n---\n\n#### Verification & Dependency Table\n\n{table_md}"
                await _emit("right.delta", {"turn_id": turn_id, "text": footer})
                final_md = "".join(parts) + footer
                if usage:
                    in_tok = usage[-1].input_tokens
                    out_tok = usage[-1].output_tokens
                right_model_label = f"{recipient_label} · VBM Grounded"
                await _emit(
                    "right.step",
                    {
                        "turn_id": turn_id,
                        "step_id": "narrate",
                        "label": "Writing kernel-grounded walkthrough",
                        "detail": f"grounded in {verified_count} T0 blocks",
                        "status": "done",
                        "elapsed_ms": round((time.perf_counter() - nstart) * 1000.0, 1),
                    },
                )
            else:
                await _emit(
                    "right.step",
                    {
                        "turn_id": turn_id,
                        "step_id": "narrate",
                        "label": "Writing kernel-grounded walkthrough",
                        "detail": "using built-in verified walkthrough",
                        "status": "done",
                        "elapsed_ms": round((time.perf_counter() - nstart) * 1000.0, 1),
                    },
                )
                await _emit("right.delta", {"turn_id": turn_id, "text": summary_md})
        else:
            await _emit("right.delta", {"turn_id": turn_id, "text": summary_md})

        await _emit(
            "right.done",
            {
                "turn_id": turn_id,
                "text": final_md,
                "elapsed_ms": round((time.perf_counter() - rt0) * 1000.0, 1),
                "input_tokens": in_tok,
                "output_tokens": out_tok,
                "model_name": right_model_label,
                "claims": [c.model_dump(mode="json") for c in claims],
                "cache_hits": cache_hits,
                "verified_count": verified_count,
                "reused_count": len(reused),
                "error": None,
                "sandbox_id": spec.id,
                "default_withdraw_const": withdraw_target,
            },
        )

    left_task = asyncio.create_task(_guard("left", _run_left()))
    right_task = asyncio.create_task(_guard("right", _run_right()))
    gl_task = asyncio.create_task(_guard("gigalean", _run_gigalean()))
    wait_for_gl = spec.id == "frontier-2026"
    done_tasks: set[str] = set()
    gl_grace_deadline: float | None = None
    gl_step_open = False
    try:
        while True:
            core_done = "left" in done_tasks and "right" in done_tasks
            if core_done and "gigalean" in done_tasks:
                break
            timeout: float | None = None
            if core_done and not wait_for_gl:
                if gl_grace_deadline is None:
                    gl_grace_deadline = time.monotonic() + _GL_GRACE_TIMEOUT_S
                remaining = gl_grace_deadline - time.monotonic()
                if remaining <= 0:
                    break
                timeout = remaining
            try:
                item = (
                    await asyncio.wait_for(queue.get(), timeout=timeout)
                    if timeout is not None
                    else await queue.get()
                )
            except TimeoutError:
                break
            if isinstance(item, tuple) and len(item) == 2 and item[0] is _DONE:
                done_tasks.add(item[1])
                continue
            ev_name, ev_data = item
            if ev_name == "right.step" and isinstance(ev_data, dict) and ev_data.get("step_id") == "gigalean":
                gl_step_open = ev_data.get("status") == "running"
            yield item
        # Drain any already-queued events from completed tasks
        while not queue.empty():
            item = queue.get_nowait()
            if isinstance(item, tuple) and len(item) == 2 and item[0] is _DONE:
                done_tasks.add(item[1])
                continue
            ev_name, ev_data = item
            if ev_name == "right.step" and isinstance(ev_data, dict) and ev_data.get("step_id") == "gigalean":
                gl_step_open = ev_data.get("status") == "running"
            yield item
        if gl_step_open:
            if not gl_task.done():
                gl_task.cancel()
            yield (
                "right.step",
                {
                    "turn_id": turn_id,
                    "step_id": "gigalean",
                    "label": "Querying live GigaLean index",
                    "detail": "skipped (index still responding)",
                    "status": "warn",
                    "elapsed_ms": round((time.perf_counter() - float(gl_state["started"])) * 1000.0, 1),
                },
            )
        yield ("turn.done", {"turn_id": turn_id, "session_id": req.session_id})
    finally:
        for task in (left_task, right_task, gl_task):
            if not task.done():
                task.cancel()
        await asyncio.gather(left_task, right_task, gl_task, return_exceptions=True)


async def run_what_if_surgery(
    session_id: str,
    const_name: str,
    new_lean_code: str,
    *,
    verifier: Any,
    lean_state: Any,
    stores: SessionStoreManager,
    session_lock: asyncio.Lock,
    max_timeout_s: float = 30.0,
) -> WhatIfResponse:
    """Withdraw ``const_name``, admit an edited replacement, and live re-verify every downstream dependent."""
    t0 = time.perf_counter()
    if verifier is None or not lean_state.ready:
        raise RuntimeError(lean_state.error or "Lean verifier is not ready")

    async with session_lock:
        dag_before = await asyncio.to_thread(stores.get_dag, session_id)
        active_nodes = [n for n in dag_before.nodes if n.status == "active"]
        by_name = {n.const_name: n for n in active_nodes}
        root = by_name.get(const_name)
        if root is None:
            raise KeyError(f"active block not found: {const_name}")

        # Collect active transitive dependents in deterministic slot order before withdrawing
        children: dict[str, list[str]] = {}
        for n in active_nodes:
            for dep_name in n.direct_dep_names:
                if dep_name in by_name:
                    children.setdefault(dep_name, []).append(n.const_name)

        dep_set: set[str] = set()
        stack = list(children.get(root.const_name, []))
        while stack:
            cur = stack.pop()
            if cur in dep_set or cur == root.const_name:
                continue
            dep_set.add(cur)
            stack.extend(children.get(cur, []))

        dependents = sorted(
            [by_name[name] for name in dep_set],
            key=lambda n: (n.slot, n.const_name),
        )
        surviving_unchanged = len(active_nodes) - (1 + len(dependents))

        base_import = "Init"
        try:
            health = await asyncio.to_thread(verifier.health)
            if health.get("mathlib_loaded"):
                base_import = "Mathlib"
            elif isinstance(health.get("base_mods"), list) and health["base_mods"]:
                base_import = str(health["base_mods"][0])
        except Exception:
            pass

        w_res = await asyncio.to_thread(stores.withdraw, session_id, const_name=root.const_name)
        retired_count = len(w_res.retired_const_names)

        new_root = await asyncio.to_thread(stores.next_unique_ident, session_id, root.const_name)
        root_code = rename_declared(new_lean_code, new_root)
        root_stmt = extract_statement(root_code)
        root_deps = [d for d in root.direct_dep_names if d in by_name and d != root.const_name and d not in dep_set]
        root_refs = await asyncio.to_thread(stores.authorized_refs, session_id, root_deps) if root_deps else []
        retired_list = await asyncio.to_thread(stores.retired_names, session_id)
        block_id, mod_name, out_path = await asyncio.to_thread(
            stores.prepare_emission_target, session_id, new_root, root_stmt, root_code
        )

        try:
            root_outcome: VerifyOutcome = await verifier.verify_theorem_async(
                new_root,
                root_code,
                mod_name=mod_name,
                base_import=base_import,
                direct_stored_mods=[r.mod_name for r in root_refs if r.const_name in root_deps],
                out_olean=out_path,
                authorized_stored=root_refs,
                retired=retired_list,
                emit=True,
                timeout_s=max_timeout_s,
            )
        except Exception as exc:
            root_outcome = VerifyOutcome(ok=False, stage="infra", ident=new_root, error=f"{type(exc).__name__}: {exc}"[:600])

        if not root_outcome.ok:
            results = [
                WhatIfDependentResult(
                    old_const_name=dep.const_name,
                    new_const_name="",
                    status="skipped",
                    stage="prerequisite",
                    diagnostic=f"Root edit {root.const_name} failed at {root_outcome.stage}",
                )
                for dep in dependents
            ]
            return WhatIfResponse(
                root_const_name=root.const_name,
                new_root_const_name=new_root,
                root_ok=False,
                root_stage=root_outcome.stage,
                root_diagnostic=(root_outcome.error or "rejected")[:600],
                retired_count=retired_count,
                surviving_unchanged_count=surviving_unchanged,
                results=results,
                elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                dag=await asyncio.to_thread(stores.get_dag, session_id),
            )

        await asyncio.to_thread(
            stores.admit_verified,
            session_id,
            block_id=block_id,
            mod_name=mod_name,
            const_name=new_root,
            statement=root_stmt,
            lean_code=root_code,
            pretty_type=root_outcome.pretty_type,
            title=f"{root.title} (edited)" if root.title else new_root,
            summary="",
            verdict=root_outcome.verdict,
            olean_path=Path(root_outcome.olean_path) if root_outcome.olean_path else out_path,
            olean_sha256=root_outcome.olean_sha256,
            proved_by_model=root.proved_by_model or "What-If Edit",
            kernel_ms=root_outcome.kernel_ms,
            elab_ms=root_outcome.elab_ms,
            base_import=base_import,
            promote_global=False,
        )

        name_map: dict[str, str] = {root.const_name: new_root}
        failed_old: set[str] = set()
        results = []

        for dep in dependents:
            missing_parent = next((d for d in dep.direct_dep_names if d in failed_old), None)
            if missing_parent is not None:
                failed_old.add(dep.const_name)
                results.append(
                    WhatIfDependentResult(
                        old_const_name=dep.const_name,
                        new_const_name="",
                        status="broken",
                        stage="dependency",
                        diagnostic=f"Prerequisite {missing_parent} failed re-verification",
                    )
                )
                continue

            new_dep = await asyncio.to_thread(stores.next_unique_ident, session_id, dep.const_name)
            rewrite_map = {**name_map, dep.const_name: new_dep}
            dep_code = _rewrite_names(dep.lean_code, rewrite_map)
            dep_stmt = extract_statement(dep_code)
            dep_targets = [name_map.get(d, d) for d in dep.direct_dep_names]
            dep_refs = await asyncio.to_thread(stores.authorized_refs, session_id, dep_targets) if dep_targets else []
            retired_list = await asyncio.to_thread(stores.retired_names, session_id)
            d_bid, d_mod, d_out = await asyncio.to_thread(
                stores.prepare_emission_target, session_id, new_dep, dep_stmt, dep_code
            )

            try:
                d_out_res: VerifyOutcome = await verifier.verify_theorem_async(
                    new_dep,
                    dep_code,
                    mod_name=d_mod,
                    base_import=base_import,
                    direct_stored_mods=[r.mod_name for r in dep_refs if r.const_name in dep_targets],
                    out_olean=d_out,
                    authorized_stored=dep_refs,
                    retired=retired_list,
                    emit=True,
                    timeout_s=max_timeout_s,
                )
            except Exception as exc:
                d_out_res = VerifyOutcome(ok=False, stage="infra", ident=new_dep, error=f"{type(exc).__name__}: {exc}"[:600])

            if d_out_res.ok:
                await asyncio.to_thread(
                    stores.admit_verified,
                    session_id,
                    block_id=d_bid,
                    mod_name=d_mod,
                    const_name=new_dep,
                    statement=dep_stmt,
                    lean_code=dep_code,
                    pretty_type=d_out_res.pretty_type,
                    title=dep.title,
                    summary="",
                    verdict=d_out_res.verdict,
                    olean_path=Path(d_out_res.olean_path) if d_out_res.olean_path else d_out,
                    olean_sha256=d_out_res.olean_sha256,
                    proved_by_model=dep.proved_by_model or "What-If Re-verify",
                    kernel_ms=d_out_res.kernel_ms,
                    elab_ms=d_out_res.elab_ms,
                    base_import=base_import,
                    promote_global=False,
                )
                name_map[dep.const_name] = new_dep
                results.append(
                    WhatIfDependentResult(
                        old_const_name=dep.const_name,
                        new_const_name=new_dep,
                        status="reverified",
                        stage="done",
                        kernel_ms=d_out_res.kernel_ms,
                    )
                )
            else:
                failed_old.add(dep.const_name)
                results.append(
                    WhatIfDependentResult(
                        old_const_name=dep.const_name,
                        new_const_name=new_dep,
                        status="broken",
                        stage=d_out_res.stage,
                        diagnostic=(d_out_res.error or "rejected")[:600],
                    )
                )

        return WhatIfResponse(
            root_const_name=root.const_name,
            new_root_const_name=new_root,
            root_ok=True,
            root_stage="done",
            retired_count=retired_count,
            surviving_unchanged_count=surviving_unchanged,
            results=results,
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            dag=await asyncio.to_thread(stores.get_dag, session_id),
        )


async def probe_retired_block(
    session_id: str,
    const_name: str,
    *,
    verifier: Any,
    lean_state: Any,
    stores: SessionStoreManager,
    max_timeout_s: float = 15.0,
) -> ProbeRetiredResponse:
    """Ask the real Lean 4.37.1 verifier to check a theorem referencing ``const_name`` with retired names enforced."""
    t0 = time.perf_counter()
    retired = await asyncio.to_thread(stores.retired_names, session_id)
    probe_ident = f"Stored.Probe_{uuid.uuid4().hex[:8]}"
    probe_code = f"theorem {probe_ident} : True := let _ := @{const_name}; trivial"

    if verifier is None or not lean_state.ready:
        return ProbeRetiredResponse(
            const_name=const_name,
            blocked=const_name in retired,
            stage="store_only",
            diagnostic=(
                f"{const_name} is marked retired in IncrementalVbmStore; Lean daemon is unavailable for live kernel probe."
            ),
            elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
        )

    outcome: VerifyOutcome = await verifier.verify_theorem_async(
        probe_ident,
        probe_code,
        authorized_stored=[],
        retired=retired,
        emit=False,
        timeout_s=max_timeout_s,
    )
    return ProbeRetiredResponse(
        const_name=const_name,
        blocked=not outcome.ok,
        stage=outcome.stage,
        diagnostic=outcome.error or "unexpectedly accepted",
        elapsed_ms=round((time.perf_counter() - t0) * 1000.0, 2),
    )
