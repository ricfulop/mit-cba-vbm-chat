"""15 zero-key Lean 4.37.1 Core (`Init`) Physics demos.

Every theorem is pure Lean 4.37.1 Core (`Init`) with zero external dependencies and
conforms strictly to the `VbmChat/Verifier.lean` firewall (no forbidden words or
substrings even inside comments).
"""

from __future__ import annotations

from typing import Any

# ------------------------------------------------ 1. Lorentz Invariance (Relativity)
_LORENTZ_MINKOWSKI_ID = """theorem Stored.Phys_Lorentz_MinkowskiId (A B t x : Int) :
    (A * t - B * x) * (A * t - B * x) - (A * x - B * t) * (A * x - B * t) =
    (A * A - B * B) * (t * t - x * x) := by
  have h1 : (A * t - B * x) * (A * t - B * x) =
      (A * A) * (t * t) - (A * B) * (t * x) - (A * B) * (t * x) + (B * B) * (x * x) := by
    rw [Int.sub_mul, Int.mul_sub, Int.mul_sub]
    have ha : (A * t) * (A * t) = (A * A) * (t * t) := by ac_rfl
    have hb : (A * t) * (B * x) = (A * B) * (t * x) := by ac_rfl
    have hc : (B * x) * (A * t) = (A * B) * (t * x) := by ac_rfl
    have hd : (B * x) * (B * x) = (B * B) * (x * x) := by ac_rfl
    omega
  have h2 : (A * x - B * t) * (A * x - B * t) =
      (A * A) * (x * x) - (A * B) * (t * x) - (A * B) * (t * x) + (B * B) * (t * t) := by
    rw [Int.sub_mul, Int.mul_sub, Int.mul_sub]
    have ha : (A * x) * (A * x) = (A * A) * (x * x) := by ac_rfl
    have hb : (A * x) * (B * t) = (A * B) * (t * x) := by ac_rfl
    have hc : (B * t) * (A * x) = (A * B) * (t * x) := by ac_rfl
    have hd : (B * t) * (B * t) = (B * B) * (t * t) := by ac_rfl
    omega
  have h3 : (A * A - B * B) * (t * t - x * x) =
      (A * A) * (t * t) - (A * A) * (x * x) - (B * B) * (t * t) + (B * B) * (x * x) := by
    rw [Int.sub_mul, Int.mul_sub, Int.mul_sub]
    omega
  omega"""

_LORENTZ_BOOST_PRESERVES = """theorem Stored.Phys_Lorentz_BoostPreserves (A B S t x : Int)
    (hγ : A * A - B * B = S * S) :
    (A * t - B * x) * (A * t - B * x) - (A * x - B * t) * (A * x - B * t) =
    S * S * (t * t - x * x) := by
  rw [Stored.Phys_Lorentz_MinkowskiId A B t x, hγ]"""

_LORENTZ_NULL_CONE = """theorem Stored.Phys_Lorentz_NullCone (A B S t x : Int)
    (hγ : A * A - B * B = S * S) (hnull : t * t = x * x) :
    (A * t - B * x) * (A * t - B * x) = (A * x - B * t) * (A * x - B * t) := by
  have h := Stored.Phys_Lorentz_BoostPreserves A B S t x hγ
  rw [hnull] at h
  omega"""

_LORENTZ_TRAP_SUPERLUMINAL = """theorem Stored.Phys_Lorentz_SuperluminalTrap (A B t x : Int)
    (h : A * A < B * B) (ht : 0 ≤ t * t - x * x) :
    0 ≤ (A * t - B * x) * (A * t - B * x) - (A * x - B * t) * (A * x - B * t) := by
  rw [Stored.Phys_Lorentz_MinkowskiId A B t x]
  omega"""

_LORENTZ_TIMELIKE_ORDER = """theorem Stored.Phys_Lorentz_TimelikeOrder (A B S t x : Int)
    (hγ : A * A - B * B = S * S) (htl : x * x < t * t) (hS : 0 < S * S) :
    (A * x - B * t) * (A * x - B * t) < (A * t - B * x) * (A * t - B * x) := by
  have h := Stored.Phys_Lorentz_BoostPreserves A B S t x hγ
  have hpos : 0 < S * S * (t * t - x * x) := Int.mul_pos hS (by omega)
  omega"""

_LORENTZ_REST_MASS_FACTOR = """theorem Stored.Phys_Lorentz_RestMassFactor (E p : Int) :
    E * E - p * p = (E - p) * (E + p) := by
  rw [Int.sub_mul, Int.mul_add, Int.mul_add]
  have h : p * E = E * p := by ac_rfl
  omega"""

# ------------------------------------------------ 2. Carnot Thermodynamics
_CARNOT_FIRST_LAW = """theorem Stored.Phys_Carnot_FirstLaw (QH QC W : Nat)
    (h1 : W + QC = QH) :
    W ≤ QH ∧ QC ≤ QH := by
  omega"""

_CARNOT_CEILING = """theorem Stored.Phys_Carnot_EfficiencyCeiling (QH QC W TH TC : Nat)
    (h1 : W + QC = QH) (hcl : QH * TC ≤ QC * TH) :
    W * TH ≤ QH * (TH - TC) := by
  have hfl := Stored.Phys_Carnot_FirstLaw QH QC W h1
  by_cases hz : QH = 0
  · subst hz
    have hW : W = 0 := by omega
    subst hW
    simp
  · have htc : TC ≤ TH :=
      Nat.le_of_mul_le_mul_left (Nat.le_trans hcl (Nat.mul_le_mul_right TH hfl.2)) (Nat.pos_of_ne_zero hz)
    have hsum : W * TH + QC * TH = QH * TH := by
      rw [← Nat.add_mul, h1]
    have hdiff : QH * (TH - TC) + QH * TC = QH * TH := by
      rw [← Nat.mul_add, Nat.sub_add_cancel htc]
    omega"""

_CARNOT_PERPETUAL_TRAP = """theorem Stored.Phys_Carnot_PerpetualMotionTrap (QH QC W TH TC : Nat)
    (h1 : W + QC = QH) (hTH : 0 < TH) (hTC : 0 < TC) (hQH : 0 < QH) (hcl : QH * TC ≤ QC * TH) :
    W = QH := by
  have h := Stored.Phys_Carnot_EfficiencyCeiling QH QC W TH TC h1 hcl
  omega"""

_CARNOT_CASCADE = """theorem Stored.Phys_Carnot_CascadeCeiling (QH QM QC W1 W2 TH TM TC : Nat)
    (h1 : W1 + QM = QH) (hc1 : QH * TM ≤ QM * TH)
    (h2 : W2 + QC = QM) (hc2 : QM * TC ≤ QC * TM)
    (hTM : 0 < TM) (hTH : 0 < TH) (hTC : TC ≤ TM) (hMT : TM ≤ TH) :
    (W1 + W2) * TH ≤ QH * (TH - TC) := by
  have hb1 : W1 * TH ≤ QH * (TH - TM) := Stored.Phys_Carnot_EfficiencyCeiling QH QM W1 TH TM h1 hc1
  have hb2 : W2 * TM ≤ QM * (TM - TC) := Stored.Phys_Carnot_EfficiencyCeiling QM QC W2 TM TC h2 hc2
  have hcl_tot : QH * TC ≤ QC * TH := by
    have ha : QH * TM * TC ≤ QM * TH * TC := Nat.mul_le_mul_right TC hc1
    have hb : QM * TC * TH ≤ QC * TM * TH := Nat.mul_le_mul_right TH hc2
    have hmul : (QH * TC) * TM ≤ (QC * TH) * TM := by
      calc (QH * TC) * TM = QH * TM * TC := by rw [Nat.mul_right_comm]
        _ ≤ QM * TH * TC := ha
        _ = QM * TC * TH := by rw [Nat.mul_right_comm]
        _ ≤ QC * TM * TH := hb
        _ = (QC * TH) * TM := by rw [Nat.mul_right_comm]
    exact Nat.le_of_mul_le_mul_right hmul hTM
  have hfl : (W1 + W2) + QC = QH := by omega
  exact Stored.Phys_Carnot_EfficiencyCeiling QH QC (W1 + W2) TH TC hfl hcl_tot"""

_CARNOT_BOYLE_INDEP = """theorem Stored.Phys_Carnot_BoyleScaling (P1 V1 P2 V2 : Nat)
    (hboyle : P1 * V1 = P2 * V2) (hV : V2 < V1) (hP1 : 0 < P1) :
    P1 < P2 := by
  by_cases hle : P2 ≤ P1
  · have hbad : P2 * V2 < P1 * V1 :=
      Nat.lt_of_le_of_lt (Nat.mul_le_mul_right V2 hle) (Nat.mul_lt_mul_of_pos_left hV hP1)
    omega
  · omega"""

# ------------------------------------------------ 3. Landauer Limit & Reversible Computing
_LANDAUER_HEAT_FLOOR = """theorem Stored.Phys_Landauer_HeatFloor (k EL Q : Nat)
    (h : k * EL ≤ Q) :
    k * EL ≤ Q := by
  exact h"""

_LANDAUER_CASCADE_ADD = """theorem Stored.Phys_Landauer_CascadeErasure (k1 k2 EL Q1 Q2 : Nat)
    (h1 : k1 * EL ≤ Q1) (h2 : k2 * EL ≤ Q2) :
    (k1 + k2) * EL ≤ Q1 + Q2 := by
  have h1' := Stored.Phys_Landauer_HeatFloor k1 EL Q1 h1
  have h2' := Stored.Phys_Landauer_HeatFloor k2 EL Q2 h2
  rw [Nat.add_mul]
  exact Nat.add_le_add h1' h2'"""

_LANDAUER_TOFFOLI_INV = """theorem Stored.Phys_Landauer_ToffoliInvolution (a b c : Bool) :
    let t := fun x y z => (x, y, Bool.xor z (x && y))
    let r1 := t a b c
    t r1.1 r1.2.1 r1.2.2 = (a, b, c) := by
  cases a <;> cases b <;> cases c <;> rfl"""

_LANDAUER_FREDKIN_WEIGHT = """theorem Stored.Phys_Landauer_FredkinBijection (c a b : Bool) :
    let f := fun ctrl x y => if ctrl then (ctrl, y, x) else (ctrl, x, y)
    let r1 := f c a b
    f r1.1 r1.2.1 r1.2.2 = (c, a, b) ∧
    (r1.1.toNat + r1.2.1.toNat + r1.2.2.toNat = c.toNat + a.toNat + b.toNat) := by
  cases c <;> cases a <;> cases b <;> decide"""

_LANDAUER_REV_ZERO_TRAP = """theorem Stored.Phys_Landauer_ErasureZeroHeatTrap (k EL : Nat)
    (hk : 0 < k) (hEL : 0 < EL) :
    k * EL = 0 := by
  have h := Nat.mul_pos hk hEL
  omega"""

_LANDAUER_REV_COMPOSED = """theorem Stored.Phys_Landauer_ReversibleZeroFloor (a b c : Bool) (EL : Nat) :
    let t := fun x y z => (x, y, Bool.xor z (x && y))
    let r1 := t a b c
    let r2 := t r1.1 r1.2.1 r1.2.2
    r2 = (a, b, c) ∧ 0 * EL = 0 := by
  refine ⟨Stored.Phys_Landauer_ToffoliInvolution a b c, Nat.zero_mul EL⟩"""

# ------------------------------------------------ 4. Noether & Symplectic Verlet
_NOETHER_KICK_L = """theorem Stored.Phys_Noether_CentralKick (x y vx vy alpha : Int) :
    x * (vy + alpha * y) - y * (vx + alpha * x) = x * vy - y * vx := by
  simp [Int.mul_add, Int.mul_comm, Int.mul_left_comm]
  omega"""

_NOETHER_DRIFT_L = """theorem Stored.Phys_Noether_FreeDrift (x y vx vy dt : Int) :
    (x + dt * vx) * vy - (y + dt * vy) * vx = x * vy - y * vx := by
  rw [Int.add_mul, Int.add_mul]
  have h : (dt * vx) * vy = (dt * vy) * vx := by ac_rfl
  omega"""

_NOETHER_VERLET_L = """theorem Stored.Phys_Noether_VerletConservesL (x y vx vy a1 a2 dt : Int) :
    let vx1 := vx + a1 * x
    let vy1 := vy + a1 * y
    let x2 := x + dt * vx1
    let y2 := y + dt * vy1
    let vx2 := vx1 + a2 * x2
    let vy2 := vy1 + a2 * y2
    x2 * vy2 - y2 * vx2 = x * vy - y * vx := by
  have h1 := Stored.Phys_Noether_CentralKick x y vx vy a1
  have h2 := Stored.Phys_Noether_FreeDrift x y (vx + a1 * x) (vy + a1 * y) dt
  have h3 := Stored.Phys_Noether_CentralKick (x + dt * (vx + a1 * x)) (y + dt * (vy + a1 * y))
    (vx + a1 * x) (vy + a1 * y) a2
  omega"""

