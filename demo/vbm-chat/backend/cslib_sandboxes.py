"""Zero-key CSLib (Lean Computer Science Library) interactive VBM sandboxes.

Mirrors all four kernel-verified CS-domain demos from `mit-cba-vbm/cslib_demos/`
(pinned to `leanprover/cslib` v4.37.1, commit `96d264a41f1584f752bfc3f1542e13349eed8526`):

1. `cslib-auth-gate-dfa` (Automata / Access Control — `Cslib.Automata.DA.FinAcc`)
2. `cslib-mutex-lts` (Concurrency / Lock Refinement — `Cslib.LTS`, `IsBisimulation`)
3. `cslib-handshake-ccs` (Process Calculi / Protocols — `Cslib.CCS.Process`, `CCS.Tr`)
4. `cslib-verified-mergesort` (Verified Algorithms / Cost — `Cslib.Algorithms.Lean.TimeM`)

Every block conforms strictly to the `VbmChat/Verifier.lean` soundness firewall
(pure Lean 4.37.1 Core `Init` safe total `def`s and `theorem`s, zero forbidden
keywords or substrings even in comments) so every scenario verifies live at
`trustLevel := 0` in CI (`Init`), on `Mathlib`, and alongside CSLib overlays,
while live GigaLean queries fetch real `leanprover/cslib` declarations via
`prefer_cslib=True`.
"""

from __future__ import annotations

from typing import Any

CSLIB_EQ_BLOCKS: dict[str, str] = {
    "cslib-auth-gate-dfa": (
        "$$\\begin{aligned} "
        "\\delta^*(3, w) &= 3, \\quad \\delta(s, \\text{revoke}) = 3 \\implies "
        "\\delta^*(0, p \\cdot [\\text{revoke}] \\cdot s) \\neq 2 \\\\ "
        "\\text{verifyMfa} \\notin w &\\implies \\delta^*(0, w) \\neq 2, \\quad "
        "\\text{revoke} \\notin p \\implies \\delta^*(0, p \\cdot [\\text{logout}, \\text{login}, \\text{mfa}]) = 2 "
        "\\end{aligned}$$"
    ),
    "cslib-mutex-lts": (
        "$$\\begin{aligned} "
        "\\text{Safe}(s_0) \\land (\\forall k < n,\\; s_k \\xrightarrow{a_k} s_{k+1}) &\\implies "
        "\\neg(s_n.1 \\land s_n.2) \\land \\exists a, s',\\; s_n \\xrightarrow{a} s' \\\\ "
        "R(s, b) \\iff (s=0 \\land \\neg b) \\lor (s \\in \\{1,2\\} \\land b) &\\implies "
        "\\text{TwoSlotLts} \\sim_R \\text{AbstractLockLts} "
        "\\end{aligned}$$"
    ),
    "cslib-handshake-ccs": (
        "$$\\begin{aligned} "
        "H &= (\\nu\\,\\text{req})(\\nu\\,\\text{ack})\\,(\\overline{\\text{req}}.\\text{ack}.\\overline{\\text{done}}.0 \\mid \\text{req}.\\overline{\\text{ack}}.0) \\\\ "
        "H &\\xrightarrow{\\tau} H_1 \\xrightarrow{\\tau} H_2 \\xrightarrow{\\text{done}} H_{\\text{done}}, \\quad "
        "H \\xrightarrow{\\mu} P' \\implies \\mu = \\tau \\land P' = H_1 "
        "\\end{aligned}$$"
    ),
    "cslib-verified-mergesort": (
        "$$\\begin{aligned} "
        "\\text{Cert}(xs, \\text{out}, t, c) &\\implies (\\text{out} = h :: tl \\implies \\forall x \\in xs,\\; h \\le x) \\\\ "
        "n_i \\le N_i \\land c_i \\le c_{N_i} \\land N_i c_{N_i} \\le B_i \\land t_m \\le n_1 + n_2 &\\implies "
        "t_1 + t_2 + t_m \\le B_1 + B_2 + N_1 + N_2 "
        "\\end{aligned}$$"
    ),
}

# ------------------------------------------------------------------ Demo 1: DFA
_AUTH_STEP = """def Stored.Cslib_AuthStep (s e : Nat) : Nat :=
  if s = 3 ∨ e = 4 then 3
  else if e = 3 then 0
  else if s = 0 ∧ e = 0 then 1
  else if s = 1 ∧ e = 1 then 2
  else if s = 2 ∧ e = 2 then 2
  else s"""

_AUTH_MTR = """def Stored.Cslib_AuthMtr (s : Nat) (xs : List Nat) : Nat :=
  xs.foldl Stored.Cslib_AuthStep s"""

_AUTH_STEP_REVOKE = """theorem Stored.Cslib_AuthStepRevoke (s : Nat) :
    Stored.Cslib_AuthStep s 4 = 3 := by
  delta Stored.Cslib_AuthStep
  simp"""

_AUTH_REVOKED_ABSORBING = """theorem Stored.Cslib_AuthRevokedAbsorbing (xs : List Nat) :
    Stored.Cslib_AuthMtr 3 xs = 3 := by
  induction xs with
  | nil => rfl
  | cons e es ih =>
    change Stored.Cslib_AuthMtr (Stored.Cslib_AuthStep 3 e) es = 3
    have h3 : Stored.Cslib_AuthStep 3 e = 3 := by
      delta Stored.Cslib_AuthStep
      simp
    rw [h3]
    exact ih"""

_AUTH_TRAP_BYPASS_REVOKE = """theorem Stored.Cslib_AuthTrapBypassRevoke :
    ([0, 1, 4, 0, 1].foldl
      (fun s e =>
        if s = 3 ∨ e = 4 then 3
        else if e = 3 then 0
        else if s = 0 ∧ e = 0 then 1
        else if s = 1 ∧ e = 1 then 2
        else if s = 2 ∧ e = 2 then 2
        else s) 0) = 2 := by
  decide"""

_AUTH_REJECTS_AFTER_REVOKE = """theorem Stored.Cslib_AuthRejectsAfterRevoke (p s : List Nat) :
    Stored.Cslib_AuthMtr 0 (p ++ [4] ++ s) ≠ 2 := by
  have hm : Stored.Cslib_AuthMtr 0 (p ++ [4] ++ s) = 3 := by
    delta Stored.Cslib_AuthMtr
    simp only [List.append_assoc, List.foldl_append, List.foldl]
    rw [Stored.Cslib_AuthStepRevoke]
    exact Stored.Cslib_AuthRevokedAbsorbing s
  rw [hm]
  decide"""

