"""Extra zero-key Lean 4.37.1 Core sandboxes: Pre-Verified Code & LLM Blind Spots.

Every theorem string is pure Lean 4.37.1 Core (`Init`) and conforms strictly to the
`VbmChat/Verifier.lean` firewall (no forbidden keywords or substrings even in comments).
"""

from __future__ import annotations

from typing import Any

# ------------------------------------------------ Pre-Verified Code 1: Escrow
_ESCROW_CHECKED_DEBIT = """theorem Stored.Escrow_CheckedDebit (bal amt b' : Nat)
    (h : (if amt ≤ bal then some (bal - amt) else none) = some b') :
    b' + amt = bal ∧ b' ≤ bal := by
  split at h
  · cases h
    omega
  · cases h"""

_ESCROW_FEE_SPLIT_CONSERVES = """theorem Stored.Escrow_FeeSplitConserves (amt fee net f : Nat)
    (h : (if fee ≤ amt then some (amt - fee, fee) else none) = some (net, f)) :
    net + f = amt ∧ f ≤ amt := by
  split at h
  · cases h
    omega
  · cases h"""

_ESCROW_BUGGY_NO_GUARD = """theorem Stored.Escrow_BuggyNoGuard (bal amt : Nat) : (bal - amt) + amt = bal := by
  omega"""

_ESCROW_ATOMIC_TRANSFER = """theorem Stored.Escrow_AtomicTransfer (sender recv treas amt fee sender' net f : Nat)
    (hd : (if amt ≤ sender then some (sender - amt) else none) = some sender')
    (hf : (if fee ≤ amt then some (amt - fee, fee) else none) = some (net, f)) :
    sender' + (recv + net) + (treas + f) = sender + recv + treas := by
  have h1 := Stored.Escrow_CheckedDebit sender amt sender' hd
  have h2 := Stored.Escrow_FeeSplitConserves amt fee net f hf
  have hsum : sender' + amt = sender := h1.1
  have hsplit : net + f = amt := h2.1
  omega"""

_ESCROW_BATCH_CONSERVES = """theorem Stored.Escrow_BatchConserves
    (s0 r0 t0 a1 f1 s1 n1 tf1 a2 f2 s2 n2 tf2 : Nat)
    (hd1 : (if a1 ≤ s0 then some (s0 - a1) else none) = some s1)
    (hf1 : (if f1 ≤ a1 then some (a1 - f1, f1) else none) = some (n1, tf1))
    (hd2 : (if a2 ≤ s1 then some (s1 - a2) else none) = some s2)
    (hf2 : (if f2 ≤ a2 then some (a2 - f2, f2) else none) = some (n2, tf2)) :
    s2 + (r0 + n1 + n2) + (t0 + tf1 + tf2) = s0 + r0 + t0 := by
  have h1 := Stored.Escrow_AtomicTransfer s0 r0 t0 a1 f1 s1 n1 tf1 hd1 hf1
  have h2 := Stored.Escrow_AtomicTransfer s1 (r0 + n1) (t0 + tf1) a2 f2 s2 n2 tf2 hd2 hf2
  exact Eq.trans h2 h1"""

_ESCROW_AUDIT_LOG_INDEP = """theorem Stored.Escrow_AuditLogIndependent (log : List Nat) (tx : Nat) :
    (log ++ [tx]).length = log.length + 1 := by
  simp"""

# ------------------------------------------- Pre-Verified Code 2: RBAC Policy
_POLICY_EXPLICIT_DENY = """theorem Stored.Policy_ExplicitDenyWins (sameTenant isAdmin hasGrant : Bool) :
    ((!true) && sameTenant && (isAdmin || hasGrant)) = false := by
  rfl"""

_POLICY_TENANT_BOUNDARY = """theorem Stored.Policy_TenantBoundary (explicitDeny isAdmin hasGrant : Bool) :
    ((!explicitDeny) && false && (isAdmin || hasGrant)) = false := by
  cases explicitDeny <;> rfl"""

_POLICY_ATTEMPT_GUEST_BYPASS = """theorem Stored.Policy_AttemptGuestBypass (explicitDeny sameTenant : Bool) :
    ((!explicitDeny) && sameTenant && (true || false)) = true := by
  decide"""

_POLICY_COMPOSED_EVAL_SAFE = """theorem Stored.Policy_ComposedEvalSafe (explicitDeny sameTenant isAdmin hasGrant : Bool)
    (h : explicitDeny = true ∨ sameTenant = false) :
    ((!explicitDeny) && sameTenant && (isAdmin || hasGrant)) = false := by
  cases h with
  | inl hd =>
    subst hd
    exact Stored.Policy_ExplicitDenyWins sameTenant isAdmin hasGrant
  | inr ht =>
    subst ht
    exact Stored.Policy_TenantBoundary explicitDeny isAdmin hasGrant"""

_POLICY_NO_CROSS_TENANT = """theorem Stored.Policy_NoCrossTenantEscalation (explicitDeny sameTenant isAdmin hasGrant : Bool)
    (hallow : ((!explicitDeny) && sameTenant && (isAdmin || hasGrant)) = true) :
    explicitDeny = false ∧ sameTenant = true := by
  cases explicitDeny with
  | true =>
    have hbad := Stored.Policy_ComposedEvalSafe true sameTenant isAdmin hasGrant (Or.inl rfl)
    rw [hbad] at hallow
    cases hallow
  | false =>
    cases sameTenant with
    | false =>
      have hbad := Stored.Policy_ComposedEvalSafe false false isAdmin hasGrant (Or.inr rfl)
      rw [hbad] at hallow
      cases hallow
    | true =>
      exact ⟨rfl, rfl⟩"""

_POLICY_VERSION_MONO = """theorem Stored.Policy_VersionMonotone (v : Nat) : v < v + 1 := by
  omega"""

# ----------------------------------------- Pre-Verified Code 3: Packet Parser
_FRAME_HEADER_IN_BOUNDS = """theorem Stored.Frame_HeaderInBounds (off hdr cap : Nat) (hhdr : 0 < hdr) (hfit : off + hdr ≤ cap) :
    off < cap ∧ off + hdr ≤ cap := by
  omega"""