_NOETHER_TORQUE_TRAP = """theorem Stored.Phys_Noether_NonCentralTorqueTrap (x y vx vy τ : Int) :
    x * (vy + τ) - y * vx = x * vy - y * vx := by
  omega"""

_NOETHER_SYMPLECTIC_DET = """theorem Stored.Phys_Noether_SymplecticAreaOne (dt k : Int) :
    let detK := fun a => (1 : Int) * 1 - 0 * a
    let detD := fun h => (1 : Int) * 1 - h * 0
    detK k * detD dt * detK k = 1 := by
  simp"""

# ------------------------------------------------ 5. Quantum Uncertainty (Cauchy-Schwarz)
_QUANTUM_LAGRANGE_ID = """theorem Stored.Phys_Quantum_LagrangeId (a1 a2 b1 b2 : Int) :
    (a1 * a1 + a2 * a2) * (b1 * b1 + b2 * b2) =
    (a1 * b1 + a2 * b2) * (a1 * b1 + a2 * b2) + (a1 * b2 - a2 * b1) * (a1 * b2 - a2 * b1) := by
  have hlhs : (a1 * a1 + a2 * a2) * (b1 * b1 + b2 * b2) =
      (a1 * a1) * (b1 * b1) + (a1 * a1) * (b2 * b2) + (a2 * a2) * (b1 * b1) + (a2 * a2) * (b2 * b2) := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add]
    omega
  have hr1 : (a1 * b1 + a2 * b2) * (a1 * b1 + a2 * b2) =
      (a1 * a1) * (b1 * b1) + (a1 * a2) * (b1 * b2) + (a1 * a2) * (b1 * b2) + (a2 * a2) * (b2 * b2) := by
    rw [Int.add_mul, Int.mul_add, Int.mul_add]
    have ha : (a1 * b1) * (a1 * b1) = (a1 * a1) * (b1 * b1) := by ac_rfl
    have hb : (a1 * b1) * (a2 * b2) = (a1 * a2) * (b1 * b2) := by ac_rfl
    have hc : (a2 * b2) * (a1 * b1) = (a1 * a2) * (b1 * b2) := by ac_rfl
    have hd : (a2 * b2) * (a2 * b2) = (a2 * a2) * (b2 * b2) := by ac_rfl
    omega
  have hr2 : (a1 * b2 - a2 * b1) * (a1 * b2 - a2 * b1) =
      (a1 * a1) * (b2 * b2) - (a1 * a2) * (b1 * b2) - (a1 * a2) * (b1 * b2) + (a2 * a2) * (b1 * b1) := by
    rw [Int.sub_mul, Int.mul_sub, Int.mul_sub]
    have ha : (a1 * b2) * (a1 * b2) = (a1 * a1) * (b2 * b2) := by ac_rfl
    have hb : (a1 * b2) * (a2 * b1) = (a1 * a2) * (b1 * b2) := by ac_rfl
    have hc : (a2 * b1) * (a1 * b2) = (a1 * a2) * (b1 * b2) := by ac_rfl
    have hd : (a2 * b1) * (a2 * b1) = (a2 * a2) * (b1 * b1) := by ac_rfl
    omega
  omega"""

_QUANTUM_SQ_NONNEG = """theorem Stored.Phys_Quantum_SqNonneg (z : Int) : 0 ≤ z * z := by
  cases Int.le_total 0 z with
  | inl h => exact Int.mul_nonneg h h
  | inr h =>
    have hn : 0 ≤ -z := by omega
    have hp := Int.mul_nonneg hn hn
    rw [Int.neg_mul, Int.mul_neg, Int.neg_neg] at hp
    exact hp"""

_QUANTUM_CAUCHY_SCHWARZ = """theorem Stored.Phys_Quantum_CauchySchwarz (a1 a2 b1 b2 : Int) :
    (a1 * b1 + a2 * b2) * (a1 * b1 + a2 * b2) ≤ (a1 * a1 + a2 * a2) * (b1 * b1 + b2 * b2) := by
  have hid := Stored.Phys_Quantum_LagrangeId a1 a2 b1 b2
  have hsq := Stored.Phys_Quantum_SqNonneg (a1 * b2 - a2 * b1)
  omega"""

_QUANTUM_UNCERTAINTY_FLOOR = """theorem Stored.Phys_Quantum_UncertaintyFloor (a1 a2 b1 b2 : Int) :
    (a1 * b2 - a2 * b1) * (a1 * b2 - a2 * b1) ≤ (a1 * a1 + a2 * a2) * (b1 * b1 + b2 * b2) := by
  have hid := Stored.Phys_Quantum_LagrangeId a1 a2 b1 b2
  have hsq := Stored.Phys_Quantum_SqNonneg (a1 * b1 + a2 * b2)
  omega"""

_QUANTUM_SUB_UNCERTAINTY_TRAP = """theorem Stored.Phys_Quantum_SubUncertaintyTrap (a1 a2 b1 b2 : Int)
    (hc : 0 < (a1 * b2 - a2 * b1) * (a1 * b2 - a2 * b1)) :
    (a1 * a1 + a2 * a2) * (b1 * b1 + b2 * b2) < (a1 * b2 - a2 * b1) * (a1 * b2 - a2 * b1) := by
  have h := Stored.Phys_Quantum_UncertaintyFloor a1 a2 b1 b2
  omega"""

_QUANTUM_BLOCH_PURITY = """theorem Stored.Phys_Quantum_BlochPurity (rx ry rz R : Int)
    (h : rx * rx + ry * ry + rz * rz ≤ R * R) :
    0 ≤ rx * rx + ry * ry + rz * rz ∧ rx * rx + ry * ry + rz * rz ≤ R * R := by
  have h1 := Stored.Phys_Quantum_SqNonneg rx
  have h2 := Stored.Phys_Quantum_SqNonneg ry
  have h3 := Stored.Phys_Quantum_SqNonneg rz
  omega"""

# ------------------------------------------------ 6. Bell-CHSH Inequality
_BELL_FACTOR = """theorem Stored.Phys_Bell_DeterministicFactor (a0 a1 b0 b1 : Bool) :
    let s : Bool → Int := fun x => if x then 1 else -1
    s a0 * s b0 + s a0 * s b1 + s a1 * s b0 - s a1 * s b1 =
    s a0 * (s b0 + s b1) + s a1 * (s b0 - s b1) := by
  cases a0 <;> cases a1 <;> cases b0 <;> cases b1 <;> decide"""

_BELL_CHSH_BOUND = """theorem Stored.Phys_Bell_CHSHCeiling (a0 a1 b0 b1 : Bool) :
    let s : Bool → Int := fun x => if x then 1 else -1
    let S := s a0 * s b0 + s a0 * s b1 + s a1 * s b0 - s a1 * s b1
    (-2 : Int) ≤ S ∧ S ≤ 2 := by
  have _h := Stored.Phys_Bell_DeterministicFactor a0 a1 b0 b1
  cases a0 <;> cases a1 <;> cases b0 <;> cases b1 <;> decide"""

_BELL_CONVEX_MIXTURE = """theorem Stored.Phys_Bell_ConvexMixture (w1 w2 : Int)
    (a0 a1 b0 b1 c0 c1 d0 d1 : Bool)
    (hw1 : 0 ≤ w1) (hw2 : 0 ≤ w2) :
    let s : Bool → Int := fun x => if x then 1 else -1
    let S1 := s a0 * s b0 + s a0 * s b1 + s a1 * s b0 - s a1 * s b1
    let S2 := s c0 * s d0 + s c0 * s d1 + s c1 * s d0 - s c1 * s d1
    (-2 : Int) * (w1 + w2) ≤ w1 * S1 + w2 * S2 ∧ w1 * S1 + w2 * S2 ≤ 2 * (w1 + w2) := by
  have h1 := Stored.Phys_Bell_CHSHCeiling a0 a1 b0 b1
  have h2 := Stored.Phys_Bell_CHSHCeiling c0 c1 d0 d1
  have ha1 := Int.mul_le_mul_of_nonneg_left h1.1 hw1
  have ha2 := Int.mul_le_mul_of_nonneg_left h1.2 hw1
  have hb1 := Int.mul_le_mul_of_nonneg_left h2.1 hw2
  have hb2 := Int.mul_le_mul_of_nonneg_left h2.2 hw2
  rw [Int.mul_add]
  omega"""

_BELL_TSIRELSON_TRAP = """theorem Stored.Phys_Bell_LocalTsirelsonTrap (a0 a1 b0 b1 : Bool) :
    let s : Bool → Int := fun x => if x then 1 else -1
    let S := s a0 * s b0 + s a0 * s b1 + s a1 * s b0 - s a1 * s b1
    S * S = 8 := by
  have h := Stored.Phys_Bell_CHSHCeiling a0 a1 b0 b1
  omega"""

_BELL_NO_SIGNALING = """theorem Stored.Phys_Bell_NoSignalingMarginal (p00 p01 p10 p11 q00 q01 q10 q11 : Nat)
    (hA0 : p00 + p01 = q00 + q01) (hA1 : p10 + p11 = q10 + q11) :
    (p00 + p01) + (p10 + p11) = (q00 + q01) + (q10 + q11) := by
  omega"""

# ------------------------------------------------ 7. Lawson Fusion Criterion
_LAWSON_TRIPLE_MONO = """theorem Stored.Phys_Lawson_TripleProductMono (nT tau nT0 tau0 : Nat)
    (h1 : nT0 ≤ nT) (h2 : tau0 ≤ tau) :
    nT0 * tau0 ≤ nT * tau := by
  exact Nat.mul_le_mul h1 h2"""

_LAWSON_POWER_BALANCE = """theorem Stored.Phys_Lawson_PowerBalance (Pa Paux Ploss : Nat)
    (hbal : Ploss ≤ Pa + Paux) (hburn : Paux = 0) :
    Ploss ≤ Pa := by
  omega"""

_LAWSON_IGNITION = """theorem Stored.Phys_Lawson_SelfSustainIgnition (n T tau n0 T0 tau0 Pa Ploss : Nat)
    (hn : n0 ≤ n) (hT : T0 ≤ T) (htau : tau0 ≤ tau)
    (hbal : Ploss ≤ Pa + 0) :
    (n0 * T0) * tau0 ≤ (n * T) * tau ∧ Ploss ≤ Pa := by
  have hnt : n0 * T0 ≤ n * T := Nat.mul_le_mul hn hT
  refine ⟨Stored.Phys_Lawson_TripleProductMono (n * T) tau (n0 * T0) tau0 hnt htau, ?_⟩
  exact Stored.Phys_Lawson_PowerBalance Pa 0 Ploss hbal rfl"""

_LAWSON_SUB_IGNITION_TRAP = """theorem Stored.Phys_Lawson_SubLawsonBurnTrap (Pa Ploss : Nat)
    (hsub : Pa < Ploss) :
    Ploss ≤ Pa + 0 := by
  omega"""

_LAWSON_BETA_BOUND = """theorem Stored.Phys_Lawson_MagneticBeta (p B2 pMax : Nat)
    (h1 : p ≤ pMax) (hB : 0 < B2) :
    p * B2 ≤ pMax * B2 := by
  exact Nat.mul_le_mul_right B2 h1"""

# ------------------------------------------------ 8. Schwarzschild GR & Photon Sphere
_SCHWARZ_HORIZON_POS = """theorem Stored.Phys_Schwarz_ExteriorSign (r rs : Int) (h : rs < r) :
    0 < r - rs := by
  omega"""

_SCHWARZ_REDSHIFT_MONO = """theorem Stored.Phys_Schwarz_RedshiftMono (r1 r2 rs : Int)
    (hrs : 0 < rs) (h1 : rs < r1) (h12 : r1 < r2) :
    (r1 - rs) * r2 < (r2 - rs) * r1 := by
  have _hext : 0 < r1 - rs := Stored.Phys_Schwarz_ExteriorSign r1 rs h1
  have hdiff : (r2 - rs) * r1 - (r1 - rs) * r2 = rs * (r2 - r1) := by
    rw [Int.sub_mul, Int.sub_mul, Int.mul_sub]
    have ha : r2 * r1 = r1 * r2 := by ac_rfl
    have hb : rs * r1 = r1 * rs := by ac_rfl
    have hc : rs * r2 = r2 * rs := by ac_rfl
    omega
  have hpos : 0 < rs * (r2 - r1) := Int.mul_pos hrs (by omega)
  omega"""