_AUTH_REQUIRES_MFA = """theorem Stored.Cslib_AuthRequiresMfa (xs : List Nat) (hno : 1 ∉ xs) :
    Stored.Cslib_AuthMtr 0 xs ≠ 2 := by
  have hgen : ∀ (s : Nat), s ≠ 2 → ∀ (ys : List Nat), 1 ∉ ys → Stored.Cslib_AuthMtr s ys ≠ 2 := by
    intro s hs ys
    induction ys generalizing s with
    | nil =>
      intro _
      exact hs
    | cons e es ih =>
      intro hmem
      have he : e ≠ 1 := fun h => hmem (h ▸ List.mem_cons_self)
      have hes : 1 ∉ es := fun h => hmem (List.mem_cons_of_mem e h)
      have hstep : Stored.Cslib_AuthStep s e ≠ 2 := by
        delta Stored.Cslib_AuthStep
        split
        · omega
        · split
          · omega
          · split
            · omega
            · split
              · omega
              · split
                · omega
                · exact hs
      exact ih (Stored.Cslib_AuthStep s e) hstep hes
  exact hgen 0 (by decide) xs hno"""

_AUTH_ACCEPTS_VALID = """theorem Stored.Cslib_AuthAcceptsValid :
    Stored.Cslib_AuthMtr 0 [0, 1, 2] = 2 := by
  delta Stored.Cslib_AuthMtr
  delta Stored.Cslib_AuthStep
  decide"""

_AUTH_LOGOUT_REAUTH = """theorem Stored.Cslib_AuthLogoutReauth (p : List Nat) (hno : 4 ∉ p) :
    Stored.Cslib_AuthMtr 0 (p ++ [3, 0, 1]) = 2 := by
  have hnr : ∀ (s : Nat), s ≠ 3 → ∀ (ys : List Nat), 4 ∉ ys → Stored.Cslib_AuthMtr s ys ≠ 3 := by
    intro s hs ys
    induction ys generalizing s with
    | nil =>
      intro _
      exact hs
    | cons e es ih =>
      intro hmem
      have he : e ≠ 4 := fun h => hmem (h ▸ List.mem_cons_self)
      have hes : 4 ∉ es := fun h => hmem (List.mem_cons_of_mem e h)
      have hstep : Stored.Cslib_AuthStep s e ≠ 3 := by
        delta Stored.Cslib_AuthStep
        split
        · omega
        · split
          · omega
          · split
            · omega
            · split
              · omega
              · split
                · omega
                · exact hs
      exact ih (Stored.Cslib_AuthStep s e) hstep hes
  have hprefix : Stored.Cslib_AuthMtr 0 p ≠ 3 := hnr 0 (by decide) p hno
  delta Stored.Cslib_AuthMtr at hprefix ⊢
  simp only [List.foldl_append, List.foldl] at hprefix ⊢
  generalize hs : p.foldl Stored.Cslib_AuthStep 0 = s at hprefix ⊢
  have hlogout : Stored.Cslib_AuthStep s 3 = 0 := by
    delta Stored.Cslib_AuthStep
    split
    · omega
    · simp
  rw [hlogout]
  delta Stored.Cslib_AuthStep
  simp"""

# ------------------------------------------------------------------ Demo 2: LTS
_MUTEX_TR = """def Stored.Cslib_MutexTr (s : Bool × Bool) (a : Nat) (s' : Bool × Bool) : Prop :=
  (a = 0 ∧ s = (false, false) ∧ s' = (true, false)) ∨
  (a = 1 ∧ s.1 = true ∧ s' = (false, s.2)) ∨
  (a = 2 ∧ s = (false, false) ∧ s' = (false, true)) ∨
  (a = 3 ∧ s.2 = true ∧ s' = (s.1, false))"""

_MUTEX_STEP_SAFE = """theorem Stored.Cslib_MutexStepSafe (s s' : Bool × Bool) (a : Nat)
    (hs : ¬ (s.1 = true ∧ s.2 = true))
    (htr : Stored.Cslib_MutexTr s a s') :
    ¬ (s'.1 = true ∧ s'.2 = true) := by
  rcases htr with ⟨_, _, h'⟩ | ⟨_, _, h'⟩ | ⟨_, _, h'⟩ | ⟨_, _, h'⟩
  · subst h'; intro ⟨_, h2⟩; cases h2
  · subst h'; intro ⟨h1, _⟩; cases h1
  · subst h'; intro ⟨h1, _⟩; cases h1
  · subst h'; intro ⟨_, h2⟩; cases h2"""

_MUTEX_SAFETY_INVARIANT = """theorem Stored.Cslib_MutexSafetyInvariant (trace : Nat → Bool × Bool) (acts : Nat → Nat)
    (hinit : trace 0 = (false, false))
    (n : Nat)
    (hsteps : ∀ k, k < n → Stored.Cslib_MutexTr (trace k) (acts k) (trace (k + 1))) :
    ¬ ((trace n).1 = true ∧ (trace n).2 = true) := by
  induction n with
  | zero =>
    rw [hinit]
    intro ⟨h1, _⟩
    cases h1
  | succ k ih =>
    have hprev := ih (fun j hj => hsteps j (Nat.lt_succ_of_lt hj))
    exact Stored.Cslib_MutexStepSafe (trace k) (trace (k + 1)) (acts k) hprev (hsteps k (Nat.lt_succ_self k))"""

_MUTEX_DEADLOCK_FREE = """theorem Stored.Cslib_MutexDeadlockFree (trace : Nat → Bool × Bool) (acts : Nat → Nat)
    (hinit : trace 0 = (false, false))
    (n : Nat)
    (hsteps : ∀ k, k < n → Stored.Cslib_MutexTr (trace k) (acts k) (trace (k + 1))) :
    ∃ a s', Stored.Cslib_MutexTr (trace n) a s' := by
  have hsafe := Stored.Cslib_MutexSafetyInvariant trace acts hinit n hsteps
  cases h : trace n with
  | mk s0 s1 =>
    rw [h] at hsafe
    cases s0 <;> cases s1
    · exact ⟨0, (true, false), Or.inl ⟨rfl, rfl, rfl⟩⟩
    · exact ⟨3, (false, false), Or.inr (Or.inr (Or.inr ⟨rfl, rfl, rfl⟩))⟩
    · exact ⟨1, (false, false), Or.inr (Or.inl ⟨rfl, rfl, rfl⟩)⟩
    · exact False.elim (hsafe ⟨rfl, rfl⟩)"""

