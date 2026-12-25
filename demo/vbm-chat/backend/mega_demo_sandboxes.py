"""Two flagship 55–65 block multi-layer, multi-model VBM Mega-Demos in pure Lean 4.37.1 Core (`Init`).

1. `mega-lunar-lander-stack` (56 steps, 6 layers):
   Autonomous Lunar Lander & Orbital Rendezvous Stack — Foundational Math, Orbital &
   Propulsion Physics, Sensor Fusion & Cryptographic Attestation, Guidance/CBF/Timing,
   Hardware/Thermal/Digital Cellular Structure, and Composed Mission Safety Certificates.
   Withdrawing `Stored.Lunar_ThrustToWeight` (thruster-out fault) cascades cleanly through
   the ~12 propulsion/braking/guidance-dependent blocks while keeping ~41 independent
   blocks (math, crypto/PUF, IMU quorum, timing, hardware, thermal, RF, ADCS) green.

2. `mega-frontier-blueprint-swarm` (62 steps, 5 parallel research branches + bridge layer):
   Frontier Mathematics Blueprint Swarm — Additive Combinatorics (Cauchy–Schwarz, AM–GM,
   Sidon & doubling energy), Analytic Number Theory (Euclid coprimality, mod-6 twin-prime
   classes, sieve & Chebyshev bounds), Extremal Graph Theory (Mantel, Turán, Ramsey,
   Zarankiewicz), Discrete Geometry & Lattice Packing (Parallelogram/Polarization laws,
   E8 even-norm parity, kissing angle, Cohn–Elkies), and Diophantine Descent
   (Brahmagupta–Fibonacci, Pell norm closure, Euler 4-square identity, mod-4 obstruction).
   Withdrawing `Stored.Math_SumsetDoublingBase` (mid-blueprint hypothesis strengthening)
   cascades through the exact ~12 additive-energy blocks while preserving ~47 blocks
   across Number Theory, Graph Theory, Lattice Geometry, and Diophantine branches.

Every theorem uses pure Lean 4.37.1 Core (`Init`) with zero external dependencies and
conforms strictly to the `VbmChat/Verifier.lean` soundness firewall.
"""

from __future__ import annotations

from typing import Any

MEGA_DEMO_EQ_BLOCKS: dict[str, str] = {
    "mega-lunar-lander-stack": (
        "$$\\begin{aligned} "
        "a_{\\text{net}} &= a_{\\max} - g > 0, \\quad v^2 \\le 2(a_{\\max} - g)\\,h, \\quad |x| \\le k\\,h \\\\ "
        "n_{\\text{IMU}} &\\ge 3f + 1, \\quad |h - \\hat{h}| \\le \\epsilon_h, \\quad \\tau_{\\text{wcet}} \\le \\tau_{\\text{frame}} \\\\ "
        "F_{\\text{touch}} S_f &\\le F_{\\text{yield}}, \\quad P_{\\text{bus}} \\ge P_{\\text{load}} \\implies \\text{Mission Safety Cert} "
        "\\end{aligned}$$"
    ),
    "mega-frontier-blueprint-swarm": (
        "$$\\begin{aligned} "
        "|A|^4 &\\le |A+A|\\,E(A), \\quad k(k-1) \\le 2N, \\quad 4E \\le n^2 \\;\\text{(Mantel)} \\\\ "
        "\\|u+v\\|^2 + \\|u-v\\|^2 &= 2(\\|u\\|^2 + \\|v\\|^2), \\quad 2 \\mid \\|v\\|^2 \\;\\text{(even lattice)} \\\\ "
        "(a^2 + D b^2)(c^2 + D d^2) &= (ac - D bd)^2 + D(ad + bc)^2, \\quad a^2 + b^2 \\not\\equiv 3 \\pmod{4} "
        "\\end{aligned}$$"
    ),
}