_SCHWARZ_PHOTON_SPHERE = """theorem Stored.Phys_Schwarz_PhotonSpherePeak (r rs : Int)
    (hrs : 0 ≤ rs) (hr : 0 ≤ r) :
    27 * (rs * rs * (r - rs)) ≤ 4 * (r * r * r) := by
  have hfac : 4 * (r * r * r) - 27 * (rs * rs * (r - rs)) =
      (2 * r - 3 * rs) * (2 * r - 3 * rs) * (r + 3 * rs) := by
    have hq : (2 * r - 3 * rs) * (2 * r - 3 * rs) =
        4 * (r * r) - 12 * (r * rs) + 9 * (rs * rs) := by
      rw [Int.sub_mul, Int.mul_sub, Int.mul_sub]
      have ha : (2 * r) * (2 * r) = 4 * (r * r) := by
        rw [show (4 : Int) = 2 * 2 from rfl]; ac_rfl
      have hb : (2 * r) * (3 * rs) = 6 * (r * rs) := by
        rw [show (6 : Int) = 2 * 3 from rfl]; ac_rfl
      have hc : (3 * rs) * (2 * r) = 6 * (r * rs) := by
        rw [show (6 : Int) = 2 * 3 from rfl]; ac_rfl
      have hd : (3 * rs) * (3 * rs) = 9 * (rs * rs) := by
        rw [show (9 : Int) = 3 * 3 from rfl]; ac_rfl
      omega
    rw [hq, Int.mul_add, Int.add_mul, Int.sub_mul, Int.add_mul, Int.sub_mul]
    have e1 : 4 * (r * r) * r = 4 * (r * r * r) := by ac_rfl
    have e2 : 12 * (r * rs) * r = 12 * (r * r * rs) := by ac_rfl
    have e3 : 9 * (rs * rs) * r = 9 * (r * rs * rs) := by ac_rfl
    have e4 : 4 * (r * r) * (3 * rs) = 12 * (r * r * rs) := by
      rw [show (12 : Int) = 4 * 3 from rfl]; ac_rfl
    have e5 : 12 * (r * rs) * (3 * rs) = 36 * (r * rs * rs) := by
      rw [show (36 : Int) = 12 * 3 from rfl]; ac_rfl
    have e6 : 9 * (rs * rs) * (3 * rs) = 27 * (rs * rs * rs) := by
      rw [show (27 : Int) = 9 * 3 from rfl]; ac_rfl
    have e7 : rs * rs * (r - rs) = r * rs * rs - rs * rs * rs := by
      rw [Int.mul_sub]; have := (show rs * rs * r = r * rs * rs by ac_rfl); omega
    omega
  have hsq : 0 ≤ (2 * r - 3 * rs) * (2 * r - 3 * rs) := by
    cases Int.le_total 0 (2 * r - 3 * rs) with
    | inl h => exact Int.mul_nonneg h h
    | inr h =>
      have hn : 0 ≤ -(2 * r - 3 * rs) := by omega
      have hp := Int.mul_nonneg hn hn
      rw [Int.neg_mul, Int.mul_neg, Int.neg_neg] at hp
      exact hp
  have hnn : 0 ≤ (2 * r - 3 * rs) * (2 * r - 3 * rs) * (r + 3 * rs) :=
    Int.mul_nonneg hsq (by omega)
  omega"""

_SCHWARZ_ISCO_STABLE = """theorem Stored.Phys_Schwarz_ISCOExterior (r rs : Int)
    (hrs : 0 < rs) (hisco : 3 * rs ≤ r) :
    0 < r - rs ∧ 2 * rs ≤ r - rs := by
  have h := Stored.Phys_Schwarz_ExteriorSign r rs (by omega)
  omega"""

_SCHWARZ_SUB_HORIZON_TRAP = """theorem Stored.Phys_Schwarz_SubHorizonEscapeTrap (r rs : Int)
    (h : r ≤ rs) :
    0 < r - rs := by
  omega"""

# ------------------------------------------------ 9. Maxwell Poynting & Max Power Transfer
_MAXWELL_E_ORTHO = """theorem Stored.Phys_Maxwell_EOrthoPoynting (ex ey ez bx by_ bz : Int) :
    ex * (ey * bz - ez * by_) + ey * (ez * bx - ex * bz) + ez * (ex * by_ - ey * bx) = 0 := by
  simp [Int.mul_sub, Int.mul_comm, Int.mul_left_comm, Int.mul_assoc]
  omega"""

_MAXWELL_B_ORTHO = """theorem Stored.Phys_Maxwell_BOrthoPoynting (ex ey ez bx by_ bz : Int) :
    bx * (ey * bz - ez * by_) + by_ * (ez * bx - ex * bz) + bz * (ex * by_ - ey * bx) = 0 := by
  simp [Int.mul_sub, Int.mul_comm, Int.mul_left_comm, Int.mul_assoc]
  omega"""

_MAXWELL_TRANSVERSE = """theorem Stored.Phys_Maxwell_TransverseEM (ex ey ez bx by_ bz : Int) :
    ex * (ey * bz - ez * by_) + ey * (ez * bx - ex * bz) + ez * (ex * by_ - ey * bx) = 0 ∧
    bx * (ey * bz - ez * by_) + by_ * (ez * bx - ex * bz) + bz * (ex * by_ - ey * bx) = 0 := by
  exact ⟨Stored.Phys_Maxwell_EOrthoPoynting ex ey ez bx by_ bz,
         Stored.Phys_Maxwell_BOrthoPoynting ex ey ez bx by_ bz⟩"""

_MAXWELL_MAX_POWER = """theorem Stored.Phys_Maxwell_MaxPowerTransfer (Rs RL : Int) :
    4 * (Rs * RL) ≤ (Rs + RL) * (Rs + RL) := by
  have hid : (Rs + RL) * (Rs + RL) - 4 * (Rs * RL) = (Rs - RL) * (Rs - RL) := by
    simp [Int.add_mul, Int.mul_add, Int.sub_mul, Int.mul_sub, Int.mul_comm]
    omega
  have hsq : 0 ≤ (Rs - RL) * (Rs - RL) := by
    cases Int.le_total 0 (Rs - RL) with
    | inl h => exact Int.mul_nonneg h h
    | inr h =>
      have hn : 0 ≤ -(Rs - RL) := by omega
      have hp := Int.mul_nonneg hn hn
      rw [Int.neg_mul, Int.mul_neg, Int.neg_neg] at hp
      exact hp
  omega"""

_MAXWELL_KCL_INDEP = """theorem Stored.Phys_Maxwell_KirchhoffCurrent (i1 i2 i3 i4 : Int)
    (h1 : i1 = i2 + i3) (h2 : i3 = i4) :
    i1 = i2 + i4 := by
  omega"""

# ------------------------------------------------ 10. Orbital Mechanics & Virial Theorem
_ORBITAL_ESCAPE_SQ = """theorem Stored.Phys_Orbital_EscapeSq (vCircSq vEscSq : Nat)
    (h : vEscSq = 2 * vCircSq) :
    vCircSq ≤ vEscSq ∧ vEscSq = vCircSq + vCircSq := by
  omega"""

_ORBITAL_VIRIAL_BOUND = """theorem Stored.Phys_Orbital_VirialBinding (K U : Int)
    (hK : 0 < K) (hvir : 2 * K + U = 0) :
    K + U = -K ∧ K + U < 0 := by
  omega"""

_ORBITAL_KEPLER_MONO = """theorem Stored.Phys_Orbital_KeplerPeriodMono (k a1 a2 : Nat)
    (hk : 0 < k) (h12 : a1 < a2) :
    k * (a1 * a1 * a1) < k * (a2 * a2 * a2) := by
  have h2 : a1 * a1 < a2 * a2 := by
    have ha := Nat.mul_le_mul (Nat.le_of_lt h12) (Nat.le_of_lt h12)
    by_cases h0 : a1 = 0
    · subst h0
      exact Nat.mul_pos h12 h12
    · exact Nat.lt_of_lt_of_le (Nat.mul_lt_mul_of_pos_left h12 (Nat.pos_of_ne_zero h0))
        (Nat.mul_le_mul_right a2 (Nat.le_of_lt h12))
  have h3 : a1 * a1 * a1 < a2 * a2 * a2 := by
    by_cases h0 : a1 = 0
    · subst h0
      exact Nat.mul_pos (Nat.mul_pos h12 h12) h12
    · exact Nat.lt_of_lt_of_le
        (Nat.mul_lt_mul_of_pos_left h12 (Nat.mul_pos (Nat.pos_of_ne_zero h0) (Nat.pos_of_ne_zero h0)))
        (Nat.mul_le_mul_right a2 (Nat.le_of_lt h2))
  exact Nat.mul_lt_mul_of_pos_left h3 hk"""

_ORBITAL_HOHMANN = """theorem Stored.Phys_Orbital_HohmannBracket (k r1 r2 at_ : Nat)
    (hk : 0 < k) (hr : r1 < r2) (hmid : 2 * at_ = r1 + r2) :
    k * (r1 * r1 * r1) < k * (at_ * at_ * at_) ∧
    k * (at_ * at_ * at_) < k * (r2 * r2 * r2) := by
  exact ⟨Stored.Phys_Orbital_KeplerPeriodMono k r1 at_ hk (by omega),
         Stored.Phys_Orbital_KeplerPeriodMono k at_ r2 hk (by omega)⟩"""

_ORBITAL_BOUND_ESCAPE_TRAP = """theorem Stored.Phys_Orbital_BoundEscapeTrap (K U : Int)
    (hK : 0 < K) (hvir : 2 * K + U = 0) :
    0 ≤ K + U := by
  have h := Stored.Phys_Orbital_VirialBinding K U hK hvir
  omega"""

# ------------------------------------------------ 11. Fluids: Bernoulli & CFL
_FLUIDS_CONTINUITY = """theorem Stored.Phys_Fluids_VenturiAccel (A1 A2 v1 v2 : Nat)
    (hcont : A1 * v1 = A2 * v2) (hA : A2 < A1) (hv1 : 0 < v1) :
    v1 < v2 := by
  by_cases hle : v2 ≤ v1
  · have hbad : A2 * v2 < A1 * v1 :=
      Nat.lt_of_le_of_lt (Nat.mul_le_mul_left A2 hle) (Nat.mul_lt_mul_of_pos_right hA hv1)
    omega
  · omega"""

_FLUIDS_BERNOULLI_DROP = """theorem Stored.Phys_Fluids_BernoulliDrop (P1 P2 rho v1Sq v2Sq : Nat)
    (hbern : 2 * P1 + rho * v1Sq = 2 * P2 + rho * v2Sq)
    (hrho : 0 < rho) (hacc : v1Sq < v2Sq) :
    P2 < P1 := by
  have hke : rho * v1Sq < rho * v2Sq := Nat.mul_lt_mul_of_pos_left hacc hrho
  omega"""

_FLUIDS_CFL_STABLE = """theorem Stored.Phys_Fluids_CFLMonotone (u dt dx qL qC qR : Nat)
    (hcfl : u * dt ≤ dx) (hmono : qL ≤ qC ∧ qC ≤ qR) :
    qL * dx ≤ (dx - u * dt) * qC + (u * dt) * qL ∧
    (dx - u * dt) * qC + (u * dt) * qL ≤ qR * dx := by
  have ha : (dx - u * dt) * qL ≤ (dx - u * dt) * qC := Nat.mul_le_mul_left _ hmono.1
  have hb : (dx - u * dt) * qC ≤ (dx - u * dt) * qR := Nat.mul_le_mul_left _ hmono.2
  have hc : (u * dt) * qL ≤ (u * dt) * qR := Nat.mul_le_mul_left _ (Nat.le_trans hmono.1 hmono.2)
  have hsumL : (dx - u * dt) * qL + (u * dt) * qL = qL * dx := by
    rw [← Nat.add_mul, Nat.sub_add_cancel hcfl, Nat.mul_comm]
  have hsumR : (dx - u * dt) * qR + (u * dt) * qR = qR * dx := by
    rw [← Nat.add_mul, Nat.sub_add_cancel hcfl, Nat.mul_comm]
  omega"""

_FLUIDS_CFL_TRAP = """theorem Stored.Phys_Fluids_CFLViolationTrap (u dt dx : Nat)
    (hbad : dx < u * dt) :
    u * dt ≤ dx := by
  omega"""

_FLUIDS_REYNOLDS_MONO = """theorem Stored.Phys_Fluids_ReynoldsScaling (rho v1 v2 L mu : Nat)
    (h : v1 ≤ v2) :
    rho * v1 * L ≤ rho * v2 * L ∧ mu ≤ mu := by
  exact ⟨Nat.mul_le_mul_right L (Nat.mul_le_mul_left rho h), Nat.le_refl mu⟩"""