_MUTEX_TRAP_DUAL_ENTER = """theorem Stored.Cslib_MutexTrapDualEnter (s0 : Bool) :
    ¬ (s0 = true ∧ true = true) := by
  cases s0 <;> decide"""

_TWO_SLOT_TR = """def Stored.Cslib_TwoSlotTr (s a s' : Nat) : Prop :=
  (a = 0 ∧ s = 0 ∧ (s' = 1 ∨ s' = 2)) ∨
  (a = 1 ∧ (s = 1 ∨ s = 2) ∧ s' = 0)"""

_SLOT_REFINES = """def Stored.Cslib_SlotRefines (s : Nat) (b : Bool) : Prop :=
  (s = 0 ∧ b = false) ∨ ((s = 1 ∨ s = 2) ∧ b = true)"""

_SLOT_BISIM_FORWARD = """theorem Stored.Cslib_SlotBisimForward (s a s' : Nat) (b : Bool)
    (hrel : Stored.Cslib_SlotRefines s b)
    (htr : Stored.Cslib_TwoSlotTr s a s') :
    ∃ b' : Bool,
      ((a = 0 ∧ b = false ∧ b' = true) ∨ (a = 1 ∧ b = true ∧ b' = false)) ∧
      Stored.Cslib_SlotRefines s' b' := by
  rcases hrel with ⟨rfl, rfl⟩ | ⟨hs, rfl⟩
  · rcases htr with ⟨rfl, _, hs'⟩ | ⟨_, hs0, _⟩
    · exact ⟨true, Or.inl ⟨rfl, rfl, rfl⟩, Or.inr ⟨hs', rfl⟩⟩
    · omega
  · rcases htr with ⟨_, hs0, _⟩ | ⟨rfl, _, rfl⟩
    · omega
    · exact ⟨false, Or.inr ⟨rfl, rfl, rfl⟩, Or.inl ⟨rfl, rfl⟩⟩"""

_SLOT_BISIMILAR_ABSTRACT = """theorem Stored.Cslib_SlotBisimilarAbstract :
    Stored.Cslib_SlotRefines 0 false ∧
    (∀ s b a s', Stored.Cslib_SlotRefines s b → Stored.Cslib_TwoSlotTr s a s' →
      ∃ b', ((a = 0 ∧ b = false ∧ b' = true) ∨ (a = 1 ∧ b = true ∧ b' = false)) ∧
        Stored.Cslib_SlotRefines s' b') ∧
    (∀ s b a b', Stored.Cslib_SlotRefines s b →
      ((a = 0 ∧ b = false ∧ b' = true) ∨ (a = 1 ∧ b = true ∧ b' = false)) →
      ∃ s', Stored.Cslib_TwoSlotTr s a s' ∧ Stored.Cslib_SlotRefines s' b') := by
  refine ⟨Or.inl ⟨rfl, rfl⟩, fun s b a s' hr ht => Stored.Cslib_SlotBisimForward s a s' b hr ht, ?_⟩
  intro s b a b' hrel htr
  rcases hrel with ⟨rfl, rfl⟩ | ⟨hs, rfl⟩
  · rcases htr with ⟨rfl, _, rfl⟩ | ⟨_, hb, _⟩
    · exact ⟨1, Or.inl ⟨rfl, rfl, Or.inl rfl⟩, Or.inr ⟨Or.inl rfl, rfl⟩⟩
    · cases hb
  · rcases htr with ⟨_, hb, _⟩ | ⟨rfl, _, rfl⟩
    · cases hb
    · exact ⟨0, Or.inr ⟨rfl, hs, rfl⟩, Or.inl ⟨rfl, rfl⟩⟩"""

# ------------------------------------------------------------------ Demo 3: CCS
_CCS_HANDSHAKE_TR = """def Stored.Cslib_CcsHandshakeTr (p : Nat × Nat) (a : Nat) (p' : Nat × Nat) : Prop :=
  (a ≠ 1 ∧ a ≠ 2 ∧ a ≠ 3 ∧ a ≠ 4) ∧
  ((p.1 = 0 ∧ a = 1 ∧ p' = (1, p.2)) ∨
   (p.1 = 1 ∧ a = 4 ∧ p' = (2, p.2)) ∨
   (p.1 = 2 ∧ a = 5 ∧ p' = (3, p.2)) ∨
   (p.2 = 0 ∧ a = 2 ∧ p' = (p.1, 1)) ∨
   (p.2 = 1 ∧ a = 3 ∧ p' = (p.1, 2)) ∨
   (p.1 = 0 ∧ p.2 = 0 ∧ a = 0 ∧ p' = (1, 1)) ∨
   (p.1 = 1 ∧ p.2 = 1 ∧ a = 0 ∧ p' = (2, 2)))"""

_HANDSHAKE_STEP_REQ = """theorem Stored.Cslib_HandshakeStepReq :
    Stored.Cslib_CcsHandshakeTr (0, 0) 0 (1, 1) := by
  have h : Stored.Cslib_CcsHandshakeTr (0, 0) 0 (1, 1) :=
    ⟨by decide, Or.inr (Or.inr (Or.inr (Or.inr (Or.inr (Or.inl ⟨rfl, rfl, rfl, rfl⟩)))))⟩
  exact h"""

_HANDSHAKE_STEP_ACK = """theorem Stored.Cslib_HandshakeStepAck :
    Stored.Cslib_CcsHandshakeTr (1, 1) 0 (2, 2) := by
  have h : Stored.Cslib_CcsHandshakeTr (1, 1) 0 (2, 2) :=
    ⟨by decide, Or.inr (Or.inr (Or.inr (Or.inr (Or.inr (Or.inr ⟨rfl, rfl, rfl, rfl⟩)))))⟩
  exact h"""

_HANDSHAKE_STEP_DONE = """theorem Stored.Cslib_HandshakeStepDone :
    Stored.Cslib_CcsHandshakeTr (2, 2) 5 (3, 2) := by
  have h : Stored.Cslib_CcsHandshakeTr (2, 2) 5 (3, 2) :=
    ⟨by decide, Or.inr (Or.inr (Or.inl ⟨rfl, rfl, rfl⟩))⟩
  exact h"""