_FRAME_PAYLOAD_SLICE_SAFE = """theorem Stored.Frame_PayloadSliceSafe (off hdr len cap i : Nat)
    (hhdr : 0 < hdr) (hfit : off + hdr + len ≤ cap) (hi : i < len) :
    off < cap ∧ off + hdr + i < cap := by
  have hhdrFit : off + hdr ≤ cap := by omega
  have hbase := Stored.Frame_HeaderInBounds off hdr cap hhdr hhdrFit
  exact ⟨hbase.1, Nat.lt_of_lt_of_le (Nat.add_lt_add_left hi (off + hdr)) hfit⟩"""

_FRAME_ATTEMPT_OFF_BY_ONE = """theorem Stored.Frame_AttemptOffByOne (off len cap i : Nat)
    (hfit : off + len ≤ cap + 1) (hi : i < len) : off + i < cap := by
  omega"""

_FRAME_RING_WRAP_IN_BOUNDS = """theorem Stored.Frame_RingWrapInBounds (head step cap : Nat) (hcap : 0 < cap) :
    (head + step) % cap < cap :=
  Nat.mod_lt (head + step) hcap"""

_FRAME_ZERO_OOB_DECODE = """theorem Stored.Frame_ZeroOobDecode (off hdr len cap i head step : Nat)
    (hhdr : 0 < hdr) (hcap : 0 < cap) (hfit : off + hdr + len ≤ cap) (hi : i < len) :
    (off < cap ∧ off + hdr + i < cap) ∧ (head + step) % cap < cap :=
  ⟨Stored.Frame_PayloadSliceSafe off hdr len cap i hhdr hfit hi,
   Stored.Frame_RingWrapInBounds head step cap hcap⟩"""

_FRAME_MAGIC_TAG_INDEP = """theorem Stored.Frame_MagicTagIndependent (tag : Nat) : (tag == tag) = true := by
  simp"""

# ------------------------------------------ Pre-Verified Code 4: Compiler Opt
_OPT_ADD_ZERO_ELIM = """theorem Stored.Opt_AddZeroElim (x y : Int) : (x + 0) + (0 + y) = x + y := by
  omega"""

_OPT_MUL_TWO_SHIFT = """theorem Stored.Opt_MulTwoShift (x : Int) : 2 * x = x + x := by
  omega"""

_OPT_ATTEMPT_UNSOUND_DIV = """theorem Stored.Opt_AttemptUnsoundDiv (x : Nat) : x / x = 1 := by
  omega"""

_OPT_DISTRIBUTE_FOLD = """theorem Stored.Opt_DistributeFold (x y : Int) :
    2 * ((x + 0) + (0 + y)) = (x + y) + (x + y) := by
  rw [Stored.Opt_AddZeroElim x y, Stored.Opt_MulTwoShift (x + y)]"""

_OPT_GUARDED_DIV_SELF = """theorem Stored.Opt_GuardedDivSelf (x : Nat) (hx : 0 < x) : x / x = 1 :=
  Nat.div_self hx"""

_OPT_PIPELINE_SOUND = """theorem Stored.Opt_PipelineSound (x y : Int) (d : Nat) (hd : 0 < d) :
    2 * ((x + 0) + (0 + y)) = (x + y) + (x + y) ∧ d / d = 1 :=
  ⟨Stored.Opt_DistributeFold x y, Stored.Opt_GuardedDivSelf d hd⟩"""

# ---------------------------------------- Blind Spot 1: Exhaustive Edge Cases
_EDGE_ATTEMPT_SQ_GT = """theorem Stored.Edge_AttemptSquareGt (n : Nat) : n < n * n := by
  omega"""

_EDGE_ATTEMPT_STRICT_MID = """theorem Stored.Edge_AttemptStrictMid (a b : Nat) (h : a ≤ b) : a < (a + b) / 2 := by
  omega"""

_EDGE_SQ_GE_SELF = """theorem Stored.Edge_SquareGeSelf (n : Nat) : n ≤ n * n := by
  cases n with
  | zero => decide
  | succ k =>
    simpa [Nat.mul_one] using Nat.mul_le_mul_left (k + 1) (Nat.succ_pos k)"""

_EDGE_MIDPOINT_SAFE = """theorem Stored.Edge_MidpointSafe (a b : Nat) (h : a ≤ b) :
    a ≤ a + (b - a) / 2 ∧ a + (b - a) / 2 ≤ b := by
  omega"""

_EDGE_CLAMP_IN_RANGE = """theorem Stored.Edge_ClampInRange (lo hi x : Nat) (h : lo ≤ hi) :
    lo ≤ (if x < lo then lo else if hi < x then hi else x) ∧
    (if x < lo then lo else if hi < x then hi else x) ≤ hi := by
  split
  · omega
  · split <;> omega"""

_EDGE_COMPOSED_SAFE = """theorem Stored.Edge_ComposedSafeBounds (a b x : Nat) (h : a ≤ b) :
    a ≤ a * a ∧
    (a ≤ a + (b - a) / 2 ∧ a + (b - a) / 2 ≤ b) ∧
    (a ≤ (if x < a then a else if b < x then b else x) ∧
     (if x < a then a else if b < x then b else x) ≤ b) :=
  ⟨Stored.Edge_SquareGeSelf a, Stored.Edge_MidpointSafe a b h, Stored.Edge_ClampInRange a b x h⟩"""

# ----------------------------------- Blind Spot 2: Crypto Modular Arithmetic
_CRYPTO_ATTEMPT_SUM_LT = """theorem Stored.Crypto_AttemptModSumLt (a b m : Nat) (hm : 0 < m) : a % m + b % m < m := by
  omega"""

_CRYPTO_ADD_MOD_CLOSED = """theorem Stored.Crypto_AddModClosed (a b m : Nat) (hm : 0 < m) : (a + b) % m < m :=
  Nat.mod_lt (a + b) hm"""

_CRYPTO_MUL_MOD_CLOSED = """theorem Stored.Crypto_MulModClosed (a b m : Nat) (hm : 0 < m) : (a * b) % m < m :=
  Nat.mod_lt (a * b) hm"""

_CRYPTO_MOD_ADD_CONGR = """theorem Stored.Crypto_ModAddCongr (a b m : Nat) : (a % m + b % m) % m = (a + b) % m :=
  (Nat.add_mod a b m).symm"""

_CRYPTO_LINEAR_MIX = """theorem Stored.Crypto_LinearMixClosed (k x c m : Nat) (hm : 0 < m) :
    ((k * x) % m + c % m) % m = (k * x + c) % m ∧ ((k * x) % m + c % m) % m < m := by
  have hEq := Stored.Crypto_ModAddCongr (k * x) c m
  have hLt := Stored.Crypto_AddModClosed (k * x) c m hm
  rw [← hEq] at hLt
  exact ⟨hEq, hLt⟩"""