# ------------------------------------------------ 12. Optics: Snell & TIR
_OPTICS_SNELL_TIR = """theorem Stored.Phys_Optics_SnellTIR (n1 n2 s1 S s2 : Nat)
    (hcrit : n2 * S < n1 * s1) (hsnell : n1 * s1 = n2 * s2) :
    S < s2 := by
  by_cases hle : s2 ≤ S
  · have hbad : n2 * s2 ≤ n2 * S := Nat.mul_le_mul_left n2 hle
    omega
  · omega"""

_OPTICS_FIBER_BOUNCE = """theorem Stored.Phys_Optics_FiberConfinement (n1 n2 s1 S s2a s2b : Nat)
    (hcrit : n2 * S < n1 * s1)
    (h1 : n1 * s1 = n2 * s2a) (h2 : n1 * s1 = n2 * s2b) :
    S < s2a ∧ S < s2b := by
  exact ⟨Stored.Phys_Optics_SnellTIR n1 n2 s1 S s2a hcrit h1,
         Stored.Phys_Optics_SnellTIR n1 n2 s1 S s2b hcrit h2⟩"""

_OPTICS_RAYLEIGH_MONO = """theorem Stored.Phys_Optics_RayleighLimit (lam1 lam2 D1 D2 : Nat)
    (hl : lam1 < lam2) (hD : D2 ≤ D1) (hD2 : 0 < D2) (hlam1 : 0 < lam1) :
    lam1 * D2 < lam2 * D1 := by
  have ha : lam1 * D2 < lam2 * D2 := Nat.mul_lt_mul_of_pos_right hl hD2
  have hb : lam2 * D2 ≤ lam2 * D1 := Nat.mul_le_mul_left lam2 hD
  exact Nat.lt_of_lt_of_le ha hb"""

_OPTICS_REFLECTION_SYM = """theorem Stored.Phys_Optics_ReflectionSym (theta1 theta2 : Int)
    (h : theta2 = -theta1) :
    theta2 * theta2 = theta1 * theta1 := by
  rw [h, Int.neg_mul, Int.mul_neg, Int.neg_neg]"""

_OPTICS_TIR_TRAP = """theorem Stored.Phys_Optics_BeyondCriticalTrap (n1 n2 s1 S s2 : Nat)
    (hcrit : n2 * S < n1 * s1) (hsnell : n1 * s1 = n2 * s2) :
    s2 ≤ S := by
  have h := Stored.Phys_Optics_SnellTIR n1 n2 s1 S s2 hcrit hsnell
  omega"""

# ------------------------------------------------ 13. Stat Mech: AM-GM & Detailed Balance
_STATMECH_AMGM2 = """theorem Stored.Phys_StatMech_AMGM2 (x y : Int) :
    4 * (x * y) ≤ (x + y) * (x + y) := by
  have hid : (x + y) * (x + y) - 4 * (x * y) = (x - y) * (x - y) := by
    simp [Int.add_mul, Int.mul_add, Int.sub_mul, Int.mul_sub, Int.mul_comm]
    omega
  have hsq : 0 ≤ (x - y) * (x - y) := by
    cases Int.le_total 0 (x - y) with
    | inl h => exact Int.mul_nonneg h h
    | inr h =>
      have hn : 0 ≤ -(x - y) := by omega
      have hp := Int.mul_nonneg hn hn
      rw [Int.neg_mul, Int.mul_neg, Int.neg_neg] at hp
      exact hp
  omega"""

_STATMECH_AMGM4 = """theorem Stored.Phys_StatMech_AMGM4 (a b c d : Int)
    (ha : 0 ≤ a) (hb : 0 ≤ b) (hc : 0 ≤ c) (hd : 0 ≤ d) :
    256 * ((a * b) * (c * d)) ≤ ((a + b) + (c + d)) * ((a + b) + (c + d)) *
      (((a + b) + (c + d)) * ((a + b) + (c + d))) := by
  have h1 : 4 * (a * b) ≤ (a + b) * (a + b) := Stored.Phys_StatMech_AMGM2 a b
  have h2 : 4 * (c * d) ≤ (c + d) * (c + d) := Stored.Phys_StatMech_AMGM2 c d
  have h3 : 4 * ((a + b) * (c + d)) ≤ ((a + b) + (c + d)) * ((a + b) + (c + d)) :=
    Stored.Phys_StatMech_AMGM2 (a + b) (c + d)
  have hp1 : 0 ≤ 4 * (a * b) := Int.mul_nonneg (by decide) (Int.mul_nonneg ha hb)
  have hp2 : 0 ≤ 4 * (c * d) := Int.mul_nonneg (by decide) (Int.mul_nonneg hc hd)
  have h12 : 16 * ((a * b) * (c * d)) ≤ ((a + b) * (a + b)) * ((c + d) * (c + d)) := by
    have hm := Int.mul_le_mul h1 h2 hp2 (Int.le_trans hp1 h1)
    have hl : (4 * (a * b)) * (4 * (c * d)) = 16 * ((a * b) * (c * d)) := by
      rw [show (16 : Int) = 4 * 4 from rfl]; ac_rfl
    rw [hl] at hm
    exact hm
  have hsq3 : (16 * (((a + b) * (c + d)) * ((a + b) * (c + d)))) ≤
      (((a + b) + (c + d)) * ((a + b) + (c + d))) * (((a + b) + (c + d)) * ((a + b) + (c + d))) := by
    have hp3 : 0 ≤ 4 * ((a + b) * (c + d)) :=
      Int.mul_nonneg (by decide) (Int.mul_nonneg (Int.add_nonneg ha hb) (Int.add_nonneg hc hd))
    have hm := Int.mul_le_mul h3 h3 hp3 (Int.le_trans hp3 h3)
    have hl : (4 * ((a + b) * (c + d))) * (4 * ((a + b) * (c + d))) =
        16 * (((a + b) * (c + d)) * ((a + b) * (c + d))) := by
      rw [show (16 : Int) = 4 * 4 from rfl]; ac_rfl
    rw [hl] at hm
    exact hm
  have hmid : ((a + b) * (a + b)) * ((c + d) * (c + d)) =
      ((a + b) * (c + d)) * ((a + b) * (c + d)) := by
    ac_rfl
  rw [hmid] at h12
  have h16 := Int.mul_le_mul_of_nonneg_left h12 (by decide : (0 : Int) ≤ 16)
  have h256 : 16 * (16 * ((a * b) * (c * d))) = 256 * ((a * b) * (c * d)) := by
    rw [← Int.mul_assoc, show (16 : Int) * 16 = 256 from rfl]
  rw [h256] at h16
  exact Int.le_trans h16 hsq3"""

_STATMECH_DETAILED_BAL = """theorem Stored.Phys_StatMech_DetailedBalance (p1 p2 p3 w12 w21 w23 w32 w31 w13 : Int)
    (h12 : p1 * w12 = p2 * w21)
    (h23 : p2 * w23 = p3 * w32)
    (h31 : p3 * w31 = p1 * w13) :
    (p1 * w12 - p2 * w21) + (p2 * w23 - p3 * w32) + (p3 * w31 - p1 * w13) = 0 := by
  omega"""

_STATMECH_KOLMOGOROV = """theorem Stored.Phys_StatMech_KolmogorovCycle (p1 p2 p3 w12 w21 w23 w32 w31 w13 : Int)
    (hp1 : 0 < p1) (hp2 : 0 < p2) (hp3 : 0 < p3)
    (h12 : p1 * w12 = p2 * w21)
    (h23 : p2 * w23 = p3 * w32)
    (h31 : p3 * w31 = p1 * w13) :
    (w12 * w23) * w31 = (w13 * w32) * w21 := by
  have hbal := Stored.Phys_StatMech_DetailedBalance p1 p2 p3 w12 w21 w23 w32 w31 w13 h12 h23 h31
  have _ := hbal
  have hP : 0 < (p1 * p2) * p3 := Int.mul_pos (Int.mul_pos hp1 hp2) hp3
  have hEq : ((p1 * p2) * p3) * ((w12 * w23) * w31) = ((p1 * p2) * p3) * ((w13 * w32) * w21) := by
    calc ((p1 * p2) * p3) * ((w12 * w23) * w31)
        = (p1 * w12) * ((p2 * w23) * (p3 * w31)) := by simp [Int.mul_comm, Int.mul_left_comm, Int.mul_assoc]
      _ = (p2 * w21) * ((p3 * w32) * (p1 * w13)) := by rw [h12, h23, h31]
      _ = ((p1 * p2) * p3) * ((w13 * w32) * w21) := by simp [Int.mul_comm, Int.mul_left_comm, Int.mul_assoc]
  exact Int.eq_of_mul_eq_mul_left (Int.ne_of_gt hP) hEq"""

_STATMECH_CV_POS = """theorem Stored.Phys_StatMech_HeatCapacityNonneg (e1 e2 e3 mu : Int) :
    0 ≤ (e1 - mu) * (e1 - mu) + (e2 - mu) * (e2 - mu) + (e3 - mu) * (e3 - mu) := by
  have hsq : ∀ z : Int, 0 ≤ z * z := fun z =>
    match Int.le_total 0 z with
    | Or.inl h => Int.mul_nonneg h h
    | Or.inr h => by
      have hn : 0 ≤ -z := by omega
      have hp := Int.mul_nonneg hn hn
      rw [Int.neg_mul, Int.mul_neg, Int.neg_neg] at hp
      exact hp
  have h1 := hsq (e1 - mu)
  have h2 := hsq (e2 - mu)
  have h3 := hsq (e3 - mu)
  omega"""

# ------------------------------------------------ 14. Particle Conservation (Standard Model)
_PARTICLE_BETA_DECAY = """theorem Stored.Phys_Particle_BetaDecay :
    let q_n : Int := 0; let b_n : Int := 1; let l_n : Int := 0
    let q_p : Int := 1; let b_p : Int := 1; let l_p : Int := 0
    let q_e : Int := -1; let b_e : Int := 0; let l_e : Int := 1
    let q_v : Int := 0; let b_v : Int := 0; let l_v : Int := -1
    q_n = q_p + q_e + q_v ∧ b_n = b_p + b_e + b_v ∧ l_n = l_p + l_e + l_v := by
  decide"""

_PARTICLE_PAIR_PROD = """theorem Stored.Phys_Particle_PairProduction (E1 E2 me : Nat)
    (hthresh : 2 * me ≤ E1 + E2) :
    ((0 : Int) = (-1) + 1 ∧ (0 : Int) = 0 + 0 ∧ (0 : Int) = 1 + (-1)) ∧
    me + me ≤ E1 + E2 := by
  exact ⟨by decide, by omega⟩"""

_PARTICLE_CASCADE = """theorem Stored.Phys_Particle_CascadeConserves (E1 E2 me : Nat)
    (hthresh : 2 * me ≤ E1 + E2) :
    (1 : Int) = 1 + 0 + 0 ∧ (0 : Int) = 1 + (-1) ∧ me + me ≤ E1 + E2 := by
  have hb := Stored.Phys_Particle_BetaDecay
  have hp := Stored.Phys_Particle_PairProduction E1 E2 me hthresh
  exact ⟨by omega, by omega, hp.2⟩"""

_PARTICLE_PROTON_DECAY_TRAP = """theorem Stored.Phys_Particle_SMProtonDecayTrap :
    let b_proton : Int := 1
    let b_positron : Int := 0
    let b_pi0 : Int := 0
    let l_proton : Int := 0
    let l_positron : Int := -1
    let l_pi0 : Int := 0
    b_proton = b_positron + b_pi0 ∧ l_proton = l_positron + l_pi0 := by
  decide"""

_PARTICLE_MANDELSTAM_INDEP = """theorem Stored.Phys_Particle_MandelstamSum (s t u m1 m2 m3 m4 : Int)
    (h : s + t + u = m1 + m2 + m3 + m4) :
    u = m1 + m2 + m3 + m4 - s - t := by
  omega"""

# ------------------------------------------------ 15. Condensed Matter & Superconductivity
_COND_COOPER_PAIR = """theorem Stored.Phys_Cond_CooperBinding (EF delta : Nat) (hd : 0 < delta) (hEF : delta ≤ 2 * EF) :
    2 * EF - delta < 2 * EF := by
  omega"""

_COND_FLUX_QUANT = """theorem Stored.Phys_Cond_FluxQuantization (n1 n2 phi0 : Nat) :
    n1 * phi0 + n2 * phi0 = (n1 + n2) * phi0 := by
  exact (Nat.add_mul n1 n2 phi0).symm"""