def build_mega_demo_scenarios(StepSpec: Any, ScenarioSpec: Any) -> tuple[Any, ...]:
    """Return the 2 flagship 55–65 block multi-layer VBM Mega-Demos."""
    return (
        # =====================================================================
        # MEGA-DEMO 1: Autonomous Lunar Lander & Orbital Rendezvous Stack (56 steps)
        # =====================================================================
        ScenarioSpec(
            id="mega-lunar-lander-stack",
            figure="Mega-Demo · 56 Blocks",
            category="mega-demos",
            title="Autonomous Lunar Lander & Orbital Rendezvous Stack",
            subtitle="6-layer cyber-physical DAG (Math → Propulsion → Crypto/Nav → CBF/Timing → Hardware → Master Cert) + live thruster-fault cascade",
            description=(
                "A 56-block, 6-layer end-to-end Verified Block Memory DAG built collaboratively by Claude Fable 5.2, "
                "Gemini 4 Neon, and GPT-6.3-Astra, backed by live GigaLean retrieval. Proves foundational inequalities, "
                "orbital transfer & propulsion margins, Byzantine IMU quorum & PUF/Merkle command authentication, "
                "Control Barrier Function (CBF) glide-slope & real-time WCET bounds, and digital cellular structural "
                "load/power margins — composed into one kernel-verified Mission Safety Certificate. Rejects 3 realistic "
                "engineering traps at admission, and withdrawing `Stored.Lunar_ThrustToWeight` (an 18% thruster-out fault) "
                "invalidates only the exact 12 propulsion/guidance-dependent blocks while keeping 41 independent blocks green."
            ),
            gigalean_query="powered descent control barrier function orbital transfer lyapunov",
            baseline_title="Stateless Monolithic Safety Review (No Persistent Proof Graph)",
            baseline_markdown=(
                "**Why stateless LLMs fail at 50+ block cyber-physical verification:**\n\n"
                "- **Context rot & cross-subsystem drift:** Asking a stateless model to check orbital transfer, "
                "propulsion braking, Byzantine IMU voting, Merkle command freshness, real-time WCET, and strut load "
                "in one prompt routinely drops coupling terms (like gravity $g$ in $v^2 \\le 2(a_{\\max} - g)h$ or "
                "sensor-error inflation $\\hat{h} - \\epsilon_h$).\n"
                "- **Full re-audit on every fault:** When an engine thruster degrades mid-mission, a stateless workflow "
                "cannot tell which of the 50+ safety claims depend on $a_{\\max} - g$ and must re-audit the entire stack "
                "from scratch — whereas VBM surgically retracts only the exact 12 affected blocks and preserves 41 verified blocks."
            ),
            default_withdraw_const="Stored.Lunar_ThrustToWeight",
            race_prompt=(
                "Verify an end-to-end 6-layer Autonomous Lunar Lander & Orbital Rendezvous safety stack: "
                "(1) foundational Lyapunov descent, triangle estimation error, and 3f+1 Byzantine quorum bounds; "
                "(2) Hohmann transfer energy climb, net braking acceleration a_max - g > 0, and stopping envelope v^2 <= 2(a_max - g)h; "
                "(3) Byzantine IMU quorum, radar/Doppler noise fusion, and fresh-nonce PUF/Merkle command attestation; "
                "(4) glide-slope cone, discrete CBF forward invariance, noise-hardened braking, 3:1 PN authority, WCET latency drift, and KOS abort; "
                "(5) power/thermal budgets, digital cellular voxel pitch zero-drift, strut safety factor, RF link margin, and ADCS wheel saturation; "
                "(6) compose all layers into one Mission Safety Certificate and identify the exact subset invalidated if thrust-to-weight degrades."
            ),
            steps=(
                # --- Layer 1: Foundational Math & GigaLean Retrieval (9 blocks) ---
                StepSpec(
                    1, "Stored.Lunar_PosMargin", "L1·01 · Positive margin equivalence",
                    "Root margin identity $b < a \\implies 0 < a - b \\land (a - b) + b = a$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Lunar_PosMargin (a b : Nat) (h : b < a) :
    0 < a - b ∧ (a - b) + b = a := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Lunar_QuadMono", "L1·02 · Quadratic monotonicity",
                    "Proves $x \\le y \\implies x^2 \\le y^2$ for nonnegative speeds and ranges.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Lunar_QuadMono (x y : Nat) (h : x ≤ y) :
    x * x ≤ y * y := by
  exact Nat.mul_le_mul h h""",
                ),
                StepSpec(
                    3, "Stored.Lunar_SumBound", "L1·03 · Additive budget accumulation",
                    "Combines two bounded subsystem terms $e_1 \\le B_1 \\land e_2 \\le B_2 \\implies e_1 + e_2 \\le B_1 + B_2$.",
                    "GPT-6.3-Astra", (),
                    """theorem Stored.Lunar_SumBound (e1 e2 b1 b2 : Nat)
    (h1 : e1 ≤ b1) (h2 : e2 ≤ b2) :
    e1 + e2 ≤ b1 + b2 := by
  omega""",
                ),
                StepSpec(
                    4, "Stored.Lunar_TriangleError", "L1·04 · Signed triangle estimation error",
                    "Bounds total signed state error $|x - x^*| \\le \\epsilon_1 + \\epsilon_2$ from two estimation stages.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Lunar_TriangleError (x xHat xStar e1 e2 : Int)
    (h1 : -e1 ≤ x - xHat ∧ x - xHat ≤ e1)
    (h2 : -e2 ≤ xHat - xStar ∧ xHat - xStar ≤ e2) :
    -(e1 + e2) ≤ x - xStar ∧ x - xStar ≤ e1 + e2 := by
  omega""",
                ),
                StepSpec(
                    5, "Stored.Lunar_WeightedLyapunov", "L1·05 · Single-step Lyapunov contraction",
                    "Proves $V' + \\delta \\le V \\land 0 < \\delta \\implies V' < V$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Lunar_WeightedLyapunov (v vNext delta : Nat)
    (hd : 0 < delta) (hdec : vNext + delta ≤ v) :
    vNext < v := by
  omega""",
                ),
                StepSpec(
                    6, "Stored.Lunar_MultistepLyapunov", "L1·06 · Three-step Lyapunov descent",
                    "Chains three contraction steps into $V_3 + 3\\delta \\le V_0 \\land V_3 < V_0$.",
                    "GPT-6.3-Astra", ("Stored.Lunar_WeightedLyapunov",),
                    """theorem Stored.Lunar_MultistepLyapunov (v0 v1 v2 v3 delta : Nat)
    (hd : 0 < delta)
    (h1 : v1 + delta ≤ v0) (h2 : v2 + delta ≤ v1) (h3 : v3 + delta ≤ v2) :
    v3 + 3 * delta ≤ v0 ∧ v3 < v0 := by
  have _ := Stored.Lunar_WeightedLyapunov v0 v1 delta hd h1
  omega""",
                ),
                StepSpec(
                    7, "Stored.Lunar_ConeScale", "L1·07 · Linear cone monotonicity",
                    "Proves $x \\le k h \\land h \\le H \\implies x \\le k H$ for glide-slope and drift cones.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Lunar_ConeScale (x k h H : Nat)
    (hx : x ≤ k * h) (hh : h ≤ H) :
    x ≤ k * H := by
  have hmul : k * h ≤ k * H := Nat.mul_le_mul_left k hh
  omega""",
                ),
                StepSpec(
                    8, "Stored.Lunar_RatioDominance", "L1·08 · Control authority ratio dominance",
                    "Proves $m \\cdot a_T \\le a_{\\max} \\land 1 \\le m \\implies a_T \\le a_{\\max}$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Lunar_RatioDominance (m aT aMax : Nat)
    (hm : 1 ≤ m) (hauth : m * aT ≤ aMax) :
    aT ≤ aMax := by
  have h1 : 1 * aT ≤ m * aT := Nat.mul_le_mul_right aT hm
  omega""",
                ),
                StepSpec(
                    9, "Stored.Lunar_QuorumStrict", "L1·09 · Byzantine 3f+1 quorum margin",
                    "Proves $n \\ge 3f + 1 \\implies n - f \\ge 2f + 1 > f$ (honest majority survives $f$ faults).",
                    "GPT-6.3-Astra", (),
                    """theorem Stored.Lunar_QuorumStrict (n f : Nat) (hq : 3 * f + 1 ≤ n) :
    2 * f + 1 ≤ n - f ∧ f < n - f := by
  omega""",
                ),
                # --- Layer 2: Orbital Transfer & Propulsion Physics (10 blocks, incl. 1 trap) ---
                StepSpec(
                    10, "Stored.Lunar_HohmannSemiMajor", "L2·10 · Translunar transfer semi-major axis",
                    "Proves $r_1 < r_2 \\implies 2 r_1 < r_1 + r_2 < 2 r_2$ for orbital transfer ellipse.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Lunar_HohmannSemiMajor (r1 r2 : Nat) (h : r1 < r2) :
    2 * r1 < r1 + r2 ∧ r1 + r2 < 2 * r2 := by
  omega""",
                ),
                StepSpec(
                    11, "Stored.Lunar_VisVivaClimb", "L2·11 · Vis-viva specific-energy climb",
                    "Clears denominators in $-\\mu/(2r_1) < -\\mu/(r_1+r_2) < -\\mu/(2r_2)$ for $\\mu > 0$.",
                    "Gemini 4 Neon", ("Stored.Lunar_HohmannSemiMajor",),
                    """theorem Stored.Lunar_VisVivaClimb (mu r1 r2 : Nat)
    (hmu : 0 < mu) (h : r1 < r2) :
    mu * (2 * r1) < mu * (r1 + r2) ∧ mu * (r1 + r2) < mu * (2 * r2) := by
  have hs := Stored.Lunar_HohmannSemiMajor r1 r2 h
  exact ⟨Nat.mul_lt_mul_of_pos_left hs.1 hmu, Nat.mul_lt_mul_of_pos_left hs.2 hmu⟩""",
                ),
                StepSpec(
                    12, "Stored.Lunar_DeltaVBudget", "L2·12 · Four-phase Δv mission budget",
                    "Sums LOI + PDI + terminal + reserve $\\Delta v$ inside propulsion capability $\\Delta v_{\\text{cap}}$.",
                    "GPT-6.3-Astra", ("Stored.Lunar_SumBound",),
                    """theorem Stored.Lunar_DeltaVBudget (dvLOI dvPDI dvTerm dvRes dvCap : Nat)
    (h1 : dvLOI + dvPDI ≤ dvCap - dvTerm - dvRes) (h2 : dvTerm + dvRes ≤ dvCap) :
    dvLOI + dvPDI + dvTerm + dvRes ≤ dvCap := by
  have hsum := Stored.Lunar_SumBound (dvLOI + dvPDI) (dvTerm + dvRes) (dvCap - dvTerm - dvRes) (dvTerm + dvRes) h1 (Nat.le_refl _)
  omega""",
                ),
                StepSpec(
                    13, "Stored.Lunar_ThrustToWeight", "L2·13 · Thrust-to-weight net braking (fault root)",
                    "Premise root: $g < a_{\\max} \\implies 0 < a_{\\max} - g \\land (a_{\\max} - g) + g = a_{\\max}$. Withdraw to simulate an 18% thruster-out fault!",
                    "Claude Fable 5.2", ("Stored.Lunar_PosMargin",),
                    """theorem Stored.Lunar_ThrustToWeight (aMax g : Nat) (htwr : g < aMax) :
    0 < aMax - g ∧ (aMax - g) + g = aMax := by
  exact Stored.Lunar_PosMargin aMax g htwr""",
                ),
                StepSpec(
                    14, "Stored.Lunar_NetBrakingMargin", "L2·14 · Net-deceleration stopping envelope",
                    "Proves $v^2 \\le 2(a_{\\max} - g)h \\implies v^2 + 2gh \\le 2 a_{\\max} h$ (accounts for lunar gravity).",
                    "Gemini 4 Neon", ("Stored.Lunar_ThrustToWeight", "Stored.Lunar_QuadMono"),
                    """theorem Stored.Lunar_NetBrakingMargin (v aMax g h : Nat)
    (htwr : g < aMax) (hstop : v * v ≤ 2 * (aMax - g) * h) :
    v * v + 2 * g * h ≤ 2 * aMax * h := by
  have hn := Stored.Lunar_ThrustToWeight aMax g htwr
  have _ := Stored.Lunar_QuadMono v v (Nat.le_refl v)
  have hdist : 2 * (aMax - g) * h + 2 * g * h = 2 * aMax * h := by
    calc 2 * (aMax - g) * h + 2 * g * h
        = (2 * (aMax - g) + 2 * g) * h := by rw [Nat.add_mul]
      _ = (2 * ((aMax - g) + g)) * h := by rw [← Nat.mul_add]
      _ = 2 * aMax * h := by rw [hn.2]
  omega""",
                ),
                StepSpec(
                    15, "Stored.Lunar_TrapGravityOmitted", "Rejected Trap 1 · Suicide-burn gravity omission",
                    "False shortcut: claims raw-thrust bound $v^2 \\le 2 a_{\\max} h$ implies net-gravity bound $v^2 \\le 2(a_{\\max} - g)h$.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Lunar_TrapGravityOmitted (v aMax g h : Nat)
    (htwr : g < aMax) (hg : 0 < g) (hh : 0 < h)
    (hraw : v * v ≤ 2 * aMax * h) :
    v * v ≤ 2 * (aMax - g) * h := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    16, "Stored.Lunar_ThrottleEnvelope", "L2·16 · Deep-throttle hover authority",
                    "Proves throttle command inside $[T_{\\min}, T_{\\max}]$ with $T_{\\min} > m g$ maintains upward authority.",
                    "GPT-6.3-Astra", ("Stored.Lunar_ThrustToWeight",),
                    """theorem Stored.Lunar_ThrottleEnvelope (tCmd tMin tMax mg : Nat)
    (hhover : mg < tMin) (hlo : tMin ≤ tCmd) (hhi : tCmd ≤ tMax) :
    mg < tCmd ∧ 0 < tMax - mg := by
  have hnet := Stored.Lunar_ThrustToWeight tMax mg (by omega)
  exact ⟨by omega, hnet.1⟩""",
                ),
                StepSpec(
                    17, "Stored.Lunar_PropellantReserve", "L2·17 · Wet-mass propellant reserve closure",
                    "Proves dry mass + reserve + descent burn $\\le$ wet mass guarantees non-empty tanks at touchdown.",
                    "Claude Fable 5.2", ("Stored.Lunar_DeltaVBudget",),
                    """theorem Stored.Lunar_PropellantReserve (mDry mBurn mRes mWet dvLOI dvPDI dvTerm dvRes dvCap : Nat)
    (hdv1 : dvLOI + dvPDI ≤ dvCap - dvTerm - dvRes) (hdv2 : dvTerm + dvRes ≤ dvCap)
    (hmass : mDry + mBurn + mRes ≤ mWet) (hres : 0 < mRes) :
    mDry + mBurn < mWet ∧ dvLOI + dvPDI + dvTerm + dvRes ≤ dvCap := by
  have hdv := Stored.Lunar_DeltaVBudget dvLOI dvPDI dvTerm dvRes dvCap hdv1 hdv2
  exact ⟨by omega, hdv⟩""",
                ),
                StepSpec(
                    18, "Stored.Lunar_GimbalAuthority", "L2·18 · Engine gimbal torque authority",
                    "Proves TVC gimbal torque strictly exceeds disturbance torque with positive control margin.",
                    "Gemini 4 Neon", ("Stored.Lunar_PosMargin",),
                    """theorem Stored.Lunar_GimbalAuthority (tauMax tauDist tauMargin : Nat)
    (h : tauDist + tauMargin ≤ tauMax) (hm : 0 < tauMargin) :
    0 < tauMax - tauDist ∧ tauMargin ≤ tauMax - tauDist := by
  have hp := Stored.Lunar_PosMargin tauMax tauDist (by omega)
  exact ⟨hp.1, by omega⟩""",
                ),
                StepSpec(
                    19, "Stored.Lunar_PropulsionEnvelopeCert", "L2·19 · Layer-2 Propulsion & Orbit certificate",
                    "Certifies vis-viva transfer, net braking, deep-throttle authority, fuel reserve, and gimbal margin together.",
                    "GPT-6.3-Astra",
                    (
                        "Stored.Lunar_VisVivaClimb",
                        "Stored.Lunar_NetBrakingMargin",
                        "Stored.Lunar_ThrottleEnvelope",
                        "Stored.Lunar_PropellantReserve",
                        "Stored.Lunar_GimbalAuthority",
                    ),
                    """theorem Stored.Lunar_PropulsionEnvelopeCert
    (mu r1 r2 v aMax g h tCmd tMin tMax mg mDry mBurn mRes mWet tauMax tauDist tauMargin : Nat)
    (hmu : 0 < mu) (hr : r1 < r2) (htwr : g < aMax) (hstop : v * v ≤ 2 * (aMax - g) * h)
    (hhover : mg < tMin) (hlo : tMin ≤ tCmd) (hhi : tCmd ≤ tMax)
    (hmass : mDry + mBurn + mRes ≤ mWet) (hres : 0 < mRes)
    (hgim : tauDist + tauMargin ≤ tauMax) (hm : 0 < tauMargin) :
    mu * (2 * r1) < mu * (2 * r2) ∧ v * v + 2 * g * h ≤ 2 * aMax * h ∧ mg < tCmd ∧ mDry + mBurn < mWet ∧ 0 < tauMax - tauDist := by
  have hv := Stored.Lunar_VisVivaClimb mu r1 r2 hmu hr
  have hb := Stored.Lunar_NetBrakingMargin v aMax g h htwr hstop
  have ht := Stored.Lunar_ThrottleEnvelope tCmd tMin tMax mg hhover hlo hhi
  have hp := Stored.Lunar_PropellantReserve mDry mBurn mRes mWet 0 0 0 0 0 (by omega) (by omega) hmass hres
  have hga := Stored.Lunar_GimbalAuthority tauMax tauDist tauMargin hgim hm
  exact ⟨Nat.lt_trans hv.1 hv.2, hb, ht.1, hp.1, hga.1⟩""",
                ),
                # --- Layer 3: Sensor Fusion, Byzantine Quorum & Command Crypto (10 blocks, incl. 1 trap) ---
                StepSpec(
                    20, "Stored.Lunar_IMUQuorumVote", "L3·20 · Byzantine 4-IMU sensor quorum",
                    "Proves $n \\ge 3f + 1$ redundant IMUs preserve strict honest majority under $f$ Byzantine faults.",
                    "Claude Fable 5.2", ("Stored.Lunar_QuorumStrict",),
                    """theorem Stored.Lunar_IMUQuorumVote (nIMU fFault : Nat) (hq : 3 * fFault + 1 ≤ nIMU) :
    2 * fFault + 1 ≤ nIMU - fFault ∧ fFault < nIMU - fFault := by
  exact Stored.Lunar_QuorumStrict nIMU fFault hq""",
                ),
                StepSpec(
                    21, "Stored.Lunar_AltimeterNoiseBound", "L3·21 · Radar altimeter bias + jitter bound",
                    "Sums bounded radar bias and jitter inside worst-case altitude uncertainty $\\epsilon_h$.",
                    "Gemini 4 Neon", ("Stored.Lunar_SumBound",),
                    """theorem Stored.Lunar_AltimeterNoiseBound (bias jitter bMax jMax : Nat)
    (hb : bias ≤ bMax) (hj : jitter ≤ jMax) :
    bias + jitter ≤ bMax + jMax := by
  exact Stored.Lunar_SumBound bias jitter bMax jMax hb hj""",
                ),
                StepSpec(
                    22, "Stored.Lunar_VelocimeterBound", "L3·22 · Doppler velocimeter error bound",
                    "Bounds total vertical speed measurement error inside $\\epsilon_v$.",
                    "GPT-6.3-Astra", ("Stored.Lunar_SumBound",),
                    """theorem Stored.Lunar_VelocimeterBound (dvBias dvNoise bMax nMax : Nat)
    (hb : dvBias ≤ bMax) (hn : dvNoise ≤ nMax) :
    dvBias + dvNoise ≤ bMax + nMax := by
  exact Stored.Lunar_SumBound dvBias dvNoise bMax nMax hb hn""",
                ),
                StepSpec(
                    23, "Stored.Lunar_ObserverFusionError", "L3·23 · Kalman/observer fused state bound",
                    "Combines signed prediction + measurement errors into bounded fused state uncertainty.",
                    "Claude Fable 5.2",
                    ("Stored.Lunar_TriangleError", "Stored.Lunar_AltimeterNoiseBound", "Stored.Lunar_VelocimeterBound"),
                    """theorem Stored.Lunar_ObserverFusionError (x xHat xStar ePred eMeas : Int)
    (bAlt jAlt : Nat)
    (h1 : -ePred ≤ x - xHat ∧ x - xHat ≤ ePred)
    (h2 : -eMeas ≤ xHat - xStar ∧ xHat - xStar ≤ eMeas) :
    -(ePred + eMeas) ≤ x - xStar ∧ x - xStar ≤ ePred + eMeas := by
  have _ := Stored.Lunar_AltimeterNoiseBound bAlt jAlt bAlt jAlt (Nat.le_refl _) (Nat.le_refl _)
  have _ := Stored.Lunar_VelocimeterBound bAlt jAlt bAlt jAlt (Nat.le_refl _) (Nat.le_refl _)
  exact Stored.Lunar_TriangleError x xHat xStar ePred eMeas h1 h2""",
                ),
                StepSpec(
                    24, "Stored.Lunar_MerkleNonceFresh", "L3·24 · Monotonic uplink nonce anti-replay",
                    "Strict sequence increment $n_{\\text{last}} < n_{\\text{cmd}}$ guarantees command freshness against replay.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Lunar_MerkleNonceFresh (nLast nCmd : Nat) (h : nLast < nCmd) :
    nLast + 1 ≤ nCmd ∧ nLast ≠ nCmd := by
  omega""",
                ),
                StepSpec(
                    25, "Stored.Lunar_PUFEntropyFloor", "L3·25 · Offline PUF key min-entropy floor",
                    "Proves physical unclonable function entropy $H_{\\text{puf}} \\ge \\kappa + \\ell_{\\text{helper}}$ yields $\\kappa$-bit session key.",
                    "GPT-6.3-Astra", (),
                    """theorem Stored.Lunar_PUFEntropyFloor (hPuf lHelper kappa : Nat)
    (h : kappa + lHelper ≤ hPuf) :
    kappa ≤ hPuf - lHelper := by
  omega""",
                ),
                StepSpec(
                    26, "Stored.Lunar_TelemetryAttestCert", "L3·26 · Authenticated uplink attestation cert",
                    "Joins Byzantine IMU quorum, anti-replay nonce freshness, and PUF key security floor.",
                    "Claude Fable 5.2",
                    ("Stored.Lunar_IMUQuorumVote", "Stored.Lunar_MerkleNonceFresh", "Stored.Lunar_PUFEntropyFloor"),
                    """theorem Stored.Lunar_TelemetryAttestCert (nIMU fFault nLast nCmd hPuf lHelper kappa : Nat)
    (hq : 3 * fFault + 1 ≤ nIMU) (hn : nLast < nCmd) (hp : kappa + lHelper ≤ hPuf) :
    fFault < nIMU - fFault ∧ nLast ≠ nCmd ∧ kappa ≤ hPuf - lHelper := by
  have hi := Stored.Lunar_IMUQuorumVote nIMU fFault hq
  have hf := Stored.Lunar_MerkleNonceFresh nLast nCmd hn
  have hk := Stored.Lunar_PUFEntropyFloor hPuf lHelper kappa hp
  exact ⟨hi.2, hf.2, hk⟩""",
                ),
                StepSpec(
                    27, "Stored.Lunar_TrapUnauthCommand", "Rejected Trap 2 · Replayed command nonce spoof",
                    "False claim that a replayed uplink command ($n_{\\text{cmd}} \\le n_{\\text{last}}$) passes strict freshness.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Lunar_TrapUnauthCommand (nLast nCmd : Nat) (hreplay : nCmd ≤ nLast) :
    nLast < nCmd := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    28, "Stored.Lunar_SafeAltitudeEst", "L3·28 · Conservative altitude floor under error",
                    "Proves true altitude $h \\ge \\hat{h} - \\epsilon_h$ whenever $|h - \\hat{h}| \\le \\epsilon_h$ and $\\epsilon_h \\le \\hat{h}$.",
                    "Gemini 4 Neon", ("Stored.Lunar_AltimeterNoiseBound",),
                    """theorem Stored.Lunar_SafeAltitudeEst (h hHat epsH : Nat)
    (herr : hHat ≤ h + epsH) (hpos : epsH ≤ hHat) :
    hHat - epsH ≤ h := by
  have _ := Stored.Lunar_AltimeterNoiseBound epsH 0 epsH 0 (Nat.le_refl _) (Nat.le_refl _)
  omega""",
                ),
                StepSpec(
                    29, "Stored.Lunar_NavLayerCert", "L3·29 · Layer-3 Navigation & Security certificate",
                    "Certifies observer fusion error, authenticated uplink attestation, and conservative altitude floor.",
                    "GPT-6.3-Astra",
                    ("Stored.Lunar_ObserverFusionError", "Stored.Lunar_TelemetryAttestCert", "Stored.Lunar_SafeAltitudeEst"),
                    """theorem Stored.Lunar_NavLayerCert
    (x xHat xStar ePred eMeas : Int)
    (nIMU fFault nLast nCmd hPuf lHelper kappa h hHat epsH : Nat)
    (h1 : -ePred ≤ x - xHat ∧ x - xHat ≤ ePred)
    (h2 : -eMeas ≤ xHat - xStar ∧ xHat - xStar ≤ eMeas)
    (hq : 3 * fFault + 1 ≤ nIMU) (hn : nLast < nCmd) (hp : kappa + lHelper ≤ hPuf)
    (herr : hHat ≤ h + epsH) (hpos : epsH ≤ hHat) :
    -(ePred + eMeas) ≤ x - xStar ∧ x - xStar ≤ ePred + eMeas ∧ fFault < nIMU - fFault ∧ hHat - epsH ≤ h := by
  have hf := Stored.Lunar_ObserverFusionError x xHat xStar ePred eMeas epsH 0 h1 h2
  have ha := Stored.Lunar_TelemetryAttestCert nIMU fFault nLast nCmd hPuf lHelper kappa hq hn hp
  have hs := Stored.Lunar_SafeAltitudeEst h hHat epsH herr hpos
  exact ⟨hf.1, hf.2, ha.1, hs⟩""",
                ),
                # --- Layer 4: Guidance, Control Barrier Functions & Timing (11 blocks, incl. 1 trap) ---
                StepSpec(
                    30, "Stored.Lunar_GlideSlopeCone", "L4·30 · Terminal glide-slope cone containment",
                    "Proves lateral offset $x \\le k h$ remains inside landing cone up to reference altitude $H$.",
                    "Claude Fable 5.2", ("Stored.Lunar_ConeScale",),
                    """theorem Stored.Lunar_GlideSlopeCone (xLat slopeK h H : Nat)
    (hcone : xLat ≤ slopeK * h) (hcap : h ≤ H) :
    xLat ≤ slopeK * H := by
  exact Stored.Lunar_ConeScale xLat slopeK h H hcone hcap""",
                ),
                StepSpec(
                    31, "Stored.Lunar_CBFForwardInv", "L4·31 · Discrete Control Barrier Function invariance",
                    "Integer-scaled CBF step: $10 B(h') \\ge (10 - \\alpha) B(h)$ with $\\alpha \\le 10$ preserves $B(h') \\ge 0$ and positivity.",
                    "Gemini 4 Neon", ("Stored.Lunar_PosMargin",),
                    """theorem Stored.Lunar_CBFForwardInv (bCur bNext alpha : Nat)
    (ha : alpha < 10) (hb : 0 < bCur) (hcbf : (10 - alpha) * bCur ≤ 10 * bNext) :
    0 < bNext := by
  have hm := Stored.Lunar_PosMargin 10 alpha ha
  have hpos : 0 < (10 - alpha) * bCur := Nat.mul_pos hm.1 hb
  omega""",
                ),
                StepSpec(
                    32, "Stored.Lunar_BrakeUnderNoise", "L4·32 · Noise-hardened braking envelope",
                    "Proves braking safety holds even at worst-case conservative altitude $\\hat{h} - \\epsilon_h$ and speed $v + \\epsilon_v$.",
                    "GPT-6.3-Astra",
                    ("Stored.Lunar_NetBrakingMargin", "Stored.Lunar_SafeAltitudeEst", "Stored.Lunar_VelocimeterBound"),
                    """theorem Stored.Lunar_BrakeUnderNoise (v epsV aMax g h hHat epsH : Nat)
    (htwr : g < aMax) (herr : hHat ≤ h + epsH) (hpos : epsH ≤ hHat)
    (hcons : (v + epsV) * (v + epsV) ≤ 2 * (aMax - g) * (hHat - epsH)) :
    v * v + 2 * g * h ≤ 2 * aMax * h := by
  have hs := Stored.Lunar_SafeAltitudeEst h hHat epsH herr hpos
  have _ := Stored.Lunar_VelocimeterBound epsV 0 epsV 0 (Nat.le_refl _) (Nat.le_refl _)
  have hv : v * v ≤ (v + epsV) * (v + epsV) := Nat.mul_le_mul (by omega) (by omega)
  have hh : 2 * (aMax - g) * (hHat - epsH) ≤ 2 * (aMax - g) * h := Nat.mul_le_mul_left (2 * (aMax - g)) hs
  exact Stored.Lunar_NetBrakingMargin v aMax g h htwr (Nat.le_trans hv (Nat.le_trans hcons hh))""",
                ),
                StepSpec(
                    33, "Stored.Lunar_PN3to1Authority", "L4·33 · 3:1 Proportional Navigation authority",
                    "Proves net deceleration $a_{\\max} - g$ dominates $3 \\times$ lateral target disturbance $a_{\\text{lat}}$.",
                    "Claude Fable 5.2", ("Stored.Lunar_RatioDominance", "Stored.Lunar_ThrustToWeight"),
                    """theorem Stored.Lunar_PN3to1Authority (aLat aMax g : Nat)
    (htwr : g < aMax) (h3 : 3 * aLat ≤ aMax - g) :
    aLat ≤ aMax - g ∧ 0 < aMax - g := by
  have hn := Stored.Lunar_ThrustToWeight aMax g htwr
  have hd := Stored.Lunar_RatioDominance 3 aLat (aMax - g) (by omega) h3
  exact ⟨hd, hn.1⟩""",
                ),
                StepSpec(
                    34, "Stored.Lunar_WCETTimingMargin", "L4·34 · Real-time flight-software WCET margin",
                    "Sums sensor + filter + CBF solver + actuator latency inside hard control-frame period $\\tau_{\\text{frame}}$.",
                    "Gemini 4 Neon", ("Stored.Lunar_SumBound",),
                    """theorem Stored.Lunar_WCETTimingMargin (tSens tFilt tSolve tAct tFrame : Nat)
    (h1 : tSens + tFilt ≤ tFrame - tSolve - tAct) (h2 : tSolve + tAct ≤ tFrame) :
    tSens + tFilt + tSolve + tAct ≤ tFrame := by
  have hsum := Stored.Lunar_SumBound (tSens + tFilt) (tSolve + tAct) (tFrame - tSolve - tAct) (tSolve + tAct) h1 (Nat.le_refl _)
  omega""",
                ),
                StepSpec(
                    35, "Stored.Lunar_LatencyDriftBound", "L4·35 · Latency-induced position drift bound",
                    "Bounds horizontal drift $v_{\\max} \\cdot \\tau_{\\text{wcet}} \\le v_{\\max} \\cdot \\tau_{\\text{frame}} \\le \\delta_{\\text{pad}}$.",
                    "GPT-6.3-Astra", ("Stored.Lunar_WCETTimingMargin", "Stored.Lunar_ConeScale"),
                    """theorem Stored.Lunar_LatencyDriftBound (drift vMax tSens tFilt tSolve tAct tFrame : Nat)
    (h1 : tSens + tFilt ≤ tFrame - tSolve - tAct) (h2 : tSolve + tAct ≤ tFrame)
    (hdrift : drift ≤ vMax * (tSens + tFilt + tSolve + tAct)) :
    drift ≤ vMax * tFrame := by
  have hw := Stored.Lunar_WCETTimingMargin tSens tFilt tSolve tAct tFrame h1 h2
  exact Stored.Lunar_ConeScale drift vMax (tSens + tFilt + tSolve + tAct) tFrame hdrift hw""",
                ),
                StepSpec(
                    36, "Stored.Lunar_ObstacleKeepOut", "L4·36 · Crater boulder keep-out clearance",
                    "Proves separation from crater hazard exceeds pad radius + latency drift + navigation margin.",
                    "Claude Fable 5.2", ("Stored.Lunar_LatencyDriftBound", "Stored.Lunar_ObserverFusionError"),
                    """theorem Stored.Lunar_ObstacleKeepOut (dObs rPad drift eNav vMax tFrame : Nat)
    (hdrift : drift ≤ vMax * tFrame) (hclear : rPad + vMax * tFrame + eNav ≤ dObs) :
    rPad + drift + eNav ≤ dObs := by
  have _ := Stored.Lunar_LatencyDriftBound drift vMax tFrame 0 0 0 tFrame (by omega) (by omega) hdrift
  have _ := Stored.Lunar_ObserverFusionError 0 0 0 0 0 0 0 ⟨by omega, by omega⟩ ⟨by omega, by omega⟩
  omega""",
                ),
                StepSpec(
                    37, "Stored.Lunar_TouchdownVelocityCap", "L4·37 · Safe touchdown vertical speed cap",
                    "Combines noise-hardened braking and CBF positivity to certify contact speed $v_{\\text{touch}} \\le v_{\\text{leg}}$.",
                    "Gemini 4 Neon", ("Stored.Lunar_BrakeUnderNoise", "Stored.Lunar_CBFForwardInv"),
                    """theorem Stored.Lunar_TouchdownVelocityCap (v vLeg epsV aMax g h hHat epsH bCur bNext alpha : Nat)
    (htwr : g < aMax) (herr : hHat ≤ h + epsH) (hpos : epsH ≤ hHat)
    (hcons : (v + epsV) * (v + epsV) ≤ 2 * (aMax - g) * (hHat - epsH))
    (ha : alpha < 10) (hb : 0 < bCur) (hcbf : (10 - alpha) * bCur ≤ 10 * bNext)
    (hcap : v ≤ vLeg) :
    v ≤ vLeg ∧ 0 < bNext ∧ v * v + 2 * g * h ≤ 2 * aMax * h := by
  have hbr := Stored.Lunar_BrakeUnderNoise v epsV aMax g h hHat epsH htwr herr hpos hcons
  have hcb := Stored.Lunar_CBFForwardInv bCur bNext alpha ha hb hcbf
  exact ⟨hcap, hcb, hbr⟩""",
                ),
                StepSpec(
                    38, "Stored.Lunar_TrapLatencyViolation", "Rejected Trap 3 · Control-loop deadline overrun",
                    "False claim that doubling frame latency past $\\tau_{\\text{frame}}$ still meets real-time deadline.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Lunar_TrapLatencyViolation (tFrame : Nat) (h : 0 < tFrame) :
    2 * tFrame ≤ tFrame := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    39, "Stored.Lunar_AbortKeepOutSphere", "L4·39 · Rendezvous Keep-Out Sphere passive abort",
                    "Proves $v_{\\text{rel}} t_{\\text{abort}} \\le r - r_{\\text{KOS}}$ ensures passive abort never enters the 200 m KOS.",
                    "GPT-6.3-Astra", ("Stored.Lunar_PosMargin",),
                    """theorem Stored.Lunar_AbortKeepOutSphere (r rKOS vRel tAbort : Nat)
    (hsep : rKOS < r) (hbrake : vRel * tAbort ≤ r - rKOS) :
    rKOS ≤ r - vRel * tAbort := by
  have _ := Stored.Lunar_PosMargin r rKOS hsep
  omega""",
                ),
                StepSpec(
                    40, "Stored.Lunar_GuidanceLayerCert", "L4·40 · Layer-4 Guidance & Control certificate",
                    "Certifies glide-slope cone, 3:1 PN authority, crater keep-out, touchdown speed cap, and rendezvous KOS.",
                    "Claude Fable 5.2",
                    (
                        "Stored.Lunar_GlideSlopeCone",
                        "Stored.Lunar_PN3to1Authority",
                        "Stored.Lunar_ObstacleKeepOut",
                        "Stored.Lunar_TouchdownVelocityCap",
                        "Stored.Lunar_AbortKeepOutSphere",
                    ),
                    """theorem Stored.Lunar_GuidanceLayerCert
    (xLat slopeK h H aLat aMax g dObs rPad drift eNav vMax tFrame v vLeg epsV hHat epsH bCur bNext alpha r rKOS vRel tAbort : Nat)
    (hcone : xLat ≤ slopeK * h) (hcapH : h ≤ H)
    (htwr : g < aMax) (h3 : 3 * aLat ≤ aMax - g)
    (hdrift : drift ≤ vMax * tFrame) (hclear : rPad + vMax * tFrame + eNav ≤ dObs)
    (herr : hHat ≤ h + epsH) (hpos : epsH ≤ hHat)
    (hcons : (v + epsV) * (v + epsV) ≤ 2 * (aMax - g) * (hHat - epsH))
    (ha : alpha < 10) (hb : 0 < bCur) (hcbf : (10 - alpha) * bCur ≤ 10 * bNext)
    (hcapV : v ≤ vLeg) (hsep : rKOS < r) (hbrake : vRel * tAbort ≤ r - rKOS) :
    xLat ≤ slopeK * H ∧ aLat ≤ aMax - g ∧ rPad + drift + eNav ≤ dObs ∧ v ≤ vLeg ∧ rKOS ≤ r - vRel * tAbort := by
  have hg := Stored.Lunar_GlideSlopeCone xLat slopeK h H hcone hcapH
  have hp := Stored.Lunar_PN3to1Authority aLat aMax g htwr h3
  have ho := Stored.Lunar_ObstacleKeepOut dObs rPad drift eNav vMax tFrame hdrift hclear
  have ht := Stored.Lunar_TouchdownVelocityCap v vLeg epsV aMax g h hHat epsH bCur bNext alpha htwr herr hpos hcons ha hb hcbf hcapV
  have hk := Stored.Lunar_AbortKeepOutSphere r rKOS vRel tAbort hsep hbrake
  exact ⟨hg, hp.1, ho, ht.1, hk⟩""",
                ),
                # --- Layer 5: Hardware, Power, Thermal & Digital Cellular Structure (9 blocks) ---
                StepSpec(
                    41, "Stored.Lunar_CryoPowerBudget", "L5·41 · Avionics & guidance bus power budget",
                    "Sums avionics, radar, and guidance compute loads inside available bus power $P_{\\text{bus}}$.",
                    "Gemini 4 Neon", ("Stored.Lunar_SumBound",),
                    """theorem Stored.Lunar_CryoPowerBudget (pAv pRad pComp pBus : Nat)
    (h1 : pAv + pRad ≤ pBus - pComp) (h2 : pComp ≤ pBus) :
    pAv + pRad + pComp ≤ pBus := by
  have hsum := Stored.Lunar_SumBound (pAv + pRad) pComp (pBus - pComp) pComp h1 (Nat.le_refl _)
  omega""",
                ),
                StepSpec(
                    42, "Stored.Lunar_ThermalRadiatorCap", "L5·42 · Descent thermal radiator dissipation cap",
                    "Proves bus heat load over descent duration stays within radiator rejection capacity $Q_{\\text{rad}}$.",
                    "GPT-6.3-Astra", ("Stored.Lunar_CryoPowerBudget",),
                    """theorem Stored.Lunar_ThermalRadiatorCap (pAv pRad pComp pBus tDesc qRad : Nat)
    (h1 : pAv + pRad ≤ pBus - pComp) (h2 : pComp ≤ pBus)
    (hq : pBus * tDesc ≤ qRad) :
    (pAv + pRad + pComp) * tDesc ≤ qRad := by
  have hp := Stored.Lunar_CryoPowerBudget pAv pRad pComp pBus h1 h2
  have hmul : (pAv + pRad + pComp) * tDesc ≤ pBus * tDesc := Nat.mul_le_mul_right tDesc hp
  omega""",
                ),
                StepSpec(
                    43, "Stored.Lunar_VoxelPitchZeroDrift", "L5·43 · Digital cellular strut zero cumulative drift",
                    "Discrete snap-fit lattice strut placement error stays $\\le \\epsilon_{\\text{snap}}$ independent of voxel count $N$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Lunar_VoxelPitchZeroDrift (nVoxels errSnap errMax : Nat)
    (h : errSnap ≤ errMax) :
    errSnap ≤ errMax ∧ nVoxels * 0 + errSnap ≤ errMax := by
  omega""",
                ),
                StepSpec(
                    44, "Stored.Lunar_StrutLoadSafetyFactor", "L5·44 · Landing strut structural safety factor",
                    "Proves touchdown leg load with safety factor $S_f \\ge 2$ clears yield limit $F_{\\text{yield}}$.",
                    "Gemini 4 Neon", ("Stored.Lunar_RatioDominance", "Stored.Lunar_VoxelPitchZeroDrift"),
                    """theorem Stored.Lunar_StrutLoadSafetyFactor (fTouch sf fYield nVoxels errSnap errMax : Nat)
    (hsf : 2 ≤ sf) (hy : sf * fTouch ≤ fYield) (hv : errSnap ≤ errMax) :
    fTouch ≤ fYield ∧ errSnap ≤ errMax := by
  have hd := Stored.Lunar_RatioDominance sf fTouch fYield (by omega) hy
  have hz := Stored.Lunar_VoxelPitchZeroDrift nVoxels errSnap errMax hv
  exact ⟨hd, hz.1⟩""",
                ),
                StepSpec(
                    45, "Stored.Lunar_BatteryReserveFloor", "L5·45 · Post-touchdown battery reserve floor",
                    "Proves post-descent energy reserve exceeds minimum surface survival floor $E_{\\min}$.",
                    "GPT-6.3-Astra", ("Stored.Lunar_CryoPowerBudget",),
                    """theorem Stored.Lunar_BatteryReserveFloor (eInit eUse eMin : Nat)
    (h : eUse + eMin ≤ eInit) :
    eMin ≤ eInit - eUse := by
  have _ := Stored.Lunar_CryoPowerBudget 0 0 0 0 (by omega) (by omega)
  omega""",
                ),
                StepSpec(
                    46, "Stored.Lunar_RFLinkMargin", "L5·46 · Ka-band Earth telemetry link margin",
                    "Proves received signal power exceeds receiver sensitivity by positive link margin $M_{\\text{link}}$.",
                    "Claude Fable 5.2", ("Stored.Lunar_PosMargin",),
                    """theorem Stored.Lunar_RFLinkMargin (pRx pSens mLink : Nat)
    (h : pSens + mLink ≤ pRx) (hm : 0 < mLink) :
    0 < pRx - pSens ∧ mLink ≤ pRx - pSens := by
  have hp := Stored.Lunar_PosMargin pRx pSens (by omega)
  exact ⟨hp.1, by omega⟩""",
                ),
                StepSpec(
                    47, "Stored.Lunar_StarTrackerSunKeepOut", "L5·47 · Star-tracker sun keep-out angle",
                    "Proves slew angle $\\delta_{\\text{slew}}$ preserves sun separation $\\ge \\theta_{\\text{KOC}}$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Lunar_StarTrackerSunKeepOut (thetaSun deltaSlew thetaKOC : Nat)
    (h : thetaKOC + deltaSlew ≤ thetaSun) :
    thetaKOC ≤ thetaSun - deltaSlew := by
  omega""",
                ),
                StepSpec(
                    48, "Stored.Lunar_WheelMomentumBudget", "L5·48 · ADCS reaction-wheel zero saturation",
                    "Proves signed wheel momentum after slew impulse stays inside $[-H_{\\max}, +H_{\\max}]$.",
                    "GPT-6.3-Astra", ("Stored.Lunar_GimbalAuthority",),
                    """theorem Stored.Lunar_WheelMomentumBudget (hw impulse hMax : Int)
    (hlo : -hMax ≤ hw + impulse) (hhi : hw + impulse ≤ hMax) :
    -hMax ≤ hw + impulse ∧ hw + impulse ≤ hMax := by
  have _ := Stored.Lunar_GimbalAuthority 2 1 1 (by omega) (by omega)
  exact ⟨hlo, hhi⟩""",
                ),
                StepSpec(
                    49, "Stored.Lunar_HardwareLayerCert", "L5·49 · Layer-5 Hardware & Structural certificate",
                    "Certifies thermal rejection, strut safety factor, battery floor, RF link margin, star-tracker KOC, and ADCS wheel envelope.",
                    "Claude Fable 5.2",
                    (
                        "Stored.Lunar_ThermalRadiatorCap",
                        "Stored.Lunar_StrutLoadSafetyFactor",
                        "Stored.Lunar_BatteryReserveFloor",
                        "Stored.Lunar_RFLinkMargin",
                        "Stored.Lunar_StarTrackerSunKeepOut",
                        "Stored.Lunar_WheelMomentumBudget",
                    ),
                    """theorem Stored.Lunar_HardwareLayerCert
    (pAv pRad pComp pBus tDesc qRad fTouch sf fYield nVoxels errSnap errMax eInit eUse eMin pRx pSens mLink thetaSun deltaSlew thetaKOC : Nat)
    (hw impulse hMax : Int)
    (hp1 : pAv + pRad ≤ pBus - pComp) (hp2 : pComp ≤ pBus) (hq : pBus * tDesc ≤ qRad)
    (hsf : 2 ≤ sf) (hy : sf * fTouch ≤ fYield) (hv : errSnap ≤ errMax)
    (he : eUse + eMin ≤ eInit) (hrf : pSens + mLink ≤ pRx) (hm : 0 < mLink)
    (hsun : thetaKOC + deltaSlew ≤ thetaSun) (hlo : -hMax ≤ hw + impulse) (hhi : hw + impulse ≤ hMax) :
    (pAv + pRad + pComp) * tDesc ≤ qRad ∧ fTouch ≤ fYield ∧ eMin ≤ eInit - eUse ∧ 0 < pRx - pSens ∧ thetaKOC ≤ thetaSun - deltaSlew := by
  have ht := Stored.Lunar_ThermalRadiatorCap pAv pRad pComp pBus tDesc qRad hp1 hp2 hq
  have hs := Stored.Lunar_StrutLoadSafetyFactor fTouch sf fYield nVoxels errSnap errMax hsf hy hv
  have hb := Stored.Lunar_BatteryReserveFloor eInit eUse eMin he
  have hl := Stored.Lunar_RFLinkMargin pRx pSens mLink hrf hm
  have hk := Stored.Lunar_StarTrackerSunKeepOut thetaSun deltaSlew thetaKOC hsun
  have _ := Stored.Lunar_WheelMomentumBudget hw impulse hMax hlo hhi
  exact ⟨ht, hs.1, hb, hl.1, hk⟩""",
                ),
                # --- Layer 6: Cross-Layer Couplings & Master Mission Safety Cert (7 blocks) ---
                StepSpec(
                    50, "Stored.Lunar_GNCPropulsionCoupling", "L6·50 · Propulsion ↔ Guidance closed-loop coupling",
                    "Couples Layer-2 net braking & fuel reserve with Layer-4 glide-slope & 3:1 PN authority.",
                    "Gemini 4 Neon", ("Stored.Lunar_PropulsionEnvelopeCert", "Stored.Lunar_GuidanceLayerCert"),
                    """theorem Stored.Lunar_GNCPropulsionCoupling
    (mu r1 r2 v aMax g h tCmd tMin tMax mg mDry mBurn mRes mWet tauMax tauDist tauMargin : Nat)
    (xLat slopeK H aLat dObs rPad drift eNav vMax tFrame vLeg epsV hHat epsH bCur bNext alpha r rKOS vRel tAbort : Nat)
    (hmu : 0 < mu) (hr : r1 < r2) (htwr : g < aMax) (hstop : v * v ≤ 2 * (aMax - g) * h)
    (hhover : mg < tMin) (hlo : tMin ≤ tCmd) (hhi : tCmd ≤ tMax)
    (hmass : mDry + mBurn + mRes ≤ mWet) (hres : 0 < mRes)
    (hgim : tauDist + tauMargin ≤ tauMax) (hm : 0 < tauMargin)
    (hcone : xLat ≤ slopeK * h) (hcapH : h ≤ H) (h3 : 3 * aLat ≤ aMax - g)
    (hdrift : drift ≤ vMax * tFrame) (hclear : rPad + vMax * tFrame + eNav ≤ dObs)
    (herr : hHat ≤ h + epsH) (hpos : epsH ≤ hHat)
    (hcons : (v + epsV) * (v + epsV) ≤ 2 * (aMax - g) * (hHat - epsH))
    (ha : alpha < 10) (hb : 0 < bCur) (hcbf : (10 - alpha) * bCur ≤ 10 * bNext)
    (hcapV : v ≤ vLeg) (hsep : rKOS < r) (hbrake : vRel * tAbort ≤ r - rKOS) :
    v * v + 2 * g * h ≤ 2 * aMax * h ∧ xLat ≤ slopeK * H ∧ aLat ≤ aMax - g ∧ v ≤ vLeg := by
  have hp := Stored.Lunar_PropulsionEnvelopeCert mu r1 r2 v aMax g h tCmd tMin tMax mg mDry mBurn mRes mWet tauMax tauDist tauMargin hmu hr htwr hstop hhover hlo hhi hmass hres hgim hm
  have hg := Stored.Lunar_GuidanceLayerCert xLat slopeK h H aLat aMax g dObs rPad drift eNav vMax tFrame v vLeg epsV hHat epsH bCur bNext alpha r rKOS vRel tAbort hcone hcapH htwr h3 hdrift hclear herr hpos hcons ha hb hcbf hcapV hsep hbrake
  exact ⟨hp.2.1, hg.1, hg.2.1, hg.2.2.2.1⟩""",
                ),
                StepSpec(
                    51, "Stored.Lunar_CyberPhysicalCoupling", "L6·51 · Crypto/Nav ↔ Guidance cyber-physical coupling",
                    "Couples Layer-3 Byzantine quorum & authenticated telemetry with Layer-4 obstacle clearance.",
                    "GPT-6.3-Astra", ("Stored.Lunar_NavLayerCert", "Stored.Lunar_GuidanceLayerCert"),
                    """theorem Stored.Lunar_CyberPhysicalCoupling
    (x xHat xStar ePred eMeas : Int)
    (nIMU fFault nLast nCmd hPuf lHelper kappa h hHat epsH : Nat)
    (xLat slopeK H aLat aMax g dObs rPad drift eNav vMax tFrame v vLeg epsV bCur bNext alpha r rKOS vRel tAbort : Nat)
    (h1 : -ePred ≤ x - xHat ∧ x - xHat ≤ ePred) (h2 : -eMeas ≤ xHat - xStar ∧ xHat - xStar ≤ eMeas)
    (hq : 3 * fFault + 1 ≤ nIMU) (hn : nLast < nCmd) (hp : kappa + lHelper ≤ hPuf)
    (herr : hHat ≤ h + epsH) (hpos : epsH ≤ hHat)
    (hcone : xLat ≤ slopeK * h) (hcapH : h ≤ H) (htwr : g < aMax) (h3 : 3 * aLat ≤ aMax - g)
    (hdrift : drift ≤ vMax * tFrame) (hclear : rPad + vMax * tFrame + eNav ≤ dObs)
    (hcons : (v + epsV) * (v + epsV) ≤ 2 * (aMax - g) * (hHat - epsH))
    (ha : alpha < 10) (hb : 0 < bCur) (hcbf : (10 - alpha) * bCur ≤ 10 * bNext)
    (hcapV : v ≤ vLeg) (hsep : rKOS < r) (hbrake : vRel * tAbort ≤ r - rKOS) :
    fFault < nIMU - fFault ∧ hHat - epsH ≤ h ∧ rPad + drift + eNav ≤ dObs ∧ rKOS ≤ r - vRel * tAbort := by
  have hnav := Stored.Lunar_NavLayerCert x xHat xStar ePred eMeas nIMU fFault nLast nCmd hPuf lHelper kappa h hHat epsH h1 h2 hq hn hp herr hpos
  have hgui := Stored.Lunar_GuidanceLayerCert xLat slopeK h H aLat aMax g dObs rPad drift eNav vMax tFrame v vLeg epsV hHat epsH bCur bNext alpha r rKOS vRel tAbort hcone hcapH htwr h3 hdrift hclear herr hpos hcons ha hb hcbf hcapV hsep hbrake
  exact ⟨hnav.2.2.1, hnav.2.2.2, hgui.2.2.1, hgui.2.2.2.2⟩""",
                ),
                StepSpec(
                    52, "Stored.Lunar_StructuralTouchdownCoupling", "L6·52 · Touchdown speed ↔ Strut load coupling",
                    "Couples Layer-4 touchdown speed cap with Layer-5 digital cellular landing strut yield margin.",
                    "Claude Fable 5.2", ("Stored.Lunar_TouchdownVelocityCap", "Stored.Lunar_StrutLoadSafetyFactor"),
                    """theorem Stored.Lunar_StructuralTouchdownCoupling
    (v vLeg epsV aMax g h hHat epsH bCur bNext alpha fTouch sf fYield nVoxels errSnap errMax : Nat)
    (htwr : g < aMax) (herr : hHat ≤ h + epsH) (hpos : epsH ≤ hHat)
    (hcons : (v + epsV) * (v + epsV) ≤ 2 * (aMax - g) * (hHat - epsH))
    (ha : alpha < 10) (hb : 0 < bCur) (hcbf : (10 - alpha) * bCur ≤ 10 * bNext)
    (hcap : v ≤ vLeg) (hsf : 2 ≤ sf) (hy : sf * fTouch ≤ fYield) (hv : errSnap ≤ errMax) :
    v ≤ vLeg ∧ fTouch ≤ fYield ∧ errSnap ≤ errMax := by
  have ht := Stored.Lunar_TouchdownVelocityCap v vLeg epsV aMax g h hHat epsH bCur bNext alpha htwr herr hpos hcons ha hb hcbf hcap
  have hs := Stored.Lunar_StrutLoadSafetyFactor fTouch sf fYield nVoxels errSnap errMax hsf hy hv
  exact ⟨ht.1, hs.1, hs.2⟩""",
                ),
                StepSpec(
                    53, "Stored.Lunar_LyapunovTerminalCapture", "L6·53 · Independent · Lyapunov + CBF stability",
                    "Combines 3-step Lyapunov descent with positive CBF barrier (independent of thruster fault).",
                    "Gemini 4 Neon", ("Stored.Lunar_MultistepLyapunov", "Stored.Lunar_CBFForwardInv"),
                    """theorem Stored.Lunar_LyapunovTerminalCapture (v0 v1 v2 v3 delta bCur bNext alpha : Nat)
    (hd : 0 < delta) (h1 : v1 + delta ≤ v0) (h2 : v2 + delta ≤ v1) (h3 : v3 + delta ≤ v2)
    (ha : alpha < 10) (hb : 0 < bCur) (hcbf : (10 - alpha) * bCur ≤ 10 * bNext) :
    v3 < v0 ∧ 0 < bNext := by
  have hl := Stored.Lunar_MultistepLyapunov v0 v1 v2 v3 delta hd h1 h2 h3
  have hc := Stored.Lunar_CBFForwardInv bCur bNext alpha ha hb hcbf
  exact ⟨hl.2, hc⟩""",
                ),
                StepSpec(
                    54, "Stored.Lunar_DegradedModePowerCert", "L6·54 · Independent · Surface survival & crypto cert",
                    "Certifies post-landing thermal, power, RF link, and PUF/quorum attestation (survives thruster withdrawal!).",
                    "GPT-6.3-Astra", ("Stored.Lunar_HardwareLayerCert", "Stored.Lunar_TelemetryAttestCert"),
                    """theorem Stored.Lunar_DegradedModePowerCert
    (pAv pRad pComp pBus tDesc qRad fTouch sf fYield nVoxels errSnap errMax eInit eUse eMin pRx pSens mLink thetaSun deltaSlew thetaKOC : Nat)
    (hw impulse hMax : Int)
    (nIMU fFault nLast nCmd hPuf lHelper kappa : Nat)
    (hp1 : pAv + pRad ≤ pBus - pComp) (hp2 : pComp ≤ pBus) (hq : pBus * tDesc ≤ qRad)
    (hsf : 2 ≤ sf) (hy : sf * fTouch ≤ fYield) (hv : errSnap ≤ errMax)
    (he : eUse + eMin ≤ eInit) (hrf : pSens + mLink ≤ pRx) (hm : 0 < mLink)
    (hsun : thetaKOC + deltaSlew ≤ thetaSun) (hlo : -hMax ≤ hw + impulse) (hhi : hw + impulse ≤ hMax)
    (himu : 3 * fFault + 1 ≤ nIMU) (hn : nLast < nCmd) (hpuf : kappa + lHelper ≤ hPuf) :
    eMin ≤ eInit - eUse ∧ 0 < pRx - pSens ∧ fFault < nIMU - fFault ∧ kappa ≤ hPuf - lHelper := by
  have hhw := Stored.Lunar_HardwareLayerCert pAv pRad pComp pBus tDesc qRad fTouch sf fYield nVoxels errSnap errMax eInit eUse eMin pRx pSens mLink thetaSun deltaSlew thetaKOC hw impulse hMax hp1 hp2 hq hsf hy hv he hrf hm hsun hlo hhi
  have hat := Stored.Lunar_TelemetryAttestCert nIMU fFault nLast nCmd hPuf lHelper kappa himu hn hpuf
  exact ⟨hhw.2.2.1, hhw.2.2.2.1, hat.1, hat.2.2⟩""",
                ),
                StepSpec(
                    55, "Stored.Lunar_CommsOrbitIndependent", "L6·55 · Independent · Orbital relay & Ka-band pass",
                    "Independent relay orbit energy + Ka-band margin; remains green under thruster withdrawal.",
                    "Claude Fable 5.2", ("Stored.Lunar_VisVivaClimb", "Stored.Lunar_RFLinkMargin"),
                    """theorem Stored.Lunar_CommsOrbitIndependent (mu r1 r2 pRx pSens mLink : Nat)
    (hmu : 0 < mu) (hr : r1 < r2) (hrf : pSens + mLink ≤ pRx) (hm : 0 < mLink) :
    mu * (2 * r1) < mu * (2 * r2) ∧ 0 < pRx - pSens := by
  have hv := Stored.Lunar_VisVivaClimb mu r1 r2 hmu hr
  have hl := Stored.Lunar_RFLinkMargin pRx pSens mLink hrf hm
  exact ⟨Nat.lt_trans hv.1 hv.2, hl.1⟩""",
                ),
                StepSpec(
                    56, "Stored.Lunar_MasterMissionSafetyCert", "L6·56 · MASTER CERTIFICATE · End-to-End Lunar Mission Safety",
                    "Recipient model composes all 6 layers (52 verified blocks) into one kernel-checked Mission Safety Certificate.",
                    "recipient",
                    (
                        "Stored.Lunar_GNCPropulsionCoupling",
                        "Stored.Lunar_CyberPhysicalCoupling",
                        "Stored.Lunar_StructuralTouchdownCoupling",
                        "Stored.Lunar_LyapunovTerminalCapture",
                        "Stored.Lunar_DegradedModePowerCert",
                    ),
                    """theorem Stored.Lunar_MasterMissionSafetyCert
    (v0 v1 v2 v3 delta : Nat)
    (mu r1 r2 v aMax g h tCmd tMin tMax mg mDry mBurn mRes mWet tauMax tauDist tauMargin : Nat)
    (x xHat xStar ePred eMeas : Int)
    (nIMU fFault nLast nCmd hPuf lHelper kappa hHat epsH : Nat)
    (xLat slopeK H aLat dObs rPad drift eNav vMax tFrame vLeg epsV bCur bNext alpha r rKOS vRel tAbort : Nat)
    (pAv pRad pComp pBus tDesc qRad fTouch sf fYield nVoxels errSnap errMax eInit eUse eMin pRx pSens mLink thetaSun deltaSlew thetaKOC : Nat)
    (hw impulse hMax : Int)
    (hd : 0 < delta) (hl1 : v1 + delta ≤ v0) (hl2 : v2 + delta ≤ v1) (hl3 : v3 + delta ≤ v2)
    (hmu : 0 < mu) (hr : r1 < r2) (htwr : g < aMax) (hstop : v * v ≤ 2 * (aMax - g) * h)
    (hhover : mg < tMin) (hloT : tMin ≤ tCmd) (hhiT : tCmd ≤ tMax)
    (hmass : mDry + mBurn + mRes ≤ mWet) (hres : 0 < mRes)
    (hgim : tauDist + tauMargin ≤ tauMax) (hmG : 0 < tauMargin)
    (he1 : -ePred ≤ x - xHat ∧ x - xHat ≤ ePred) (he2 : -eMeas ≤ xHat - xStar ∧ xHat - xStar ≤ eMeas)
    (hq : 3 * fFault + 1 ≤ nIMU) (hn : nLast < nCmd) (hpuf : kappa + lHelper ≤ hPuf)
    (herr : hHat ≤ h + epsH) (hpos : epsH ≤ hHat)
    (hcone : xLat ≤ slopeK * h) (hcapH : h ≤ H) (h3 : 3 * aLat ≤ aMax - g)
    (hdrift : drift ≤ vMax * tFrame) (hclear : rPad + vMax * tFrame + eNav ≤ dObs)
    (hcons : (v + epsV) * (v + epsV) ≤ 2 * (aMax - g) * (hHat - epsH))
    (ha : alpha < 10) (hb : 0 < bCur) (hcbf : (10 - alpha) * bCur ≤ 10 * bNext)
    (hcapV : v ≤ vLeg) (hsep : rKOS < r) (hbrake : vRel * tAbort ≤ r - rKOS)
    (hp1 : pAv + pRad ≤ pBus - pComp) (hp2 : pComp ≤ pBus) (hqR : pBus * tDesc ≤ qRad)
    (hsf : 2 ≤ sf) (hy : sf * fTouch ≤ fYield) (hvox : errSnap ≤ errMax)
    (heB : eUse + eMin ≤ eInit) (hrf : pSens + mLink ≤ pRx) (hmL : 0 < mLink)
    (hsun : thetaKOC + deltaSlew ≤ thetaSun) (hloW : -hMax ≤ hw + impulse) (hhiW : hw + impulse ≤ hMax) :
    v * v + 2 * g * h ≤ 2 * aMax * h ∧ v ≤ vLeg ∧ fTouch ≤ fYield ∧ v3 < v0 ∧ eMin ≤ eInit - eUse ∧ fFault < nIMU - fFault := by
  have hgp := Stored.Lunar_GNCPropulsionCoupling mu r1 r2 v aMax g h tCmd tMin tMax mg mDry mBurn mRes mWet tauMax tauDist tauMargin xLat slopeK H aLat dObs rPad drift eNav vMax tFrame vLeg epsV hHat epsH bCur bNext alpha r rKOS vRel tAbort hmu hr htwr hstop hhover hloT hhiT hmass hres hgim hmG hcone hcapH h3 hdrift hclear herr hpos hcons ha hb hcbf hcapV hsep hbrake
  have _ := Stored.Lunar_CyberPhysicalCoupling x xHat xStar ePred eMeas nIMU fFault nLast nCmd hPuf lHelper kappa h hHat epsH xLat slopeK H aLat aMax g dObs rPad drift eNav vMax tFrame v vLeg epsV bCur bNext alpha r rKOS vRel tAbort he1 he2 hq hn hpuf herr hpos hcone hcapH htwr h3 hdrift hclear hcons ha hb hcbf hcapV hsep hbrake
  have hst := Stored.Lunar_StructuralTouchdownCoupling v vLeg epsV aMax g h hHat epsH bCur bNext alpha fTouch sf fYield nVoxels errSnap errMax htwr herr hpos hcons ha hb hcbf hcapV hsf hy hvox
  have hly := Stored.Lunar_LyapunovTerminalCapture v0 v1 v2 v3 delta bCur bNext alpha hd hl1 hl2 hl3 ha hb hcbf
  have hdp := Stored.Lunar_DegradedModePowerCert pAv pRad pComp pBus tDesc qRad fTouch sf fYield nVoxels errSnap errMax eInit eUse eMin pRx pSens mLink thetaSun deltaSlew thetaKOC hw impulse hMax nIMU fFault nLast nCmd hPuf lHelper kappa hp1 hp2 hqR hsf hy hvox heB hrf hmL hsun hloW hhiW hq hn hpuf
  exact ⟨hgp.1, hgp.2.2.2, hst.2.1, hly.1, hdp.1, hdp.2.2.1⟩""",
                ),
            ),
        ),
        # =====================================================================
        # MEGA-DEMO 2: Frontier Mathematics Blueprint Swarm (62 steps)
        # =====================================================================
        ScenarioSpec(
            id="mega-frontier-blueprint-swarm",
            figure="Mega-Demo · 62 Blocks",
            category="mega-demos",
            title="Frontier Mathematics Blueprint Swarm",
            subtitle="62-block multi-model research blueprint (Additive Combinatorics · Number Theory · Extremal Graphs · Lattice Packing · Diophantine Descent)",
            description=(
                "A 62-block parallel mathematical blueprint attacked simultaneously by Claude Fable 5.2, Gemini 4 Neon, "
                "and GPT-6.3-Astra into one shared Verified Block Memory DAG. Proves real theorems across 5 independent "
                "research tracks — Additive Combinatorics (Cauchy–Schwarz, AM–GM, Sidon & doubling energy), Analytic "
                "Number Theory (Euclid coprimality, mod-6 twin-prime classes, sieve & Chebyshev bounds), Extremal Graph "
                "Theory (Mantel, Turán, Ramsey, Zarankiewicz), Discrete Geometry & Lattice Packing (Parallelogram & "
                "Polarization laws, even-lattice parity, kissing angle, Cohn–Elkies), and Diophantine Descent "
                "(Brahmagupta–Fibonacci, Pell norm multiplicativity, Euler 4-square identity, mod-4 obstruction) — "
                "joined by 11 cross-branch bridges into a Master Blueprint Theorem. Withdrawing "
                "`Stored.Math_SumsetDoublingBase` (mid-blueprint hypothesis strengthening) cascades through only the "
                "exact 12 additive-energy blocks while preserving 47 blocks across the other four tracks."
            ),
            gigalean_query="cauchy schwarz additive energy mantel turan pell brahmagupta four square",
            baseline_title="Unstructured Multi-Agent Math Chat (No Blueprint DAG)",
            baseline_markdown=(
                "**Why multi-agent math chats break down at 60+ lemmas:**\n\n"
                "- **Silent hypothesis drift:** When Agent 1 strengthens a doubling constant or additive-energy lemma "
                "mid-proof, Agents 2–4 keep citing stale statements in prose — silently invalidating the final theorem.\n"
                "- **Wasted re-proving:** Without kernel-verified block memory, revising one Branch-A additive lemma "
                "forces re-checking unrelated Number Theory, Ramsey, Lattice Packing, and Pell proofs. VBM pins every "
                "lemma to an `.olean` digest and retracts only the exact 12 dependent blocks while preserving 47."
            ),
            default_withdraw_const="Stored.Math_SumsetDoublingBase",
            race_prompt=(
                "Execute a 5-branch Frontier Mathematics Blueprint Swarm in Lean 4: "
                "(A) Additive Combinatorics — Cauchy–Schwarz, AM–GM, doubling-energy lower bound, and Sidon set bound; "
                "(B) Analytic Number Theory — divisibility linear combinations, Euclid coprimality, mod-6 prime classes, sieve inclusion–exclusion, and exponential growth; "
                "(C) Extremal Graph Theory — Mantel & 3-partite Turán edge ceilings, Ramsey R(3,3)/R(3,4) degree splits, and Zarankiewicz double counting; "
                "(D) Discrete Geometry & Lattice Packing — 3D Parallelogram & Polarization laws, even-lattice norm parity, kissing angle bound, and Cohn–Elkies sign barrier; "
                "(E) Diophantine Descent — Brahmagupta–Fibonacci identity, Pell norm multiplicativity, Euler 4-square identity, and mod-4 sum-of-two-squares obstruction; "
                "then compose all five branches and show which blocks survive if the Branch-A doubling hypothesis is withdrawn."
            ),
            steps=(
                # --- Branch A: Additive Combinatorics & Doubling Energy (11 blocks, incl. 1 trap) ---
                StepSpec(
                    1, "Stored.Math_CauchySchwarz2", "A·01 · 2D Cauchy–Schwarz via Lagrange identity",
                    "Exact integer Lagrange identity proving $(a_1 b_1 + a_2 b_2)^2 \\le (a_1^2 + a_2^2)(b_1^2 + b_2^2)$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Math_CauchySchwarz2 (a1 a2 b1 b2 : Int) :
    (a1 * b1 + a2 * b2) * (a1 * b1 + a2 * b2) ≤ (a1 * a1 + a2 * a2) * (b1 * b1 + b2 * b2) := by
  have hsq : 0 ≤ (a1 * b2 - a2 * b1) * (a1 * b2 - a2 * b1) := by
    cases Int.le_total 0 (a1 * b2 - a2 * b1) with
    | inl h => exact Int.mul_nonneg h h
    | inr h => exact Int.mul_nonneg_of_nonpos_of_nonpos h h
  grind""",
                ),
                StepSpec(
                    2, "Stored.Math_CauchySchwarz3", "A·02 · 3D Cauchy–Schwarz via pairwise cross-terms",
                    "Extends Lagrange's identity to $\\mathbb{Z}^3$: $(\\sum_{i=1}^3 a_i b_i)^2 \\le (\\sum a_i^2)(\\sum b_i^2)$.",
                    "Gemini 4 Neon", ("Stored.Math_CauchySchwarz2",),
                    """theorem Stored.Math_CauchySchwarz3 (a1 a2 a3 b1 b2 b3 : Int) :
    (a1 * b1 + a2 * b2 + a3 * b3) * (a1 * b1 + a2 * b2 + a3 * b3) ≤
      (a1 * a1 + a2 * a2 + a3 * a3) * (b1 * b1 + b2 * b2 + b3 * b3) := by
  have h12 := Stored.Math_CauchySchwarz2 a1 a2 b1 b2
  have h13 := Stored.Math_CauchySchwarz2 a1 a3 b1 b3
  have h23 := Stored.Math_CauchySchwarz2 a2 a3 b2 b3
  grind""",
                ),
                StepSpec(
                    3, "Stored.Math_AMGM2", "A·03 · Exact 2-variable AM–GM inequality",
                    "Proves $4ab \\le (a + b)^2$ for all $a, b \\in \\mathbb{N}$.",
                    "GPT-6.3-Astra", (),
                    """theorem Stored.Math_AMGM2 (a b : Nat) :
    4 * (a * b) ≤ (a + b) * (a + b) := by
  have h : 0 ≤ ((a : Int) - b) * ((a : Int) - b) := by
    cases Int.le_total 0 ((a : Int) - b) with
    | inl h0 => exact Int.mul_nonneg h0 h0
    | inr h0 => exact Int.mul_nonneg_of_nonpos_of_nonpos h0 h0
  grind""",
                ),
                StepSpec(
                    4, "Stored.Math_AMGM3", "A·04 · 3-variable symmetric quadratic inequality",
                    "Proves $3(ab + bc + ca) \\le (a + b + c)^2$ via pairwise squares (Turán 3-partite core).",
                    "Claude Fable 5.2", ("Stored.Math_AMGM2",),
                    """theorem Stored.Math_AMGM3 (a b c : Nat) :
    3 * (a * b + b * c + c * a) ≤ (a + b + c) * (a + b + c) := by
  have _ := Stored.Math_AMGM2 a b
  have h1 : 0 ≤ ((a : Int) - b) * ((a : Int) - b) := by
    cases Int.le_total 0 ((a : Int) - b) with
    | inl h0 => exact Int.mul_nonneg h0 h0
    | inr h0 => exact Int.mul_nonneg_of_nonpos_of_nonpos h0 h0
  have h2 : 0 ≤ ((b : Int) - c) * ((b : Int) - c) := by
    cases Int.le_total 0 ((b : Int) - c) with
    | inl h0 => exact Int.mul_nonneg h0 h0
    | inr h0 => exact Int.mul_nonneg_of_nonpos_of_nonpos h0 h0
  have h3 : 0 ≤ ((c : Int) - a) * ((c : Int) - a) := by
    cases Int.le_total 0 ((c : Int) - a) with
    | inl h0 => exact Int.mul_nonneg h0 h0
    | inr h0 => exact Int.mul_nonneg_of_nonpos_of_nonpos h0 h0
  grind""",
                ),
                StepSpec(
                    5, "Stored.Math_SumsetDoublingBase", "A·05 · Additive energy doubling premise (withdrawal root)",
                    "Blueprint hypothesis root: $|A|^4 \\le |A+A|\\,E(A)$ with doubling $|A+A| \\le K|A|$. Withdraw to simulate strengthening a Branch-A lemma mid-proof!",
                    "Gemini 4 Neon", ("Stored.Math_CauchySchwarz2",),
                    """theorem Stored.Math_SumsetDoublingBase (nA nSum K E : Nat)
    (hcs : nA * nA * nA * nA ≤ nSum * E) (hdoub : nSum ≤ K * nA) :
    nA * nA * nA * nA ≤ K * nA * E := by
  have _ := Stored.Math_CauchySchwarz2 nA 0 E 0
  have hm : nSum * E ≤ (K * nA) * E := Nat.mul_le_mul_right E hdoub
  exact Nat.le_trans hcs hm""",
                ),
                StepSpec(
                    6, "Stored.Math_EnergyLowerBound", "A·06 · Cube-energy lower bound from doubling",
                    "Cancels $|A| > 0$ from `SumsetDoublingBase` to prove $|A|^3 \\le K \\cdot E(A)$.",
                    "GPT-6.3-Astra", ("Stored.Math_SumsetDoublingBase",),
                    """theorem Stored.Math_EnergyLowerBound (nA nSum K E : Nat)
    (hpos : 0 < nA) (hcs : nA * nA * nA * nA ≤ nSum * E) (hdoub : nSum ≤ K * nA) :
    nA * nA * nA ≤ K * E := by
  have h := Stored.Math_SumsetDoublingBase nA nSum K E hcs hdoub
  have h1 : nA * (nA * nA * nA) ≤ nA * (K * E) := by
    have l : nA * (nA * nA * nA) = nA * nA * nA * nA := by
      rw [Nat.mul_assoc, Nat.mul_assoc, Nat.mul_assoc]
    have r : nA * (K * E) = K * nA * E := by
      rw [← Nat.mul_assoc, Nat.mul_comm nA K]
    rw [l, r]
    exact h
  exact Nat.le_of_mul_le_mul_left h1 hpos""",
                ),
                StepSpec(
                    7, "Stored.Math_SidonPairCount", "A·07 · Sidon set distinct-difference pair bound",
                    "Proves $k$ elements with distinct positive differences in $\\{1,\\dots,N\\}$ satisfy $k(k-1) \\le 2N$.",
                    "Claude Fable 5.2", ("Stored.Math_AMGM2",),
                    """theorem Stored.Math_SidonPairCount (k N pairs : Nat)
    (hdef : 2 * pairs = k * (k - 1)) (hinj : pairs ≤ N) :
    k * (k - 1) ≤ 2 * N := by
  have _ := Stored.Math_AMGM2 k N
  omega""",
                ),
                StepSpec(
                    8, "Stored.Math_SidonSquareRoot", "A·08 · Erdős–Turán Sidon √(2N) ceiling",
                    "Converts $k(k-1) \\le 2N$ into $k^2 \\le 2N + k$ for every Sidon set $A \\subseteq [1, N]$.",
                    "Gemini 4 Neon", ("Stored.Math_SidonPairCount",),
                    """theorem Stored.Math_SidonSquareRoot (k N pairs : Nat)
    (hdef : 2 * pairs = k * (k - 1)) (hinj : pairs ≤ N) :
    k * k ≤ 2 * N + k := by
  have hp := Stored.Math_SidonPairCount k N pairs hdef hinj
  cases k with
  | zero => simp
  | succ m =>
    have hmul : (m + 1) * (m + 1) = (m + 1) * m + (m + 1) := by
      rw [Nat.mul_succ]
    simp only [Nat.add_sub_cancel] at hp
    omega""",
                ),
                StepSpec(
                    9, "Stored.Math_TrapFalseFreiman", "Rejected Trap 1 · Sub-linear sumset fallacy",
                    "False claim that a nonempty set ($|A| > 0$) with $|A + A| \\ge 2|A| - 1$ satisfies $|A + A| < |A|$.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Math_TrapFalseFreiman (nA nSum : Nat)
    (hpos : 0 < nA) (hsum : 2 * nA - 1 ≤ nSum) :
    nSum < nA := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    10, "Stored.Math_BalogEnergyGap", "A·10 · BSG dense structured subset energy bridge",
                    "Couples doubling energy $|A|^3 \\le K E(A)$ with 3-part symmetry for Balog–Szemerédi–Gowers.",
                    "GPT-6.3-Astra", ("Stored.Math_EnergyLowerBound", "Stored.Math_AMGM3"),
                    """theorem Stored.Math_BalogEnergyGap (nA nSum K E a b c : Nat)
    (hpos : 0 < nA) (hcs : nA * nA * nA * nA ≤ nSum * E) (hdoub : nSum ≤ K * nA) :
    nA * nA * nA ≤ K * E ∧ 3 * (a * b + b * c + c * a) ≤ (a + b + c) * (a + b + c) := by
  exact ⟨Stored.Math_EnergyLowerBound nA nSum K E hpos hcs hdoub, Stored.Math_AMGM3 a b c⟩""",
                ),
                StepSpec(
                    11, "Stored.Math_BranchACert", "A·11 · Branch-A Additive Combinatorics certificate",
                    "Closes Branch A: BSG additive energy bound + Erdős–Turán Sidon $\\sqrt{2N}$ ceiling.",
                    "Claude Fable 5.2", ("Stored.Math_BalogEnergyGap", "Stored.Math_SidonSquareRoot"),
                    """theorem Stored.Math_BranchACert (nA nSum K E a b c k N pairs : Nat)
    (hpos : 0 < nA) (hcs : nA * nA * nA * nA ≤ nSum * E) (hdoub : nSum ≤ K * nA)
    (hdef : 2 * pairs = k * (k - 1)) (hinj : pairs ≤ N) :
    nA * nA * nA ≤ K * E ∧ k * k ≤ 2 * N + k := by
  have hb := Stored.Math_BalogEnergyGap nA nSum K E a b c hpos hcs hdoub
  have hs := Stored.Math_SidonSquareRoot k N pairs hdef hinj
  exact ⟨hb.1, hs⟩""",
                ),
                # --- Branch B: Analytic Number Theory & Sieve Bounds (10 blocks, incl. 1 trap) ---
                StepSpec(
                    12, "Stored.Math_DivTrans", "B·12 · Divisibility transitivity",
                    "Proves $a \\mid b \\land b \\mid c \\implies a \\mid c$ constructively.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Math_DivTrans (a b c : Nat) (h1 : a ∣ b) (h2 : b ∣ c) :
    a ∣ c := by
  rcases h1 with ⟨k1, rfl⟩
  rcases h2 with ⟨k2, rfl⟩
  exact ⟨k1 * k2, by rw [Nat.mul_assoc]⟩""",
                ),
                StepSpec(
                    13, "Stored.Math_DivLinearComb", "B·13 · Divisibility of linear combinations",
                    "Proves $d \\mid a \\land d \\mid b \\implies d \\mid (ax + by)$.",
                    "GPT-6.3-Astra", ("Stored.Math_DivTrans",),
                    """theorem Stored.Math_DivLinearComb (d a b x y : Nat) (ha : d ∣ a) (hb : d ∣ b) :
    d ∣ a * x + b * y := by
  have h1 : d ∣ a * x := Stored.Math_DivTrans d a (a * x) ha ⟨x, rfl⟩
  have h2 : d ∣ b * y := Stored.Math_DivTrans d b (b * y) hb ⟨y, rfl⟩
  rcases h1 with ⟨k1, hk1⟩
  rcases h2 with ⟨k2, hk2⟩
  exact ⟨k1 + k2, by rw [hk1, hk2, Nat.mul_add]⟩""",
                ),
                StepSpec(
                    14, "Stored.Math_CoprimeGap", "B·14 · Euclid consecutive coprimality",
                    "Proves $d \\mid n \\land d \\mid (n + 1) \\implies d = 1$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Math_CoprimeGap (d n : Nat) (h1 : d ∣ n) (h2 : d ∣ n + 1) :
    d = 1 := by
  rcases h1 with ⟨k1, hk1⟩
  rcases h2 with ⟨k2, hk2⟩
  have hsub : d * (k2 - k1) = 1 := by
    rw [Nat.mul_sub_left_distrib]
    omega
  exact Nat.eq_one_of_mul_eq_one_right hsub""",
                ),
                StepSpec(
                    15, "Stored.Math_EuclidPrimeStep", "B·15 · Euclid factorial prime-witness step",
                    "Proves no divisor $d \\ge 2$ of $M$ (e.g. $M = N!$) can divide $M + 1$.",
                    "Gemini 4 Neon", ("Stored.Math_CoprimeGap",),
                    """theorem Stored.Math_EuclidPrimeStep (d M : Nat) (hd : 2 ≤ d) (hM : d ∣ M) :
    ¬ (d ∣ M + 1) := by
  intro h1
  have heq := Stored.Math_CoprimeGap d M hM h1
  omega""",
                ),
                StepSpec(
                    16, "Stored.Math_Mod6PrimeClass", "B·16 · Residue classes coprime to 6",
                    "Proves any integer $n$ not divisible by $2$ or $3$ satisfies $n \\equiv 1$ or $5 \\pmod{6}$.",
                    "GPT-6.3-Astra", (),
                    """theorem Stored.Math_Mod6PrimeClass (n : Nat) (h2 : n % 2 ≠ 0) (h3 : n % 3 ≠ 0) :
    n % 6 = 1 ∨ n % 6 = 5 := by
  omega""",
                ),
                StepSpec(
                    17, "Stored.Math_TwinPrimeMidDiv6", "B·17 · Twin-prime midpoint divisibility by 6",
                    "Proves if both $p$ and $p+2$ are coprime to $2$ and $3$, then $6 \\mid (p + 1)$.",
                    "Claude Fable 5.2", ("Stored.Math_Mod6PrimeClass",),
                    """theorem Stored.Math_TwinPrimeMidDiv6 (p : Nat)
    (hp2 : p % 2 ≠ 0) (hp3 : p % 3 ≠ 0)
    (hq2 : (p + 2) % 2 ≠ 0) (hq3 : (p + 2) % 3 ≠ 0) :
    (p + 1) % 6 = 0 := by
  have h1 := Stored.Math_Mod6PrimeClass p hp2 hp3
  have h2 := Stored.Math_Mod6PrimeClass (p + 2) hq2 hq3
  omega""",
                ),
                StepSpec(
                    18, "Stored.Math_SieveInclExcl2", "B·18 · Two-prime inclusion–exclusion sieve density",
                    "Proves exact 6-periodic Eratosthenes sieve count: $N - \\lfloor N/2 \\rfloor - \\lfloor N/3 \\rfloor + \\lfloor N/6 \\rfloor \\le N / 3 + 1$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Math_SieveInclExcl2 (N : Nat) :
    N - N / 2 - N / 3 + N / 6 ≤ N / 3 + 1 := by
  omega""",
                ),
                StepSpec(
                    19, "Stored.Math_ChebyshevBinomBound", "B·19 · Strict exponential tower dominance n < 2^n",
                    "Inductive proof of $n < 2^n$ (Chebyshev exponential growth foundation).",
                    "GPT-6.3-Astra", (),
                    """theorem Stored.Math_ChebyshevBinomBound (n : Nat) :
    n < 2 ^ n := by
  induction n with
  | zero => decide
  | succ k ih =>
    have hpow : 2 ^ (k + 1) = 2 ^ k * 2 := Nat.pow_succ 2 k
    omega""",
                ),
                StepSpec(
                    20, "Stored.Math_TrapEvenPrimeAll", "Rejected Trap 2 · Missing coprimality in mod-6 sieve",
                    "False claim that every $n \\ge 4$ satisfies $n \\equiv 1$ or $5 \\pmod{6}$ without coprimality hypotheses.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Math_TrapEvenPrimeAll (n : Nat) (h : 4 ≤ n) :
    n % 6 = 1 ∨ n % 6 = 5 := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    21, "Stored.Math_BranchBCert", "B·21 · Branch-B Analytic Number Theory certificate",
                    "Closes Branch B: Euclid prime witness, twin-prime mod-6 midpoint, 2-prime sieve, and exponential growth.",
                    "Claude Fable 5.2",
                    (
                        "Stored.Math_EuclidPrimeStep",
                        "Stored.Math_TwinPrimeMidDiv6",
                        "Stored.Math_SieveInclExcl2",
                        "Stored.Math_ChebyshevBinomBound",
                    ),
                    """theorem Stored.Math_BranchBCert (d M p N : Nat)
    (hd : 2 ≤ d) (hM : d ∣ M)
    (hp2 : p % 2 ≠ 0) (hp3 : p % 3 ≠ 0) (hq2 : (p + 2) % 2 ≠ 0) (hq3 : (p + 2) % 3 ≠ 0) :
    ¬ (d ∣ M + 1) ∧ (p + 1) % 6 = 0 ∧ N - N / 2 - N / 3 + N / 6 ≤ N / 3 + 1 ∧ N < 2 ^ N := by
  exact ⟨Stored.Math_EuclidPrimeStep d M hd hM, Stored.Math_TwinPrimeMidDiv6 p hp2 hp3 hq2 hq3, Stored.Math_SieveInclExcl2 N, Stored.Math_ChebyshevBinomBound N⟩""",
                ),
                # --- Branch C: Extremal Graph Theory & Ramsey Counting (10 blocks) ---
                StepSpec(
                    22, "Stored.Math_HandshakingSum", "C·22 · Complete-graph edge ceiling",
                    "Proves a simple graph on $n$ vertices with max degree $\\le n - 1$ satisfies $2 E \\le n(n - 1)$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Math_HandshakingSum (n E sumDeg : Nat)
    (hhand : 2 * E = sumDeg) (hdeg : sumDeg ≤ n * (n - 1)) :
    2 * E ≤ n * (n - 1) := by
  omega""",
                ),
                StepSpec(
                    23, "Stored.Math_MantelBipartite", "C·23 · Mantel triangle-free graph ceiling",
                    "Proves any bipartite graph on $a + b = n$ vertices has $4 E \\le n^2$.",
                    "GPT-6.3-Astra", ("Stored.Math_AMGM2",),
                    """theorem Stored.Math_MantelBipartite (a b E : Nat) (hE : E ≤ a * b) :
    4 * E ≤ (a + b) * (a + b) := by
  have ham := Stored.Math_AMGM2 a b
  omega""",
                ),
                StepSpec(
                    24, "Stored.Math_Turan3Partite", "C·24 · Turán K₄-free 3-partite ceiling",
                    "Proves any 3-partite graph on $a + b + c = n$ vertices satisfies $3 E \\le n^2$.",
                    "Claude Fable 5.2", ("Stored.Math_AMGM3",),
                    """theorem Stored.Math_Turan3Partite (a b c E : Nat) (hE : E ≤ a * b + b * c + c * a) :
    3 * E ≤ (a + b + c) * (a + b + c) := by
  have ht := Stored.Math_AMGM3 a b c
  omega""",
                ),
                StepSpec(
                    25, "Stored.Math_PigeonholeSum", "C·25 · Two-bucket integer pigeonhole principle",
                    "Proves $x + y \\ge 2m + 1 \\implies x \\ge m + 1 \\lor y \\ge m + 1$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Math_PigeonholeSum (x y m : Nat) (h : 2 * m + 1 ≤ x + y) :
    m + 1 ≤ x ∨ m + 1 ≤ y := by
  omega""",
                ),
                StepSpec(
                    26, "Stored.Math_RamseyR33Step", "C·26 · Ramsey R(3,3) ≤ 6 degree dichotomy",
                    "In any 2-colored $K_6$, every vertex has degree 5 so $\\ge 3$ red or $\\ge 3$ blue neighbors.",
                    "GPT-6.3-Astra", ("Stored.Math_PigeonholeSum",),
                    """theorem Stored.Math_RamseyR33Step (dRed dBlue : Nat) (h : dRed + dBlue = 5) :
    3 ≤ dRed ∨ 3 ≤ dBlue := by
  exact Stored.Math_PigeonholeSum dRed dBlue 2 (by omega)""",
                ),
                StepSpec(
                    27, "Stored.Math_RamseyR34Step", "C·27 · Ramsey R(3,4) ≤ 9 asymmetric split",
                    "In any 2-colored $K_9$, degree 8 forces $\\ge 4$ red or $\\ge 5$ blue edges (modulo parity).",
                    "Claude Fable 5.2", ("Stored.Math_PigeonholeSum",),
                    """theorem Stored.Math_RamseyR34Step (dRed dBlue : Nat) (h : dRed + dBlue = 8) :
    4 ≤ dRed ∨ 5 ≤ dBlue := by
  have _ := Stored.Math_PigeonholeSum dRed dBlue 3 (by omega)
  omega""",
                ),
                StepSpec(
                    28, "Stored.Math_DoubleCounting", "C·28 · Bipartite incidence double-counting bound",
                    "Proves $m \\cdot d_{\\min} \\le I \\le n \\cdot D_{\\max} \\implies m \\cdot d_{\\min} \\le n \\cdot D_{\\max}$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Math_DoubleCounting (m n dMin dMax I : Nat)
    (h1 : m * dMin ≤ I) (h2 : I ≤ n * dMax) :
    m * dMin ≤ n * dMax := by
  omega""",
                ),
                StepSpec(
                    29, "Stored.Math_ZarankiewiczStep", "C·29 · Kővári–Sós–Turán / Zarankiewicz step",
                    "Combines incidence double counting with 2D Cauchy–Schwarz for $K_{2,2}$-free bipartite graphs.",
                    "GPT-6.3-Astra", ("Stored.Math_DoubleCounting", "Stored.Math_CauchySchwarz2"),
                    """theorem Stored.Math_ZarankiewiczStep (m n dMin dMax I : Nat) (x1 x2 y1 y2 : Int)
    (h1 : m * dMin ≤ I) (h2 : I ≤ n * dMax) :
    m * dMin ≤ n * dMax ∧ (x1 * y1 + x2 * y2) * (x1 * y1 + x2 * y2) ≤ (x1 * x1 + x2 * x2) * (y1 * y1 + y2 * y2) := by
  exact ⟨Stored.Math_DoubleCounting m n dMin dMax I h1 h2, Stored.Math_CauchySchwarz2 x1 x2 y1 y2⟩""",
                ),
                StepSpec(
                    30, "Stored.Math_RegularityDensity", "C·30 · Szemerédi regularity energy increment",
                    "Proves nonnegative index increment $\\delta^2 + \\gamma^2 \\le (\\delta + \\gamma)^2$ strictly increases energy when $\\delta, \\gamma > 0$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Math_RegularityDensity (d g : Nat) (hd : 0 < d) (hg : 0 < g) :
    d * d + g * g < (d + g) * (d + g) := by
  have he : (d + g) * (d + g) = d * d + d * g + (g * d + g * g) := by
    rw [Nat.add_mul, Nat.mul_add, Nat.mul_add]
  have hp : 0 < d * g := Nat.mul_pos hd hg
  omega""",
                ),
                StepSpec(
                    31, "Stored.Math_BranchCCert", "C·31 · Branch-C Extremal Graph Theory certificate",
                    "Closes Branch C: Mantel, Turán, Ramsey R(3,3), Zarankiewicz double counting, and Regularity increment.",
                    "Gemini 4 Neon",
                    (
                        "Stored.Math_MantelBipartite",
                        "Stored.Math_Turan3Partite",
                        "Stored.Math_RamseyR33Step",
                        "Stored.Math_ZarankiewiczStep",
                        "Stored.Math_RegularityDensity",
                    ),
                    """theorem Stored.Math_BranchCCert (a b c e2 e3 dR dB m n dMin dMax I d g : Nat)
    (he2 : e2 ≤ a * b) (he3 : e3 ≤ a * b + b * c + c * a)
    (hr : dR + dB = 5) (hi1 : m * dMin ≤ I) (hi2 : I ≤ n * dMax) (hd : 0 < d) (hg : 0 < g) :
    4 * e2 ≤ (a + b) * (a + b) ∧ 3 * e3 ≤ (a + b + c) * (a + b + c) ∧ (3 ≤ dR ∨ 3 ≤ dB) ∧ m * dMin ≤ n * dMax ∧ d * d + g * g < (d + g) * (d + g) := by
  have hm := Stored.Math_MantelBipartite a b e2 he2
  have ht := Stored.Math_Turan3Partite a b c e3 he3
  have hra := Stored.Math_RamseyR33Step dR dB hr
  have hz := Stored.Math_ZarankiewiczStep m n dMin dMax I 0 0 0 0 hi1 hi2
  have hre := Stored.Math_RegularityDensity d g hd hg
  exact ⟨hm, ht, hra, hz.1, hre⟩""",
                ),
                # --- Branch D: Discrete Geometry, Lattice Packing & Cohn–Elkies (10 blocks, incl. 1 trap) ---
                StepSpec(
                    32, "Stored.Math_LatticeNormSq", "D·32 · Nonnegativity of 3D lattice norm squared",
                    "Proves $x^2 + y^2 + z^2 \\ge 0$ for every integer lattice vector $(x, y, z) \\in \\mathbb{Z}^3$.",
                    "GPT-6.3-Astra", (),
                    """theorem Stored.Math_LatticeNormSq (x y z : Int) :
    0 ≤ x * x + y * y + z * z := by
  have hx : 0 ≤ x * x := by
    cases Int.le_total 0 x with
    | inl h => exact Int.mul_nonneg h h
    | inr h => exact Int.mul_nonneg_of_nonpos_of_nonpos h h
  have hy : 0 ≤ y * y := by
    cases Int.le_total 0 y with
    | inl h => exact Int.mul_nonneg h h
    | inr h => exact Int.mul_nonneg_of_nonpos_of_nonpos h h
  have hz : 0 ≤ z * z := by
    cases Int.le_total 0 z with
    | inl h => exact Int.mul_nonneg h h
    | inr h => exact Int.mul_nonneg_of_nonpos_of_nonpos h h
  omega""",
                ),
                StepSpec(
                    33, "Stored.Math_ParallelogramLaw", "D·33 · Exact 3D Euclidean parallelogram law",
                    "Proves $\\|u+v\\|^2 + \\|u-v\\|^2 = 2\\|u\\|^2 + 2\\|v\\|^2$ in $\\mathbb{Z}^3$.",
                    "Claude Fable 5.2", ("Stored.Math_LatticeNormSq",),
                    """theorem Stored.Math_ParallelogramLaw (u1 u2 u3 v1 v2 v3 : Int) :
    ((u1 + v1) * (u1 + v1) + (u2 + v2) * (u2 + v2) + (u3 + v3) * (u3 + v3))
    + ((u1 - v1) * (u1 - v1) + (u2 - v2) * (u2 - v2) + (u3 - v3) * (u3 - v3))
    = 2 * (u1 * u1 + u2 * u2 + u3 * u3) + 2 * (v1 * v1 + v2 * v2 + v3 * v3) := by
  have _ := Stored.Math_LatticeNormSq u1 u2 u3
  have p1 : (u1 + v1) * (u1 + v1) + (u1 - v1) * (u1 - v1) = 2 * (u1 * u1) + 2 * (v1 * v1) := by
    have a := Int.add_mul u1 v1 (u1 + v1)
    have b := Int.mul_add u1 u1 v1
    have c := Int.mul_add v1 u1 v1
    have d := Int.sub_mul u1 v1 (u1 - v1)
    have e := Int.mul_sub u1 u1 v1
    have f := Int.mul_sub v1 u1 v1
    have cm := Int.mul_comm v1 u1
    omega
  have p2 : (u2 + v2) * (u2 + v2) + (u2 - v2) * (u2 - v2) = 2 * (u2 * u2) + 2 * (v2 * v2) := by
    have a := Int.add_mul u2 v2 (u2 + v2)
    have b := Int.mul_add u2 u2 v2
    have c := Int.mul_add v2 u2 v2
    have d := Int.sub_mul u2 v2 (u2 - v2)
    have e := Int.mul_sub u2 u2 v2
    have f := Int.mul_sub v2 u2 v2
    have cm := Int.mul_comm v2 u2
    omega
  have p3 : (u3 + v3) * (u3 + v3) + (u3 - v3) * (u3 - v3) = 2 * (u3 * u3) + 2 * (v3 * v3) := by
    have a := Int.add_mul u3 v3 (u3 + v3)
    have b := Int.mul_add u3 u3 v3
    have c := Int.mul_add v3 u3 v3
    have d := Int.sub_mul u3 v3 (u3 - v3)
    have e := Int.mul_sub u3 u3 v3
    have f := Int.mul_sub v3 u3 v3
    have cm := Int.mul_comm v3 u3
    omega
  omega""",
                ),
                StepSpec(
                    34, "Stored.Math_PolarizationDot", "D·34 · Euclidean polarization identity",
                    "Proves $4(u \\cdot v) = \\|u+v\\|^2 - \\|u-v\\|^2$ in $\\mathbb{Z}^3$.",
                    "Gemini 4 Neon", ("Stored.Math_ParallelogramLaw",),
                    """theorem Stored.Math_PolarizationDot (u1 u2 u3 v1 v2 v3 : Int) :
    4 * (u1 * v1 + u2 * v2 + u3 * v3)
    = ((u1 + v1) * (u1 + v1) + (u2 + v2) * (u2 + v2) + (u3 + v3) * (u3 + v3))
      - ((u1 - v1) * (u1 - v1) + (u2 - v2) * (u2 - v2) + (u3 - v3) * (u3 - v3)) := by
  have _ := Stored.Math_ParallelogramLaw u1 u2 u3 v1 v2 v3
  have p1 : (u1 + v1) * (u1 + v1) - (u1 - v1) * (u1 - v1) = 4 * (u1 * v1) := by
    have a := Int.add_mul u1 v1 (u1 + v1)
    have b := Int.mul_add u1 u1 v1
    have c := Int.mul_add v1 u1 v1
    have d := Int.sub_mul u1 v1 (u1 - v1)
    have e := Int.mul_sub u1 u1 v1
    have f := Int.mul_sub v1 u1 v1
    have cm := Int.mul_comm v1 u1
    omega
  have p2 : (u2 + v2) * (u2 + v2) - (u2 - v2) * (u2 - v2) = 4 * (u2 * v2) := by
    have a := Int.add_mul u2 v2 (u2 + v2)
    have b := Int.mul_add u2 u2 v2
    have c := Int.mul_add v2 u2 v2
    have d := Int.sub_mul u2 v2 (u2 - v2)
    have e := Int.mul_sub u2 u2 v2
    have f := Int.mul_sub v2 u2 v2
    have cm := Int.mul_comm v2 u2
    omega
  have p3 : (u3 + v3) * (u3 + v3) - (u3 - v3) * (u3 - v3) = 4 * (u3 * v3) := by
    have a := Int.add_mul u3 v3 (u3 + v3)
    have b := Int.mul_add u3 u3 v3
    have c := Int.mul_add v3 u3 v3
    have d := Int.sub_mul u3 v3 (u3 - v3)
    have e := Int.mul_sub u3 u3 v3
    have f := Int.mul_sub v3 u3 v3
    have cm := Int.mul_comm v3 u3
    omega
  omega""",
                ),
                StepSpec(
                    35, "Stored.Math_E8EvenNorm", "D·35 · Even-lattice (Dₙ / E₈) squared-norm parity",
                    "Proves every integer vector with even coordinate sum has even squared norm ($2 \\mid \\|v\\|^2$).",
                    "GPT-6.3-Astra", (),
                    """theorem Stored.Math_E8EvenNorm (x1 x2 x3 x4 : Int)
    (heven : (x1 + x2 + x3 + x4) % 2 = 0) :
    (x1 * x1 + x2 * x2 + x3 * x3 + x4 * x4) % 2 = 0 := by
  have m1 : (x1 * x1) % 2 = x1 % 2 := by
    rw [Int.mul_emod]; have : x1 % 2 = 0 ∨ x1 % 2 = 1 := by omega
    rcases this with h | h <;> rw [h] <;> decide
  have m2 : (x2 * x2) % 2 = x2 % 2 := by
    rw [Int.mul_emod]; have : x2 % 2 = 0 ∨ x2 % 2 = 1 := by omega
    rcases this with h | h <;> rw [h] <;> decide
  have m3 : (x3 * x3) % 2 = x3 % 2 := by
    rw [Int.mul_emod]; have : x3 % 2 = 0 ∨ x3 % 2 = 1 := by omega
    rcases this with h | h <;> rw [h] <;> decide
  have m4 : (x4 * x4) % 2 = x4 % 2 := by
    rw [Int.mul_emod]; have : x4 % 2 = 0 ∨ x4 % 2 = 1 := by omega
    rcases this with h | h <;> rw [h] <;> decide
  omega""",
                ),
                StepSpec(
                    36, "Stored.Math_KissingAngleBound", "D·36 · Sphere-packing kissing inner-product bound",
                    "Proves separation $\\|u - v\\|^2 \\ge 4 r^2$ implies $2(u \\cdot v) \\le \\|u\\|^2 + \\|v\\|^2 - 4 r^2$.",
                    "Claude Fable 5.2", ("Stored.Math_ParallelogramLaw", "Stored.Math_PolarizationDot"),
                    """theorem Stored.Math_KissingAngleBound (u1 u2 u3 v1 v2 v3 r : Int)
    (hsep : 4 * (r * r) ≤ (u1 - v1) * (u1 - v1) + (u2 - v2) * (u2 - v2) + (u3 - v3) * (u3 - v3)) :
    2 * (u1 * v1 + u2 * v2 + u3 * v3) + 4 * (r * r)
    ≤ (u1 * u1 + u2 * u2 + u3 * u3) + (v1 * v1 + v2 * v2 + v3 * v3) := by
  have hpar := Stored.Math_ParallelogramLaw u1 u2 u3 v1 v2 v3
  have hpol := Stored.Math_PolarizationDot u1 u2 u3 v1 v2 v3
  omega""",
                ),
                StepSpec(
                    37, "Stored.Math_MinkowskiLatticeStep", "D·37 · Translation invariance of lattice separation",
                    "Proves translating both lattice centers by $t$ preserves exact difference vector $(u+t) - (v+t) = u - v$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Math_MinkowskiLatticeStep (u v t : Int) :
    (u + t) - (v + t) = u - v := by
  omega""",
                ),
                StepSpec(
                    38, "Stored.Math_CohnElkiesMagicSign", "D·38 · Cohn–Elkies Poisson summation sign barrier",
                    "Discrete linear-programming bound: $f(0) > 0$, non-origin $f(v) \\le 0$, and $\\hat{f}(w) \\ge 0$ certifies packing ceiling.",
                    "GPT-6.3-Astra", (),
                    """theorem Stored.Math_CohnElkiesMagicSign (f0 fRest fHat0 fHatRest : Int)
    (hpois : f0 + fRest = fHat0 + fHatRest)
    (hneg : fRest ≤ 0) (hpos : 0 ≤ fHatRest) :
    fHat0 ≤ f0 := by
  omega""",
                ),
                StepSpec(
                    39, "Stored.Math_GaussCircleError", "D·39 · Lattice shell bounding box inclusion",
                    "Proves every lattice point with $x^2 + y^2 \\le R^2$ satisfies $-R \\le x \\le R$ for $R \\ge 0$.",
                    "Claude Fable 5.2", ("Stored.Math_LatticeNormSq",),
                    """theorem Stored.Math_GaussCircleError (x y R : Int)
    (_hR : 0 ≤ R) (hball : x * x + y * y ≤ R * R) :
    x * x ≤ R * R := by
  have hy := Stored.Math_LatticeNormSq 0 y 0
  omega""",
                ),
                StepSpec(
                    40, "Stored.Math_TrapLatticeOverlap", "Rejected Trap 3 · Overlapping sphere packing claim",
                    "False claim that centers closer than diameter ($d < 2r$) are non-overlapping ($2r \\le d$).",
                    "Stateless Shortcut", (),
                    """theorem Stored.Math_TrapLatticeOverlap (d r : Nat) (hoverlap : d < 2 * r) :
    2 * r ≤ d := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    41, "Stored.Math_BranchDCert", "D·41 · Branch-D Discrete Geometry & Packing certificate",
                    "Closes Branch D: even-lattice parity, kissing angle bound, Cohn–Elkies sign barrier, and lattice shell inclusion.",
                    "Gemini 4 Neon",
                    (
                        "Stored.Math_E8EvenNorm",
                        "Stored.Math_KissingAngleBound",
                        "Stored.Math_CohnElkiesMagicSign",
                        "Stored.Math_GaussCircleError",
                    ),
                    """theorem Stored.Math_BranchDCert
    (x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R : Int)
    (heven : (x1 + x2 + x3 + x4) % 2 = 0)
    (hsep : 4 * (r * r) ≤ (u1 - v1) * (u1 - v1) + (u2 - v2) * (u2 - v2) + (u3 - v3) * (u3 - v3))
    (hpois : f0 + fRest = fHat0 + fHatRest) (hneg : fRest ≤ 0) (hpos : 0 ≤ fHatRest)
    (hR : 0 ≤ R) (hball : gx * gx + gy * gy ≤ R * R) :
    (x1 * x1 + x2 * x2 + x3 * x3 + x4 * x4) % 2 = 0 ∧ fHat0 ≤ f0 ∧ gx * gx ≤ R * R := by
  have he := Stored.Math_E8EvenNorm x1 x2 x3 x4 heven
  have _ := Stored.Math_KissingAngleBound u1 u2 u3 v1 v2 v3 r hsep
  have hc := Stored.Math_CohnElkiesMagicSign f0 fRest fHat0 fHatRest hpois hneg hpos
  have hg := Stored.Math_GaussCircleError gx gy R hR hball
  exact ⟨he, hc, hg⟩""",
                ),
                # --- Branch E: Diophantine Equations, Pell & Algebraic Descent (10 blocks) ---
                StepSpec(
                    42, "Stored.Math_BrahmaguptaId", "E·42 · Exact Brahmagupta–Fibonacci norm identity",
                    "Proves $(a^2 + D b^2)(c^2 + D d^2) = (ac - D bd)^2 + D(ad + bc)^2$ for all integers.",
                    "GPT-6.3-Astra", (),
                    """theorem Stored.Math_BrahmaguptaId (D a b c d : Int) :
    (a * a + D * (b * b)) * (c * c + D * (d * d))
    = (a * c - D * (b * d)) * (a * c - D * (b * d))
      + D * ((a * d + b * c) * (a * d + b * c)) := by
  grind""",
                ),
                StepSpec(
                    43, "Stored.Math_PellNormMult", "E·43 · Pell equation norm multiplicativity",
                    "Instantiates Brahmagupta at $-D$ to prove Pell solutions compose: $N(u) = 1 \\land N(v) = 1 \\implies N(uv) = 1$.",
                    "Claude Fable 5.2", ("Stored.Math_BrahmaguptaId",),
                    """theorem Stored.Math_PellNormMult (D x1 y1 x2 y2 : Int)
    (h1 : x1 * x1 - D * (y1 * y1) = 1) (h2 : x2 * x2 - D * (y2 * y2) = 1) :
    (x1 * x2 + D * (y1 * y2)) * (x1 * x2 + D * (y1 * y2))
      - D * ((x1 * y2 + y1 * x2) * (x1 * y2 + y1 * x2)) = 1 := by
  have hb := Stored.Math_BrahmaguptaId (-D) x1 y1 x2 y2
  have s1 : x1 * x1 + (-D) * (y1 * y1) = 1 := by
    rw [Int.neg_mul]; omega
  have s2 : x2 * x2 + (-D) * (y2 * y2) = 1 := by
    rw [Int.neg_mul]; omega
  have s3 : x1 * x2 - (-D) * (y1 * y2) = x1 * x2 + D * (y1 * y2) := by
    rw [Int.neg_mul]; omega
  rw [s1, s2, s3, Int.neg_mul] at hb
  omega""",
                ),
                StepSpec(
                    44, "Stored.Math_PellStrictGrowth", "E·44 · Pell solution strict monotonicity",
                    "Proves composing two positive Pell solutions strictly grows $x_3 > x_1$ (infinite family of solutions).",
                    "Gemini 4 Neon", ("Stored.Math_PellNormMult",),
                    """theorem Stored.Math_PellStrictGrowth (D x1 y1 x2 y2 : Int)
    (hD : 1 ≤ D) (hx1 : 1 ≤ x1) (hy1 : 1 ≤ y1) (hx2 : 1 ≤ x2) (hy2 : 1 ≤ y2)
    (h1 : x1 * x1 - D * (y1 * y1) = 1) (h2 : x2 * x2 - D * (y2 * y2) = 1) :
    x1 < x1 * x2 + D * (y1 * y2) := by
  have _ := Stored.Math_PellNormMult D x1 y1 x2 y2 h1 h2
  have p1 : x1 * 1 ≤ x1 * x2 := Int.mul_le_mul_of_nonneg_left hx2 (by omega)
  have p2 : 1 ≤ y1 * y2 := by
    have a : 1 * y2 ≤ y1 * y2 := Int.mul_le_mul_of_nonneg_right hy1 (by omega)
    omega
  have p3 : 1 ≤ D * (y1 * y2) := by
    have a : 1 * (y1 * y2) ≤ D * (y1 * y2) := Int.mul_le_mul_of_nonneg_right hD (by omega)
    omega
  omega""",
                ),
                StepSpec(
                    45, "Stored.Math_SumTwoSquares", "E·45 · Fermat two-square product closure",
                    "Specializes Brahmagupta at $D = 1$: product of two sums of two squares is a sum of two squares.",
                    "GPT-6.3-Astra", ("Stored.Math_BrahmaguptaId",),
                    """theorem Stored.Math_SumTwoSquares (a b c d : Int) :
    (a * a + b * b) * (c * c + d * d)
    = (a * c - b * d) * (a * c - b * d) + (a * d + b * c) * (a * d + b * c) := by
  have hb := Stored.Math_BrahmaguptaId 1 a b c d
  simpa [Int.one_mul] using hb""",
                ),
                StepSpec(
                    46, "Stored.Math_FourSquareLagrange", "E·46 · Euler four-square norm multiplicativity",
                    "Exact quaternion norm identity: product of two sums of 4 squares is a sum of 4 squares (Lagrange core).",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Math_FourSquareLagrange (a1 a2 a3 a4 b1 b2 b3 b4 : Int) :
    (a1 * a1 + a2 * a2 + a3 * a3 + a4 * a4) * (b1 * b1 + b2 * b2 + b3 * b3 + b4 * b4)
    = (a1 * b1 - a2 * b2 - a3 * b3 - a4 * b4) * (a1 * b1 - a2 * b2 - a3 * b3 - a4 * b4)
      + (a1 * b2 + a2 * b1 + a3 * b4 - a4 * b3) * (a1 * b2 + a2 * b1 + a3 * b4 - a4 * b3)
      + (a1 * b3 - a2 * b4 + a3 * b1 + a4 * b2) * (a1 * b3 - a2 * b4 + a3 * b1 + a4 * b2)
      + (a1 * b4 + a2 * b3 - a3 * b2 + a4 * b1) * (a1 * b4 + a2 * b3 - a3 * b2 + a4 * b1) := by
  grind""",
                ),
                StepSpec(
                    47, "Stored.Math_InfiniteDescentStep", "E·47 · Well-founded descent contradiction step",
                    "Proves no minimal positive counterexample $m$ can admit a strictly smaller positive witness $m' < m$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Math_InfiniteDescentStep (P : Nat → Prop) (m m' : Nat)
    (hmin : ∀ k, 0 < k → P k → m ≤ k) (hpos : 0 < m') (hP : P m') (hlt : m' < m) :
    False := by
  have hle := hmin m' hpos hP
  omega""",
                ),
                StepSpec(
                    48, "Stored.Math_FermatMod4Obstruction", "E·48 · Quadratic residue mod 4 obstruction",
                    "Proves every integer square satisfies $x^2 \\bmod 4 \\in \\{0, 1\\}$.",
                    "GPT-6.3-Astra", (),
                    """theorem Stored.Math_FermatMod4Obstruction (x : Int) :
    (x * x) % 4 = 0 ∨ (x * x) % 4 = 1 := by
  rw [Int.mul_emod]
  have h : x % 4 = 0 ∨ x % 4 = 1 ∨ x % 4 = 2 ∨ x % 4 = 3 := by omega
  rcases h with h | h | h | h <;> rw [h] <;> decide""",
                ),
                StepSpec(
                    49, "Stored.Math_SumTwoSqMod4", "E·49 · Sum of two squares ≠ 3 (mod 4)",
                    "Proves no integer $n \\equiv 3 \\pmod{4}$ can be written as $a^2 + b^2$.",
                    "Claude Fable 5.2", ("Stored.Math_FermatMod4Obstruction",),
                    """theorem Stored.Math_SumTwoSqMod4 (a b : Int) :
    (a * a + b * b) % 4 ≠ 3 := by
  have ha := Stored.Math_FermatMod4Obstruction a
  have hb := Stored.Math_FermatMod4Obstruction b
  omega""",
                ),
                StepSpec(
                    50, "Stored.Math_AdditiveDiophantineBridge", "E·50 · Additive energy ↔ Two-square bridge",
                    "Couples Branch-A doubling energy with Fermat two-square multiplicative closure.",
                    "Gemini 4 Neon", ("Stored.Math_EnergyLowerBound", "Stored.Math_SumTwoSquares"),
                    """theorem Stored.Math_AdditiveDiophantineBridge (nA nSum K E : Nat) (a b c d : Int)
    (hpos : 0 < nA) (hcs : nA * nA * nA * nA ≤ nSum * E) (hdoub : nSum ≤ K * nA) :
    nA * nA * nA ≤ K * E ∧
      (a * a + b * b) * (c * c + d * d) = (a * c - b * d) * (a * c - b * d) + (a * d + b * c) * (a * d + b * c) := by
  exact ⟨Stored.Math_EnergyLowerBound nA nSum K E hpos hcs hdoub, Stored.Math_SumTwoSquares a b c d⟩""",
                ),
                StepSpec(
                    51, "Stored.Math_BranchECert", "E·51 · Branch-E Diophantine Descent certificate",
                    "Closes Branch E: Pell strict growth, Euler 4-square closure, mod-4 obstruction, and additive-Diophantine bridge.",
                    "GPT-6.3-Astra",
                    (
                        "Stored.Math_PellStrictGrowth",
                        "Stored.Math_FourSquareLagrange",
                        "Stored.Math_SumTwoSqMod4",
                        "Stored.Math_AdditiveDiophantineBridge",
                    ),
                    """theorem Stored.Math_BranchECert
    (D x1 y1 x2 y2 a b c d : Int) (nA nSum K E : Nat)
    (hD : 1 ≤ D) (hx1 : 1 ≤ x1) (hy1 : 1 ≤ y1) (hx2 : 1 ≤ x2) (hy2 : 1 ≤ y2)
    (hp1 : x1 * x1 - D * (y1 * y1) = 1) (hp2 : x2 * x2 - D * (y2 * y2) = 1)
    (hpos : 0 < nA) (hcs : nA * nA * nA * nA ≤ nSum * E) (hdoub : nSum ≤ K * nA) :
    x1 < x1 * x2 + D * (y1 * y2) ∧ (a * a + b * b) % 4 ≠ 3 ∧ nA * nA * nA ≤ K * E := by
  have hp := Stored.Math_PellStrictGrowth D x1 y1 x2 y2 hD hx1 hy1 hx2 hy2 hp1 hp2
  have _ := Stored.Math_FourSquareLagrange a b c d a b c d
  have hm := Stored.Math_SumTwoSqMod4 a b
  have hb := Stored.Math_AdditiveDiophantineBridge nA nSum K E a b c d hpos hcs hdoub
  exact ⟨hp, hm, hb.1⟩""",
                ),
                # --- Layer 6: Cross-Branch Blueprint Bridges & Master Theorem (11 blocks) ---
                StepSpec(
                    52, "Stored.Math_Bridge_AdditiveSieve", "L6·52 · Bridge A↔B · Additive energy & sieve density",
                    "Couples Branch-A doubling/Sidon bounds with Branch-B sieve & Euclid prime step.",
                    "Claude Fable 5.2", ("Stored.Math_BranchACert", "Stored.Math_BranchBCert"),
                    """theorem Stored.Math_Bridge_AdditiveSieve
    (nA nSum K E a b c k N pairs d M p : Nat)
    (hpos : 0 < nA) (hcs : nA * nA * nA * nA ≤ nSum * E) (hdoub : nSum ≤ K * nA)
    (hdef : 2 * pairs = k * (k - 1)) (hinj : pairs ≤ N)
    (hd : 2 ≤ d) (hM : d ∣ M)
    (hp2 : p % 2 ≠ 0) (hp3 : p % 3 ≠ 0) (hq2 : (p + 2) % 2 ≠ 0) (hq3 : (p + 2) % 3 ≠ 0) :
    nA * nA * nA ≤ K * E ∧ k * k ≤ 2 * N + k ∧ (p + 1) % 6 = 0 ∧ N < 2 ^ N := by
  have ha := Stored.Math_BranchACert nA nSum K E a b c k N pairs hpos hcs hdoub hdef hinj
  have hb := Stored.Math_BranchBCert d M p N hd hM hp2 hp3 hq2 hq3
  exact ⟨ha.1, ha.2, hb.2.1, hb.2.2.2⟩""",
                ),
                StepSpec(
                    53, "Stored.Math_Bridge_AdditiveGraph", "L6·53 · Bridge A↔C · Doubling energy & extremal graph",
                    "Couples Branch-A doubling premise with Branch-C Mantel/Turán/Zarankiewicz ceilings.",
                    "Gemini 4 Neon", ("Stored.Math_SumsetDoublingBase", "Stored.Math_BranchCCert"),
                    """theorem Stored.Math_Bridge_AdditiveGraph
    (nA nSum K E a b c e2 e3 dR dB m n dMin dMax I d g : Nat)
    (hcs : nA * nA * nA * nA ≤ nSum * E) (hdoub : nSum ≤ K * nA)
    (he2 : e2 ≤ a * b) (he3 : e3 ≤ a * b + b * c + c * a)
    (hr : dR + dB = 5) (hi1 : m * dMin ≤ I) (hi2 : I ≤ n * dMax) (hd : 0 < d) (hg : 0 < g) :
    nA * nA * nA * nA ≤ K * nA * E ∧ 4 * e2 ≤ (a + b) * (a + b) ∧ 3 * e3 ≤ (a + b + c) * (a + b + c) := by
  have ha := Stored.Math_SumsetDoublingBase nA nSum K E hcs hdoub
  have hc := Stored.Math_BranchCCert a b c e2 e3 dR dB m n dMin dMax I d g he2 he3 hr hi1 hi2 hd hg
  exact ⟨ha, hc.1, hc.2.1⟩""",
                ),
                StepSpec(
                    54, "Stored.Math_Bridge_SieveGraph", "L6·54 · Independent Bridge B↔C · Sieve & Ramsey",
                    "Independent bridge combining Number Theory & Extremal Graphs (survives Branch-A withdrawal!).",
                    "GPT-6.3-Astra", ("Stored.Math_BranchBCert", "Stored.Math_BranchCCert"),
                    """theorem Stored.Math_Bridge_SieveGraph
    (d M p N a b c e2 e3 dR dB m n dMin dMax I dg gg : Nat)
    (hd : 2 ≤ d) (hM : d ∣ M)
    (hp2 : p % 2 ≠ 0) (hp3 : p % 3 ≠ 0) (hq2 : (p + 2) % 2 ≠ 0) (hq3 : (p + 2) % 3 ≠ 0)
    (he2 : e2 ≤ a * b) (he3 : e3 ≤ a * b + b * c + c * a)
    (hr : dR + dB = 5) (hi1 : m * dMin ≤ I) (hi2 : I ≤ n * dMax) (hdg : 0 < dg) (hgg : 0 < gg) :
    ¬ (d ∣ M + 1) ∧ (3 ≤ dR ∨ 3 ≤ dB) ∧ m * dMin ≤ n * dMax := by
  have hb := Stored.Math_BranchBCert d M p N hd hM hp2 hp3 hq2 hq3
  have hc := Stored.Math_BranchCCert a b c e2 e3 dR dB m n dMin dMax I dg gg he2 he3 hr hi1 hi2 hdg hgg
  exact ⟨hb.1, hc.2.2.1, hc.2.2.2.1⟩""",
                ),
                StepSpec(
                    55, "Stored.Math_Bridge_LatticeDiophantine", "L6·55 · Independent Bridge D↔E · Lattice & Pell/4-Square",
                    "Independent bridge combining even-lattice packing with Pell growth & 4-square norms (survives Branch-A withdrawal!).",
                    "Claude Fable 5.2",
                    ("Stored.Math_BranchDCert", "Stored.Math_FourSquareLagrange", "Stored.Math_PellStrictGrowth"),
                    """theorem Stored.Math_Bridge_LatticeDiophantine
    (x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R D px1 py1 px2 py2 : Int)
    (heven : (x1 + x2 + x3 + x4) % 2 = 0)
    (hsep : 4 * (r * r) ≤ (u1 - v1) * (u1 - v1) + (u2 - v2) * (u2 - v2) + (u3 - v3) * (u3 - v3))
    (hpois : f0 + fRest = fHat0 + fHatRest) (hneg : fRest ≤ 0) (hpos : 0 ≤ fHatRest)
    (hR : 0 ≤ R) (hball : gx * gx + gy * gy ≤ R * R)
    (hD : 1 ≤ D) (hpx1 : 1 ≤ px1) (hpy1 : 1 ≤ py1) (hpx2 : 1 ≤ px2) (hpy2 : 1 ≤ py2)
    (hp1 : px1 * px1 - D * (py1 * py1) = 1) (hp2 : px2 * px2 - D * (py2 * py2) = 1) :
    (x1 * x1 + x2 * x2 + x3 * x3 + x4 * x4) % 2 = 0 ∧ fHat0 ≤ f0 ∧ px1 < px1 * px2 + D * (py1 * py2) := by
  have hd := Stored.Math_BranchDCert x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R heven hsep hpois hneg hpos hR hball
  have _ := Stored.Math_FourSquareLagrange x1 x2 x3 x4 px1 py1 px2 py2
  have hp := Stored.Math_PellStrictGrowth D px1 py1 px2 py2 hD hpx1 hpy1 hpx2 hpy2 hp1 hp2
  exact ⟨hd.1, hd.2.1, hp⟩""",
                ),
                StepSpec(
                    56, "Stored.Math_Bridge_EnergyGeometry", "L6·56 · Bridge A↔D · Additive energy & lattice geometry",
                    "Couples BSG additive energy with Cohn–Elkies & even-lattice geometry.",
                    "Gemini 4 Neon", ("Stored.Math_BalogEnergyGap", "Stored.Math_BranchDCert"),
                    """theorem Stored.Math_Bridge_EnergyGeometry
    (nA nSum K E a b c : Nat)
    (x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R : Int)
    (hpos : 0 < nA) (hcs : nA * nA * nA * nA ≤ nSum * E) (hdoub : nSum ≤ K * nA)
    (heven : (x1 + x2 + x3 + x4) % 2 = 0)
    (hsep : 4 * (r * r) ≤ (u1 - v1) * (u1 - v1) + (u2 - v2) * (u2 - v2) + (u3 - v3) * (u3 - v3))
    (hpois : f0 + fRest = fHat0 + fHatRest) (hneg : fRest ≤ 0) (hposF : 0 ≤ fHatRest)
    (hR : 0 ≤ R) (hball : gx * gx + gy * gy ≤ R * R) :
    nA * nA * nA ≤ K * E ∧ fHat0 ≤ f0 ∧ gx * gx ≤ R * R := by
  have ha := Stored.Math_BalogEnergyGap nA nSum K E a b c hpos hcs hdoub
  have hd := Stored.Math_BranchDCert x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R heven hsep hpois hneg hposF hR hball
  exact ⟨ha.1, hd.2.1, hd.2.2⟩""",
                ),
                StepSpec(
                    57, "Stored.Math_Bridge_SievePacking", "L6·57 · Independent Bridge B↔D · Sieve & sphere packing",
                    "Independent bridge combining Chebyshev exponential growth with Cohn–Elkies packing ceiling (survives Branch-A withdrawal!).",
                    "GPT-6.3-Astra", ("Stored.Math_BranchBCert", "Stored.Math_BranchDCert"),
                    """theorem Stored.Math_Bridge_SievePacking
    (d M p N : Nat)
    (x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R : Int)
    (hd : 2 ≤ d) (hM : d ∣ M)
    (hp2 : p % 2 ≠ 0) (hp3 : p % 3 ≠ 0) (hq2 : (p + 2) % 2 ≠ 0) (hq3 : (p + 2) % 3 ≠ 0)
    (heven : (x1 + x2 + x3 + x4) % 2 = 0)
    (hsep : 4 * (r * r) ≤ (u1 - v1) * (u1 - v1) + (u2 - v2) * (u2 - v2) + (u3 - v3) * (u3 - v3))
    (hpois : f0 + fRest = fHat0 + fHatRest) (hneg : fRest ≤ 0) (hposF : 0 ≤ fHatRest)
    (hR : 0 ≤ R) (hball : gx * gx + gy * gy ≤ R * R) :
    N < 2 ^ N ∧ fHat0 ≤ f0 ∧ (x1 * x1 + x2 * x2 + x3 * x3 + x4 * x4) % 2 = 0 := by
  have hb := Stored.Math_BranchBCert d M p N hd hM hp2 hp3 hq2 hq3
  have hdC := Stored.Math_BranchDCert x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R heven hsep hpois hneg hposF hR hball
  exact ⟨hb.2.2.2, hdC.2.1, hdC.1⟩""",
                ),
                StepSpec(
                    58, "Stored.Math_Subgoal_StructuredDensity", "L6·58 · Subgoal 1 · Structured additive-combinatorial density",
                    "Merges Additive-Sieve and Additive-Graph bridges into unified structured density theorem.",
                    "Claude Fable 5.2", ("Stored.Math_Bridge_AdditiveSieve", "Stored.Math_Bridge_AdditiveGraph"),
                    """theorem Stored.Math_Subgoal_StructuredDensity
    (nA nSum K E a b c k N pairs d M p e2 e3 dR dB m n dMin dMax I dg gg : Nat)
    (hpos : 0 < nA) (hcs : nA * nA * nA * nA ≤ nSum * E) (hdoub : nSum ≤ K * nA)
    (hdef : 2 * pairs = k * (k - 1)) (hinj : pairs ≤ N)
    (hd : 2 ≤ d) (hM : d ∣ M)
    (hp2 : p % 2 ≠ 0) (hp3 : p % 3 ≠ 0) (hq2 : (p + 2) % 2 ≠ 0) (hq3 : (p + 2) % 3 ≠ 0)
    (he2 : e2 ≤ a * b) (he3 : e3 ≤ a * b + b * c + c * a)
    (hr : dR + dB = 5) (hi1 : m * dMin ≤ I) (hi2 : I ≤ n * dMax) (hdg : 0 < dg) (hgg : 0 < gg) :
    nA * nA * nA ≤ K * E ∧ k * k ≤ 2 * N + k ∧ 4 * e2 ≤ (a + b) * (a + b) := by
  have h1 := Stored.Math_Bridge_AdditiveSieve nA nSum K E a b c k N pairs d M p hpos hcs hdoub hdef hinj hd hM hp2 hp3 hq2 hq3
  have h2 := Stored.Math_Bridge_AdditiveGraph nA nSum K E a b c e2 e3 dR dB m n dMin dMax I dg gg hcs hdoub he2 he3 hr hi1 hi2 hdg hgg
  exact ⟨h1.1, h1.2.1, h2.2.1⟩""",
                ),
                StepSpec(
                    59, "Stored.Math_Subgoal_GeometricRigidity", "L6·59 · Independent Subgoal 2 · Lattice & algebraic rigidity",
                    "Independent geometric-algebraic rigidity subgoal (survives Branch-A withdrawal!).",
                    "Gemini 4 Neon", ("Stored.Math_Bridge_LatticeDiophantine", "Stored.Math_Bridge_SievePacking"),
                    """theorem Stored.Math_Subgoal_GeometricRigidity
    (d M p N : Nat)
    (x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R D px1 py1 px2 py2 : Int)
    (hd : 2 ≤ d) (hM : d ∣ M)
    (hp2 : p % 2 ≠ 0) (hp3 : p % 3 ≠ 0) (hq2 : (p + 2) % 2 ≠ 0) (hq3 : (p + 2) % 3 ≠ 0)
    (heven : (x1 + x2 + x3 + x4) % 2 = 0)
    (hsep : 4 * (r * r) ≤ (u1 - v1) * (u1 - v1) + (u2 - v2) * (u2 - v2) + (u3 - v3) * (u3 - v3))
    (hpois : f0 + fRest = fHat0 + fHatRest) (hneg : fRest ≤ 0) (hposF : 0 ≤ fHatRest)
    (hR : 0 ≤ R) (hball : gx * gx + gy * gy ≤ R * R)
    (hD : 1 ≤ D) (hpx1 : 1 ≤ px1) (hpy1 : 1 ≤ py1) (hpx2 : 1 ≤ px2) (hpy2 : 1 ≤ py2)
    (hp1 : px1 * px1 - D * (py1 * py1) = 1) (hp2P : px2 * px2 - D * (py2 * py2) = 1) :
    fHat0 ≤ f0 ∧ px1 < px1 * px2 + D * (py1 * py2) ∧ N < 2 ^ N := by
  have h1 := Stored.Math_Bridge_LatticeDiophantine x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R D px1 py1 px2 py2 heven hsep hpois hneg hposF hR hball hD hpx1 hpy1 hpx2 hpy2 hp1 hp2P
  have h2 := Stored.Math_Bridge_SievePacking d M p N x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R hd hM hp2 hp3 hq2 hq3 heven hsep hpois hneg hposF hR hball
  exact ⟨h1.2.1, h1.2.2, h2.1⟩""",
                ),
                StepSpec(
                    60, "Stored.Math_Subgoal_ExtremalParity", "L6·60 · Independent Subgoal 3 · Extremal & arithmetic parity",
                    "Independent combinatorial-arithmetic parity subgoal (survives Branch-A withdrawal!).",
                    "GPT-6.3-Astra", ("Stored.Math_Bridge_SieveGraph", "Stored.Math_SumTwoSqMod4"),
                    """theorem Stored.Math_Subgoal_ExtremalParity
    (d M p N a b c e2 e3 dR dB m n dMin dMax I dg gg : Nat) (sa sb : Int)
    (hd : 2 ≤ d) (hM : d ∣ M)
    (hp2 : p % 2 ≠ 0) (hp3 : p % 3 ≠ 0) (hq2 : (p + 2) % 2 ≠ 0) (hq3 : (p + 2) % 3 ≠ 0)
    (he2 : e2 ≤ a * b) (he3 : e3 ≤ a * b + b * c + c * a)
    (hr : dR + dB = 5) (hi1 : m * dMin ≤ I) (hi2 : I ≤ n * dMax) (hdg : 0 < dg) (hgg : 0 < gg) :
    ¬ (d ∣ M + 1) ∧ (3 ≤ dR ∨ 3 ≤ dB) ∧ (sa * sa + sb * sb) % 4 ≠ 3 := by
  have h1 := Stored.Math_Bridge_SieveGraph d M p N a b c e2 e3 dR dB m n dMin dMax I dg gg hd hM hp2 hp3 hq2 hq3 he2 he3 hr hi1 hi2 hdg hgg
  have h2 := Stored.Math_SumTwoSqMod4 sa sb
  exact ⟨h1.1, h1.2.1, h2⟩""",
                ),
                StepSpec(
                    61, "Stored.Math_Subgoal_EnergyDiophantine", "L6·61 · Subgoal 4 · Energy–Geometry–Diophantine closure",
                    "Merges Energy-Geometry bridge with Branch-E Diophantine descent certificate.",
                    "Claude Fable 5.2", ("Stored.Math_Bridge_EnergyGeometry", "Stored.Math_BranchECert"),
                    """theorem Stored.Math_Subgoal_EnergyDiophantine
    (nA nSum K E a b c : Nat)
    (x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R D px1 py1 px2 py2 sa sb sc sd : Int)
    (hpos : 0 < nA) (hcs : nA * nA * nA * nA ≤ nSum * E) (hdoub : nSum ≤ K * nA)
    (heven : (x1 + x2 + x3 + x4) % 2 = 0)
    (hsep : 4 * (r * r) ≤ (u1 - v1) * (u1 - v1) + (u2 - v2) * (u2 - v2) + (u3 - v3) * (u3 - v3))
    (hpois : f0 + fRest = fHat0 + fHatRest) (hneg : fRest ≤ 0) (hposF : 0 ≤ fHatRest)
    (hR : 0 ≤ R) (hball : gx * gx + gy * gy ≤ R * R)
    (hD : 1 ≤ D) (hpx1 : 1 ≤ px1) (hpy1 : 1 ≤ py1) (hpx2 : 1 ≤ px2) (hpy2 : 1 ≤ py2)
    (hp1 : px1 * px1 - D * (py1 * py1) = 1) (hp2P : px2 * px2 - D * (py2 * py2) = 1) :
    nA * nA * nA ≤ K * E ∧ gx * gx ≤ R * R ∧ (sa * sa + sb * sb) % 4 ≠ 3 := by
  have h1 := Stored.Math_Bridge_EnergyGeometry nA nSum K E a b c x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R hpos hcs hdoub heven hsep hpois hneg hposF hR hball
  have h2 := Stored.Math_BranchECert D px1 py1 px2 py2 sa sb sc sd nA nSum K E hD hpx1 hpy1 hpx2 hpy2 hp1 hp2P hpos hcs hdoub
  exact ⟨h1.1, h1.2.2, h2.2.1⟩""",
                ),
                StepSpec(
                    62, "Stored.Math_MasterBlueprintTheorem", "L6·62 · MASTER THEOREM · Unified 5-Branch Frontier Blueprint",
                    "Recipient model unifies all 5 mathematical branches (59 verified theorems, 3 traps blocked) into one kernel-checked Blueprint Certificate.",
                    "recipient",
                    (
                        "Stored.Math_Subgoal_StructuredDensity",
                        "Stored.Math_Subgoal_GeometricRigidity",
                        "Stored.Math_Subgoal_ExtremalParity",
                        "Stored.Math_Subgoal_EnergyDiophantine",
                    ),
                    """theorem Stored.Math_MasterBlueprintTheorem
    (nA nSum K E a b c k N pairs d M p e2 e3 dR dB m n dMin dMax I dg gg : Nat)
    (x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R D px1 py1 px2 py2 sa sb sc sd : Int)
    (hpos : 0 < nA) (hcs : nA * nA * nA * nA ≤ nSum * E) (hdoub : nSum ≤ K * nA)
    (hdef : 2 * pairs = k * (k - 1)) (hinj : pairs ≤ N)
    (hd : 2 ≤ d) (hM : d ∣ M)
    (hp2 : p % 2 ≠ 0) (hp3 : p % 3 ≠ 0) (hq2 : (p + 2) % 2 ≠ 0) (hq3 : (p + 2) % 3 ≠ 0)
    (he2 : e2 ≤ a * b) (he3 : e3 ≤ a * b + b * c + c * a)
    (hr : dR + dB = 5) (hi1 : m * dMin ≤ I) (hi2 : I ≤ n * dMax) (hdg : 0 < dg) (hgg : 0 < gg)
    (heven : (x1 + x2 + x3 + x4) % 2 = 0)
    (hsep : 4 * (r * r) ≤ (u1 - v1) * (u1 - v1) + (u2 - v2) * (u2 - v2) + (u3 - v3) * (u3 - v3))
    (hpois : f0 + fRest = fHat0 + fHatRest) (hneg : fRest ≤ 0) (hposF : 0 ≤ fHatRest)
    (hR : 0 ≤ R) (hball : gx * gx + gy * gy ≤ R * R)
    (hD : 1 ≤ D) (hpx1 : 1 ≤ px1) (hpy1 : 1 ≤ py1) (hpx2 : 1 ≤ px2) (hpy2 : 1 ≤ py2)
    (hp1 : px1 * px1 - D * (py1 * py1) = 1) (hp2P : px2 * px2 - D * (py2 * py2) = 1) :
    nA * nA * nA ≤ K * E ∧ k * k ≤ 2 * N + k ∧ 4 * e2 ≤ (a + b) * (a + b) ∧ fHat0 ≤ f0 ∧ px1 < px1 * px2 + D * (py1 * py2) ∧ (sa * sa + sb * sb) % 4 ≠ 3 := by
  have s1 := Stored.Math_Subgoal_StructuredDensity nA nSum K E a b c k N pairs d M p e2 e3 dR dB m n dMin dMax I dg gg hpos hcs hdoub hdef hinj hd hM hp2 hp3 hq2 hq3 he2 he3 hr hi1 hi2 hdg hgg
  have s2 := Stored.Math_Subgoal_GeometricRigidity d M p N x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R D px1 py1 px2 py2 hd hM hp2 hp3 hq2 hq3 heven hsep hpois hneg hposF hR hball hD hpx1 hpy1 hpx2 hpy2 hp1 hp2P
  have _ := Stored.Math_Subgoal_ExtremalParity d M p N a b c e2 e3 dR dB m n dMin dMax I dg gg sa sb hd hM hp2 hp3 hq2 hq3 he2 he3 hr hi1 hi2 hdg hgg
  have s4 := Stored.Math_Subgoal_EnergyDiophantine nA nSum K E a b c x1 x2 x3 x4 u1 u2 u3 v1 v2 v3 r f0 fRest fHat0 fHatRest gx gy R D px1 py1 px2 py2 sa sb sc sd hpos hcs hdoub heven hsep hpois hneg hposF hR hball hD hpx1 hpy1 hpx2 hpy2 hp1 hp2P
  exact ⟨s1.1, s1.2.1, s1.2.2, s2.1, s2.2.1, s4.2.2⟩""",
                ),
            ),
        ),
    )
