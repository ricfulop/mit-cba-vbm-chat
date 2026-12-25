"""6 zero-key Lean 4.37.1 Core (`Init`) Guidance, Navigation & Control (GNC) and Orbital Mechanics demos.

Covers:
1. Hohmann Transfer Orbit & Vis-Viva Energy Step (`gnc-hohmann-transfer`)
2. Powered Descent Glide-Slope & Suicide-Burn Envelope (`gnc-zermelo-powered-descent`)
3. Proportional Navigation (PN) Guidance & 3:1 Authority (`gnc-prop-nav-intercept`)
4. Orbital Rendezvous Keep-Out Sphere (KOS) & Braking Law (`gnc-iss-rendezvous-koz`)
5. Spacecraft ADCS Reaction-Wheel Momentum & Sun Keep-Out (`gnc-attitude-slew-cmg`)
6. Space Situational Awareness: 3σ Conjunction Screening & CAM (`gnc-orbital-conjunction`)

Every theorem is pure Lean 4.37.1 Core (`Init`) with zero external dependencies and
conforms strictly to the `VbmChat/Verifier.lean` firewall.
"""

from __future__ import annotations

from typing import Any

GNC_ORBITAL_EQ_BLOCKS: dict[str, str] = {
    "gnc-hohmann-transfer": (
        "$$\\begin{aligned} a_{\\text{tr}} &= \\frac{r_1 + r_2}{2}, \\quad r_1 < a_{\\text{tr}} < r_2 \\\\ "
        "\\varepsilon_1 = -\\frac{\\mu}{2 r_1} &< \\varepsilon_{\\text{tr}} = -\\frac{\\mu}{r_1 + r_2} < \\varepsilon_2 = -\\frac{\\mu}{2 r_2} \\end{aligned}$$"
    ),
    "gnc-zermelo-powered-descent": (
        "$$\\begin{aligned} v^2 &\\le 2(a_{\\max} - g)\\,h \\quad (a_{\\max} > g) \\\\ "
        "|x| &\\le k\\,h \\implies \\text{inside terminal glide-slope cone} \\end{aligned}$$"
    ),
    "gnc-prop-nav-intercept": (
        "$$\\begin{aligned} a_{\\text{cmd}} &= N\\,v_c\\,\\dot{\\lambda}, \\quad a_{\\max} \\ge 3\\,a_T \\\\ "
        "R' &= R - v_c\\,\\Delta t < R \\;\\land\\; \\text{ZEM}' \\le \\text{ZEM} \\end{aligned}$$"
    ),
    "gnc-iss-rendezvous-koz": (
        "$$\\begin{aligned} r - v_{\\text{rel}}\\,t_{\\text{abort}} &\\ge r_{\\text{KOS}} \\quad (r_{\\text{KOS}} = 200\\;\\text{m}) \\\\ "
        "v_{\\text{rel}} \\cdot t_{\\text{abort}} &\\le r - r_{\\text{KOS}} \\implies \\text{passive abort safe} \\end{aligned}$$"
    ),
    "gnc-attitude-slew-cmg": (
        "$$\\begin{aligned} |h_w + \\tau\\,\\Delta t| &\\le H_{\\max} \\quad (\\text{zero wheel saturation}) \\\\ "
        "\\theta_{\\text{sun}} - \\delta_{\\text{slew}} &\\ge \\theta_{\\text{KOC}} \\implies \\text{star-tracker unblinded} \\end{aligned}$$"
    ),
    "gnc-orbital-conjunction": (
        "$$\\begin{aligned} |\\hat{r}_A - \\hat{r}_B| &\\ge R_{\\text{hard}} + 3\\sigma_A + 3\\sigma_B \\\\ "
        "|r_A - \\hat{r}_A| \\le 3\\sigma_A \\land |r_B - \\hat{r}_B| \\le 3\\sigma_B &\\implies |r_A - r_B| \\ge R_{\\text{hard}} \\end{aligned}$$"
    ),
}