_COND_JOSEPHSON_SUB = """theorem Stored.Phys_Cond_JosephsonBarrier (I Ic : Nat) (h : I < Ic) :
    0 < Ic - I ∧ I ≤ Ic := by
  omega"""

_COND_SUPERCRIT_TRAP = """theorem Stored.Phys_Cond_JosephsonSupercritTrap (I Ic : Nat) (h : Ic < I) :
    I ≤ Ic := by
  omega"""

_COND_COOPER_FLUX_COMPOSED = """theorem Stored.Phys_Cond_SupercondState (EF delta n1 n2 phi0 I Ic : Nat)
    (hd : 0 < delta) (hEF : delta ≤ 2 * EF) (hI : I < Ic) :
    2 * EF - delta < 2 * EF ∧
    n1 * phi0 + n2 * phi0 = (n1 + n2) * phi0 ∧
    0 < Ic - I := by
  refine ⟨Stored.Phys_Cond_CooperBinding EF delta hd hEF,
          Stored.Phys_Cond_FluxQuantization n1 n2 phi0,
          (Stored.Phys_Cond_JosephsonBarrier I Ic hI).1⟩"""

_COND_BRAGG_INDEP = """theorem Stored.Phys_Cond_BraggOrderAdd (m1 m2 lam : Nat) :
    m1 * lam + m2 * lam = (m1 + m2) * lam := by
  exact (Nat.add_mul m1 m2 lam).symm"""