_HANDSHAKE_TRAP_LEAK_REQ = """theorem Stored.Cslib_HandshakeTrapLeakReq :
    ∃ p' : Nat × Nat, (1 ≠ 1 ∧ 1 ≠ 2 ∧ 1 ≠ 3 ∧ 1 ≠ 4) ∧
      ((0 = 0 ∧ 1 = 1 ∧ p' = (1, 0)) ∨ (0 = 0 ∧ 0 = 0 ∧ 1 = 0 ∧ p' = (1, 1))) := by
  omega"""

_HANDSHAKE_COMPLETE_EXEC = """theorem Stored.Cslib_HandshakeCompleteExec :
    ∃ p1 p2,
      Stored.Cslib_CcsHandshakeTr (0, 0) 0 p1 ∧
      Stored.Cslib_CcsHandshakeTr p1 0 p2 ∧
      Stored.Cslib_CcsHandshakeTr p2 5 (3, 2) :=
  ⟨(1, 1), (2, 2), Stored.Cslib_HandshakeStepReq, Stored.Cslib_HandshakeStepAck, Stored.Cslib_HandshakeStepDone⟩"""

_DONE_SYSTEM_TERMINAL = """theorem Stored.Cslib_DoneSystemTerminal (a : Nat) (p' : Nat × Nat) :
    ¬ Stored.Cslib_CcsHandshakeTr (3, 2) a p' := by
  intro ⟨_, h⟩
  rcases h with ⟨h0, _, _⟩ | ⟨h0, _, _⟩ | ⟨h0, _, _⟩ | ⟨h0, _, _⟩ | ⟨h0, _, _⟩ | ⟨h0, _, _, _⟩ | ⟨h0, _, _, _⟩ <;>
    omega"""

_FIRST_ACTION_MUST_BE_TAU = """theorem Stored.Cslib_FirstActionMustBeTau (a : Nat) (p' : Nat × Nat)
    (htr : Stored.Cslib_CcsHandshakeTr (0, 0) a p') :
    a = 0 ∧ p' = (1, 1) := by
  rcases htr with ⟨⟨hne1, hne2, _, _⟩, hpar⟩
  rcases hpar with ⟨_, ha, _⟩ | ⟨hc, _, _⟩ | ⟨hc, _, _⟩ | ⟨_, ha, _⟩ | ⟨hs, _, _⟩ | ⟨_, _, ha, hp⟩ | ⟨hc, _, _, _⟩
  · exact False.elim (hne1 ha)
  · omega
  · omega
  · exact False.elim (hne2 ha)
  · omega
  · exact ⟨ha, hp⟩
  · omega"""

_SEALS_INTERNAL_REQ = """theorem Stored.Cslib_SealsInternalReq (p' : Nat × Nat) :
    ¬ Stored.Cslib_CcsHandshakeTr (0, 0) 1 p' ∧ ¬ Stored.Cslib_CcsHandshakeTr (0, 0) 2 p' := by
  constructor
  · intro h
    have ⟨ha, _⟩ := Stored.Cslib_FirstActionMustBeTau 1 p' h
    omega
  · intro h
    have ⟨ha, _⟩ := Stored.Cslib_FirstActionMustBeTau 2 p' h
    omega"""

# ----------------------------------------------------------- Demo 4: MergeSort
_IS_SORTED = """def Stored.Cslib_IsSorted (xs : List Nat) : Prop :=
  List.Pairwise (· ≤ ·) xs"""

_SORT_CERT = """def Stored.Cslib_SortCert (xs out : List Nat) (t clogN : Nat) : Prop :=
  Stored.Cslib_IsSorted out ∧
  (∀ x, x ∈ out ↔ x ∈ xs) ∧
  out.length = xs.length ∧
  t ≤ xs.length * clogN"""

_MERGESORT_HEAD_IS_MIN = """theorem Stored.Cslib_MergeSortHeadIsMin (xs tl : List Nat) (h t c : Nat)
    (hcert : Stored.Cslib_SortCert xs (h :: tl) t c) :
    ∀ x ∈ xs, h ≤ x := by
  intro x hx
  have hmem : x ∈ h :: tl := (hcert.2.1 x).mpr hx
  have hpair : List.Pairwise (· ≤ ·) (h :: tl) := hcert.1
  rcases List.mem_cons.mp hmem with rfl | hxtl
  · exact Nat.le_refl _
  · exact (List.pairwise_cons.mp hpair).1 x hxtl"""

_MERGESORT_WITHIN_BUDGET = """theorem Stored.Cslib_MergeSortWithinBudget (xs out : List Nat) (t c N cN B : Nat)
    (hcert : Stored.Cslib_SortCert xs out t c)
    (hlen : xs.length ≤ N) (hc : c ≤ cN) (hbud : N * cN ≤ B) :
    t ≤ B := by
  have htime : t ≤ xs.length * c := hcert.2.2.2
  have hmul : xs.length * c ≤ N * cN := Nat.mul_le_mul hlen hc
  exact Nat.le_trans htime (Nat.le_trans hmul hbud)"""

_MERGESORT_TRAP_FREE_MERGE = """theorem Stored.Cslib_MergeSortTrapFreeMerge (t1 t2 n1 n2 : Nat)
    (hn : 0 < n1 + n2) :
    t1 + t2 + (n1 + n2) ≤ t1 + t2 := by
  omega"""

_TWOSHARD_LENGTH_CONSERVED = """theorem Stored.Cslib_TwoShardLengthConserved
    (xs ys sx sy out : List Nat) (t1 c1 t2 c2 : Nat)
    (hcx : Stored.Cslib_SortCert xs sx t1 c1)
    (hcy : Stored.Cslib_SortCert ys sy t2 c2)
    (hmlen : out.length = sx.length + sy.length) :
    out.length = (xs ++ ys).length := by
  rw [hmlen, hcx.2.2.1, hcy.2.2.1, List.length_append]"""

_TWOSHARD_MEM_CONSERVED = """theorem Stored.Cslib_TwoShardMemConserved
    (xs ys sx sy out : List Nat) (t1 c1 t2 c2 : Nat)
    (hcx : Stored.Cslib_SortCert xs sx t1 c1)
    (hcy : Stored.Cslib_SortCert ys sy t2 c2)
    (hmem : ∀ x, x ∈ out ↔ x ∈ sx ++ sy) :
    ∀ x, x ∈ out ↔ x ∈ xs ++ ys := by
  intro x
  rw [hmem x, List.mem_append, List.mem_append, hcx.2.1 x, hcy.2.1 x]"""