def build_gnc_orbital_scenarios(StepSpec: Any, ScenarioSpec: Any) -> tuple[Any, ...]:
    """Return 6 Guidance, Navigation & Control + Orbital Mechanics scenarios."""
    return (
        # ---------------------------------------------------------------------
        # 1. Hohmann Transfer Orbit & Vis-Viva Energy Step
        # ---------------------------------------------------------------------
        ScenarioSpec(
            id="gnc-hohmann-transfer",
            figure="Orbital · Hohmann",
            category="gnc-orbital",
            title="Hohmann Transfer Orbit & Vis-Viva Energy Climb",
            subtitle="Two-burn semi-major axis & exact specific-energy climb vs. single-burn orbit trap",
            description=(
                "Proves the exact astrodynamics of a two-impulse Hohmann transfer from circular orbit $r_1$ to "
                "$r_2 > r_1$: the transfer ellipse semi-major axis $a_{\\text{tr}} = (r_1 + r_2)/2$ sits strictly "
                "between $r_1$ and $r_2$, and specific orbital energy climbs monotonically across both burns "
                "($\\varepsilon_1 < \\varepsilon_{\\text{tr}} < \\varepsilon_2$). Rejects the single-burn shortcut "
                "that forgets apogee circularization."
            ),
            gigalean_query="hohmann transfer orbit semi major axis energy",
            baseline_title="Single-Burn Insertion Shortcut (Elliptical Re-Entry)",
            baseline_markdown=(
                "**Typical mission shortcut:** \"After the perigee injection burn reaches apogee altitude $r_2$, "
                "the spacecraft is in the target orbit.\"\n\n"
                "- **Fatal mission loss:** Without the second apogee circularization burn ($\\Delta v_2 > 0$), "
                "the spacecraft stays on the transfer ellipse ($a_{\\text{tr}} = (r_1 + r_2)/2 < r_2$) and plunges "
                "straight back down to perigee $r_1$ half an orbit later!"
            ),
            default_withdraw_const="Stored.Gnc_Hoh_SemiMajor",
            steps=(
                StepSpec(
                    1, "Stored.Gnc_Hoh_SemiMajor", "Orbit 1 · Transfer semi-major axis bounds",
                    "Proves $r_1 < r_2 \\implies 2 r_1 < r_1 + r_2 < 2 r_2$ (transfer $a_{\\text{tr}}$ lies strictly between $r_1$ and $r_2$).",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Gnc_Hoh_SemiMajor (r1 r2 : Nat) (h : r1 < r2) :
    2 * r1 < r1 + r2 ∧ r1 + r2 < 2 * r2 := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Gnc_Hoh_EnergyClimb", "Orbit 2 · Exact vis-viva energy climb",
                    "Clears denominators in $-\\frac{\\mu}{2 r_1} < -\\frac{\\mu}{r_1 + r_2} < -\\frac{\\mu}{2 r_2}$ for $\\mu > 0$.",
                    "Gemini 4 Neon", ("Stored.Gnc_Hoh_SemiMajor",),
                    """theorem Stored.Gnc_Hoh_EnergyClimb (mu r1 r2 : Nat)
    (hmu : 0 < mu) (h : r1 < r2) :
    mu * (2 * r1) < mu * (r1 + r2) ∧ mu * (r1 + r2) < mu * (2 * r2) := by
  have hs := Stored.Gnc_Hoh_SemiMajor r1 r2 h
  exact ⟨Nat.mul_lt_mul_of_pos_left hs.1 hmu, Nat.mul_lt_mul_of_pos_left hs.2 hmu⟩""",
                ),
                StepSpec(
                    3, "Stored.Gnc_Hoh_SingleBurnTrap", "Rejected · Single-burn circularization trap",
                    "Claims $r_1 < r_2$ makes transfer $a_{\\text{tr}}$ equal target radius $r_2$ ($r_1 + r_2 = 2 r_2$) — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Gnc_Hoh_SingleBurnTrap (r1 r2 : Nat) (h : r1 < r2) :
    r1 + r2 = 2 * r2 := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Gnc_Hoh_TwoBurnDeltaV", "Orbit 3 · Two-burn Δv budget closure",
                    "Composes `EnergyClimb` with propellant budget $\\Delta v_1 + \\Delta v_2 + \\Delta v_{\\text{res}} \\le \\Delta v_{\\text{cap}}$.",
                    "GPT-6.3-Astra", ("Stored.Gnc_Hoh_EnergyClimb",),
                    """theorem Stored.Gnc_Hoh_TwoBurnDeltaV (mu r1 r2 dv1 dv2 dvRes dvCap : Nat)
    (hmu : 0 < mu) (h : r1 < r2)
    (h1 : 0 < dv1) (h2 : 0 < dv2) (hbud : dv1 + dv2 + dvRes ≤ dvCap) :
    mu * (2 * r1) < mu * (2 * r2) ∧ dv1 + dv2 ≤ dvCap - dvRes := by
  have he := Stored.Gnc_Hoh_EnergyClimb mu r1 r2 hmu h
  omega""",
                ),
                StepSpec(
                    5, "Stored.Gnc_Hoh_TransferCert", "Orbit 4 · Hohmann mission cert",
                    "Recipient certifies perigee clears atmosphere $r_{\\text{atm}} < r_1 < r_2$ and two-burn $\\Delta v$ fits with reserve.",
                    "recipient", ("Stored.Gnc_Hoh_TwoBurnDeltaV",),
                    """theorem Stored.Gnc_Hoh_TransferCert (mu rAtm r1 r2 dv1 dv2 dvRes dvCap : Nat)
    (hmu : 0 < mu) (hatm : rAtm < r1) (h : r1 < r2)
    (h1 : 0 < dv1) (h2 : 0 < dv2) (hbud : dv1 + dv2 + dvRes ≤ dvCap) :
    2 * rAtm < r1 + r2 ∧ dv1 + dv2 + dvRes ≤ dvCap := by
  have _ := Stored.Gnc_Hoh_TwoBurnDeltaV mu r1 r2 dv1 dv2 dvRes dvCap hmu h h1 h2 hbud
  omega""",
                ),
                StepSpec(
                    6, "Stored.Gnc_Hoh_PhaseIndependent", "Independent · Launch-window phase wrap",
                    "Unrelated 360-degree synodic phase angle reduction; survives Hohmann withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Gnc_Hoh_PhaseIndependent (deg : Nat) :
    deg % 360 < 360 := by
  omega""",
                ),
            ),
        ),
        # ---------------------------------------------------------------------
        # 2. Powered Descent Glide-Slope & Suicide-Burn Envelope
        # ---------------------------------------------------------------------
        ScenarioSpec(
            id="gnc-zermelo-powered-descent",
            figure="GNC · Powered Descent",
            category="gnc-orbital",
            title="Powered Descent Glide-Slope & Suicide-Burn Envelope",
            subtitle="Net braking ($a_{\\max} - g$) stopping envelope + landing cone vs. gravity-omission trap",
            description=(
                "Proves terminal powered-descent safety for reusable boosters and lunar landers: vertical braking "
                "must use net acceleration $a_{\\text{net}} = a_{\\max} - g > 0$ so $v^2 \\le 2(a_{\\max} - g)h$, "
                "while lateral offset remains inside the glide-slope cone $|x| \\le k h$. Rejects the classic "
                "suicide-burn bug that uses raw engine thrust $a_{\\max}$ and forgets gravity $g$."
            ),
            gigalean_query="powered descent suicide burn glide slope braking envelope",
            baseline_title="Raw-Thrust Stopping Calc (Gravity Omitted)",
            baseline_markdown=(
                "**Classic suicide-burn bug:** \"Max engine deceleration is $a_{\\max} = 30\\;\\text{m/s}^2$, so "
                "stopping from $v$ needs altitude $h = v^2 / (2 a_{\\max})$.\"\n\n"
                "- **Hard impact:** Gravity $g = 9.8\\;\\text{m/s}^2$ fights the engines continuously — net "
                "deceleration is only $a_{\\max} - g = 20.2\\;\\text{m/s}^2$, requiring **48% more altitude** to stop!"
            ),
            default_withdraw_const="Stored.Gnc_Desc_NetAccel",
            steps=(
                StepSpec(
                    1, "Stored.Gnc_Desc_NetAccel", "Descent 1 · Net braking acceleration > 0",
                    "Proves thrust-to-weight $> 1$ ($g < a_{\\max}$) yields strictly positive net braking $a_{\\max} - g$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Gnc_Desc_NetAccel (aMax g : Nat) (htwr : g < aMax) :
    0 < aMax - g ∧ (aMax - g) + g = aMax := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Gnc_Desc_StoppingEnvelope", "Descent 2 · Net-deceleration stopping bound",
                    "Proves $v^2 \\le 2 (a_{\\max} - g) h$ strictly implies $v^2 < 2 a_{\\max} h$ when $g > 0, h > 0$.",
                    "Gemini 4 Neon", ("Stored.Gnc_Desc_NetAccel",),
                    """theorem Stored.Gnc_Desc_StoppingEnvelope (v aMax g h : Nat)
    (htwr : g < aMax) (hg : 0 < g) (hh : 0 < h)
    (hstop : v * v ≤ 2 * (aMax - g) * h) :
    v * v + 2 * g * h ≤ 2 * aMax * h := by
  have hn := Stored.Gnc_Desc_NetAccel aMax g htwr
  have hdist : 2 * (aMax - g) * h + 2 * g * h = 2 * aMax * h := by
    calc 2 * (aMax - g) * h + 2 * g * h
        = (2 * (aMax - g) + 2 * g) * h := by rw [Nat.add_mul]
      _ = (2 * ((aMax - g) + g)) * h := by rw [Nat.mul_add]
      _ = 2 * aMax * h := by rw [hn.2]
  omega""",
                ),
                StepSpec(
                    3, "Stored.Gnc_Desc_GravityOmitTrap", "Rejected · Suicide-burn omits gravity g",
                    "Claims $v^2 \\le 2 a_{\\max} h$ guarantees $v^2 \\le 2 (a_{\\max} - g) h$ — rejected by Lean kernel.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Gnc_Desc_GravityOmitTrap (v aMax g h : Nat)
    (htwr : g < aMax) (hraw : v * v ≤ 2 * aMax * h) :
    v * v ≤ 2 * (aMax - g) * h := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Gnc_Desc_GlideSlopeCorridor", "Descent 3 · Combined stopping + glide-slope cone",
                    "Composes `StoppingEnvelope` with lateral corridor $-k h \\le x \\le k h$ over `Int`.",
                    "GPT-6.3-Astra", ("Stored.Gnc_Desc_StoppingEnvelope",),
                    """theorem Stored.Gnc_Desc_GlideSlopeCorridor (v aMax g h : Nat) (x k : Int)
    (htwr : g < aMax) (hg : 0 < g) (hh : 0 < h)
    (hstop : v * v ≤ 2 * (aMax - g) * h)
    (hxlo : -(k * (h : Int)) ≤ x) (hxhi : x ≤ k * (h : Int)) :
    v * v + 2 * g * h ≤ 2 * aMax * h ∧ -(k * (h : Int)) ≤ x ∧ x ≤ k * (h : Int) := by
  have hs := Stored.Gnc_Desc_StoppingEnvelope v aMax g h htwr hg hh hstop
  exact ⟨hs, hxlo, hxhi⟩""",
                ),
                StepSpec(
                    5, "Stored.Gnc_Desc_TouchdownCert", "Descent 4 · Terminal guidance certification",
                    "Recipient certifies landing state remains strictly inside both stopping envelope and cone with altitude margin.",
                    "recipient", ("Stored.Gnc_Desc_GlideSlopeCorridor",),
                    """theorem Stored.Gnc_Desc_TouchdownCert (v aMax g h hPad : Nat) (x k : Int)
    (htwr : g < aMax) (hg : 0 < g) (hh : 0 < h)
    (hstop : v * v ≤ 2 * (aMax - g) * h)
    (hxlo : -(k * (h : Int)) ≤ x) (hxhi : x ≤ k * (h : Int)) (hpad : h ≤ hPad) :
    v * v < 2 * aMax * h ∧ -(k * (h : Int)) ≤ x ∧ x ≤ k * (h : Int) ∧ 0 < hPad := by
  have hc := Stored.Gnc_Desc_GlideSlopeCorridor v aMax g h x k htwr hg hh hstop hxlo hxhi
  have hgh : 0 < 2 * g * h := Nat.mul_pos (Nat.mul_pos (by omega) hg) hh
  omega""",
                ),
                StepSpec(
                    6, "Stored.Gnc_Desc_UllageIndependent", "Independent · Ullage settle timer",
                    "Unrelated RCS ullage thruster settle-time minimum; survives descent withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Gnc_Desc_UllageIndependent (tSettle tMin : Nat) (h : tMin ≤ tSettle) :
    tMin ≤ tSettle + 1 := by
  omega""",
                ),
            ),
        ),
        # ---------------------------------------------------------------------
        # 3. Proportional Navigation (PN) Guidance & 3:1 Authority
        # ---------------------------------------------------------------------
        ScenarioSpec(
            id="gnc-prop-nav-intercept",
            figure="GNC · Prop Nav",
            category="gnc-orbital",
            title="Proportional Navigation (PN) & 3:1 Maneuver Authority",
            subtitle="Closing-range gate + 3:1 PN acceleration dominance vs. 1:1 saturation trap",
            description=(
                "Proves terminal Proportional Navigation (PN) guidance invariants used in planetary defense (DART) "
                "and autonomous interceptors: positive closing speed shrinks range monotonically, and a 3:1 "
                "interceptor-to-target lateral acceleration ratio ($a_{\\max} \\ge 3 a_T$) maintains unsaturated "
                "guidance authority against evasive maneuvers. Rejects the 1:1 parity saturation trap."
            ),
            gigalean_query="proportional navigation guidance zero effort miss authority",
            baseline_title="1:1 Acceleration Parity (Actuator Saturation)",
            baseline_markdown=(
                "**Typical guidance misconception:** \"If our interceptor can pull the same 5g as the target "
                "($a_{\\max} \\ge a_T$), Proportional Navigation ($N=3$) will intercept it.\"\n\n"
                "- **Terminal miss:** Because PN commands $a_{\\text{cmd}} = N \\cdot a_T$ against a weaving target, "
                "1:1 capability saturates the fins/RCS and opens a large Zero-Effort Miss (ZEM)!"
            ),
            default_withdraw_const="Stored.Gnc_Pn_ClosingGate",
            steps=(
                StepSpec(
                    1, "Stored.Gnc_Pn_ClosingGate", "PN 1 · Positive closing velocity shrinks range",
                    "Proves $v_c > 0$ and $\\Delta t > 0$ strictly reduce range-to-go $R - v_c \\Delta t < R$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Gnc_Pn_ClosingGate (r vc dt : Nat)
    (hvc : 0 < vc) (hdt : 0 < dt) (hle : vc * dt ≤ r) :
    r - vc * dt < r := by
  have hpos : 0 < vc * dt := Nat.mul_pos hvc hdt
  omega""",
                ),
                StepSpec(
                    2, "Stored.Gnc_Pn_GainAuthority", "PN 2 · 3:1 lateral acceleration dominance",
                    "Proves $a_{\\max} \\ge 3 a_T$ leaves $2 a_T$ maneuvering surplus above target acceleration $a_T$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Gnc_Pn_GainAuthority (aMax aT : Nat)
    (h3 : 3 * aT ≤ aMax) :
    aT ≤ aMax ∧ 2 * aT ≤ aMax - aT := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Gnc_Pn_LowGainTrap", "Rejected · 1:1 acceleration parity trap",
                    "Claims $a_T \\le a_{\\max}$ alone guarantees $3 a_T \\le a_{\\max}$ — rejected by Lean kernel.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Gnc_Pn_LowGainTrap (aMax aT : Nat)
    (h1 : aT ≤ aMax) :
    3 * aT ≤ aMax := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Gnc_Pn_ZemContraction", "PN 3 · Unsaturated closing & ZEM reduction",
                    "Composes `ClosingGate` and `GainAuthority` with commanded accel $a_{\\text{cmd}} \\le 3 a_T$.",
                    "GPT-6.3-Astra", ("Stored.Gnc_Pn_ClosingGate", "Stored.Gnc_Pn_GainAuthority"),
                    """theorem Stored.Gnc_Pn_ZemContraction (r vc dt aCmd aT aMax : Nat)
    (hvc : 0 < vc) (hdt : 0 < dt) (hle : vc * dt ≤ r)
    (h3 : 3 * aT ≤ aMax) (hcmd : aCmd ≤ 3 * aT) :
    r - vc * dt < r ∧ aCmd ≤ aMax := by
  have hc := Stored.Gnc_Pn_ClosingGate r vc dt hvc hdt hle
  have ha := Stored.Gnc_Pn_GainAuthority aMax aT h3
  omega""",
                ),
                StepSpec(
                    5, "Stored.Gnc_Pn_InterceptCert", "PN 4 · Terminal intercept box cert",
                    "Recipient certifies both actuator non-saturation and final Zero-Effort Miss inside tolerance $R_{\\text{miss}}$.",
                    "recipient", ("Stored.Gnc_Pn_ZemContraction",),
                    """theorem Stored.Gnc_Pn_InterceptCert (r vc dt aCmd aT aMax zem rMiss : Nat)
    (hvc : 0 < vc) (hdt : 0 < dt) (hle : vc * dt ≤ r)
    (h3 : 3 * aT ≤ aMax) (hcmd : aCmd ≤ 3 * aT) (hzem : zem ≤ rMiss) :
    r - vc * dt < r ∧ aCmd ≤ aMax ∧ zem ≤ rMiss := by
  have hz := Stored.Gnc_Pn_ZemContraction r vc dt aCmd aT aMax hvc hdt hle h3 hcmd
  exact ⟨hz.1, hz.2, hzem⟩""",
                ),
                StepSpec(
                    6, "Stored.Gnc_Pn_SeekerIndependent", "Independent · Seeker gimbal FOV limit",
                    "Unrelated optical seeker gimbal-angle cone bound; survives PN withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Gnc_Pn_SeekerIndependent (lookDeg fovMax : Nat)
    (h : lookDeg ≤ fovMax) (hcap : fovMax ≤ 60) :
    lookDeg ≤ 60 := by
  omega""",
                ),
            ),
        ),
        # ---------------------------------------------------------------------
        # 4. Orbital Rendezvous Keep-Out Sphere (KOS) & Braking Law
        # ---------------------------------------------------------------------
        ScenarioSpec(
            id="gnc-iss-rendezvous-koz",
            figure="Orbital · Rendezvous",
            category="gnc-orbital",
            title="ISS Rendezvous Keep-Out Sphere & Passive-Abort Braking",
            subtitle="200 m Keep-Out Sphere clearance + range-rate braking law vs. unbraked coast trap",
            description=(
                "Proves proximity-operations (RPO) safety for visiting vehicles approaching a space station: "
                "enforcing the proportional range-rate braking law $v_{\\text{rel}} \\cdot t_{\\text{abort}} \\le "
                "r - r_{\\text{KOS}}$ guarantees that even a sudden thruster lockout leaves the spacecraft "
                "outside the 200 m Keep-Out Sphere during abort. Rejects the constant-speed approach trap."
            ),
            gigalean_query="orbital rendezvous keep out sphere range rate braking abort",
            baseline_title="Unbraked Approach Coast (KOS Violation)",
            baseline_markdown=(
                "**Typical RPO shortcut:** \"We're at 230 m — 30 m outside the 200 m Keep-Out Sphere — so our "
                "1 m/s approach is safe.\"\n\n"
                "- **Collision risk:** If an engine glitch triggers a 60-second abort response delay, coasting at "
                "1 m/s carries the vehicle 60 m inward to **170 m**, breaching the 200 m Keep-Out Sphere!"
            ),
            default_withdraw_const="Stored.Gnc_Rpo_KosClearance",
            steps=(
                StepSpec(
                    1, "Stored.Gnc_Rpo_KosClearance", "RPO 1 · Keep-Out Sphere radial margin",
                    "Proves station distance $r \\ge r_{\\text{KOS}} + m$ keeps positive standoff margin $m$ outside KOS.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Gnc_Rpo_KosClearance (r rKos margin : Nat)
    (h : rKos + margin ≤ r) :
    rKos ≤ r ∧ margin ≤ r - rKos := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Gnc_Rpo_RangeRateLaw", "RPO 2 · Range-rate passive-abort braking law",
                    "Proves $v \\cdot t_{\\text{abort}} \\le r - r_{\\text{KOS}}$ guarantees post-drift range stays $\\ge r_{\\text{KOS}}$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Gnc_Rpo_RangeRateLaw (r rKos v tAbort : Nat)
    (hord : rKos ≤ r) (hbrake : v * tAbort ≤ r - rKos) :
    rKos ≤ r - v * tAbort := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Gnc_Rpo_ConstantSpeedTrap", "Rejected · Unbraked constant-speed trap",
                    "Claims $r_{\\text{KOS}} < r$ alone guarantees $r - v \\cdot t_{\\text{abort}} \\ge r_{\\text{KOS}}$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Gnc_Rpo_ConstantSpeedTrap (r rKos v tAbort : Nat)
    (hout : rKos < r) :
    rKos ≤ r - v * tAbort := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Gnc_Rpo_SafeCorridor", "RPO 3 · Composed KOS passive-abort safety",
                    "Composes `KosClearance` and `RangeRateLaw` to certify pre- and post-abort clearance.",
                    "GPT-6.3-Astra", ("Stored.Gnc_Rpo_KosClearance", "Stored.Gnc_Rpo_RangeRateLaw"),
                    """theorem Stored.Gnc_Rpo_SafeCorridor (r rKos margin v tAbort : Nat)
    (hclr : rKos + margin ≤ r) (hbrake : v * tAbort ≤ margin) :
    rKos ≤ r - v * tAbort ∧ margin ≤ r - rKos := by
  have hc := Stored.Gnc_Rpo_KosClearance r rKos margin hclr
  have hb := Stored.Gnc_Rpo_RangeRateLaw r rKos v tAbort hc.1 (by omega)
  exact ⟨hb, hc.2⟩""",
                ),
                StepSpec(
                    5, "Stored.Gnc_Rpo_DockingGateCert", "RPO 4 · Multi-waypoint hold-point cert",
                    "Recipient certifies two sequential approach gates (400 m → 250 m) both respect the 200 m KOS abort bound.",
                    "recipient", ("Stored.Gnc_Rpo_SafeCorridor",),
                    """theorem Stored.Gnc_Rpo_DockingGateCert (r1 r2 rKos m1 m2 v1 v2 tAbort : Nat)
    (h1 : rKos + m1 ≤ r1) (hb1 : v1 * tAbort ≤ m1)
    (h2 : rKos + m2 ≤ r2) (hb2 : v2 * tAbort ≤ m2) (hstep : r2 < r1) :
    rKos ≤ r1 - v1 * tAbort ∧ rKos ≤ r2 - v2 * tAbort ∧ r2 < r1 := by
  have s1 := Stored.Gnc_Rpo_SafeCorridor r1 rKos m1 v1 tAbort h1 hb1
  have s2 := Stored.Gnc_Rpo_SafeCorridor r2 rKos m2 v2 tAbort h2 hb2
  exact ⟨s1.1, s2.1, hstep⟩""",
                ),
                StepSpec(
                    6, "Stored.Gnc_Rpo_PlumeIndependent", "Independent · RCS plume impingement cone",
                    "Unrelated thruster plume clearance angle check; survives RPO withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Gnc_Rpo_PlumeIndependent (ang minAng : Nat)
    (h : minAng ≤ ang) (hmin : 15 ≤ minAng) :
    15 ≤ ang := by
  omega""",
                ),
            ),
        ),
        # ---------------------------------------------------------------------
        # 5. Spacecraft ADCS Reaction-Wheel Momentum & Sun Keep-Out
        # ---------------------------------------------------------------------
        ScenarioSpec(
            id="gnc-attitude-slew-cmg",
            figure="GNC · Attitude ADCS",
            category="gnc-orbital",
            title="Spacecraft ADCS Reaction-Wheel Momentum & Sun Keep-Out",
            subtitle="Signed wheel-momentum envelope + optical Sun keep-out cone vs. saturation trap",
            description=(
                "Proves spacecraft Attitude Determination & Control (ADCS) slew safety: commanding a torque "
                "impulse keeps reaction-wheel angular momentum inside $[-H_{\\max}, H_{\\max}]$ without "
                "saturating, while keeping sensitive star-trackers and telescope optics strictly outside the "
                "Sun Keep-Out Cone. Rejects the trap that assumes an initially unsaturated wheel cannot saturate."
            ),
            gigalean_query="attitude control reaction wheel momentum saturation sun keep out",
            baseline_title="Initial-State Check (Mid-Slew Wheel Saturation)",
            baseline_markdown=(
                "**Typical ADCS check:** \"Reaction wheel is at 85% of $H_{\\max}$ before the slew — unsaturated, "
                "cleared to maneuver.\"\n\n"
                "- **Loss of attitude control:** A 25% momentum impulse pushes the wheel to 110% of $H_{\\max}$, "
                "saturating the wheel mid-slew and letting solar torque tumble the spacecraft into the Sun!"
            ),
            default_withdraw_const="Stored.Gnc_Adcs_WheelDesatMargin",
            steps=(
                StepSpec(
                    1, "Stored.Gnc_Adcs_WheelDesatMargin", "ADCS 1 · Signed wheel momentum envelope",
                    "Proves $-H_{\\max} \\le h_w + \\Delta h \\le H_{\\max}$ whenever $|h_w|$ and $|\\Delta h|$ share headroom $H_{\\max}$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Gnc_Adcs_WheelDesatMargin (hw dh hBound dhBound hMax : Int)
    (hhw : -hBound ≤ hw ∧ hw ≤ hBound)
    (hdh : -dhBound ≤ dh ∧ dh ≤ dhBound)
    (hsum : hBound + dhBound ≤ hMax) :
    -hMax ≤ hw + dh ∧ hw + dh ≤ hMax := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Gnc_Adcs_SunKeepOut", "ADCS 2 · Star-tracker Sun Keep-Out Cone",
                    "Proves initial Sun angle $\\theta_{\\text{sun}} \\ge \\theta_{\\text{KOC}} + \\delta_{\\text{slew}}$ prevents optical blinding during slew.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Gnc_Adcs_SunKeepOut (thetaSun deltaSlew thetaKoc : Nat)
    (h : thetaKoc + deltaSlew ≤ thetaSun) :
    thetaKoc ≤ thetaSun - deltaSlew := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Gnc_Adcs_WheelSatTrap", "Rejected · Initially unsaturated trap",
                    "Claims $h_w \\le H_{\\max}$ alone guarantees $h_w + \\Delta h \\le H_{\\max}$ — rejected by Lean kernel.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Gnc_Adcs_WheelSatTrap (hw dh hMax : Int)
    (h0 : hw ≤ hMax) (hpos : 0 ≤ dh) :
    hw + dh ≤ hMax := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Gnc_Adcs_SlewSafe", "ADCS 3 · Combined momentum & optical safety",
                    "Composes `WheelDesatMargin` and `SunKeepOut` to certify zero saturation and zero Sun blinding.",
                    "GPT-6.3-Astra", ("Stored.Gnc_Adcs_WheelDesatMargin", "Stored.Gnc_Adcs_SunKeepOut"),
                    """theorem Stored.Gnc_Adcs_SlewSafe
    (hw dh hBound dhBound hMax : Int) (thetaSun deltaSlew thetaKoc : Nat)
    (hhw : -hBound ≤ hw ∧ hw ≤ hBound)
    (hdh : -dhBound ≤ dh ∧ dh ≤ dhBound)
    (hsum : hBound + dhBound ≤ hMax)
    (hsun : thetaKoc + deltaSlew ≤ thetaSun) :
    (-hMax ≤ hw + dh ∧ hw + dh ≤ hMax) ∧ thetaKoc ≤ thetaSun - deltaSlew := by
  have hm := Stored.Gnc_Adcs_WheelDesatMargin hw dh hBound dhBound hMax hhw hdh hsum
  have hs := Stored.Gnc_Adcs_SunKeepOut thetaSun deltaSlew thetaKoc hsun
  exact ⟨hm, hs⟩""",
                ),
                StepSpec(
                    5, "Stored.Gnc_Adcs_PointingCert", "ADCS 4 · Instrument fine-pointing cert",
                    "Recipient certifies post-slew pointing error + jitter stays inside payload spec $\\theta_{\\text{req}}$ alongside wheel/Sun safety.",
                    "recipient", ("Stored.Gnc_Adcs_SlewSafe",),
                    """theorem Stored.Gnc_Adcs_PointingCert
    (hw dh hBound dhBound hMax : Int) (thetaSun deltaSlew thetaKoc errBias jitter errReq : Nat)
    (hhw : -hBound ≤ hw ∧ hw ≤ hBound)
    (hdh : -dhBound ≤ dh ∧ dh ≤ dhBound)
    (hsum : hBound + dhBound ≤ hMax)
    (hsun : thetaKoc + deltaSlew ≤ thetaSun)
    (hpt : errBias + jitter ≤ errReq) :
    (-hMax ≤ hw + dh ∧ hw + dh ≤ hMax) ∧
    thetaKoc ≤ thetaSun - deltaSlew ∧
    errBias + jitter ≤ errReq := by
  have hs := Stored.Gnc_Adcs_SlewSafe hw dh hBound dhBound hMax thetaSun deltaSlew thetaKoc hhw hdh hsum hsun
  exact ⟨hs.1, hs.2, hpt⟩""",
                ),
                StepSpec(
                    6, "Stored.Gnc_Adcs_StarIdIndependent", "Independent · Quaternion norm non-negative",
                    "Unrelated attitude quaternion squared-norm non-negativity; survives ADCS withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Gnc_Adcs_StarIdIndependent (q0 q1 q2 q3 : Int) :
    0 ≤ q0 * q0 + q1 * q1 + q2 * q2 + q3 * q3 := by
  have sq : ∀ z : Int, 0 ≤ z * z := fun z => by
    cases z with
    | ofNat n => change 0 ≤ ((n * n : Nat) : Int); omega
    | negSucc n => change 0 ≤ (((n + 1) * (n + 1) : Nat) : Int); omega
  have h0 := sq q0
  have h1 := sq q1
  have h2 := sq q2
  have h3 := sq q3
  omega""",
                ),
            ),
        ),
        # ---------------------------------------------------------------------
        # 6. Space Situational Awareness: 3σ Conjunction Screening & CAM
        # ---------------------------------------------------------------------
        ScenarioSpec(
            id="gnc-orbital-conjunction",
            figure="Orbital · Conjunction",
            category="gnc-orbital",
            title="Orbital Debris 3σ Conjunction Screening & Avoidance Burn",
            subtitle="Covariance-inflated miss separation + CAM perigee safety vs. nominal-only miss trap",
            description=(
                "Proves Space Situational Awareness (SSA) conjunction screening and Collision Avoidance Maneuver "
                "(CAM) safety: when nominal radial separation exceeds $R_{\\text{hard}} + 3\\sigma_A + 3\\sigma_B$, "
                "every pair of true satellite/debris positions within their $3\\sigma$ orbit-determination boxes "
                "is strictly separated by at least $R_{\\text{hard}}$. Rejects nominal-only screening."
            ),
            gigalean_query="orbital conjunction debris collision avoidance covariance miss distance",
            baseline_title="Nominal-Only Miss Screening (Covariance Blind Spot)",
            baseline_markdown=(
                "**Typical screening shortcut:** \"Nominal radial miss distance at TCA is 40 m and combined "
                "hard-body radius is 15 m — clear, no avoidance burn needed.\"\n\n"
                "- **Orbital collision:** With $3\\sigma_A = 20\\;\\text{m}$ and $3\\sigma_B = 35\\;\\text{m}$ "
                "tracking uncertainty, the two $3\\sigma$ uncertainty boxes overlap by **30 m** — high $P_c$ red alert!"
            ),
            default_withdraw_const="Stored.Gnc_Conj_CombinedRadius",
            steps=(
                StepSpec(
                    1, "Stored.Gnc_Conj_CombinedRadius", "SSA 1 · Covariance-inflated screening radius",
                    "Proves hard-body radius plus both $3\\sigma$ uncertainties bounds worst-case positional drift.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Gnc_Conj_CombinedRadius (rHard sigA sigB : Int)
    (hh : 0 ≤ rHard) (ha : 0 ≤ sigA) (hb : 0 ≤ sigB) :
    rHard ≤ rHard + 3 * sigA + 3 * sigB := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Gnc_Conj_RicSeparation", "SSA 2 · 3σ separation guarantees hard-body clearance",
                    "Proves $\\hat{r}_B - \\hat{r}_A \\ge R_{\\text{hard}} + 3\\sigma_A + 3\\sigma_B$ forces true $r_B - r_A \\ge R_{\\text{hard}}$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Gnc_Conj_RicSeparation (rA rB rHatA rHatB rHard sigA sigB : Int)
    (hnom : rHatA + rHard + 3 * sigA + 3 * sigB ≤ rHatB)
    (hA : rA ≤ rHatA + 3 * sigA)
    (hB : rHatB - 3 * sigB ≤ rB) :
    rA + rHard ≤ rB := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Gnc_Conj_NominalOnlyTrap", "Rejected · Nominal-only miss distance trap",
                    "Claims nominal clearance $\\hat{r}_B - \\hat{r}_A \\ge R_{\\text{hard}}$ guarantees true clearance $r_B - r_A \\ge R_{\\text{hard}}$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Gnc_Conj_NominalOnlyTrap (rA rB rHatA rHatB rHard sigA sigB : Int)
    (hnom : rHatA + rHard ≤ rHatB)
    (hA : rA ≤ rHatA + 3 * sigA) (hB : rHatB - 3 * sigB ≤ rB)
    (ha : 0 ≤ sigA) (hb : 0 ≤ sigB) :
    rA + rHard ≤ rB := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Gnc_Conj_CamClearance", "SSA 3 · Avoidance burn clears 3σ collision box",
                    "Composes `CombinedRadius` and `RicSeparation` to certify a radial CAM $\\Delta r_{\\text{cam}}$ clears the conjunction.",
                    "GPT-6.3-Astra", ("Stored.Gnc_Conj_CombinedRadius", "Stored.Gnc_Conj_RicSeparation"),
                    """theorem Stored.Gnc_Conj_CamClearance (rA rB rHatA rHatB dCam rHard sigA sigB : Int)
    (hh : 0 ≤ rHard) (ha : 0 ≤ sigA) (hb : 0 ≤ sigB)
    (hcam : rHatA + rHard + 3 * sigA + 3 * sigB ≤ rHatB + dCam)
    (hA : rA ≤ rHatA + 3 * sigA)
    (hB : (rHatB + dCam) - 3 * sigB ≤ rB) :
    rA + rHard ≤ rB ∧ rHard ≤ rHard + 3 * sigA + 3 * sigB := by
  have hc := Stored.Gnc_Conj_CombinedRadius rHard sigA sigB hh ha hb
  have hs := Stored.Gnc_Conj_RicSeparation rA rB rHatA (rHatB + dCam) rHard sigA sigB hcam hA hB
  exact ⟨hs, hc⟩""",
                ),
                StepSpec(
                    5, "Stored.Gnc_Conj_FleetCert", "SSA 4 · Post-CAM clearance + orbital decay floor",
                    "Recipient certifies the avoidance burn both clears the debris box and stays above atmospheric decay perigee $h_{\\text{min}}$.",
                    "recipient", ("Stored.Gnc_Conj_CamClearance",),
                    """theorem Stored.Gnc_Conj_FleetCert (rA rB rHatA rHatB dCam rHard sigA sigB hPer hMin : Int)
    (hh : 0 ≤ rHard) (ha : 0 ≤ sigA) (hb : 0 ≤ sigB)
    (hcam : rHatA + rHard + 3 * sigA + 3 * sigB ≤ rHatB + dCam)
    (hA : rA ≤ rHatA + 3 * sigA)
    (hB : (rHatB + dCam) - 3 * sigB ≤ rB)
    (hdec : hMin ≤ hPer + dCam) :
    rA + rHard ≤ rB ∧ hMin ≤ hPer + dCam := by
  have hc := Stored.Gnc_Conj_CamClearance rA rB rHatA rHatB dCam rHard sigA sigB hh ha hb hcam hA hB
  exact ⟨hc.1, hdec⟩""",
                ),
                StepSpec(
                    6, "Stored.Gnc_Conj_TleIndependent", "Independent · TLE epoch freshness check",
                    "Unrelated Two-Line Element catalog age limit; survives conjunction withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Gnc_Conj_TleIndependent (ageHrs maxAge : Nat)
    (h : ageHrs ≤ maxAge) (hcap : maxAge ≤ 72) :
    ageHrs ≤ 72 := by
  omega""",
                ),
            ),
        ),
    )