_CRYPTO_TWO_ROUND_RANGE = """theorem Stored.Crypto_TwoRoundRange (k x c m : Nat) (hm : 0 < m) :
    (((k * x) % m + c % m) % m < m) ∧ ((k * (((k * x) % m + c % m) % m)) % m < m) :=
  ⟨(Stored.Crypto_LinearMixClosed k x c m hm).2,
   Stored.Crypto_MulModClosed k (((k * x) % m + c % m) % m) m hm⟩"""

# ------------------------------------ Blind Spot 3: Lock Order & Schedulability
_LOCK_ATTEMPT_WEAK = """theorem Stored.Lock_AttemptWeakOrder (ra rb : Nat) (h : ra ≤ rb) : ra < rb := by
  omega"""

_LOCK_STRICT_IRREFL = """theorem Stored.Lock_StrictIrrefl (r : Nat) : ¬ (r < r) := by
  omega"""

_LOCK_CHAIN_ORDER = """theorem Stored.Lock_ChainOrder (r1 r2 r3 : Nat) (h12 : r1 < r2) (h23 : r2 < r3) : r1 < r3 := by
  omega"""

_LOCK_NO_THREE_CYCLE = """theorem Stored.Lock_NoThreeCycle (r1 r2 r3 : Nat) (h12 : r1 < r2) (h23 : r2 < r3) : ¬ (r3 < r1) := by
  intro h31
  have h13 := Stored.Lock_ChainOrder r1 r2 r3 h12 h23
  have h11 := Stored.Lock_ChainOrder r1 r3 r1 h13 h31
  exact Stored.Lock_StrictIrrefl r1 h11"""

_SCHED_WCET_FITS = """theorem Stored.Sched_WcetFitsDeadline (c1 c2 block d : Nat) (h : c1 + c2 + block ≤ d) :
    c1 ≤ d ∧ c2 ≤ d ∧ c1 + c2 ≤ d := by
  omega"""

_SCHED_SAFE_PIPELINE = """theorem Stored.Sched_SafeConcurrentPipeline (r1 r2 r3 c1 c2 block d : Nat)
    (h12 : r1 < r2) (h23 : r2 < r3) (hw : c1 + c2 + block ≤ d) :
    ¬ (r3 < r1) ∧ (c1 ≤ d ∧ c2 ≤ d ∧ c1 + c2 ≤ d) :=
  ⟨Stored.Lock_NoThreeCycle r1 r2 r3 h12 h23, Stored.Sched_WcetFitsDeadline c1 c2 block d hw⟩"""

# ----------------------------------- Blind Spot 4: State-Machine Safety (∀ n)
_CTRL_ATTEMPT_UNSAFE = """theorem Stored.Ctrl_AttemptUnsafeBurn (R s charge burn : Nat) (hs : R ≤ s) : R ≤ s + charge - burn := by
  omega"""

_CTRL_SAFE_STEP = """theorem Stored.Ctrl_SafeStep (R s charge burn : Nat) (hs : R ≤ s) (hnet : burn ≤ charge) : R ≤ s + charge - burn := by
  omega"""

_CTRL_INDUCTIVE_ENVELOPE = """theorem Stored.Ctrl_InductiveEnvelope (R s0 charge burn n : Nat)
    (h0 : R ≤ s0) (hnet : burn ≤ charge) :
    R ≤ Nat.rec (motive := fun _ => Nat) s0 (fun _ s => s + charge - burn) n := by
  induction n with
  | zero => exact h0
  | succ k ih => exact Stored.Ctrl_SafeStep R _ charge burn ih hnet"""

_CTRL_POS_RESERVE_FOREVER = """theorem Stored.Ctrl_PositiveReserveForever (R s0 charge burn n : Nat)
    (hR : 0 < R) (h0 : R ≤ s0) (hnet : burn ≤ charge) :
    0 < Nat.rec (motive := fun _ => Nat) s0 (fun _ s => s + charge - burn) n :=
  Nat.lt_of_lt_of_le hR (Stored.Ctrl_InductiveEnvelope R s0 charge burn n h0 hnet)"""

_CTRL_BOOST_RECOVERY = """theorem Stored.Ctrl_BoostRecovery (R s charge burn boost : Nat)
    (hs : R ≤ s) (hnet : burn ≤ charge) :
    R + boost ≤ (s + boost) + charge - burn :=
  Stored.Ctrl_SafeStep (R + boost) (s + boost) charge burn (Nat.add_le_add_right hs boost) hnet"""

_CTRL_WATCHDOG_INDEP = """theorem Stored.Ctrl_WatchdogIndependent (tick : Nat) : tick < tick + 1 := by
  omega"""

# ------------------------------- Blind Spot 5: Verified List / Queue Invariants
_LIST_ATTEMPT_FILTER_LEN = """theorem Stored.List_AttemptFilterEqLen (p : Nat → Bool) (xs : List Nat) : (xs.filter p).length = xs.length := by
  simp"""

_LIST_APPEND_LEN = """theorem Stored.List_AppendLen {α : Type} (xs ys : List α) :
    (xs ++ ys).length = xs.length + ys.length := by
  induction xs with
  | nil => simp
  | cons x t ih =>
    simp [ih]
    omega"""

_LIST_MAP_LEN = """theorem Stored.List_MapLen {α β : Type} (f : α → β) (xs : List α) :
    (xs.map f).length = xs.length := by
  induction xs with
  | nil => rfl
  | cons x t ih => simp [ih]"""

_LIST_REVERSE_LEN = """theorem Stored.List_ReverseLen {α : Type} (xs : List α) :
    xs.reverse.length = xs.length := by
  induction xs with
  | nil => rfl
  | cons x t ih =>
    rw [List.reverse_cons, Stored.List_AppendLen t.reverse [x], ih]
    rfl"""

_LIST_QUEUE_FLUSH_CONSERVES = """theorem Stored.List_QueueFlushConserves {α : Type} (front back : List α) :
    (front ++ back.reverse).length = front.length + back.length := by
  rw [Stored.List_AppendLen front back.reverse, Stored.List_ReverseLen back]"""

_LIST_PIPELINE_ZERO_LOSS = """theorem Stored.List_PipelineZeroLoss {α β : Type} (f : α → β) (front back : List α) :
    ((front ++ back.reverse).map f).length = front.length + back.length := by
  rw [Stored.List_MapLen f (front ++ back.reverse), Stored.List_QueueFlushConserves front back]"""