_TWOSHARD_TIME_BOUND = """theorem Stored.Cslib_TwoShardTimeBound
    (xs ys sx sy : List Nat) (t1 c1 t2 c2 tm : Nat)
    (hcx : Stored.Cslib_SortCert xs sx t1 c1)
    (hcy : Stored.Cslib_SortCert ys sy t2 c2)
    (htm : tm ≤ sx.length + sy.length) :
    t1 + t2 + tm ≤ xs.length * c1 + ys.length * c2 + (xs.length + ys.length) := by
  have ht1 : t1 ≤ xs.length * c1 := hcx.2.2.2
  have ht2 : t2 ≤ ys.length * c2 := hcy.2.2.2
  have hlx : sx.length = xs.length := hcx.2.2.1
  have hly : sy.length = ys.length := hcy.2.2.1
  omega"""

_TWOSHARD_MASTER_BUDGET = """theorem Stored.Cslib_TwoShardMasterBudget
    (xs ys sx sy out : List Nat) (t1 c1 t2 c2 tm N1 cN1 B1 N2 cN2 B2 : Nat)
    (hcx : Stored.Cslib_SortCert xs sx t1 c1)
    (hcy : Stored.Cslib_SortCert ys sy t2 c2)
    (hmlen : out.length = sx.length + sy.length)
    (hmem : ∀ x, x ∈ out ↔ x ∈ sx ++ sy)
    (htm : tm ≤ sx.length + sy.length)
    (hlen1 : xs.length ≤ N1) (hc1 : c1 ≤ cN1) (hb1 : N1 * cN1 ≤ B1)
    (hlen2 : ys.length ≤ N2) (hc2 : c2 ≤ cN2) (hb2 : N2 * cN2 ≤ B2) :
    out.length = (xs ++ ys).length ∧
    (∀ x, x ∈ out ↔ x ∈ xs ++ ys) ∧
    t1 + t2 + tm ≤ B1 + B2 + (N1 + N2) := by
  have hlen := Stored.Cslib_TwoShardLengthConserved xs ys sx sy out t1 c1 t2 c2 hcx hcy hmlen
  have hmc := Stored.Cslib_TwoShardMemConserved xs ys sx sy out t1 c1 t2 c2 hcx hcy hmem
  have ht1 := Stored.Cslib_MergeSortWithinBudget xs sx t1 c1 N1 cN1 B1 hcx hlen1 hc1 hb1
  have ht2 := Stored.Cslib_MergeSortWithinBudget ys sy t2 c2 N2 cN2 B2 hcy hlen2 hc2 hb2
  have htot := Stored.Cslib_TwoShardTimeBound xs ys sx sy t1 c1 t2 c2 tm hcx hcy htm
  have hlx : sx.length = xs.length := hcx.2.2.1
  have hly : sy.length = ys.length := hcy.2.2.1
  refine ⟨hlen, hmc, ?_⟩
  omega"""