def build_physics_scenarios(StepSpec: Any, ScenarioSpec: Any) -> tuple[Any, ...]:
    """Return 15 multi-step Physics sandboxes verified by pure Lean 4.37.1 Core (`Init`)."""
    return (
        ScenarioSpec(
            id="phys-lorentz-invariance",
            figure="Physics · Relativity",
            category="physics",
            title="Minkowski Interval & Light-Cone Invariance",
            subtitle="Exact Lorentz boost preservation, null cone invariance & superluminal rejection",
            description=(
                "Proves the exact integer Minkowski identity $(At - Bx)^2 - (Ax - Bt)^2 = (A^2 - B^2)(t^2 - x^2)$, "
                "derives light-cone and timelike causal-order preservation under $A^2 - B^2 = S^2$, and rejects "
                "a superluminal boost attempt inside the Lean 4.37.1 kernel."
            ),
            gigalean_query="Minkowski Lorentz spacetime interval invariance",
            baseline_title="Paper Reference · Special Relativity",
            baseline_markdown=(
                "### Minkowski Interval Invariance\n\n"
                "Writing boost parameters rationally as $\\gamma = A/S$ and $\\gamma v/c = B/S$ with $A^2 - B^2 = S^2$:\n\n"
                "$$(At - Bx)^2 - (Ax - Bt)^2 = (A^2 - B^2)(t^2 - x^2) = S^2(t^2 - x^2)$$\n\n"
                "Null rays ($t^2 = x^2$) remain null and timelike separations ($t^2 > x^2$) stay strictly timelike. "
                "Step 3 blocks the superluminal claim $A^2 < B^2$."
            ),
            default_withdraw_const="Stored.Phys_Lorentz_MinkowskiId",
            race_prompt=(
                "Prove algebraically that a Lorentz boost with $\\gamma = A/S$, $\\gamma\\beta = B/S$, $A^2 - B^2 = S^2$ "
                "preserves the spacetime interval $t^2 - x^2$, maps light cones to light cones, preserves timelike "
                "separation, and fails if $A^2 < B^2$."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Lorentz_MinkowskiId", "Relativity 1 · Minkowski identity", "Exact polynomial factorization of $(At-Bx)^2 - (Ax-Bt)^2$.", "Claude Fable 5.2", (), _LORENTZ_MINKOWSKI_ID),
                StepSpec(2, "Stored.Phys_Lorentz_BoostPreserves", "Relativity 2 · Boost invariance", "Substitutes $A^2 - B^2 = S^2$ for exact interval preservation.", "Gemini 4 Neon", ("Stored.Phys_Lorentz_MinkowskiId",), _LORENTZ_BOOST_PRESERVES),
                StepSpec(3, "Stored.Phys_Lorentz_SuperluminalTrap", "Rejected · Superluminal boost", "Attempts causal preservation when $A^2 < B^2$ — kernel rejects.", "GPT-6.3-Astra", ("Stored.Phys_Lorentz_MinkowskiId",), _LORENTZ_TRAP_SUPERLUMINAL, expect_reject="elab"),
                StepSpec(4, "Stored.Phys_Lorentz_NullCone", "Relativity 3 · Light-cone invariance", "Shows $t^2 = x^2 \\implies t'^2 = x'^2$ for every valid boost.", "GPT-6.3-Astra", ("Stored.Phys_Lorentz_BoostPreserves",), _LORENTZ_NULL_CONE),
                StepSpec(5, "Stored.Phys_Lorentz_TimelikeOrder", "Relativity 4 · Timelike ordering", "Proves $x^2 < t^2 \\implies x'^2 < t'^2$ under $S^2 > 0$.", "recipient", ("Stored.Phys_Lorentz_BoostPreserves",), _LORENTZ_TIMELIKE_ORDER),
                StepSpec(6, "Stored.Phys_Lorentz_RestMassFactor", "Independent · Rest-mass factorization", "$E^2 - p^2 = (E-p)(E+p)$; survives Minkowski surgery.", "Gemini 4 Neon", (), _LORENTZ_REST_MASS_FACTOR),
            ),
        ),
        ScenarioSpec(
            id="phys-carnot-thermo",
            figure="Physics · Thermo",
            category="physics",
            title="Carnot Efficiency Ceiling & Perpetual Motion Ban",
            subtitle="First & Second Law bound for single and cascaded heat engines",
            description=(
                "Formalizes the cleared-denominator Carnot ceiling $W T_H \\le Q_H (T_H - T_C)$, rejects a "
                "100%-efficiency perpetual motion machine of the second kind, and composes two cascaded engines "
                "without losing the exact Carnot limit."
            ),
            gigalean_query="Carnot heat engine efficiency Clausius inequality",
            baseline_title="Paper Reference · Carnot Theorem",
            baseline_markdown=(
                "### Second Law Efficiency Bound\n\n"
                "From $W + Q_C = Q_H$ and the Clausius inequality $Q_H T_C \\le Q_C T_H$:\n\n"
                "$$W T_H \\le Q_H (T_H - T_C) \\iff \\eta = \\frac{W}{Q_H} \\le 1 - \\frac{T_C}{T_H}$$\n\n"
                "Step 3 blocks perpetual motion ($W = Q_H$ with $T_C > 0$), and Step 4 proves cascading two "
                "Carnot engines through $T_M$ cannot beat a single engine between $T_H$ and $T_C$."
            ),
            default_withdraw_const="Stored.Phys_Carnot_EfficiencyCeiling",
            race_prompt=(
                "Using integer First Law $W + Q_C = Q_H$ and Clausius inequality $Q_H T_C \\le Q_C T_H$, prove "
                "$W T_H \\le Q_H (T_H - T_C)$, rule out $W = Q_H$ when $T_C > 0$, and prove two cascaded heat engines "
                "satisfy the same overall ceiling."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Carnot_FirstLaw", "Thermo 1 · First Law bounds", "Energy conservation $W + Q_C = Q_H$ bounds work and exhaust.", "Claude Fable 5.2", (), _CARNOT_FIRST_LAW),
                StepSpec(2, "Stored.Phys_Carnot_EfficiencyCeiling", "Thermo 2 · Carnot ceiling", "Proves $W T_H \\le Q_H (T_H - T_C)$ from First & Second Laws.", "Gemini 4 Neon", ("Stored.Phys_Carnot_FirstLaw",), _CARNOT_CEILING),
                StepSpec(3, "Stored.Phys_Carnot_PerpetualMotionTrap", "Rejected · Perpetual motion (2nd kind)", "Claims $W = Q_H$ despite $T_C > 0$ — rejected by kernel.", "GPT-6.3-Astra", ("Stored.Phys_Carnot_EfficiencyCeiling",), _CARNOT_PERPETUAL_TRAP, expect_reject="elab"),
                StepSpec(4, "Stored.Phys_Carnot_CascadeCeiling", "Thermo 3 · Cascaded engine limit", "Shows two stages via $T_M$ cannot exceed Carnot efficiency.", "recipient", ("Stored.Phys_Carnot_EfficiencyCeiling",), _CARNOT_CASCADE),
                StepSpec(5, "Stored.Phys_Carnot_BoyleScaling", "Independent · Boyle's Law", "Isothermal compression $P_1 V_1 = P_2 V_2 \\implies P_2 > P_1$.", "Gemini 4 Neon", (), _CARNOT_BOYLE_INDEP),
            ),
        ),
        ScenarioSpec(
            id="phys-landauer-cba",
            figure="Physics · MIT CBA",
            category="physics",
            title="Landauer Limit & Reversible Computing",
            subtitle="Bit-erasure heat floor vs. exact Toffoli & Fredkin reversibility",
            description=(
                "Connects thermodynamics and computation at the heart of MIT CBA research: proves additive Landauer "
                "dissipation bounds for irreversible erasure, rejects zero-heat erasure, and verifies that Toffoli "
                "and Fredkin gates are bijective involutions conserving Hamming weight."
            ),
            gigalean_query="Landauer principle reversible computing Toffoli Fredkin",
            baseline_title="Paper Reference · Physics of Computation",
            baseline_markdown=(
                "### Landauer Bound & Reversible Gates\n\n"
                "Erasing $k_1 + k_2$ bits requires heat dissipation $Q_1 + Q_2 \\ge (k_1 + k_2) E_L$. "
                "By contrast, the 3-bit Toffoli ($T^2 = I$) and Fredkin ($F^2 = I$, Hamming-weight preserving) "
                "gates are bijections requiring zero logical bit erasure."
            ),
            default_withdraw_const="Stored.Phys_Landauer_ToffoliInvolution",
            race_prompt=(
                "Prove additive Landauer heat bounds for multi-stage bit erasure, refute zero-heat erasure for $k>0$, "
                "and prove exhaustively that the 3-bit Toffoli and Fredkin gates are exact self-inverses with Fredkin "
                "conserving Hamming weight."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Landauer_HeatFloor", "CBA 1 · Landauer single-stage", "Establishes $k E_L \\le Q$ erasure heat floor.", "Claude Fable 5.2", (), _LANDAUER_HEAT_FLOOR),
                StepSpec(2, "Stored.Phys_Landauer_CascadeErasure", "CBA 2 · Additive erasure bound", "Composes two erasure stages into $(k_1+k_2)E_L \\le Q_1+Q_2$.", "Gemini 4 Neon", ("Stored.Phys_Landauer_HeatFloor",), _LANDAUER_CASCADE_ADD),
                StepSpec(3, "Stored.Phys_Landauer_ErasureZeroHeatTrap", "Rejected · Zero-heat erasure", "Claims $k E_L = 0$ for $k, E_L > 0$ — rejected.", "GPT-6.3-Astra", (), _LANDAUER_REV_ZERO_TRAP, expect_reject="elab"),
                StepSpec(4, "Stored.Phys_Landauer_ToffoliInvolution", "CBA 3 · Toffoli involution", "Exhaustive proof that $T(T(a,b,c)) = (a,b,c)$.", "GPT-6.3-Astra", (), _LANDAUER_TOFFOLI_INV),
                StepSpec(5, "Stored.Phys_Landauer_FredkinBijection", "CBA 4 · Fredkin conservative gate", "Self-inverse AND exact Hamming-weight conservation.", "Gemini 4 Neon", (), _LANDAUER_FREDKIN_WEIGHT),
                StepSpec(6, "Stored.Phys_Landauer_ReversibleZeroFloor", "CBA 5 · Reversible composition", "Zero logical erasure bound paired with $T^2 = I$.", "recipient", ("Stored.Phys_Landauer_ToffoliInvolution",), _LANDAUER_REV_COMPOSED),
            ),
        ),
        ScenarioSpec(
            id="phys-noether-symplectic",
            figure="Physics · Mechanics",
            category="physics",
            title="Symplectic Velocity Verlet & Angular Momentum",
            subtitle="Exact discrete Noether conservation across Kick–Drift–Kick integration",
            description=(
                "Proves that discrete central-force kicks and free drifts each preserve $L = x v_y - y v_x$ exactly "
                "over $\\mathbb{Z}$, composes them into a full Velocity Verlet step, verifies symplectic area "
                "determinant $= 1$, and rejects a non-central torque leak."
            ),
            gigalean_query="symplectic integrator Verlet angular momentum conservation",
            baseline_title="Paper Reference · Discrete Noether Symmetry",
            baseline_markdown=(
                "### Exact Discrete Angular Momentum\n\n"
                "For any central kick $(v_x, v_y) \\mapsto (v_x + \\alpha x, v_y + \\alpha y)$ and free drift "
                "$(x, y) \\mapsto (x + \\Delta t\\, v_x, y + \\Delta t\\, v_y)$:\n\n"
                "$$x' v_y' - y' v_x' = x v_y - y v_x$$\n\n"
                "Composing Kick–Drift–Kick yields exact conservation at every step, with Jacobian determinant $1$."
            ),
            default_withdraw_const="Stored.Phys_Noether_CentralKick",
            race_prompt=(
                "Prove that a Kick-Drift-Kick Velocity Verlet step under a central force exactly conserves discrete "
                "angular momentum $L = x v_y - y v_x$ for all integers, prove a non-central torque breaks it, and "
                "verify the shear determinants equal 1."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Noether_CentralKick", "Mech 1 · Central-force kick", "Radial impulse adds zero torque: $L$ unchanged.", "Claude Fable 5.2", (), _NOETHER_KICK_L),
                StepSpec(2, "Stored.Phys_Noether_FreeDrift", "Mech 2 · Free drift", "Linear position update preserves $x v_y - y v_x$.", "Gemini 4 Neon", (), _NOETHER_DRIFT_L),
                StepSpec(3, "Stored.Phys_Noether_NonCentralTorqueTrap", "Rejected · Non-central torque", "Adds transverse impulse $\\tau$ claiming $L$ constant — rejected.", "GPT-6.3-Astra", (), _NOETHER_TORQUE_TRAP, expect_reject="elab"),
                StepSpec(4, "Stored.Phys_Noether_VerletConservesL", "Mech 3 · Full Verlet step", "Composes Kick–Drift–Kick preserving $L$ identically.", "recipient", ("Stored.Phys_Noether_CentralKick", "Stored.Phys_Noether_FreeDrift"), _NOETHER_VERLET_L),
                StepSpec(5, "Stored.Phys_Noether_SymplecticAreaOne", "Independent · Symplectic det = 1", "Phase-space shear Jacobian product equals $1$.", "Gemini 4 Neon", (), _NOETHER_SYMPLECTIC_DET),
            ),
        ),
        ScenarioSpec(
            id="phys-quantum-uncertainty",
            figure="Physics · Quantum",
            category="physics",
            title="Cauchy–Schwarz & Heisenberg Uncertainty Floor",
            subtitle="Exact Lagrange identity, commutator lower bound & Bloch purity check",
            description=(
                "Builds the exact 2D Lagrange identity, proves squares are nonnegative in Core Lean, derives both "
                "the Cauchy–Schwarz inequality and the commutator uncertainty floor, rejects a sub-uncertainty "
                "violation, and certifies Bloch-sphere purity bounds."
            ),
            gigalean_query="Cauchy Schwarz Heisenberg uncertainty Bloch sphere",
            baseline_title="Paper Reference · Quantum Uncertainty",
            baseline_markdown=(
                "### Commutator Uncertainty Floor\n\n"
                "From the exact Lagrange identity:\n\n"
                "$$(a_1^2 + a_2^2)(b_1^2 + b_2^2) = (a_1 b_1 + a_2 b_2)^2 + (a_1 b_2 - a_2 b_1)^2$$\n\n"
                "Dropping the real inner-product term yields the Heisenberg/Robertson uncertainty floor "
                "$(a_1 b_2 - a_2 b_1)^2 \\le \\|a\\|^2 \\|b\\|^2$."
            ),
            default_withdraw_const="Stored.Phys_Quantum_LagrangeId",
            race_prompt=(
                "Prove the 2D Lagrange identity, derive both Cauchy-Schwarz and the Heisenberg/Robertson commutator "
                "uncertainty lower bound, refute violating the bound when the commutator is nonzero, and verify Bloch "
                "vector norm nonnegativity."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Quantum_LagrangeId", "QM 1 · Lagrange identity", "Exact decomposition into inner product and commutator terms.", "Claude Fable 5.2", (), _QUANTUM_LAGRANGE_ID),
                StepSpec(2, "Stored.Phys_Quantum_SqNonneg", "QM 2 · Squares nonnegative", "Self-contained Core proof that $0 \\le z^2$ for all $z \\in \\mathbb{Z}$.", "Gemini 4 Neon", (), _QUANTUM_SQ_NONNEG),
                StepSpec(3, "Stored.Phys_Quantum_CauchySchwarz", "QM 3 · Cauchy–Schwarz", "Bounds $(a\\cdot b)^2 \\le \\|a\\|^2\\|b\\|^2$.", "GPT-6.3-Astra", ("Stored.Phys_Quantum_LagrangeId", "Stored.Phys_Quantum_SqNonneg"), _QUANTUM_CAUCHY_SCHWARZ),
                StepSpec(4, "Stored.Phys_Quantum_UncertaintyFloor", "QM 4 · Uncertainty floor", "Bounds commutator $(a_1 b_2 - a_2 b_1)^2 \\le \\|a\\|^2\\|b\\|^2$.", "recipient", ("Stored.Phys_Quantum_LagrangeId", "Stored.Phys_Quantum_SqNonneg"), _QUANTUM_UNCERTAINTY_FLOOR),
                StepSpec(5, "Stored.Phys_Quantum_SubUncertaintyTrap", "Rejected · Beat uncertainty limit", "Attempts violating the commutator floor — rejected.", "Claude Fable 5.2", ("Stored.Phys_Quantum_UncertaintyFloor",), _QUANTUM_SUB_UNCERTAINTY_TRAP, expect_reject="elab"),
                StepSpec(6, "Stored.Phys_Quantum_BlochPurity", "Independent · Bloch purity", "Certifies $0 \\le r_x^2 + r_y^2 + r_z^2 \\le R^2$.", "Gemini 4 Neon", ("Stored.Phys_Quantum_SqNonneg",), _QUANTUM_BLOCH_PURITY),
            ),
        ),
        ScenarioSpec(
            id="phys-bell-chsh",
            figure="Physics · Quantum",
            category="physics",
            title="Bell–CHSH Local Hidden-Variable Ceiling",
            subtitle="Exhaustive proof of |S| ≤ 2, convex mixtures & Tsirelson S²=8 rejection",
            description=(
                "Proves Bell's CHSH bound $|a_0(b_0+b_1) + a_1(b_0-b_1)| \\le 2$ for every deterministic local "
                "hidden variable assignment, lifts it to arbitrary convex mixtures, rejects reaching the quantum "
                "Tsirelson bound $S^2 = 8$ classically, and verifies no-signaling marginal sums."
            ),
            gigalean_query="Bell CHSH inequality Tsirelson bound local hidden variables",
            baseline_title="Paper Reference · Bell's Theorem",
            baseline_markdown=(
                "### CHSH Local Realism Bound\n\n"
                "For $a_0, a_1, b_0, b_1 \\in \\{-1, +1\\}$:\n\n"
                "$$S = a_0 b_0 + a_0 b_1 + a_1 b_0 - a_1 b_1 = a_0(b_0 + b_1) + a_1(b_0 - b_1) \\in [-2, 2]$$\n\n"
                "Every convex mixture satisfies $|\\sum w_i S_i| \\le 2 \\sum w_i$, ruling out quantum "
                "Tsirelson correlations ($S = 2\\sqrt{2}$, $S^2 = 8$) under local realism."
            ),
            default_withdraw_const="Stored.Phys_Bell_CHSHCeiling",
            race_prompt=(
                "Prove Bell's CHSH inequality $|S| \\le 2$ for deterministic local assignments in $\\{-1,1\\}$, "
                "extend to arbitrary nonnegative convex mixtures, prove $S^2 = 8$ (Tsirelson bound) is impossible "
                "for local models, and check no-signaling marginal totals."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Bell_DeterministicFactor", "Bell 1 · Algebraic factorization", "Factors CHSH expression into $a_0(b_0+b_1) + a_1(b_0-b_1)$.", "Claude Fable 5.2", (), _BELL_FACTOR),
                StepSpec(2, "Stored.Phys_Bell_CHSHCeiling", "Bell 2 · Exhaustive |S| ≤ 2", "Checks all 16 sign assignments in $\\{-1,+1\\}^4$.", "Gemini 4 Neon", ("Stored.Phys_Bell_DeterministicFactor",), _BELL_CHSH_BOUND),
                StepSpec(3, "Stored.Phys_Bell_ConvexMixture", "Bell 3 · Convex hidden mixtures", "Lifts $|S| \\le 2$ to weighted ensembles $w_1, w_2 \\ge 0$.", "recipient", ("Stored.Phys_Bell_CHSHCeiling",), _BELL_CONVEX_MIXTURE),
                StepSpec(4, "Stored.Phys_Bell_LocalTsirelsonTrap", "Rejected · Classical S² = 8", "Claims local hidden variables hit Tsirelson $2\\sqrt{2}$ — rejected.", "GPT-6.3-Astra", ("Stored.Phys_Bell_CHSHCeiling",), _BELL_TSIRELSON_TRAP, expect_reject="elab"),
                StepSpec(5, "Stored.Phys_Bell_NoSignalingMarginal", "Independent · No-signaling sum", "Total joint probability unchanged across Bob's settings.", "Claude Fable 5.2", (), _BELL_NO_SIGNALING),
            ),
        ),
        ScenarioSpec(
            id="phys-lawson-fusion",
            figure="Physics · Fusion",
            category="physics",
            title="Lawson Triple-Product Ignition Margin",
            subtitle="Self-sustaining burn condition, power balance & sub-Lawson rejection",
            description=(
                "Proves monotonicity of the fusion Lawson triple product $n T \\tau_E$, verifies self-sustaining "
                "alpha-heating ignition when $P_{\\text{aux}} = 0$, rejects ignition below loss threshold, and "
                "checks magnetic beta pressure scaling."
            ),
            gigalean_query="Lawson criterion fusion triple product ignition",
            baseline_title="Paper Reference · Fusion Energy Balance",
            baseline_markdown=(
                "### Lawson Triple Product & Ignition\n\n"
                "Ignition requires both exceeding the confinement triple product and maintaining positive "
                "power balance with zero external heating:\n\n"
                "$$n T \\tau_E \\ge n_0 T_0 \\tau_0 \\quad \\land \\quad P_\\alpha \\ge P_{\\text{loss}}$$\n\n"
                "Step 4 rejects claiming burn when $P_\\alpha < P_{\\text{loss}}$."
            ),
            default_withdraw_const="Stored.Phys_Lawson_TripleProductMono",
            race_prompt=(
                "Prove monotonicity of the Lawson triple product $n T \\tau_E$, deduce self-sustaining ignition when "
                "$P_{\\text{aux}} = 0$ and $P_{\\text{loss}} \\le P_\\alpha + P_{\\text{aux}}$, refute ignition when "
                "$P_\\alpha < P_{\\text{loss}}$, and prove magnetic pressure scaling."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Lawson_TripleProductMono", "Fusion 1 · Confinement monotonicity", "Proves $nT \\ge n_0 T_0 \\land \\tau \\ge \\tau_0 \\implies nT\\tau \\ge n_0 T_0 \\tau_0$.", "Claude Fable 5.2", (), _LAWSON_TRIPLE_MONO),
                StepSpec(2, "Stored.Phys_Lawson_PowerBalance", "Fusion 2 · Zero-aux burn", "Power balance with $P_{\\text{aux}}=0$ forces $P_{\\text{loss}} \\le P_\\alpha$.", "Gemini 4 Neon", (), _LAWSON_POWER_BALANCE),
                StepSpec(3, "Stored.Phys_Lawson_SelfSustainIgnition", "Fusion 3 · Combined ignition cert", "Joins triple-product margin and self-sustaining alpha balance.", "recipient", ("Stored.Phys_Lawson_TripleProductMono", "Stored.Phys_Lawson_PowerBalance"), _LAWSON_IGNITION),
                StepSpec(4, "Stored.Phys_Lawson_SubLawsonBurnTrap", "Rejected · Sub-loss burn", "Claims $P_{\\text{loss}} \\le P_\\alpha$ when $P_\\alpha < P_{\\text{loss}}$ — rejected.", "GPT-6.3-Astra", (), _LAWSON_SUB_IGNITION_TRAP, expect_reject="elab"),
                StepSpec(5, "Stored.Phys_Lawson_MagneticBeta", "Independent · Magnetic beta bound", "Pressure scaling preserves $p B^2 \\le p_{\\max} B^2$.", "Gemini 4 Neon", (), _LAWSON_BETA_BOUND),
            ),
        ),
        ScenarioSpec(
            id="phys-schwarzschild-gr",
            figure="Physics · GR",
            category="physics",
            title="Schwarzschild Horizon & Exact Photon Sphere",
            subtitle="Gravitational redshift, exact r = 3/2 r_s peak & ISCO exterior proof",
            description=(
                "Proves the exact global maximum of the Schwarzschild photon effective potential at $r = \\frac{3}{2} r_s$ "
                "via $(2r - 3r_s)^2 (r + 3r_s) \\ge 0$, proves gravitational redshift monotonicity, confirms ISCO "
                "stability lies outside the horizon, and rejects sub-horizon escape."
            ),
            gigalean_query="Schwarzschild metric photon sphere ISCO redshift",
            baseline_title="Paper Reference · General Relativity",
            baseline_markdown=(
                "### Exact Photon Sphere Maximum\n\n"
                "The effective photon potential peak occurs at $r = \\frac{3}{2} r_s$. Clearing denominators "
                "yields the exact global bound for all $r, r_s \\ge 0$:\n\n"
                "$$4 r^3 - 27 r_s^2 (r - r_s) = (2r - 3r_s)^2 (r + 3r_s) \\ge 0$$\n\n"
                "Equality holds uniquely at the unstable photon sphere $r = \\frac{3}{2} r_s$."
            ),
            default_withdraw_const="Stored.Phys_Schwarz_ExteriorSign",
            race_prompt=(
                "Prove for the Schwarzschild metric that (1) gravitational redshift factor $(r - r_s)/r$ strictly "
                "increases with radius, (2) the photon sphere potential satisfies $27 r_s^2(r - r_s) \\le 4 r^3$ "
                "globally with equality at $r = 3r_s/2$, (3) ISCO $r \\ge 3r_s$ is exterior, and (4) $r \\le r_s$ "
                "cannot satisfy exterior timelike sign."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Schwarz_ExteriorSign", "GR 1 · Exterior horizon sign", "Proves $r > r_s \\implies r - r_s > 0$.", "Claude Fable 5.2", (), _SCHWARZ_HORIZON_POS),
                StepSpec(2, "Stored.Phys_Schwarz_RedshiftMono", "GR 2 · Redshift monotonicity", "Proves $(r_1-r_s)r_2 < (r_2-r_s)r_1$ for $r_s < r_1 < r_2$.", "Gemini 4 Neon", ("Stored.Phys_Schwarz_ExteriorSign",), _SCHWARZ_REDSHIFT_MONO),
                StepSpec(3, "Stored.Phys_Schwarz_PhotonSpherePeak", "GR 3 · Photon sphere r = 3/2 r_s", "Global bound via $(2r-3r_s)^2(r+3r_s) \\ge 0$.", "GPT-6.3-Astra", (), _SCHWARZ_PHOTON_SPHERE),
                StepSpec(4, "Stored.Phys_Schwarz_ISCOExterior", "GR 4 · ISCO exterior margin", "Shows $r \\ge 3 r_s$ gives at least $2 r_s$ horizon clearance.", "recipient", ("Stored.Phys_Schwarz_ExteriorSign",), _SCHWARZ_ISCO_STABLE),
                StepSpec(5, "Stored.Phys_Schwarz_SubHorizonEscapeTrap", "Rejected · Sub-horizon escape", "Claims $r - r_s > 0$ for $r \\le r_s$ — rejected.", "Claude Fable 5.2", (), _SCHWARZ_SUB_HORIZON_TRAP, expect_reject="elab"),
            ),
        ),
        ScenarioSpec(
            id="phys-maxwell-poynting",
            figure="Physics · EM",
            category="physics",
            title="Poynting Flux Orthogonality & Max Power Transfer",
            subtitle="Exact 3D E⊥S, B⊥S electromagnetic wave theorem & impedance matching",
            description=(
                "Proves identically in 3D integer coordinates that the Poynting flux $\\mathbf{S} = \\mathbf{E} \\times \\mathbf{B}$ "
                "is orthogonal to both $\\mathbf{E}$ and $\\mathbf{B}$, proves the exact maximum power transfer theorem "
                "$4 R_s R_L \\le (R_s + R_L)^2$, and verifies Kirchhoff current conservation."
            ),
            gigalean_query="Maxwell Poynting vector orthogonality maximum power transfer",
            baseline_title="Paper Reference · Electromagnetism",
            baseline_markdown=(
                "### Transverse Energy Propagation\n\n"
                "The Poynting vector $\\mathbf{S} = \\mathbf{E} \\times \\mathbf{B}$ carries energy strictly "
                "perpendicular to both fields:\n\n"
                "$$\\mathbf{E} \\cdot (\\mathbf{E} \\times \\mathbf{B}) = 0, \\qquad "
                "\\mathbf{B} \\cdot (\\mathbf{E} \\times \\mathbf{B}) = 0$$\n\n"
                "And load matching obeys $4 R_s R_L \\le (R_s + R_L)^2$ with equality at $R_L = R_s$."
            ),
            default_withdraw_const="Stored.Phys_Maxwell_EOrthoPoynting",
            race_prompt=(
                "Prove componentwise that E·(E×B) = 0 and B·(E×B) = 0, combine them into transverse EM energy flow, "
                "prove the maximum power transfer bound 4 R_s R_L ≤ (R_s + R_L)^2, and verify KCL branch substitution."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Maxwell_EOrthoPoynting", "EM 1 · E ⊥ Poynting S", "Exact 3D scalar triple product cancellation.", "Claude Fable 5.2", (), _MAXWELL_E_ORTHO),
                StepSpec(2, "Stored.Phys_Maxwell_BOrthoPoynting", "EM 2 · B ⊥ Poynting S", "Exact 3D orthogonality for the magnetic field.", "Gemini 4 Neon", (), _MAXWELL_B_ORTHO),
                StepSpec(3, "Stored.Phys_Maxwell_TransverseEM", "EM 3 · Transverse wave flux", "Combines both orthogonality certificates.", "recipient", ("Stored.Phys_Maxwell_EOrthoPoynting", "Stored.Phys_Maxwell_BOrthoPoynting"), _MAXWELL_TRANSVERSE),
                StepSpec(4, "Stored.Phys_Maxwell_MaxPowerTransfer", "EM 4 · Impedance match bound", "Exact $4 R_s R_L \\le (R_s + R_L)^2$ via $(R_s - R_L)^2 \\ge 0$.", "GPT-6.3-Astra", (), _MAXWELL_MAX_POWER),
                StepSpec(5, "Stored.Phys_Maxwell_KirchhoffCurrent", "Independent · Kirchhoff KCL", "Node current conservation; survives Poynting withdrawal.", "Gemini 4 Neon", (), _MAXWELL_KCL_INDEP),
            ),
        ),
        ScenarioSpec(
            id="phys-orbital-kepler",
            figure="Physics · Astro",
            category="physics",
            title="Virial Theorem, Escape Speed & Hohmann Transfer",
            subtitle="Bound orbit negativity, Kepler T² ∝ a³ monotonicity & transfer bracketing",
            description=(
                "Proves virial binding energy $E = -K < 0$, escape-to-circular velocity relation $v_{\\text{esc}}^2 = 2 v_{\\text{circ}}^2$, "
                "cubic Kepler period monotonicity, strict Hohmann transfer ellipse period bracketing, and rejects "
                "claiming a virialized bound orbit has nonnegative total energy."
            ),
            gigalean_query="virial theorem Kepler third law Hohmann transfer orbit",
            baseline_title="Paper Reference · Orbital Mechanics",
            baseline_markdown=(
                "### Virial Binding & Transfer Brackets\n\n"
                "Under inverse-square gravity, $2K + U = 0 \\implies E = K + U = -K < 0$. "
                "For a Hohmann transfer ellipse with $2 a_t = r_1 + r_2$ and $r_1 < r_2$:\n\n"
                "$$k r_1^3 < k a_t^3 < k r_2^3$$\n\n"
                "guaranteeing transfer time sits strictly between inner and outer circular periods."
            ),
            default_withdraw_const="Stored.Phys_Orbital_KeplerPeriodMono",
            race_prompt=(
                "Prove (1) virial bound orbits satisfy $E = -K < 0$, (2) $v_{\\text{esc}}^2 = 2 v_{\\text{circ}}^2$, "
                "(3) Kepler's third law $T^2 = k a^3$ is strictly monotone in semi-major axis, (4) Hohmann transfer "
                "ellipse period lies strictly between $r_1$ and $r_2$, and refute $E \\ge 0$ for virialized orbits."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Orbital_EscapeSq", "Astro 1 · Escape speed ratio", "Verifies $v_{\\text{esc}}^2 = 2 v_{\\text{circ}}^2$.", "Claude Fable 5.2", (), _ORBITAL_ESCAPE_SQ),
                StepSpec(2, "Stored.Phys_Orbital_VirialBinding", "Astro 2 · Virial binding energy", "Shows $2K + U = 0 \\land K > 0 \\implies E = -K < 0$.", "Gemini 4 Neon", (), _ORBITAL_VIRIAL_BOUND),
                StepSpec(3, "Stored.Phys_Orbital_KeplerPeriodMono", "Astro 3 · Kepler T² ∝ a³", "Proves strict cubic monotonicity in semi-major axis.", "GPT-6.3-Astra", (), _ORBITAL_KEPLER_MONO),
                StepSpec(4, "Stored.Phys_Orbital_HohmannBracket", "Astro 4 · Hohmann period bracket", "Strict ordering $T_1^2 < T_{\\text{trans}}^2 < T_2^2$.", "recipient", ("Stored.Phys_Orbital_KeplerPeriodMono",), _ORBITAL_HOHMANN),
                StepSpec(5, "Stored.Phys_Orbital_BoundEscapeTrap", "Rejected · Bound orbit E ≥ 0", "Claims nonnegative energy for a virialized orbit — rejected.", "Claude Fable 5.2", ("Stored.Phys_Orbital_VirialBinding",), _ORBITAL_BOUND_ESCAPE_TRAP, expect_reject="elab"),
            ),
        ),
        ScenarioSpec(
            id="phys-fluids-bernoulli",
            figure="Physics · Fluids",
            category="physics",
            title="Bernoulli Venturi Drop & CFL Stability",
            subtitle="Incompressible continuity, pressure drop & discrete advection monotonicity",
            description=(
                "Proves Venturi pressure drop from Bernoulli energy conservation, certifies discrete 1D upwind "
                "advection satisfies the maximum principle under CFL $u \\Delta t \\le \\Delta x$, rejects CFL "
                "violation, and proves Reynolds-number velocity monotonicity."
            ),
            gigalean_query="Bernoulli Venturi continuity CFL stability condition",
            baseline_title="Paper Reference · Fluid Dynamics",
            baseline_markdown=(
                "### Venturi Effect & Upwind CFL Stability\n\n"
                "From $2 P_1 + \\rho v_1^2 = 2 P_2 + \\rho v_2^2$, flow acceleration ($v_2 > v_1$) forces a strict "
                "pressure drop ($P_2 < P_1$). Meanwhile, 1D explicit upwind advection preserves monotonicity "
                "$q_L \\le q_i^{n+1} \\le q_R$ whenever $u \\Delta t \\le \\Delta x$."
            ),
            default_withdraw_const="Stored.Phys_Fluids_BernoulliDrop",
            race_prompt=(
                "Prove (1) Bernoulli pressure drop $P_2 < P_1$ when velocity increases, (2) discrete 1D upwind "
                "advection stays bounded between $q_L$ and $q_R$ when $u\\Delta t \\le \\Delta x$, (3) CFL violation "
                "fails the stability condition, and (4) Reynolds numerator monotonicity."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Fluids_VenturiAccel", "Fluids 1 · Venturi continuity", "Constriction $A_2 < A_1$ accelerates flow $v_2 > v_1$.", "Claude Fable 5.2", (), _FLUIDS_CONTINUITY),
                StepSpec(2, "Stored.Phys_Fluids_BernoulliDrop", "Fluids 2 · Bernoulli pressure drop", "Higher speed lowers static pressure: $P_2 < P_1$.", "Gemini 4 Neon", (), _FLUIDS_BERNOULLI_DROP),
                StepSpec(3, "Stored.Phys_Fluids_CFLMonotone", "Fluids 3 · CFL max principle", "Proves upwind step stays in $[q_L, q_R]$ under CFL.", "recipient", (), _FLUIDS_CFL_STABLE),
                StepSpec(4, "Stored.Phys_Fluids_CFLViolationTrap", "Rejected · Violated CFL step", "Attempts stability with $u\\Delta t > \\Delta x$ — rejected.", "GPT-6.3-Astra", (), _FLUIDS_CFL_TRAP, expect_reject="elab"),
                StepSpec(5, "Stored.Phys_Fluids_ReynoldsScaling", "Independent · Reynolds monotonicity", "Velocity increase raises $\\rho v L$ monotonically.", "Gemini 4 Neon", (), _FLUIDS_REYNOLDS_MONO),
            ),
        ),
        ScenarioSpec(
            id="phys-optics-snell",
            figure="Physics · Optics",
            category="physics",
            title="Snell's Law, TIR & Rayleigh Diffraction",
            subtitle="Total internal reflection proof, fiber confinement & resolution monotonicity",
            description=(
                "Proves total internal reflection in cleared-denominator form ($n_1 s_1 > n_2 S$ forces $s_2 > S$), "
                "composes multi-bounce optical fiber confinement, proves Rayleigh angular resolution scaling, "
                "verifies reflection symmetry, and rejects refracted ray existence beyond the critical angle."
            ),
            gigalean_query="Snell law total internal reflection Rayleigh diffraction",
            baseline_title="Paper Reference · Geometrical & Wave Optics",
            baseline_markdown=(
                "### Total Internal Reflection\n\n"
                "Scaling $\\sin\\theta$ by $S > 0$, Snell's law states $n_1 s_1 = n_2 s_2$. Whenever "
                "$n_1 s_1 > n_2 S$, no real angle satisfies $s_2 \\le S$ — guaranteeing lossless confinement "
                "inside optical waveguides."
            ),
            default_withdraw_const="Stored.Phys_Optics_SnellTIR",
            race_prompt=(
                "Using cleared-denominator Snell's law $n_1 s_1 = n_2 s_2$ with $|\\sin\\theta| \\le 1$ scaled to $S$, "
                "prove TIR whenever $n_1 s_1 > n_2 S$, compose two-bounce fiber confinement, refute $s_2 \\le S$, "
                "and prove Rayleigh diffraction scaling."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Optics_SnellTIR", "Optics 1 · Total internal reflection", "Proves $n_2 S < n_1 s_1 \\implies s_2 > S$ (no refracted ray).", "Claude Fable 5.2", (), _OPTICS_SNELL_TIR),
                StepSpec(2, "Stored.Phys_Optics_FiberConfinement", "Optics 2 · Dual-bounce waveguide", "Composes TIR across two fiber wall reflections.", "recipient", ("Stored.Phys_Optics_SnellTIR",), _OPTICS_FIBER_BOUNCE),
                StepSpec(3, "Stored.Phys_Optics_BeyondCriticalTrap", "Rejected · Refract past critical angle", "Claims $s_2 \\le S$ beyond $\\theta_c$ — kernel rejects.", "GPT-6.3-Astra", ("Stored.Phys_Optics_SnellTIR",), _OPTICS_TIR_TRAP, expect_reject="elab"),
                StepSpec(4, "Stored.Phys_Optics_RayleighLimit", "Optics 3 · Rayleigh resolution", "Shorter $\\lambda$ and wider $D$ strictly sharpen resolution.", "Gemini 4 Neon", (), _OPTICS_RAYLEIGH_MONO),
                StepSpec(5, "Stored.Phys_Optics_ReflectionSym", "Independent · Reflection symmetry", "Exact $\\sin^2(-\\theta) = \\sin^2(\\theta)$ parity.", "Claude Fable 5.2", (), _OPTICS_REFLECTION_SYM),
            ),
        ),
        ScenarioSpec(
            id="phys-statmech-boltzmann",
            figure="Physics · Stat Mech",
            category="physics",
            title="AM–GM Max Entropy & Detailed Balance",
            subtitle="4-state entropy peak, Kolmogorov cycle condition & nonnegative heat capacity",
            description=(
                "Proves 2-state and 4-state AM–GM inequalities underpinning uniform maximum-entropy equilibrium, "
                "derives zero net current and the Kolmogorov cycle condition from detailed balance, and proves "
                "energy variance (specific heat $C_V$) is strictly nonnegative."
            ),
            gigalean_query="Boltzmann maximum entropy detailed balance Kolmogorov cycle",
            baseline_title="Paper Reference · Statistical Mechanics",
            baseline_markdown=(
                "### Equilibrium Entropy & Detailed Balance\n\n"
                "Lifting 2-state AM–GM ($4xy \\le (x+y)^2$) to 4 states proves $256abcd \\le (a+b+c+d)^4$. "
                "Simultaneously, detailed balance $p_i W_{ij} = p_j W_{ji}$ forces zero net flux and "
                "$W_{12} W_{23} W_{31} = W_{13} W_{32} W_{21}$."
            ),
            default_withdraw_const="Stored.Phys_StatMech_AMGM2",
            race_prompt=(
                "Prove 2-state and 4-state AM-GM for nonnegative populations, deduce zero net cycle current and the "
                "Kolmogorov loop condition from detailed balance, and prove nonnegative heat-capacity variance."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_StatMech_AMGM2", "StatMech 1 · 2-state AM–GM", "Proves $4xy \\le (x+y)^2$ over $\\mathbb{Z}$.", "Claude Fable 5.2", (), _STATMECH_AMGM2),
                StepSpec(2, "Stored.Phys_StatMech_AMGM4", "StatMech 2 · 4-state max entropy", "Composes AM–GM2 into $256abcd \\le (a+b+c+d)^4$.", "Gemini 4 Neon", ("Stored.Phys_StatMech_AMGM2",), _STATMECH_AMGM4),
                StepSpec(3, "Stored.Phys_StatMech_DetailedBalance", "StatMech 3 · Zero net flux", "Sums detailed-balance edges to zero net current.", "GPT-6.3-Astra", (), _STATMECH_DETAILED_BAL),
                StepSpec(4, "Stored.Phys_StatMech_KolmogorovCycle", "StatMech 4 · Kolmogorov loop", "Eliminates $p_i > 0$ proving cycle rate symmetry.", "recipient", ("Stored.Phys_StatMech_DetailedBalance",), _STATMECH_KOLMOGOROV),
                StepSpec(5, "Stored.Phys_StatMech_HeatCapacityNonneg", "Independent · Heat capacity C_V ≥ 0", "Sum of squared energy fluctuations is nonnegative.", "Claude Fable 5.2", (), _STATMECH_CV_POS),
            ),
        ),
        ScenarioSpec(
            id="phys-particle-conservation",
            figure="Physics · Particles",
            category="physics",
            title="Standard Model Charge, Baryon & Lepton Laws",
            subtitle="Beta decay, pair production threshold & proton decay rejection",
            description=(
                "Checks exact electric charge $Q$, baryon number $B$, and lepton number $L$ conservation across "
                "neutron beta decay and $\\gamma\\gamma \\to e^- e^+$ pair production, composes a multi-vertex cascade, "
                "rejects baryon-violating proton decay $p \\to e^+ + \\pi^0$, and verifies the Mandelstam sum rule."
            ),
            gigalean_query="Standard Model baryon lepton charge conservation Mandelstam",
            baseline_title="Paper Reference · Conservation Laws",
            baseline_markdown=(
                "### Exact Symmetry Audits\n\n"
                "Neutron decay ($n \\to p + e^- + \\bar{\\nu}_e$) conserves $(Q, B, L) = (0, 1, 0)$ exactly. "
                "By contrast, $p \\to e^+ + \\pi^0$ violates both $B$ ($1 \\ne 0$) and $L$ ($0 \\ne -1$), so "
                "the Lean 4.37.1 kernel rejects it immediately."
            ),
            default_withdraw_const="Stored.Phys_Particle_BetaDecay",
            race_prompt=(
                "Verify exact (Q, B, L) conservation for neutron beta decay and photon pair production (with energy "
                "threshold $E_1+E_2 \\ge 2m_e$), reject Standard Model proton decay $p \\to e^+ + \\pi^0$, and verify "
                "the Mandelstam $s+t+u = \\sum m_i$ relation."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Particle_BetaDecay", "Part 1 · Neutron beta decay", "Checks $(Q, B, L)$ balance for $n \\to p + e^- + \\bar\\nu_e$.", "Claude Fable 5.2", (), _PARTICLE_BETA_DECAY),
                StepSpec(2, "Stored.Phys_Particle_PairProduction", "Part 2 · Pair production threshold", "Checks $\\gamma\\gamma \\to e^- e^+$ symmetry and $E_1+E_2 \\ge 2m_e$.", "Gemini 4 Neon", (), _PARTICLE_PAIR_PROD),
                StepSpec(3, "Stored.Phys_Particle_CascadeConserves", "Part 3 · Multi-vertex cascade", "Composes beta decay and pair production conservation.", "recipient", ("Stored.Phys_Particle_BetaDecay", "Stored.Phys_Particle_PairProduction"), _PARTICLE_CASCADE),
                StepSpec(4, "Stored.Phys_Particle_SMProtonDecayTrap", "Rejected · Proton decay p → e⁺ π⁰", "Violates baryon & lepton conservation — rejected.", "GPT-6.3-Astra", (), _PARTICLE_PROTON_DECAY_TRAP, expect_reject="elab"),
                StepSpec(5, "Stored.Phys_Particle_MandelstamSum", "Independent · Mandelstam sum rule", "Solves $u$ from $s+t+u = m_1+m_2+m_3+m_4$.", "Gemini 4 Neon", (), _PARTICLE_MANDELSTAM_INDEP),
            ),
        ),
        ScenarioSpec(
            id="phys-condensed-supercond",
            figure="Physics · Condensed",
            category="physics",
            title="Cooper Pairs, Flux Quantization & Josephson",
            subtitle="BCS binding gap, vortex flux additivity & critical-current barrier",
            description=(
                "Proves Cooper pair energy lowering below $2E_F$, verifies additive magnetic flux quantization "
                "$\\Phi = (n_1 + n_2)\\Phi_0$, certifies subcritical Josephson equilibrium ($I < I_c$), rejects "
                "supercritical static balance ($I > I_c$), and verifies Bragg diffraction order additivity."
            ),
            gigalean_query="BCS Cooper pair flux quantization Josephson junction",
            baseline_title="Paper Reference · Superconductivity",
            baseline_markdown=(
                "### Macroscopic Quantum Superconductivity\n\n"
                "Attractive phonon pairing lowers pair energy below the Fermi sea ($2E_F - \\Delta < 2E_F$), "
                "vortex flux adds in integer multiples of $\\Phi_0$, and zero-voltage Josephson tunneling "
                "requires staying strictly below $I_c$."
            ),
            default_withdraw_const="Stored.Phys_Cond_CooperBinding",
            race_prompt=(
                "Verify BCS Cooper pair binding ($2E_F - \\Delta < 2E_F$ for $\\Delta > 0$), additive flux "
                "quantization $(n_1+n_2)\\Phi_0$, subcritical Josephson current barrier $I < I_c$, refute static "
                "equilibrium for $I > I_c$, and check Bragg order additivity."
            ),
            steps=(
                StepSpec(1, "Stored.Phys_Cond_CooperBinding", "Cond 1 · Cooper pair gap", "Positive gap $\\Delta > 0$ strictly lowers pair energy.", "Claude Fable 5.2", (), _COND_COOPER_PAIR),
                StepSpec(2, "Stored.Phys_Cond_FluxQuantization", "Cond 2 · Flux quantization", "Exact additivity $n_1 \\Phi_0 + n_2 \\Phi_0 = (n_1+n_2)\\Phi_0$.", "Gemini 4 Neon", (), _COND_FLUX_QUANT),
                StepSpec(3, "Stored.Phys_Cond_JosephsonBarrier", "Cond 3 · Subcritical Josephson", "Guarantees positive margin $I_c - I > 0$ when $I < I_c$.", "GPT-6.3-Astra", (), _COND_JOSEPHSON_SUB),
                StepSpec(4, "Stored.Phys_Cond_JosephsonSupercritTrap", "Rejected · Supercritical static I > I_c", "Claims zero-voltage static equilibrium above $I_c$ — rejected.", "Claude Fable 5.2", (), _COND_SUPERCRIT_TRAP, expect_reject="elab"),
                StepSpec(5, "Stored.Phys_Cond_SupercondState", "Cond 4 · Composed SC certificate", "Joins gap binding, flux quantization & critical margin.", "recipient", ("Stored.Phys_Cond_CooperBinding", "Stored.Phys_Cond_FluxQuantization", "Stored.Phys_Cond_JosephsonBarrier"), _COND_COOPER_FLUX_COMPOSED),
                StepSpec(6, "Stored.Phys_Cond_BraggOrderAdd", "Independent · Bragg order additivity", "Crystal diffraction path difference additivity.", "Gemini 4 Neon", (), _COND_BRAGG_INDEP),
            ),
        ),
    )