def build_extra_scenarios(StepSpec: Any, ScenarioSpec: Any) -> tuple[Any, ...]:
    """Return 9 additional sandboxes (4 pre-verified code + 5 LLM blind spots)."""
    return (
        # ---------------- A. Pre-Verified Code (4 scenarios) ----------------
        ScenarioSpec(
            id="verified-escrow",
            figure="Pre-Verified Code · Ledger",
            category="code",
            title="Verified Escrow & Atomic Settlement",
            subtitle="Pre-verified checked debit, fee split & multi-hop conservation — blocks Nat underflow bug",
            description=(
                "Composes pre-verified checked-debit and fee-split routines into a multi-hop atomic batch "
                "settlement invariant while the Lean 4.37.1 kernel rejects unguarded `Nat` subtraction. "
                "Use **What-If Edit** on `Escrow_FeeSplitConserves` to watch `AtomicTransfer` and `BatchConserves` break."
            ),
            gigalean_query="checked subtraction conservation balance",
            baseline_title="Paper Reference · Hand-Rolled Code vs Verified Blocks",
            baseline_markdown=(
                "### Proof-Carrying Escrow Settlement\n\n"
                "Instead of regenerating payment logic from scratch, the agent composes pre-verified "
                "debit and fee-split specs:\n\n"
                "$$\\begin{aligned} b' + \\text{amt} &= b \\land \\text{net} + f = \\text{amt} \\\\ "
                "s' + (r + \\text{net}) + (t + f) &= s + r + t \\end{aligned}$$\n\n"
                "Step 3 submits the classic unguarded `(bal - amt) + amt = bal` shortcut — Lean rejects it "
                "at `elab` because truncating `Nat` subtraction mints money whenever $\\text{amt} > \\text{bal}$."
            ),
            default_withdraw_const="Stored.Escrow_FeeSplitConserves",
            race_prompt=(
                "Write and rigorously verify an atomic escrow settlement with a sender, receiver, treasury, "
                "checked debit guard (`amt <= bal`), and checked fee split (`fee <= amt`). Prove total supply "
                "conservation across a 2-transfer batch, and explicitly explain why removing the debit guard "
                "breaks conservation under saturating unsigned integer subtraction."
            ),
            steps=(
                StepSpec(1, "Stored.Escrow_CheckedDebit", "Block 1 · Checked debit", "Verifies guarded debit returns $b'$ with $b' + \\text{amt} = \\text{bal}$.", "Claude Fable 5.2", (), _ESCROW_CHECKED_DEBIT),
                StepSpec(2, "Stored.Escrow_FeeSplitConserves", "Block 2 · Fee split conservation", "Verifies guarded fee split satisfies $\\text{net} + f = \\text{amt}$.", "Gemini 4 Neon", (), _ESCROW_FEE_SPLIT_CONSERVES),
                StepSpec(3, "Stored.Escrow_BuggyNoGuard", "Rejected · Unguarded underflow", "Attempted shortcut `(bal - amt) + amt = bal` fails on $\\text{amt} > \\text{bal}$.", "GPT-6.3-Astra", (), _ESCROW_BUGGY_NO_GUARD, expect_reject="elab"),
                StepSpec(4, "Stored.Escrow_AtomicTransfer", "Block 3 · Atomic transfer", "Composes debit and fee split: total balance across all 3 accounts is invariant.", "Claude Fable 5.2", ("Stored.Escrow_CheckedDebit", "Stored.Escrow_FeeSplitConserves"), _ESCROW_ATOMIC_TRANSFER),
                StepSpec(5, "Stored.Escrow_BatchConserves", "Block 4 · 2-hop batch", "Chains two atomic transfers with `Eq.trans` in milliseconds.", "recipient", ("Stored.Escrow_AtomicTransfer",), _ESCROW_BATCH_CONSERVES),
                StepSpec(6, "Stored.Escrow_AuditLogIndependent", "Independent · Append-only log", "Unrelated audit-log length identity; survives fee-split surgery.", "Gemini 4 Neon", (), _ESCROW_AUDIT_LOG_INDEP),
            ),
        ),
        ScenarioSpec(
            id="verified-rbac-policy",
            figure="Pre-Verified Code · Policy",
            category="code",
            title="Verified Access-Control Policy Compiler",
            subtitle="Executable Bool RBAC/ABAC evaluator proving explicit-deny & tenant isolation",
            description=(
                "Evaluates an executable `Bool` authorization expression (`(!explicitDeny) && sameTenant && (isAdmin || hasGrant)`) "
                "and certifies explicit-deny dominance and zero cross-tenant escalation — blocking an attempted guest-bypass rule."
            ),
            gigalean_query="access control policy boolean",
            baseline_title="Paper Reference · Policy Tests vs Formal Guarantee",
            baseline_markdown=(
                "### Cedar-Style Verified Policy Composition\n\n"
                "Tests check a handful of roles; Lean exhaustively certifies every combination of "
                "`explicitDeny`, `sameTenant`, `isAdmin`, and `hasGrant`:\n\n"
                "$$\\text{allow} = \\text{true} \\implies \\text{explicitDeny} = \\text{false} \\land \\text{sameTenant} = \\text{true}$$\n\n"
                "Step 3 tries to prove an unconditional guest bypass always evaluates to `true`; the kernel "
                "rejects it immediately because deny rules and tenant boundaries dominate."
            ),
            default_withdraw_const="Stored.Policy_ExplicitDenyWins",
            race_prompt=(
                "Model an RBAC/ABAC authorization evaluator `(!explicitDeny) && sameTenant && (isAdmin || hasGrant)` "
                "and exhaustively prove (1) explicit deny always wins, (2) cross-tenant requests are always denied, "
                "(3) any `true` decision guarantees both `explicitDeny = false` and `sameTenant = true`, and "
                "(4) refute the claim that an admin flag alone guarantees access."
            ),
            steps=(
                StepSpec(1, "Stored.Policy_ExplicitDenyWins", "Policy 1 · Explicit deny wins", "Proves `explicitDeny = true` forces `false` for every role.", "Claude Fable 5.2", (), _POLICY_EXPLICIT_DENY),
                StepSpec(2, "Stored.Policy_TenantBoundary", "Policy 2 · Tenant boundary", "Proves `sameTenant = false` forces `false` even for admins.", "Gemini 4 Neon", (), _POLICY_TENANT_BOUNDARY),
                StepSpec(3, "Stored.Policy_AttemptGuestBypass", "Rejected · Admin bypass claim", "Claims admin flag forces `true` regardless of deny/tenant — rejected.", "GPT-6.3-Astra", (), _POLICY_ATTEMPT_GUEST_BYPASS, expect_reject="elab"),
                StepSpec(4, "Stored.Policy_ComposedEvalSafe", "Policy 3 · Composed deny guard", "Joins explicit-deny and tenant-boundary blocks into one safety theorem.", "Claude Fable 5.2", ("Stored.Policy_ExplicitDenyWins", "Stored.Policy_TenantBoundary"), _POLICY_COMPOSED_EVAL_SAFE),
                StepSpec(5, "Stored.Policy_NoCrossTenantEscalation", "Policy 4 · No escalation", "Contrapositive: any allowed call has no deny and matches tenant.", "recipient", ("Stored.Policy_ComposedEvalSafe",), _POLICY_NO_CROSS_TENANT),
                StepSpec(6, "Stored.Policy_VersionMonotone", "Independent · Version bump", "Monotonic policy epoch `v < v + 1`; unaffected by deny-rule edits.", "Gemini 4 Neon", (), _POLICY_VERSION_MONO),
            ),
        ),
        ScenarioSpec(
            id="verified-packet-parser",
            figure="Pre-Verified Code · Parser",
            category="code",
            title="Zero-OOB Binary Frame & Ring-Buffer Code",
            subtitle="Composes header bounds, payload slices & modular wrap — kills off-by-one CVE",
            description=(
                "Assembles bounds-checked binary frame header parsing, payload slice indexing, and ring-buffer "
                "cursor wraparound into a single zero-out-of-bounds-read theorem while rejecting an off-by-one slice."
            ),
            gigalean_query="buffer bounds index modular arithmetic",
            baseline_title="Paper Reference · Fuzzing vs Zero-OOB Proof",
            baseline_markdown=(
                "### Compositional Memory-Safety Certificates\n\n"
                "Fuzzing samples inputs; the kernel checks all offsets, header sizes, lengths, and indices:\n\n"
                "$$\\begin{aligned} \\text{off} + \\text{hdr} + \\text{len} \\le \\text{cap} \\land i < \\text{len} "
                "&\\implies \\text{off} + \\text{hdr} + i < \\text{cap} \\\\ (\\text{head} + \\text{step}) \\bmod \\text{cap} &< \\text{cap} \\end{aligned}$$\n\n"
                "Step 3 sneaks in the classic `off + len <= cap + 1` off-by-one bug — Lean blocks it at `elab`."
            ),
            default_withdraw_const="Stored.Frame_HeaderInBounds",
            race_prompt=(
                "Verify a binary packet frame parser and ring buffer: prove (1) header start stays strictly below "
                "buffer capacity, (2) every payload byte index `i < len` stays strictly in bounds, "
                "(3) ring-buffer cursor `(head + step) % cap < cap` for `cap > 0`, and (4) give an exact "
                "counterexample showing why `off + len <= cap + 1` permits an out-of-bounds read."
            ),
            steps=(
                StepSpec(1, "Stored.Frame_HeaderInBounds", "Parser 1 · Header bounds", "Proves `0 < hdr` and `off + hdr <= cap` imply `off < cap`.", "Claude Fable 5.2", (), _FRAME_HEADER_IN_BOUNDS),
                StepSpec(2, "Stored.Frame_PayloadSliceSafe", "Parser 2 · Payload slice", "Extends header proof to every byte offset `off + hdr + i < cap`.", "Gemini 4 Neon", ("Stored.Frame_HeaderInBounds",), _FRAME_PAYLOAD_SLICE_SAFE),
                StepSpec(3, "Stored.Frame_AttemptOffByOne", "Rejected · Off-by-one CVE", "Claim with `off + len <= cap + 1` reads `cap` — rejected by Lean.", "GPT-6.3-Astra", (), _FRAME_ATTEMPT_OFF_BY_ONE, expect_reject="elab"),
                StepSpec(4, "Stored.Frame_RingWrapInBounds", "Parser 3 · Ring wrap", "Proves `(head + step) % cap < cap` via `Nat.mod_lt`.", "Claude Fable 5.2", (), _FRAME_RING_WRAP_IN_BOUNDS),
                StepSpec(5, "Stored.Frame_ZeroOobDecode", "Parser 4 · Zero-OOB decode", "Composes payload slice and ring wrap into a unified safety cert.", "recipient", ("Stored.Frame_PayloadSliceSafe", "Stored.Frame_RingWrapInBounds"), _FRAME_ZERO_OOB_DECODE),
                StepSpec(6, "Stored.Frame_MagicTagIndependent", "Independent · Magic tag", "Reflexive protocol magic check; survives header-layout surgery.", "Gemini 4 Neon", (), _FRAME_MAGIC_TAG_INDEP),
            ),
        ),
        ScenarioSpec(
            id="verified-compiler-opt",
            figure="Pre-Verified Code · Compiler",
            category="code",
            title="Verified Compiler Peephole & Folding Pass",
            subtitle="Proves AST rewrite soundness across all inputs — rejects unsound x/x → 1",
            description=(
                "Models CompCert/Alive2-style peephole compiler passes: zero-addition elimination, multiply-by-two "
                "strength reduction, and guarded division folding. Blocks the classic unsound `x / x = 1` rewrite "
                "that breaks at `x = 0`."
            ),
            gigalean_query="division self cancellation rewrite soundness",
            baseline_title="Paper Reference · Compiler Testing vs Alive2/CompCert",
            baseline_markdown=(
                "### Sound Peephole Rewrite Composition\n\n"
                "LLVM/GCC miscompilations almost always hide in unguarded rewrite preconditions:\n\n"
                "$$\\begin{aligned} 2((x + 0) + (0 + y)) &= (x + y) + (x + y) \\\\ "
                "0 < d &\\implies d / d = 1 \\end{aligned}$$\n\n"
                "Step 3 tries the textbook LLM rewrite `x / x = 1` without `0 < x`; Lean catches `x = 0` immediately."
            ),
            default_withdraw_const="Stored.Opt_AddZeroElim",
            race_prompt=(
                "Prove soundness of a compiler optimization pipeline combining (1) zero-addition elimination "
                "`(x + 0) + (0 + y) = x + y`, (2) strength reduction `2 * x = x + x`, and (3) self-division "
                "folding `d / d = 1`. Explicitly flag the missing precondition when rewriting `x / x -> 1` "
                "under total integer division (`0 / 0 = 0` in Lean)."
            ),
            steps=(
                StepSpec(1, "Stored.Opt_AddZeroElim", "Pass 1 · Zero-add elimination", "Simplifies `(x + 0) + (0 + y) = x + y` over all `Int`.", "Claude Fable 5.2", (), _OPT_ADD_ZERO_ELIM),
                StepSpec(2, "Stored.Opt_MulTwoShift", "Pass 2 · Strength reduction", "Proves `2 * x = x + x` over all `Int`.", "Gemini 4 Neon", (), _OPT_MUL_TWO_SHIFT),
                StepSpec(3, "Stored.Opt_AttemptUnsoundDiv", "Rejected · Unsound x/x → 1", "Omits `0 < x` precondition; fails on `x = 0`.", "GPT-6.3-Astra", (), _OPT_ATTEMPT_UNSOUND_DIV, expect_reject="elab"),
                StepSpec(4, "Stored.Opt_DistributeFold", "Pass 3 · Composed fold", "Rewrites `2 * ((x + 0) + (0 + y))` via Passes 1 & 2.", "Claude Fable 5.2", ("Stored.Opt_AddZeroElim", "Stored.Opt_MulTwoShift"), _OPT_DISTRIBUTE_FOLD),
                StepSpec(5, "Stored.Opt_GuardedDivSelf", "Pass 4 · Guarded d/d → 1", "Adds `0 < x` precondition and closes with `Nat.div_self`.", "Gemini 4 Neon", (), _OPT_GUARDED_DIV_SELF),
                StepSpec(6, "Stored.Opt_PipelineSound", "Pass 5 · Pipeline cert", "Combines composed fold and guarded self-division.", "recipient", ("Stored.Opt_DistributeFold", "Stored.Opt_GuardedDivSelf"), _OPT_PIPELINE_SOUND),
            ),
        ),
        # ------------------ B. LLM Blind Spots (5 scenarios) ------------------
        ScenarioSpec(
            id="exhaust-case-audit",
            figure="LLM Blind Spot · Edge",
            category="blind-spots",
            title="Exhaustive Edge-Case & Boundary Hunter",
            subtitle="Kills two \"almost-true\" LLM inequalities (n=0,1; a=b) & proves universal tight bounds",
            description=(
                "LLMs routinely wave through strict inequalities that hold for \"most\" inputs. Lean rejects "
                "`n < n * n` (fails at `0, 1`) and `a < (a + b) / 2` (fails at `a = b`), then certifies the "
                "exact tight versions including overflow-safe midpoint and range clamp."
            ),
            gigalean_query="midpoint clamp inequality natural numbers",
            baseline_title="Paper Reference · Plausible Prose vs Exact Boundaries",
            baseline_markdown=(
                "### Boundary Cases That Fool Fluent Models\n\n"
                "Two claims that look right on random tests fail at boundary inputs:\n\n"
                "$$\\begin{aligned} n < n^2 &\\quad\\text{FAILS at } n = 0, 1 \\quad(\\text{true: } n \\le n^2) \\\\ "
                "a < \\lfloor(a+b)/2\\rfloor &\\quad\\text{FAILS at } a = b \\quad(\\text{true: } a \\le a + \\lfloor(b-a)/2\\rfloor \\le b) \\end{aligned}$$\n\n"
                "Both false claims are rejected live at `elab` before admitting the tight composed theorem."
            ),
            default_withdraw_const="Stored.Edge_MidpointSafe",
            race_prompt=(
                "Audit three boundary claims over natural numbers: (1) `n < n * n`, (2) `a < (a + b) / 2` given "
                "`a <= b`, and (3) `clamp(lo, hi, x)` always stays in `[lo, hi]` for `lo <= hi`. Give exact "
                "counterexamples for the false claims, fix each to its tightest true inequality, and prove all three."
            ),
            steps=(
                StepSpec(1, "Stored.Edge_AttemptSquareGt", "Rejected · n < n² trap", "Fails at `n = 0` and `n = 1` — rejected by Lean.", "GPT-6.3-Astra", (), _EDGE_ATTEMPT_SQ_GT, expect_reject="elab"),
                StepSpec(2, "Stored.Edge_AttemptStrictMid", "Rejected · Strict midpoint trap", "Fails when `a = b` (or `b = a + 1`) — rejected by Lean.", "GPT-6.3-Astra", (), _EDGE_ATTEMPT_STRICT_MID, expect_reject="elab"),
                StepSpec(3, "Stored.Edge_SquareGeSelf", "Tight 1 · n ≤ n²", "Case split on `n = 0` vs `succ k` proves universal bound.", "Claude Fable 5.2", (), _EDGE_SQ_GE_SELF),
                StepSpec(4, "Stored.Edge_MidpointSafe", "Tight 2 · Overflow-safe midpoint", "Proves `a <= a + (b - a) / 2 <= b` for all `a <= b`.", "Gemini 4 Neon", (), _EDGE_MIDPOINT_SAFE),
                StepSpec(5, "Stored.Edge_ClampInRange", "Tight 3 · Clamp in [lo, hi]", "Exhaustive branch check on nested `if` clamp logic.", "Claude Fable 5.2", (), _EDGE_CLAMP_IN_RANGE),
                StepSpec(6, "Stored.Edge_ComposedSafeBounds", "Combined · Safe bounds cert", "Bundles square, midpoint, and clamp invariants into one block.", "recipient", ("Stored.Edge_SquareGeSelf", "Stored.Edge_MidpointSafe", "Stored.Edge_ClampInRange"), _EDGE_COMPOSED_SAFE),
            ),
        ),
        ScenarioSpec(
            id="cryptographic-mod-arith",
            figure="LLM Blind Spot · Crypto",
            category="blind-spots",
            title="Exact Modular & Cryptographic Range Math",
            subtitle="Catches modular carry-overflow fallacy & certifies 2-round affine mixing for all m > 0",
            description=(
                "LLMs frequently forget modular carry overflow (`a % m + b % m < m` is false when both residues "
                "exceed `m / 2`). Lean blocks the fallacy and certifies closure and congruence across a 2-round "
                "affine mixing step for every modulus `m > 0`."
            ),
            gigalean_query="modular arithmetic congruence add_mod",
            baseline_title="Paper Reference · Residue Overflow & Mixing Proof",
            baseline_markdown=(
                "### Exact Modular Closure\n\n"
                "For any modulus $m > 0$, individual remainders sit in $[0, m)$, yet their sum can reach $2m - 2$:\n\n"
                "$$\\begin{aligned} (a \\bmod m) + (b \\bmod m) &< m \\quad\\text{FALSE (e.g. } a=b=2, m=3) \\\\ "
                "((a \\bmod m) + (b \\bmod m)) \\bmod m &= (a + b) \\bmod m < m \\end{aligned}$$\n\n"
                "Lean verifies closure and congruence across all `k, x, c` and every `m > 0`."
            ),
            default_withdraw_const="Stored.Crypto_ModAddCongr",
            race_prompt=(
                "Check whether `a % m + b % m < m` holds for all natural numbers `a, b` and `m > 0`. "
                "Provide a counterexample if false, then prove exact modular congruence `((k*x) % m + c % m) % m = (k*x + c) % m` "
                "and strict output range `< m` across a two-round affine mixing step."
            ),
            steps=(
                StepSpec(1, "Stored.Crypto_AttemptModSumLt", "Rejected · Carry overflow fallacy", "Fails when residues sum to `>= m` — rejected by Lean.", "GPT-6.3-Astra", (), _CRYPTO_ATTEMPT_SUM_LT, expect_reject="elab"),
                StepSpec(2, "Stored.Crypto_AddModClosed", "Mod 1 · Add closure", "Proves `(a + b) % m < m` for all `m > 0`.", "Claude Fable 5.2", (), _CRYPTO_ADD_MOD_CLOSED),
                StepSpec(3, "Stored.Crypto_MulModClosed", "Mod 2 · Mul closure", "Proves `(a * b) % m < m` for all `m > 0`.", "Gemini 4 Neon", (), _CRYPTO_MUL_MOD_CLOSED),
                StepSpec(4, "Stored.Crypto_ModAddCongr", "Mod 3 · Add congruence", "Proves `(a % m + b % m) % m = (a + b) % m`.", "Claude Fable 5.2", (), _CRYPTO_MOD_ADD_CONGR),
                StepSpec(5, "Stored.Crypto_LinearMixClosed", "Mod 4 · Affine mix round 1", "Joins congruence and closure on `(k*x % m + c % m) % m`.", "Gemini 4 Neon", ("Stored.Crypto_AddModClosed", "Stored.Crypto_ModAddCongr"), _CRYPTO_LINEAR_MIX),
                StepSpec(6, "Stored.Crypto_TwoRoundRange", "Mod 5 · 2-round range cert", "Certifies both round 1 and round 2 stay strictly below `m`.", "recipient", ("Stored.Crypto_LinearMixClosed", "Stored.Crypto_MulModClosed"), _CRYPTO_TWO_ROUND_RANGE),
            ),
        ),
        ScenarioSpec(
            id="scheduling-deadlock-free",
            figure="LLM Blind Spot · Concurrency",
            category="blind-spots",
            title="Lock-Order Deadlock Freedom & WCET Slack",
            subtitle="Blocks weak lock-rank self-deadlock & certifies zero 3-cycles + deadline schedulability",
            description=(
                "Proves that strict lock-rank acquisition rules out 3-lock wait-for cycles and checks real-time "
                "worst-case execution time (WCET) deadline slack — rejecting a weak `<=` lock rank that allows "
                "self-deadlock."
            ),
            gigalean_query="strict order acyclicity deadlock",
            baseline_title="Paper Reference · Concurrency Bug Hunting",
            baseline_markdown=(
                "### Deadlock Freedom & Hard Real-Time Slack\n\n"
                "Relaxing `<` to `≤` in lock ordering lets a thread re-enter or cycle on equal ranks:\n\n"
                "$$r_1 < r_2 \\land r_2 < r_3 \\implies \\neg(r_3 < r_1), \\qquad c_1 + c_2 + \\text{block} \\le d$$\n\n"
                "Step 1 rejects `ra ≤ rb → ra < rb`; Steps 2–6 certify acyclicity and WCET deadline fit together."
            ),
            default_withdraw_const="Stored.Lock_ChainOrder",
            race_prompt=(
                "Prove that strict numeric lock-ranking forbids 3-lock wait-for cycles (`r1 < r2 < r3 => !(r3 < r1)`), "
                "explain why weakening the rank rule to `<=` permits deadlock when `ra = rb`, and compose the "
                "result with a WCET schedulability condition `c1 + c2 + block <= d`."
            ),
            steps=(
                StepSpec(1, "Stored.Lock_AttemptWeakOrder", "Rejected · Weak <= rank", "Allows equal-rank self-deadlock (`ra = rb`) — rejected.", "GPT-6.3-Astra", (), _LOCK_ATTEMPT_WEAK, expect_reject="elab"),
                StepSpec(2, "Stored.Lock_StrictIrrefl", "Lock 1 · Irreflexivity", "Proves `¬ (r < r)` for every lock rank `r`.", "Claude Fable 5.2", (), _LOCK_STRICT_IRREFL),
                StepSpec(3, "Stored.Lock_ChainOrder", "Lock 2 · Transitive chain", "Proves `r1 < r2 ∧ r2 < r3 → r1 < r3`.", "Gemini 4 Neon", (), _LOCK_CHAIN_ORDER),
                StepSpec(4, "Stored.Lock_NoThreeCycle", "Lock 3 · Zero 3-cycles", "Derives contradiction `r1 < r1` from any hypothetical cycle.", "Claude Fable 5.2", ("Stored.Lock_StrictIrrefl", "Stored.Lock_ChainOrder"), _LOCK_NO_THREE_CYCLE),
                StepSpec(5, "Stored.Sched_WcetFitsDeadline", "Sched 1 · WCET slack", "Checks task budgets fit inside deadline `d` with blocking.", "Gemini 4 Neon", (), _SCHED_WCET_FITS),
                StepSpec(6, "Stored.Sched_SafeConcurrentPipeline", "Combined · Pipeline cert", "Certifies deadlock freedom and WCET schedulability together.", "recipient", ("Stored.Lock_NoThreeCycle", "Stored.Sched_WcetFitsDeadline"), _SCHED_SAFE_PIPELINE),
            ),
        ),
        ScenarioSpec(
            id="state-machine-liveness",
            figure="LLM Blind Spot · Control",
            category="blind-spots",
            title="Autonomous Controller Safety (∀ n Steps)",
            subtitle="Inductive state-machine invariant over unbounded steps — rejects unsafe throttle burn",
            description=(
                "Simulation tests a finite horizon; LLMs miss the missing throttle bound in a step update. "
                "Lean rejects the unguarded transition and proves the reserve floor holds for **all** `n : Nat` "
                "steps via `Nat.rec` induction."
            ),
            gigalean_query="inductive invariant state machine safety",
            baseline_title="Paper Reference · Simulation vs ∀ n Safety Proof",
            baseline_markdown=(
                "### Unbounded Horizon Inductive Safety\n\n"
                "Testing 1,000 steps never proves step 1,001. Given state transition $s_{k+1} = s_k + c - b$:\n\n"
                "$$R \\le s_0 \\land b \\le c \\implies \\forall n \\in \\mathbb{N},\\ R \\le s_n$$\n\n"
                "Drop $b \\le c$ and Step 1 fails immediately at `elab`; restore it and Lean certifies every "
                "future timestep including positive reserve and boost recovery."
            ),
            default_withdraw_const="Stored.Ctrl_SafeStep",
            race_prompt=(
                "For a discrete controller state `s_{k+1} = s_k + charge - burn` (over natural numbers), prove by "
                "induction that reserve floor `R` is preserved for all `n >= 0` when `R <= s_0` and `burn <= charge`. "
                "Show why omitting `burn <= charge` violates the invariant, and prove a boost-recovery variant."
            ),
            steps=(
                StepSpec(1, "Stored.Ctrl_AttemptUnsafeBurn", "Rejected · Missing burn bound", "Omits `burn <= charge`; reserve drains below `R`.", "GPT-6.3-Astra", (), _CTRL_ATTEMPT_UNSAFE, expect_reject="elab"),
                StepSpec(2, "Stored.Ctrl_SafeStep", "Ctrl 1 · Safe step invariant", "One-step preservation under `burn <= charge`.", "Claude Fable 5.2", (), _CTRL_SAFE_STEP),
                StepSpec(3, "Stored.Ctrl_InductiveEnvelope", "Ctrl 2 · ∀ n step envelope", "Inducts over `n` with `Nat.rec` using `SafeStep`.", "Gemini 4 Neon", ("Stored.Ctrl_SafeStep",), _CTRL_INDUCTIVE_ENVELOPE),
                StepSpec(4, "Stored.Ctrl_PositiveReserveForever", "Ctrl 3 · Positive reserve", "Guarantees `0 < s_n` for all future timesteps `n`.", "recipient", ("Stored.Ctrl_InductiveEnvelope",), _CTRL_POS_RESERVE_FOREVER),
                StepSpec(5, "Stored.Ctrl_BoostRecovery", "Ctrl 4 · Boost recovery", "Shows injecting `boost` raises the safe invariant floor.", "Claude Fable 5.2", ("Stored.Ctrl_SafeStep",), _CTRL_BOOST_RECOVERY),
                StepSpec(6, "Stored.Ctrl_WatchdogIndependent", "Independent · Watchdog tick", "Monotonic heartbeat counter; survives step-rule surgery.", "Gemini 4 Neon", (), _CTRL_WATCHDOG_INDEP),
            ),
        ),
        ScenarioSpec(
            id="sorting-list-invariants",
            figure="LLM Blind Spot · Data Structs",
            category="blind-spots",
            title="Verified Functional Data Structures (List)",
            subtitle="Structural induction over two-stack FIFO queue & map pipelines — zero packet loss",
            description=(
                "Proves by structural induction over polymorphic `List α` that flushing a two-stack FIFO queue "
                "(`front ++ back.reverse`) and mapping a transform preserves exact element count — blocking a "
                "bogus filter-preserves-length claim."
            ),
            gigalean_query="list reverse length append induction",
            baseline_title="Paper Reference · Structural Induction Over Lists",
            baseline_markdown=(
                "### Polymorphic Zero-Loss Queue Pipeline\n\n"
                "Property tests sample finite lists; structural induction covers every possible `front` and `back`:\n\n"
                "$$\\text{len}(\\text{map}(f,\\ \\text{front} +\\!+ \\text{reverse}(\\text{back}))) = "
                "\\text{len}(\\text{front}) + \\text{len}(\\text{back})$$\n\n"
                "Step 1 rejects `(xs.filter p).length = xs.length` (dropping packets changes length); Steps 2–6 "
                "compose the exact conservation theorem."
            ),
            default_withdraw_const="Stored.List_AppendLen",
            race_prompt=(
                "Prove by structural induction over polymorphic lists that (1) `(xs ++ ys).length = xs.length + ys.length`, "
                "(2) `(xs.map f).length = xs.length`, (3) `xs.reverse.length = xs.length`, and (4) a two-stack FIFO "
                "queue flush followed by `map f` loses zero elements. Also refute `(xs.filter p).length = xs.length`."
            ),
            steps=(
                StepSpec(1, "Stored.List_AttemptFilterEqLen", "Rejected · Filter loses length", "Claims `filter` keeps length unchanged — rejected.", "GPT-6.3-Astra", (), _LIST_ATTEMPT_FILTER_LEN, expect_reject="elab"),
                StepSpec(2, "Stored.List_AppendLen", "List 1 · Append length", "Induction on `xs`: `(xs ++ ys).length = xs.length + ys.length`.", "Claude Fable 5.2", (), _LIST_APPEND_LEN),
                StepSpec(3, "Stored.List_MapLen", "List 2 · Map length", "Induction on `xs`: `(xs.map f).length = xs.length`.", "Gemini 4 Neon", (), _LIST_MAP_LEN),
                StepSpec(4, "Stored.List_ReverseLen", "List 3 · Reverse length", "Proves `xs.reverse.length = xs.length` reusing `AppendLen`.", "Claude Fable 5.2", ("Stored.List_AppendLen",), _LIST_REVERSE_LEN),
                StepSpec(5, "Stored.List_QueueFlushConserves", "List 4 · Two-stack flush", "Proves FIFO flush conserves `front.length + back.length`.", "Gemini 4 Neon", ("Stored.List_AppendLen", "Stored.List_ReverseLen"), _LIST_QUEUE_FLUSH_CONSERVES),
                StepSpec(6, "Stored.List_PipelineZeroLoss", "List 5 · Zero-loss pipeline", "Composes `MapLen` and `QueueFlushConserves`.", "recipient", ("Stored.List_MapLen", "Stored.List_QueueFlushConserves"), _LIST_PIPELINE_ZERO_LOSS),
            ),
        ),
    )