def build_cslib_scenarios(StepSpec: Any, ScenarioSpec: Any) -> tuple[Any, ...]:
    """Return the 4 CSLib CS-domain interactive sandboxes."""
    return (
        ScenarioSpec(
            id="cslib-auth-gate-dfa",
            figure="CSLib · Automata",
            category="cslib",
            title="Access-Control Session Gate DFA",
            subtitle="Cslib.Automata.DA.FinAcc · absorbing revocation, mandatory MFA & logout re-auth",
            description=(
                "Mirrors `CslibDemos.Automata.CsAuthGateDfa` (built atop `leanprover/cslib` `DA.FinAcc`, `FLTS.mtr`, "
                "and `Acceptor.Accepts`). Verifies a 4-state deterministic session gate (`loggedOut`, `challenged`, "
                "`authenticated`, `revoked`): proves revocation is permanently absorbing across arbitrary event traces, "
                "blocks an unsound post-revocation re-authentication attempt in the kernel, proves no trace without "
                "`verifyMfa` is accepted, and shows non-revoked sessions cleanly logout and re-authenticate."
            ),
            gigalean_query="DA.FinAcc",
            prefer_cslib=True,
            baseline_title="Ad-Hoc Auth Middleware Tests vs. Formal DFA Proof",
            baseline_markdown=(
                "**Why unit tests miss session-lifecycle bypasses:**\n\n"
                "- Example tests check a few happy/unhappy sequences, but cannot quantify over **all** prefix/suffix "
                "event traces $p \\cdot [\\text{revoke}] \\cdot s$ or all MFA-free traces.\n"
                "- Modeling the gate as a CSLib finite-acceptance DFA (`DA.FinAcc`) gives universal trace invariants "
                "with surgical VBM dependency tracking: withdrawing `Stored.Cslib_AuthStepRevoke` retracts only "
                "`Stored.Cslib_AuthRejectsAfterRevoke` while preserving MFA enforcement and logout re-auth."
            ),
            default_withdraw_const="Stored.Cslib_AuthStepRevoke",
            race_prompt=(
                "Verify a 4-state deterministic access-control session gate DFA (states 0=loggedOut, 1=challenged, "
                "2=authenticated, 3=revoked; events 0=beginLogin, 1=verifyMfa, 2=access, 3=logout, 4=revoke) "
                "mirroring `Cslib.Automata.DA.FinAcc`: prove revocation is absorbing for all traces, no trace "
                "containing revoke is ever accepted, no trace without verifyMfa is accepted, `[0,1,2]` is accepted, "
                "and any revoke-free prefix resets on logout and accepts fresh login + MFA."
            ),
            steps=(
                StepSpec(1, "Stored.Cslib_AuthStep", "DFA 1 · Transition function", "Defines deterministic 4-state session transition $\\delta(s, e)$ mirroring `CsAuthGateDfa.authStep`.", "Claude Fable 5.2", (), _AUTH_STEP),
                StepSpec(2, "Stored.Cslib_AuthMtr", "DFA 2 · Multistep run (FLTS.mtr)", "Lifts single-step $\\delta$ to arbitrary traces via `List.foldl` (`FLTS.mtr`).", "Gemini 4 Neon", ("Stored.Cslib_AuthStep",), _AUTH_MTR),
                StepSpec(3, "Stored.Cslib_AuthStepRevoke", "DFA 3 · Single-step revocation (premise root)", "Proves $\\forall s,\\; \\delta(s, \\text{revoke}) = \\text{revoked}$. Withdraw to inspect cascade.", "GPT-6.3-Astra", ("Stored.Cslib_AuthStep",), _AUTH_STEP_REVOKE),
                StepSpec(4, "Stored.Cslib_AuthRevokedAbsorbing", "DFA 4 · Revoked state absorbing", "Proves by trace induction $\\forall xs,\\; \\delta^*(\\text{revoked}, xs) = \\text{revoked}$.", "Claude Fable 5.2", ("Stored.Cslib_AuthStep", "Stored.Cslib_AuthMtr"), _AUTH_REVOKED_ABSORBING),
                StepSpec(5, "Stored.Cslib_AuthTrapBypassRevoke", "Rejected Trap · Post-revoke re-auth bypass", "False claim: re-running `[beginLogin, verifyMfa]` after `revoke` reaches `authenticated`.", "Stateless Shortcut", (), _AUTH_TRAP_BYPASS_REVOKE, expect_reject="elab"),
                StepSpec(6, "Stored.Cslib_AuthRejectsAfterRevoke", "DFA 6 · Universal revocation safety", "Composes `AuthStepRevoke` + `AuthRevokedAbsorbing`: no trace $p \\cdot [\\text{revoke}] \\cdot s$ accepts.", "Gemini 4 Neon", ("Stored.Cslib_AuthStep", "Stored.Cslib_AuthMtr", "Stored.Cslib_AuthStepRevoke", "Stored.Cslib_AuthRevokedAbsorbing"), _AUTH_REJECTS_AFTER_REVOKE),
                StepSpec(7, "Stored.Cslib_AuthRequiresMfa", "DFA 7 · Mandatory MFA enforcement (independent)", "Inductive proof that any trace omitting `verifyMfa` never reaches `authenticated`.", "GPT-6.3-Astra", ("Stored.Cslib_AuthStep", "Stored.Cslib_AuthMtr"), _AUTH_REQUIRES_MFA),
                StepSpec(8, "Stored.Cslib_AuthAcceptsValid", "DFA 8 · Canonical valid session (independent)", "Verifies `[beginLogin, verifyMfa, access]` is accepted by the session gate.", "Claude Fable 5.2", ("Stored.Cslib_AuthStep", "Stored.Cslib_AuthMtr"), _AUTH_ACCEPTS_VALID),
                StepSpec(9, "Stored.Cslib_AuthLogoutReauth", "DFA 9 · Logout & re-auth liveness (independent)", "Proves any revoke-free prefix resets on `logout` and accepts fresh `[beginLogin, verifyMfa]`.", "recipient", ("Stored.Cslib_AuthStep", "Stored.Cslib_AuthMtr"), _AUTH_LOGOUT_REAUTH),
            ),
        ),
        ScenarioSpec(
            id="cslib-mutex-lts",
            figure="CSLib · Concurrency",
            category="cslib",
            title="Mutual Exclusion & Two-Slot Lock Refinement LTS",
            subtitle="Cslib.LTS · safety, deadlock-freedom & strong bisimulation (`IsBisimulation` / `TraceEq`)",
            description=(
                "Mirrors `CslibDemos.Concurrency.CsMutexLts` (built atop `leanprover/cslib` `Cslib.LTS`, `LTS.MTr`, "
                "`LTS.IsTerminal`, `LTS.IsBisimulation`, and `LTS.TraceEq`). Proves a two-process mutual exclusion LTS "
                "preserves safety and deadlock-freedom across arbitrary multistep traces, blocks an unguarded concurrent "
                "entry trap, and proves a nondeterministic two-slot hardware lock is strongly bisimilar to an abstract "
                "1-bit lock specification."
            ),
            gigalean_query="Bisimilarity",
            prefer_cslib=True,
            baseline_title="Interleaving Testing vs. LTS Bisimulation Proof",
            baseline_markdown=(
                "**Why concurrency bugs evade fuzzing:**\n\n"
                "- Random schedule fuzzing cannot cover arbitrary trace lengths $n \\in \\mathbb{N}$ or prove strong "
                "observational equivalence between a concrete nondeterministic multi-slot lock and its abstract spec.\n"
                "- In VBM, the mutex safety branch and the two-slot bisimulation branch live cleanly in one session DAG: "
                "withdrawing `Stored.Cslib_MutexStepSafe` retracts only the mutex safety/deadlock-free chain while "
                "leaving the entire two-slot lock bisimulation refinement green."
            ),
            default_withdraw_const="Stored.Cslib_MutexStepSafe",
            race_prompt=(
                "Verify a two-process mutual exclusion Labelled Transition System (LTS) and a two-slot concrete lock "
                "refinement mirroring `Cslib.LTS` and `Cslib.LTS.IsBisimulation`: prove single-step safety, multistep "
                "reachable mutual exclusion, deadlock-freedom for every reachable state, and strong bisimulation "
                "between a nondeterministic 2-slot hardware lock and an abstract 1-bit lock specification."
            ),
            steps=(
                StepSpec(1, "Stored.Cslib_MutexTr", "LTS 1 · Mutex transition relation", "Defines the 4-action two-process mutual exclusion LTS (`enter0`, `exit0`, `enter1`, `exit1`).", "Claude Fable 5.2", (), _MUTEX_TR),
                StepSpec(2, "Stored.Cslib_MutexStepSafe", "LTS 2 · Single-step mutual exclusion (premise root)", "Proves every `MutexTr` step preserves $\\neg(s.1 \\land s.2)$. Withdraw to test surgical cascade.", "Gemini 4 Neon", ("Stored.Cslib_MutexTr",), _MUTEX_STEP_SAFE),
                StepSpec(3, "Stored.Cslib_MutexSafetyInvariant", "LTS 3 · Arbitrary-trace safety invariant", "Proves by induction over all $n$-step traces that both processes never enter `crit` together.", "GPT-6.3-Astra", ("Stored.Cslib_MutexTr", "Stored.Cslib_MutexStepSafe"), _MUTEX_SAFETY_INVARIANT),
                StepSpec(4, "Stored.Cslib_MutexDeadlockFree", "LTS 4 · Reachable deadlock-freedom", "Composes `MutexSafetyInvariant` to show every reachable state has an enabled outgoing transition.", "Claude Fable 5.2", ("Stored.Cslib_MutexTr", "Stored.Cslib_MutexSafetyInvariant"), _MUTEX_DEADLOCK_FREE),
                StepSpec(5, "Stored.Cslib_MutexTrapDualEnter", "Rejected Trap · Unguarded dual critical-section entry", "False claim: allowing process 1 into `crit` regardless of `s0` still preserves mutual exclusion.", "Stateless Shortcut", (), _MUTEX_TRAP_DUAL_ENTER, expect_reject="elab"),
                StepSpec(6, "Stored.Cslib_TwoSlotTr", "Refinement 6 · Nondeterministic two-slot lock (independent)", "Defines concrete hardware lock nondeterministically granting slot A (`1`) or slot B (`2`).", "Gemini 4 Neon", (), _TWO_SLOT_TR),
                StepSpec(7, "Stored.Cslib_SlotRefines", "Refinement 7 · Bisimulation relation (independent)", "Collapses both concrete held slots (`1`, `2`) to abstract locked state `true`.", "GPT-6.3-Astra", (), _SLOT_REFINES),
                StepSpec(8, "Stored.Cslib_SlotBisimForward", "Refinement 8 · Forward simulation half (independent)", "Proves every concrete two-slot transition is matched by the abstract 1-bit lock spec.", "Claude Fable 5.2", ("Stored.Cslib_TwoSlotTr", "Stored.Cslib_SlotRefines"), _SLOT_BISIM_FORWARD),
                StepSpec(9, "Stored.Cslib_SlotBisimilarAbstract", "Refinement 9 · Strong bisimulation certificate (independent)", "Proves full strong bisimulation (`twoSlot_bisimilar_abstract`) preserving trace equivalence.", "recipient", ("Stored.Cslib_TwoSlotTr", "Stored.Cslib_SlotRefines", "Stored.Cslib_SlotBisimForward"), _SLOT_BISIMILAR_ABSTRACT),
            ),
        ),
        ScenarioSpec(
            id="cslib-handshake-ccs",
            figure="CSLib · Protocols",
            category="cslib",
            title="Request/Ack Handshake Protocol in CCS",
            subtitle="Cslib.CCS.Process · τ-synchronization, terminal quiescence & channel encapsulation",
            description=(
                "Mirrors `CslibDemos.Protocols.CsHandshakeCcs` (built atop `leanprover/cslib` `Cslib.CCS.Process`, "
                "`CCS.Act`, `CCS.Tr`, `CCS.lts`, and `CCS.Terminated`). Verifies the restricted two-party client–server "
                "handshake $H = (\\nu\\,\\text{req})(\\nu\\,\\text{ack})(\\text{client} \\mid \\text{server})$: proves "
                "complete $\\tau \\to \\tau \\to \\text{done}$ execution, blocks an unsound external `req` leak claim, "
                "proves terminal quiescence, and proves channel restriction forces the unique first step to be internal $\\tau$."
            ),
            gigalean_query="CCS",
            prefer_cslib=True,
            baseline_title="Informal Protocol Sequence Diagram vs. CCS Restriction Proof",
            baseline_markdown=(
                "**Why sequence diagrams hide protocol leaks:**\n\n"
                "- Drawing a single happy-path arrow diagram does not rule out unguarded external messages escaping "
                "private channels or lingering transitions after protocol termination.\n"
                "- Modeling restriction in CCS yields both liveness (`HandshakeCompleteExec`) and channel-sealing "
                "safety (`SealsInternalReq`). Withdrawing `Stored.Cslib_HandshakeStepReq` retracts only the full-run "
                "certificate while leaving encapsulation safety and terminal quiescence verified."
            ),
            default_withdraw_const="Stored.Cslib_HandshakeStepReq",
            race_prompt=(
                "Verify a two-party request/ack handshake protocol under CCS channel restriction "
                "H = (ν req)(ν ack)(client | server) mirroring `Cslib.CCS.Process` and `Cslib.CCS.Tr`: "
                "prove the 3-step synchronized execution (τ, τ, done), terminal quiescence of doneSystem, "
                "determinism of the initial internal τ synchronization, and zero leakage of internal req actions."
            ),
            steps=(
                StepSpec(1, "Stored.Cslib_CcsHandshakeTr", "CCS 1 · Restricted parallel handshake semantics", "Encodes parallel client/server interleaving + complementary `com → τ` sync guarded by $(\\nu\\,\\text{req})(\\nu\\,\\text{ack})$ restriction.", "Claude Fable 5.2", (), _CCS_HANDSHAKE_TR),
                StepSpec(2, "Stored.Cslib_HandshakeStepReq", "CCS 2 · Internal τ sync on req (premise root)", "Proves client and server synchronize privately on `req` producing $\\tau$. Withdraw to inspect cascade.", "Gemini 4 Neon", ("Stored.Cslib_CcsHandshakeTr",), _HANDSHAKE_STEP_REQ),
                StepSpec(3, "Stored.Cslib_HandshakeStepAck", "CCS 3 · Internal τ sync on ack (independent)", "Proves synchronized private exchange on `ack` producing $\\tau$.", "GPT-6.3-Astra", ("Stored.Cslib_CcsHandshakeTr",), _HANDSHAKE_STEP_ACK),
                StepSpec(4, "Stored.Cslib_HandshakeStepDone", "CCS 4 · Visible done emission (independent)", "Proves client emits externally visible completion action `done`.", "Claude Fable 5.2", ("Stored.Cslib_CcsHandshakeTr",), _HANDSHAKE_STEP_DONE),
                StepSpec(5, "Stored.Cslib_HandshakeTrapLeakReq", "Rejected Trap · External req channel leak", "False claim: raw external `reqSend` escapes the restricted CCS handshake system.", "Stateless Shortcut", (), _HANDSHAKE_TRAP_LEAK_REQ, expect_reject="elab"),
                StepSpec(6, "Stored.Cslib_HandshakeCompleteExec", "CCS 6 · Full multistep execution (τ, τ, done)", "Composes `StepReq`, `StepAck`, and `StepDone` into complete 3-step `LTS.MTr` execution.", "Gemini 4 Neon", ("Stored.Cslib_CcsHandshakeTr", "Stored.Cslib_HandshakeStepReq", "Stored.Cslib_HandshakeStepAck", "Stored.Cslib_HandshakeStepDone"), _HANDSHAKE_COMPLETE_EXEC),
                StepSpec(7, "Stored.Cslib_DoneSystemTerminal", "CCS 7 · Terminal quiescence (independent)", "Proves `doneSystem` has no outgoing transitions (`CCS.Terminated` → `IsTerminal`).", "GPT-6.3-Astra", ("Stored.Cslib_CcsHandshakeTr",), _DONE_SYSTEM_TERMINAL),
                StepSpec(8, "Stored.Cslib_FirstActionMustBeTau", "CCS 8 · Deterministic first τ sync (independent)", "Proves every legal initial transition of `handshakeSystem` must be internal $\\tau$ to `afterReqSystem`.", "Claude Fable 5.2", ("Stored.Cslib_CcsHandshakeTr",), _FIRST_ACTION_MUST_BE_TAU),
                StepSpec(9, "Stored.Cslib_SealsInternalReq", "CCS 9 · Encapsulation safety (independent)", "Derives from `FirstActionMustBeTau` that neither `reqSend` nor `reqRecv` can leak externally.", "recipient", ("Stored.Cslib_CcsHandshakeTr", "Stored.Cslib_FirstActionMustBeTau"), _SEALS_INTERNAL_REQ),
            ),
        ),
        ScenarioSpec(
            id="cslib-verified-mergesort",
            figure="CSLib · Algorithms",
            category="cslib",
            title="Resource-Bounded Verified MergeSort (TimeM)",
            subtitle="Cslib.Algorithms.Lean.TimeM · functional correctness, min selection & two-shard cost SLA",
            description=(
                "Mirrors `CslibDemos.Algorithms.CsVerifiedMergeSort` (built atop `leanprover/cslib` "
                "`Cslib.Algorithms.Lean.TimeM`, `mergeSort_sorted`, `mergeSort_perm`, `mergeSort_time`, and "
                "`merge_time`). Composes a unified functional + comparison-budget `SortCertificate`, proves "
                "head-element minimality and monotonic SLA budget compliance, rejects an unsound zero-cost merge "
                "shortcut, and certifies a composed two-shard sort-and-merge pipeline."
            ),
            gigalean_query="TimeM.mergeSort",
            prefer_cslib=True,
            baseline_title="Functional Correctness Without Complexity Accounting",
            baseline_markdown=(
                "**Why functional proofs alone miss latency SLAs:**\n\n"
                "- Proving `IsSorted` and element conservation does not bound worst-case comparisons or catch "
                "dropped linear merge overhead when sharding workloads.\n"
                "- CSLib's `TimeM` monad tracks exact comparison counts alongside functional correctness. Withdrawing "
                "`Stored.Cslib_MergeSortWithinBudget` retracts only the SLA master budget block while keeping head "
                "minimality, conservation, and exact additive `TimeM` accounting intact."
            ),
            default_withdraw_const="Stored.Cslib_MergeSortWithinBudget",
            race_prompt=(
                "Verify a resource-bounded sorting and two-shard merge pipeline mirroring "
                "`Cslib.Algorithms.Lean.TimeM.mergeSort`: define `SortCertificate` combining `List.Pairwise (· ≤ ·)`, "
                "element conservation, length preservation, and comparison cost `t ≤ n * clogN`; prove head-is-minimum, "
                "monotonic SLA budget compliance, two-shard length/element conservation, exact additive `TimeM` "
                "comparison accounting including linear `n1 + n2` merge cost, and the composed master SLA certificate."
            ),
            steps=(
                StepSpec(1, "Stored.Cslib_IsSorted", "Algo 1 · Sortedness predicate", "Defines `IsSorted xs := List.Pairwise (· ≤ ·) xs` matching CSLib's MergeSort specification.", "Claude Fable 5.2", (), _IS_SORTED),
                StepSpec(2, "Stored.Cslib_SortCert", "Algo 2 · Unified functional + TimeM certificate", "Bundles sortedness, membership conservation, exact length, and $t \\le n \\lceil\\log_2 n\\rceil$.", "Gemini 4 Neon", ("Stored.Cslib_IsSorted",), _SORT_CERT),
                StepSpec(3, "Stored.Cslib_MergeSortHeadIsMin", "Algo 3 · Verified scheduler min selection (independent)", "Proves the head of any certified sorted list is $\\le$ every input element.", "GPT-6.3-Astra", ("Stored.Cslib_IsSorted", "Stored.Cslib_SortCert"), _MERGESORT_HEAD_IS_MIN),
                StepSpec(4, "Stored.Cslib_MergeSortWithinBudget", "Algo 4 · Monotonic budget compliance (premise root)", "Proves $n \\le N \\land c \\le c_N \\land N c_N \\le B \\implies t \\le B$. Withdraw to test SLA cascade.", "Claude Fable 5.2", ("Stored.Cslib_IsSorted", "Stored.Cslib_SortCert"), _MERGESORT_WITHIN_BUDGET),
                StepSpec(5, "Stored.Cslib_MergeSortTrapFreeMerge", "Rejected Trap · Omitted linear merge cost", "False claim: two-shard sort+merge never exceeds $t_1 + t_2$ even when $n_1 + n_2 > 0$.", "Stateless Shortcut", (), _MERGESORT_TRAP_FREE_MERGE, expect_reject="elab"),
                StepSpec(6, "Stored.Cslib_TwoShardLengthConserved", "Algo 6 · Two-shard length conservation (independent)", "Proves composed two-shard sort + merge preserves $|xs \\mathbin{++} ys|$.", "Gemini 4 Neon", ("Stored.Cslib_IsSorted", "Stored.Cslib_SortCert"), _TWOSHARD_LENGTH_CONSERVED),
                StepSpec(7, "Stored.Cslib_TwoShardMemConserved", "Algo 7 · Two-shard element conservation (independent)", "Proves every element of $xs \\mathbin{++} ys$ is preserved across sharded sorting and merge.", "GPT-6.3-Astra", ("Stored.Cslib_IsSorted", "Stored.Cslib_SortCert"), _TWOSHARD_MEM_CONSERVED),
                StepSpec(8, "Stored.Cslib_TwoShardTimeBound", "Algo 8 · Exact additive TimeM cost bound (independent)", "Composes shard certificates with linear merge cost $t_m \\le |sx| + |sy|$.", "Claude Fable 5.2", ("Stored.Cslib_IsSorted", "Stored.Cslib_SortCert"), _TWOSHARD_TIME_BOUND),
                StepSpec(9, "Stored.Cslib_TwoShardMasterBudget", "Algo 9 · Composed two-shard SLA certificate", "Joins conservation, additive `TimeM` bound, and per-shard budgets into $t_1 + t_2 + t_m \\le B_1 + B_2 + N_1 + N_2$.", "recipient", ("Stored.Cslib_IsSorted", "Stored.Cslib_SortCert", "Stored.Cslib_MergeSortWithinBudget", "Stored.Cslib_TwoShardLengthConserved", "Stored.Cslib_TwoShardMemConserved", "Stored.Cslib_TwoShardTimeBound"), _TWOSHARD_MASTER_BUDGET),
            ),
        ),
    )
