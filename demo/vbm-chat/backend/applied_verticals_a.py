"""18 zero-key Lean 4.37.1 Core (`Init`) Applied Vertical demos — Part A.

Verticals included (6 demos each):
1. Hardware, Chips & Digital Fabrication (`hardware`)
2. Aerospace, Robotics & Drones (`aerospace`)
3. Biomedical & Clinical Safety (`biomed`)

Every theorem is pure Lean 4.37.1 Core (`Init`) with zero external dependencies and
conforms strictly to the `VbmChat/Verifier.lean` firewall.
"""

from __future__ import annotations

from typing import Any

APPLIED_EQ_BLOCKS_A: dict[str, str] = {
    # 1. Hardware, Chips & Digital Fabrication (6)
    "hw-sta-timing": (
        "$$\\begin{aligned} t_{\\text{cq}} + t_{\\text{comb}} + t_{\\text{su}} + t_{\\text{skew}} &\\le T_{\\text{clk}} \\\\ "
        "t_{\\text{hold}} + t_{\\text{skew}} &\\le t_{\\text{cq,min}} + t_{\\text{comb,min}} \\end{aligned}$$"
    ),
    "hw-tolerance-stack": (
        "$$\\begin{aligned} d_{\\text{shaft}} + \\delta_s &\\le d_{\\text{bore}} - \\delta_b \\implies \\text{clearance} \\ge \\delta_s + \\delta_b \\\\ "
        "L_{\\text{nom}} + \\Delta L_{\\text{therm}} + \\sum_i \\delta_i &\\le L_{\\text{encl}} \\end{aligned}$$"
    ),
    "hw-structural-fos": (
        "$$\\begin{aligned} F_{\\text{safe}} \\cdot \\sigma_{\\text{applied}} &\\le \\sigma_{\\text{yield}} \\;\\land\\; F_{\\text{safe}} \\cdot P \\le P_{\\text{crit}} \\\\ "
        "\\sigma_{\\text{applied}} + \\sigma_{\\text{gust}} &\\le \\sigma_{\\text{allow}} \\end{aligned}$$"
    ),
    "hw-thermal-margin": (
        "$$\\begin{aligned} T_j &= T_{\\text{amb}} + P \\cdot R_{\\theta} \\le T_{j,\\max} \\\\ "
        "P_{\\text{throttle}} \\le P_{\\text{nom}} &\\implies T_{\\text{amb}} + P_{\\text{throttle}} R_{\\theta} \\le T_{j,\\max} \\end{aligned}$$"
    ),
    "hw-fifo-depth": (
        "$$\\begin{aligned} \\text{occ} + w - r &\\le D \\quad (r \\le \\text{occ} + w) \\\\ "
        "B_{\\text{burst}} \\cdot (f_w - f_r) &\\le D \\cdot f_w \\implies \\text{zero overflow} \\end{aligned}$$"
    ),
    "hw-power-rail-drop": (
        "$$\\begin{aligned} V_{\\text{drop}} = I_{\\text{dyn}} R_{\\text{pdn}} + V_{\\text{noise}}, &\\quad V_{\\text{nom}} - V_{\\text{drop}} \\ge V_{\\min} \\\\ "
        "C_{\\text{dec}} \\cdot \\Delta V_{\\max} &\\ge Q_{\\text{step}} \\end{aligned}$$"
    ),
    # 2. Aerospace, Robotics & Drones (6)
    "aero-drone-headwind": (
        "$$\\begin{aligned} d_{\\text{out}} \\cdot c_{\\text{tail}} + d_{\\text{ret}} \\cdot c_{\\text{head}} + E_{\\text{res}} &\\le E_{\\text{batt}} \\\\ "
        "c_{\\text{head}} > c_{\\text{tail}} &\\implies E_{\\text{roundtrip}} > 2\\,d\\,c_{\\text{tail}} \\end{aligned}$$"
    ),
    "aero-cobot-iso": (
        "$$\\begin{aligned} m_{\\text{eff}} v^2 &\\le 2 E_{\\text{ISO}}, \\quad F_{\\text{contact}} \\le F_{\\max} \\\\ "
        "d_{\\text{react}} + d_{\\text{brake}} &\\le d_{\\text{human}} \\end{aligned}$$"
    ),
    "aero-rocket-dv": (
        "$$\\begin{aligned} m_0 &= m_{\\text{dry}} + m_{\\text{prop}} + m_{\\text{pay}} \\\\ "
        "T_{\\text{thrust}} > m_0 g &\\implies \\text{TWR} > 1 \\;\\land\\; m_{\\text{prop}} \\ge k\\,m_{\\text{dry}} \\end{aligned}$$"
    ),
    "aero-atc-separation": (
        "$$\\begin{aligned} |x_A - x_B| \\ge S_h \\;\\lor\\; |z_A - z_B| \\ge S_v \\\\ "
        "S_{\\text{init}} - (v_A + v_B)\\,\\Delta t &\\ge S_{\\min} \\implies \\text{conflict-free} \\end{aligned}$$"
    ),
    "aero-wing-load": (
        "$$\\begin{aligned} n_{\\text{maneuver}} + \\Delta n_{\\text{gust}} &\\le n_{\\text{limit}} \\\\ "
        "3\\,n_{\\text{limit}} &\\le 2\\,n_{\\text{ult}} \\quad (1.5\\times\\text{ FAA ultimate factor}) \\end{aligned}$$"
    ),
    "aero-landing-runway": (
        "$$\\begin{aligned} d_{\\text{air}} + d_{\\text{roll,wet}} + d_{\\text{margin}} &\\le L_{\\text{runway}} \\\\ "
        "10\\,d_{\\text{roll,wet}} &= 15\\,d_{\\text{roll,dry}} \\quad (\\text{wet runway } 1.5\\times\\text{ factor}) \\end{aligned}$$"
    ),
    # 3. Biomedical & Clinical Safety (6)
    "bio-infusion-pump": (
        "$$\\begin{aligned} r_{\\text{basal}} \\cdot T + n_{\\text{bolus}} \\cdot D_{\\text{bolus}} &\\le D_{\\max} \\\\ "
        "n_{\\text{bolus}} \\cdot t_{\\text{lock}} &\\le T \\implies \\text{lockout-bounded delivery} \\end{aligned}$$"
    ),
    "bio-radiotherapy": (
        "$$\\begin{aligned} \\sum_{i=1}^k d_{i,\\text{tumor}} &\\ge D_{\\text{target}} \\\\ "
        "\\sum_{i=1}^k d_{i,\\text{OAR}} &\\le D_{\\text{OAR,max}} \\end{aligned}$$"
    ),
    "bio-renal-dosing": (
        "$$\\begin{aligned} D_{\\text{ped}} = w \\cdot d_{\\text{mg/kg}} &\\le D_{\\text{adult,cap}} \\\\ "
        "D_{\\text{adj}} \\cdot \\text{CrCl}_{\\text{ref}} &\\le D_{\\text{std}} \\cdot \\text{CrCl}_{\\text{pat}} \\end{aligned}$$"
    ),
    "bio-ventilator-pressure": (
        "$$\\begin{aligned} P_{\\text{plat}} &= P_{\\text{PEEP}} + \\Delta P_{\\text{drive}} \\le 30\\;\\text{cmH}_2\\text{O} \\\\ "
        "V_T &\\le 6\\cdot \\text{PBW} \\;\\land\\; \\Delta P_{\\text{drive}} \\le 15\\;\\text{cmH}_2\\text{O} \\end{aligned}$$"
    ),
    "bio-blood-bank": (
        "$$\\begin{aligned} T_{\\min} \\le T_k \\le T_{\\max}, &\\quad \\sum_j e_j \\le E_{\\text{budget}} \\\\ "
        "t_{\\text{store}} + t_{\\text{transit}} &\\le t_{\\text{shelf}} \\end{aligned}$$"
    ),
    "bio-pacemaker-rate": (
        "$$\\begin{aligned} T_{\\text{URI}} \\le T_{\\text{cycle}} \\le T_{\\text{LRI}} \\\\ "
        "T_{\\text{AV}} + T_{\\text{PVARP}} &\\le T_{\\text{TARP}} \\le T_{\\text{URI}} \\end{aligned}$$"
    ),
}


def build_applied_verticals_a(StepSpec: Any, ScenarioSpec: Any) -> tuple[Any, ...]:
    """Return 18 applied-vertical scenarios (6 Hardware, 6 Aerospace, 6 Biomedical)."""
    return (
        # =====================================================================
        # VERTICAL 1: HARDWARE, CHIPS & DIGITAL FABRICATION (6 DEMOS)
        # =====================================================================
        ScenarioSpec(
            id="hw-sta-timing",
            figure="Hardware · Chips",
            category="hardware",
            title="Pipeline Setup & Hold Timing Closure (STA)",
            subtitle="Setup slack + hold-time floor across pipelined registers vs. fast-path hold trap",
            description=(
                "Verifies synchronous register-to-register static timing analysis: setup closure against clock period "
                "$T_{\\text{clk}}$ and hold closure against clock skew. Catches the classic silicon bug where speeding "
                "up combinational logic to fix setup silently breaks hold time."
            ),
            gigalean_query="clock timing pipeline inequality bound",
            baseline_title="Prose STA Review (Hold Violation Missed)",
            baseline_markdown=(
                "**Typical prose review:** \"Reducing combinational delay from 800 ps to 120 ps gives plenty of setup "
                "slack, so timing is closed.\"\n\n"
                "- **Silent silicon bug:** With 150 ps clock skew and 90 ps hold requirement, a fast 120 ps path causes "
                "a fatal **hold-time violation** ($t_{\\text{cq}} + t_{\\text{comb}} < t_{\\text{hold}} + t_{\\text{skew}}$) "
                "that cannot be fixed by lowering clock frequency!"
            ),
            default_withdraw_const="Stored.Hw_Sta_SetupClosed",
            race_prompt=(
                "Formalize synchronous register-to-register Static Timing Analysis (setup slack and hold slack with "
                "clock skew) over Nat. Prove two-stage pipeline setup closure, show why speeding a path without a min-delay "
                "bound violates hold time, and compose a full setup+hold timing certificate."
            ),
            steps=(
                StepSpec(
                    1, "Stored.Hw_Sta_SetupClosed", "STA 1 · Setup timing closure",
                    "Proves positive setup slack $t_{\\text{clk}} - (t_{\\text{cq}} + t_{\\text{comb}} + t_{\\text{su}} + t_{\\text{skew}}) \\ge s$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Hw_Sta_SetupClosed (tcq tcomb tsu tskew tclk slack : Nat)
    (h : tcq + tcomb + tsu + tskew + slack ≤ tclk) :
    tcq + tcomb + tsu + tskew ≤ tclk ∧ slack ≤ tclk := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Hw_Sta_HoldClosed", "STA 2 · Hold timing floor",
                    "Proves min-path delay beats hold requirement plus clock skew: $t_{\\text{hold}} + t_{\\text{skew}} \\le t_{\\text{cq,min}} + t_{\\text{comb,min}}$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Hw_Sta_HoldClosed (thold tskew tcqMin tcombMin : Nat)
    (h : thold + tskew ≤ tcqMin + tcombMin) :
    thold ≤ tcqMin + tcombMin ∧ tskew ≤ tcqMin + tcombMin := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Hw_Sta_FastPathHoldTrap", "Rejected · Fast-path hold trap",
                    "Claims setup closure implies hold closure even when $t_{\\text{comb,min}} = 0$ — rejected by kernel.",
                    "Stateless Shortcut", ("Stored.Hw_Sta_SetupClosed",),
                    """theorem Stored.Hw_Sta_FastPathHoldTrap (tcq tcomb tsu tskew tclk slack thold : Nat)
    (hsu : tcq + tcomb + tsu + tskew + slack ≤ tclk) :
    thold + tskew ≤ tcq := by
  have _ := Stored.Hw_Sta_SetupClosed tcq tcomb tsu tskew tclk slack hsu
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Hw_Sta_TwoStageWindow", "STA 3 · Delay window validity",
                    "Combines setup ceiling and hold floor into a valid delay window $t_{\\text{min}} \\le t_{\\text{max}}$.",
                    "GPT-6.3-Astra", ("Stored.Hw_Sta_SetupClosed", "Stored.Hw_Sta_HoldClosed"),
                    """theorem Stored.Hw_Sta_TwoStageWindow (tcq tcomb tsu tskew tclk slack thold tcqMin tcombMin : Nat)
    (hsu : tcq + tcomb + tsu + tskew + slack ≤ tclk)
    (hhd : thold + tskew ≤ tcqMin + tcombMin)
    (hmin : tcqMin + tcombMin ≤ tcq + tcomb) :
    thold + tskew + tsu + tskew + slack ≤ tclk := by
  have h1 := Stored.Hw_Sta_SetupClosed tcq tcomb tsu tskew tclk slack hsu
  have h2 := Stored.Hw_Sta_HoldClosed thold tskew tcqMin tcombMin hhd
  omega""",
                ),
                StepSpec(
                    5, "Stored.Hw_Sta_SignoffCert", "STA 4 · Timing signoff cert",
                    "Recipient certifies simultaneous setup closure, hold closure, and valid delay corridor.",
                    "recipient", ("Stored.Hw_Sta_TwoStageWindow",),
                    """theorem Stored.Hw_Sta_SignoffCert (tcq tcomb tsu tskew tclk slack thold tcqMin tcombMin : Nat)
    (hsu : tcq + tcomb + tsu + tskew + slack ≤ tclk)
    (hhd : thold + tskew ≤ tcqMin + tcombMin)
    (hmin : tcqMin + tcombMin ≤ tcq + tcomb) :
    thold + tskew ≤ tcq + tcomb ∧ tcq + tcomb + tsu + tskew ≤ tclk := by
  have _ := Stored.Hw_Sta_TwoStageWindow tcq tcomb tsu tskew tclk slack thold tcqMin tcombMin hsu hhd hmin
  omega""",
                ),
                StepSpec(
                    6, "Stored.Hw_Sta_PinCountIndependent", "Independent · Bus width additivity",
                    "Unrelated data+ECC bus width identity $(w_{\\text{data}} + w_{\\text{ecc}}) = w_{\\text{ecc}} + w_{\\text{data}}$; survives STA withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Hw_Sta_PinCountIndependent (wData wEcc : Nat) :
    wData + wEcc = wEcc + wData := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="hw-tolerance-stack",
            figure="Hardware · MIT CBA",
            category="hardware",
            title="Digital Fab Tolerance Stack-Up & Clearance",
            subtitle="Worst-case shaft/bore fit + 3-part thermal stack vs. nominal-only interference trap",
            description=(
                "Certifies worst-case mechanical assembly clearance across CNC/3D-printed tolerances and thermal "
                "expansion. Blocks the classic manufacturing error of checking only nominal dimensions."
            ),
            gigalean_query="tolerance interval clearance sum inequality",
            baseline_title="Nominal-Only CAD Check (Interference Missed)",
            baseline_markdown=(
                "**Typical CAD sanity check:** \"Nominal shaft is 10.00 mm and nominal bore is 10.10 mm, so we have "
                "0.10 mm clearance.\"\n\n"
                "- **Assembly jam:** With $\\pm 0.08$ mm tolerance on each part, worst-case shaft ($10.08$ mm) exceeds "
                "worst-case bore ($10.02$ mm) — parts will not assemble!"
            ),
            default_withdraw_const="Stored.Hw_Tol_ShaftBoreFit",
            steps=(
                StepSpec(
                    1, "Stored.Hw_Tol_ShaftBoreFit", "Fab 1 · Worst-case shaft/bore fit",
                    "Proves $d_s + \\delta_s + c_{\\min} \\le d_b - \\delta_b$ guarantees minimum clearance $c_{\\min}$ at extremes.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Hw_Tol_ShaftBoreFit (ds db ts tb cmin : Nat)
    (hb : tb ≤ db) (hfit : ds + ts + cmin ≤ db - tb) :
    ds + ts + cmin + tb ≤ db := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Hw_Tol_ThreePartStack", "Fab 2 · 3-part stack envelope",
                    "Bounds worst-case length of three stacked parts inside enclosure $L_{\\text{encl}}$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Hw_Tol_ThreePartStack (l1 l2 l3 t1 t2 t3 lencl : Nat)
    (h : (l1 + t1) + (l2 + t2) + (l3 + t3) ≤ lencl) :
    (l1 + l2 + l3) + (t1 + t2 + t3) ≤ lencl := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Hw_Tol_NominalOnlyTrap", "Rejected · Nominal-only check",
                    "Claims $d_s < d_b$ implies $d_s + \\delta_s \\le d_b - \\delta_b$ — rejected by Lean kernel.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Hw_Tol_NominalOnlyTrap (ds db ts tb : Nat)
    (hnom : ds < db) (hb : tb ≤ db) :
    ds + ts ≤ db - tb := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Hw_Tol_ThermalStack", "Fab 3 · Thermal growth margin",
                    "Adds thermal expansion $\\Delta L_{\\text{th}}$ to the 3-part worst-case stack.",
                    "GPT-6.3-Astra", ("Stored.Hw_Tol_ThreePartStack",),
                    """theorem Stored.Hw_Tol_ThermalStack (l1 l2 l3 t1 t2 t3 dth lencl : Nat)
    (h : (l1 + t1) + (l2 + t2) + (l3 + t3) + dth ≤ lencl) :
    (l1 + l2 + l3) + (t1 + t2 + t3) + dth ≤ lencl := by
  have hbase := Stored.Hw_Tol_ThreePartStack l1 l2 l3 t1 t2 t3 lencl (by omega)
  omega""",
                ),
                StepSpec(
                    5, "Stored.Hw_Tol_AssemblyCert", "Fab 4 · Assembly clearance cert",
                    "Recipient joins shaft/bore fit and thermal stack into a manufacturing signoff.",
                    "recipient", ("Stored.Hw_Tol_ShaftBoreFit", "Stored.Hw_Tol_ThermalStack"),
                    """theorem Stored.Hw_Tol_AssemblyCert (ds db ts tb cmin l1 l2 l3 t1 t2 t3 dth lencl : Nat)
    (hb : tb ≤ db) (hfit : ds + ts + cmin ≤ db - tb)
    (hstk : (l1 + t1) + (l2 + t2) + (l3 + t3) + dth ≤ lencl) :
    ds + ts + tb ≤ db ∧ (l1 + l2 + l3) + dth ≤ lencl := by
  have h1 := Stored.Hw_Tol_ShaftBoreFit ds db ts tb cmin hb hfit
  have h2 := Stored.Hw_Tol_ThermalStack l1 l2 l3 t1 t2 t3 dth lencl hstk
  omega""",
                ),
                StepSpec(
                    6, "Stored.Hw_Tol_MassBalanceIndependent", "Independent · BOM weight sum",
                    "Unrelated sub-assembly mass associativity; survives fit-tolerance withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Hw_Tol_MassBalanceIndependent (m1 m2 m3 : Nat) :
    (m1 + m2) + m3 = m1 + (m2 + m3) := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="hw-structural-fos",
            figure="Hardware · MechE",
            category="hardware",
            title="Beam Bending & Buckling Factor of Safety",
            subtitle="Yield FoS + Euler buckling margin + combined load vs. unfactored yield trap",
            description=(
                "Proves structural safety margins for yield stress and Euler buckling under integer-scaled safety "
                "factors, rejecting designs that pass static load but fail combined dynamic + safety-factor checks."
            ),
            gigalean_query="structural factor of safety buckling stress bound",
            baseline_title="Unfactored Static Check (FoS Dropped)",
            baseline_markdown=(
                "**Typical static check:** \"Applied stress is 180 MPa and yield is 250 MPa, so the bracket won't yield.\"\n\n"
                "- **Missing safety factor:** Under a mandatory $2\\times$ Factor of Safety, allowable stress is $125$ MPa "
                "— $2 \\times 180 = 360 > 250$ fails certification!"
            ),
            default_withdraw_const="Stored.Hw_Struct_YieldFos",
            steps=(
                StepSpec(
                    1, "Stored.Hw_Struct_YieldFos", "MechE 1 · Yield Factor of Safety",
                    "Proves $F \\cdot \\sigma \\le \\sigma_y$ with $F \\ge 2$ implies $\\sigma + \\sigma \\le \\sigma_y$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Hw_Struct_YieldFos (fos sigma yield : Nat)
    (hf : 2 ≤ fos) (h : fos * sigma ≤ yield) :
    sigma + sigma ≤ yield := by
  have h2 : 2 * sigma ≤ fos * sigma := Nat.mul_le_mul_right sigma hf
  omega""",
                ),
                StepSpec(
                    2, "Stored.Hw_Struct_BucklingFos", "MechE 2 · Buckling load margin",
                    "Proves $F \\cdot P \\le P_{\\text{crit}}$ with $F \\ge 1$ guarantees $P \\le P_{\\text{crit}}$ with positive slack.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Hw_Struct_BucklingFos (fos P Pcrit : Nat)
    (hf : 2 ≤ fos) (hP : 0 < P) (h : fos * P ≤ Pcrit) :
    P < Pcrit := by
  have h2 : 2 * P ≤ fos * P := Nat.mul_le_mul_right P hf
  omega""",
                ),
                StepSpec(
                    3, "Stored.Hw_Struct_UnfactoredTrap", "Rejected · Unfactored yield trap",
                    "Claims $\\sigma < \\sigma_y$ implies $2\\sigma \\le \\sigma_y$ — rejected by Lean kernel.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Hw_Struct_UnfactoredTrap (sigma yield : Nat)
    (h : sigma < yield) :
    2 * sigma ≤ yield := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Hw_Struct_CombinedLoad", "MechE 3 · Static + shock margin",
                    "Shows static + shock stress $\\sigma_s + \\sigma_d \\le \\sigma$ still fits under yield via `YieldFos`.",
                    "GPT-6.3-Astra", ("Stored.Hw_Struct_YieldFos",),
                    """theorem Stored.Hw_Struct_CombinedLoad (fos sStatic sShock yield : Nat)
    (hf : 2 ≤ fos) (h : fos * (sStatic + sShock) ≤ yield) :
    sStatic + sShock + sStatic + sShock ≤ yield := by
  have h1 := Stored.Hw_Struct_YieldFos fos (sStatic + sShock) yield hf h
  omega""",
                ),
                StepSpec(
                    5, "Stored.Hw_Struct_Cert", "MechE 4 · Structural release cert",
                    "Recipient certifies both combined yield safety and strict buckling margin.",
                    "recipient", ("Stored.Hw_Struct_CombinedLoad", "Stored.Hw_Struct_BucklingFos"),
                    """theorem Stored.Hw_Struct_Cert (fos sStatic sShock yield P Pcrit : Nat)
    (hf : 2 ≤ fos) (hP : 0 < P)
    (hy : fos * (sStatic + sShock) ≤ yield) (hb : fos * P ≤ Pcrit) :
    sStatic + sShock ≤ yield ∧ P < Pcrit := by
  have h1 := Stored.Hw_Struct_CombinedLoad fos sStatic sShock yield hf hy
  have h2 := Stored.Hw_Struct_BucklingFos fos P Pcrit hf hP hb
  omega""",
                ),
                StepSpec(
                    6, "Stored.Hw_Struct_FastenerCount", "Independent · Bolt shear split",
                    "Unrelated symmetric bolt-pair identity; survives yield-limit withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Hw_Struct_FastenerCount (n : Nat) :
    n + n = 2 * n := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="hw-thermal-margin",
            figure="Hardware · SoC",
            category="hardware",
            title="SoC Junction Thermal Budget & Throttling",
            subtitle="T_j = T_amb + P·R_θ ≤ T_max + DVFS throttle safety vs. ambient-spike trap",
            description=(
                "Proves semiconductor junction temperature stays below $T_{j,\\max}$ across nominal and DVFS-throttled "
                "power states, blocking a thermal claim that ignores high-ambient datacenter excursions."
            ),
            gigalean_query="thermal resistance temperature monotonicity bound",
            baseline_title="Room-Temp Thermal Estimate (Hot-Aisle Ignored)",
            baseline_markdown=(
                "**Typical datasheet check:** \"At 25 °C ambient and 100 W with 0.6 °C/W, $T_j = 85\\,^\\circ\\text{C} < 100\\,^\\circ\\text{C}$.\"\n\n"
                "- **Datacenter hot-aisle failure:** At 45 °C ambient, $T_j = 105\\,^\\circ\\text{C}$ trips emergency shutdown!"
            ),
            default_withdraw_const="Stored.Hw_Therm_JunctionBound",
            steps=(
                StepSpec(
                    1, "Stored.Hw_Therm_JunctionBound", "Thermal 1 · Junction ceiling",
                    "Proves $T_{\\text{amb}} + P \\cdot R_\\theta \\le T_{\\max}$ bounds both ambient and thermal rise.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Hw_Therm_JunctionBound (tamb P rth tmax : Nat)
    (h : tamb + P * rth ≤ tmax) :
    tamb ≤ tmax ∧ P * rth ≤ tmax := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Hw_Therm_ThrottleMono", "Thermal 2 · DVFS throttle monotonicity",
                    "Proves throttling power $P_{\\text{low}} \\le P_{\\text{hi}}$ monotonically lowers junction temperature.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Hw_Therm_ThrottleMono (tamb Plow Phi rth : Nat)
    (hp : Plow ≤ Phi) :
    tamb + Plow * rth ≤ tamb + Phi * rth := by
  have hm := Nat.mul_le_mul_right rth hp
  omega""",
                ),
                StepSpec(
                    3, "Stored.Hw_Therm_AmbientSpikeTrap", "Rejected · Ignore ambient spike",
                    "Claims nominal clearance guarantees safety after an unbounded ambient rise $\\Delta T$ — rejected.",
                    "Stateless Shortcut", ("Stored.Hw_Therm_JunctionBound",),
                    """theorem Stored.Hw_Therm_AmbientSpikeTrap (tamb dT P rth tmax : Nat)
    (h : tamb + P * rth ≤ tmax) :
    (tamb + dT) + P * rth ≤ tmax := by
  have _ := Stored.Hw_Therm_JunctionBound tamb P rth tmax h
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Hw_Therm_ThrottleSafe", "Thermal 3 · Throttled state safe",
                    "Composes `ThrottleMono` and `JunctionBound` to certify every throttled P-state.",
                    "GPT-6.3-Astra", ("Stored.Hw_Therm_JunctionBound", "Stored.Hw_Therm_ThrottleMono"),
                    """theorem Stored.Hw_Therm_ThrottleSafe (tamb Plow Phi rth tmax : Nat)
    (hp : Plow ≤ Phi) (hhi : tamb + Phi * rth ≤ tmax) :
    tamb + Plow * rth ≤ tmax := by
  have _ := Stored.Hw_Therm_JunctionBound tamb Phi rth tmax hhi
  have hm := Stored.Hw_Therm_ThrottleMono tamb Plow Phi rth hp
  omega""",
                ),
                StepSpec(
                    5, "Stored.Hw_Therm_DualDieBudget", "Thermal 4 · Multi-chiplet budget",
                    "Recipient verifies two chiplets sharing a heatsink stay under total TDP ceiling.",
                    "recipient", ("Stored.Hw_Therm_ThrottleSafe",),
                    """theorem Stored.Hw_Therm_DualDieBudget (tamb P1 P2 Pcap rth tmax : Nat)
    (hsum : P1 + P2 ≤ Pcap) (hcap : tamb + Pcap * rth ≤ tmax) :
    tamb + (P1 + P2) * rth ≤ tmax := by
  exact Stored.Hw_Therm_ThrottleSafe tamb (P1 + P2) Pcap rth tmax hsum hcap""",
                ),
                StepSpec(
                    6, "Stored.Hw_Therm_FanRpmIndependent", "Independent · Fan tach headroom",
                    "Unrelated fan PWM duty bound; survives thermal-resistance withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Hw_Therm_FanRpmIndependent (pwm : Nat) (h : pwm ≤ 100) :
    pwm + (100 - pwm) = 100 := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="hw-fifo-depth",
            figure="Hardware · RTL",
            category="hardware",
            title="Async Clock-Domain FIFO Depth & No-Overflow",
            subtitle="Write-burst sizing + pointer occupancy invariant vs. equal-rate-only trap",
            description=(
                "Proves asynchronous FIFO depth sizing prevents buffer overflow across clock domains and maintains "
                "occupancy invariants on every write/read cycle, rejecting an under-sized burst buffer."
            ),
            gigalean_query="queue buffer depth occupancy overflow bound",
            baseline_title="Average-Rate Sizing (Burst Overflow Missed)",
            baseline_markdown=(
                "**Typical RTL shortcut:** \"Average read rate matches average write rate, so a 4-entry FIFO is enough.\"\n\n"
                "- **Dropped packets:** During a back-to-back burst of length $B$ while the slower read clock drains "
                "only $r < B$ entries, occupancy spikes by $B - r$ and overflows!"
            ),
            default_withdraw_const="Stored.Hw_Fifo_StepSafe",
            steps=(
                StepSpec(
                    1, "Stored.Hw_Fifo_StepSafe", "RTL 1 · Single-cycle occupancy bound",
                    "Proves guarded write $w$ and read $r$ preserve $0 \\le \\text{occ}' \\le D$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Hw_Fifo_StepSafe (occ w r D : Nat)
    (hr : r ≤ occ + w) (hd : occ + w ≤ D + r) :
    (occ + w) - r ≤ D := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Hw_Fifo_BurstSizing", "RTL 2 · Cross-clock burst formula",
                    "Proves $B \\cdot (f_w - f_r) \\le D \\cdot f_w$ guarantees worst-case burst accumulation fits in $D$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Hw_Fifo_BurstSizing (B fw fr D drained : Nat)
    (hfr : fr ≤ fw) (hdr : B * fr ≤ drained * fw)
    (hsize : B * (fw - fr) ≤ D * fw) (hfw : 0 < fw) :
    B ≤ D + drained := by
  have hsplit : B * (fw - fr) + B * fr = B * fw := by
    rw [← Nat.mul_add, Nat.sub_add_cancel hfr]
  have hsum : B * fw ≤ (D + drained) * fw := by
    rw [Nat.add_mul]
    omega
  exact Nat.le_of_mul_le_mul_right hsum hfw""",
                ),
                StepSpec(
                    3, "Stored.Hw_Fifo_UnderSizedTrap", "Rejected · Ignore burst depth",
                    "Claims any positive depth $D > 0$ avoids overflow for arbitrary burst $B$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Hw_Fifo_UnderSizedTrap (B D drained : Nat)
    (hD : 0 < D) (hd : drained ≤ B) :
    B - drained ≤ D := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Hw_Fifo_EmptyToBurstSafe", "RTL 3 · Burst absorption theorem",
                    "Composes `BurstSizing` and `StepSafe` to prove starting from empty absorbs burst $B$ without overflow.",
                    "GPT-6.3-Astra", ("Stored.Hw_Fifo_StepSafe", "Stored.Hw_Fifo_BurstSizing"),
                    """theorem Stored.Hw_Fifo_EmptyToBurstSafe (B fw fr D drained : Nat)
    (hfr : fr ≤ fw) (hfw : 0 < fw) (hr : drained ≤ B)
    (hdr : B * fr ≤ drained * fw) (hsize : B * (fw - fr) ≤ D * fw) :
    B - drained ≤ D := by
  have hb := Stored.Hw_Fifo_BurstSizing B fw fr D drained hfr hdr hsize hfw
  have hs := Stored.Hw_Fifo_StepSafe 0 B drained D (by omega) (by omega)
  omega""",
                ),
                StepSpec(
                    5, "Stored.Hw_Fifo_TwoBurstCert", "RTL 4 · Back-to-back burst cert",
                    "Recipient certifies FIFO occupancy stays bounded when read catch-up resets before burst 2.",
                    "recipient", ("Stored.Hw_Fifo_EmptyToBurstSafe",),
                    """theorem Stored.Hw_Fifo_TwoBurstCert (B fw fr D drained : Nat)
    (hfr : fr ≤ fw) (hfw : 0 < fw) (hr : drained ≤ B)
    (hdr : B * fr ≤ drained * fw) (hsize : B * (fw - fr) ≤ D * fw) :
    B - drained ≤ D ∧ (B - drained) + drained = B := by
  have h1 := Stored.Hw_Fifo_EmptyToBurstSafe B fw fr D drained hfr hfw hr hdr hsize
  omega""",
                ),
                StepSpec(
                    6, "Stored.Hw_Fifo_GrayCodeIndependent", "Independent · Gray-code parity",
                    "Unrelated Boolean XOR involution for Gray-pointer sync; survives depth-formula withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Hw_Fifo_GrayCodeIndependent (a b : Bool) :
    xor (xor a b) b = a := by
  cases a <;> cases b <;> rfl""",
                ),
            ),
        ),
        ScenarioSpec(
            id="hw-power-rail-drop",
            figure="Hardware · PDN",
            category="hardware",
            title="PDN IR-Drop & Decoupling Noise Margin",
            subtitle="Static IR drop + dynamic droop ≤ V_margin + decap charge vs. static-only trap",
            description=(
                "Certifies chip power-delivery network (PDN) voltage rails stay above $V_{\\min}$ under simultaneous "
                "DC IR drop and transient switching droop, rejecting designs that check DC drop alone."
            ),
            gigalean_query="voltage drop power delivery margin inequality",
            baseline_title="DC-Only IR Drop Check (Switching Droop Ignored)",
            baseline_markdown=(
                "**Typical static check:** \"DC IR drop is 40 mV on a 900 mV rail with 800 mV $V_{\\min}$, leaving 60 mV margin.\"\n\n"
                "- **Timing crash:** A simultaneous $L\\,di/dt$ clock-gating transient adds 75 mV dynamic droop, pulling "
                "the rail to $785\\,\\text{mV} < V_{\\min}$!"
            ),
            default_withdraw_const="Stored.Hw_Pdn_TotalDroop",
            steps=(
                StepSpec(
                    1, "Stored.Hw_Pdn_TotalDroop", "PDN 1 · Combined DC + transient droop",
                    "Proves $V_{\\min} + I R + V_{\\text{ac}} \\le V_{\\text{nom}}$ keeps rail voltage above $V_{\\min}$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Hw_Pdn_TotalDroop (vnom vmin irDrop acDroop : Nat)
    (h : vmin + irDrop + acDroop ≤ vnom) :
    vmin ≤ vnom - (irDrop + acDroop) := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Hw_Pdn_DecapCharge", "PDN 2 · Decoupling capacitor sizing",
                    "Proves $Q_{\\text{step}} \\le C_{\\text{dec}} \\cdot \\Delta V_{\\max}$ bounds transient charge droop.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Hw_Pdn_DecapCharge (qStep cDec dvMax dvCap : Nat)
    (hq : qStep ≤ cDec * dvMax) (hdv : dvMax ≤ dvCap) :
    qStep ≤ cDec * dvCap := by
  exact Nat.le_trans hq (Nat.mul_le_mul_left cDec hdv)""",
                ),
                StepSpec(
                    3, "Stored.Hw_Pdn_StaticOnlyTrap", "Rejected · DC-only rail check",
                    "Claims DC clearance $V_{\\min} + I R \\le V_{\\text{nom}}$ covers arbitrary AC droop — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Hw_Pdn_StaticOnlyTrap (vnom vmin irDrop acDroop : Nat)
    (hdc : vmin + irDrop ≤ vnom) :
    vmin + irDrop + acDroop ≤ vnom := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Hw_Pdn_VoltageGuard", "PDN 3 · Rail noise margin",
                    "Shows adding extra guardband $g$ leaves positive margin above $V_{\\min}$.",
                    "GPT-6.3-Astra", ("Stored.Hw_Pdn_TotalDroop",),
                    """theorem Stored.Hw_Pdn_VoltageGuard (vnom vmin irDrop acDroop g : Nat)
    (h : vmin + irDrop + acDroop + g ≤ vnom) :
    vmin + g ≤ vnom - (irDrop + acDroop) := by
  have _ := Stored.Hw_Pdn_TotalDroop vnom vmin irDrop acDroop (by omega)
  omega""",
                ),
                StepSpec(
                    5, "Stored.Hw_Pdn_SignoffCert", "PDN 4 · Power integrity signoff",
                    "Recipient certifies rail voltage guardband and decoupling charge capacity together.",
                    "recipient", ("Stored.Hw_Pdn_VoltageGuard", "Stored.Hw_Pdn_DecapCharge"),
                    """theorem Stored.Hw_Pdn_SignoffCert (vnom vmin irDrop acDroop g qStep cDec dvMax dvCap : Nat)
    (hv : vmin + irDrop + acDroop + g ≤ vnom)
    (hq : qStep ≤ cDec * dvMax) (hdv : dvMax ≤ dvCap) :
    vmin + g ≤ vnom - (irDrop + acDroop) ∧ qStep ≤ cDec * dvCap := by
  exact ⟨Stored.Hw_Pdn_VoltageGuard vnom vmin irDrop acDroop g hv,
         Stored.Hw_Pdn_DecapCharge qStep cDec dvMax dvCap hq hdv⟩""",
                ),
                StepSpec(
                    6, "Stored.Hw_Pdn_PhaseCountIndependent", "Independent · VRM phase balance",
                    "Unrelated $k$-phase current sum identity; survives PDN-droop withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Hw_Pdn_PhaseCountIndependent (iPh : Nat) :
    iPh + iPh + iPh + iPh = 4 * iPh := by
  omega""",
                ),
            ),
        ),
        # =====================================================================
        # VERTICAL 2: AEROSPACE, ROBOTICS & DRONES (6 DEMOS)
        # =====================================================================
        ScenarioSpec(
            id="aero-drone-headwind",
            figure="Aerospace · Drones",
            category="aerospace",
            title="Drone Headwind Return-to-Home Fuel Reserve",
            subtitle="Asymmetric tailwind/headwind round-trip reserve vs. still-air symmetry trap",
            description=(
                "Proves UAV/eVTOL battery energy covers outbound leg, higher-cost headwind return leg, and statutory "
                "landing reserve. Catches the classic drone crash bug of doubling outbound energy."
            ),
            gigalean_query="flight range reserve wind energy bound",
            baseline_title="Symmetric Range Assumption (Headwind Crash)",
            baseline_markdown=(
                "**Typical flight-planner shortcut:** \"Outbound leg used 42% battery, so return takes 42% leaving 16% reserve.\"\n\n"
                "- **Crash on return:** A tailwind out means a **headwind back** ($c_{\\text{head}} > c_{\\text{tail}}$), "
                "burning $>58\\%$ on the return leg and exhausting the pack short of home!"
            ),
            default_withdraw_const="Stored.Aero_Drone_AsymCost",
            steps=(
                StepSpec(
                    1, "Stored.Aero_Drone_AsymCost", "UAV 1 · Headwind asymmetry bound",
                    "Proves when $c_{\\text{tail}} < c_{\\text{head}}$ and $d > 0$, round-trip energy strictly exceeds $2 d c_{\\text{tail}}$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Aero_Drone_AsymCost (d cTail cHead : Nat)
    (hd : 0 < d) (hw : cTail < cHead) :
    d * cTail + d * cTail < d * cTail + d * cHead := by
  have hm : d * cTail < d * cHead := Nat.mul_lt_mul_of_pos_left hw hd
  omega""",
                ),
                StepSpec(
                    2, "Stored.Aero_Drone_ReserveSafe", "UAV 2 · Return-to-home reserve",
                    "Proves $d c_{\\text{tail}} + d c_{\\text{head}} + E_{\\text{res}} \\le E_{\\text{batt}}$ guarantees reserve upon landing.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Aero_Drone_ReserveSafe (d cTail cHead eRes eBatt : Nat)
    (h : d * cTail + d * cHead + eRes ≤ eBatt) :
    eRes ≤ eBatt - (d * cTail + d * cHead) := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Aero_Drone_StillAirTrap", "Rejected · Still-air symmetry trap",
                    "Claims $2 d c_{\\text{tail}} + E_{\\text{res}} \\le E_{\\text{batt}}$ guarantees safe headwind return — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Aero_Drone_StillAirTrap (d cTail cHead eRes eBatt : Nat)
    (hw : cTail < cHead) (h : d * cTail + d * cTail + eRes ≤ eBatt) :
    d * cTail + d * cHead + eRes ≤ eBatt := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Aero_Drone_TurnaroundGate", "UAV 3 · Point-of-no-return gate",
                    "Shows remaining battery after outbound leg strictly covers headwind return plus reserve.",
                    "GPT-6.3-Astra", ("Stored.Aero_Drone_ReserveSafe",),
                    """theorem Stored.Aero_Drone_TurnaroundGate (d cTail cHead eRes eBatt : Nat)
    (h : d * cTail + d * cHead + eRes ≤ eBatt) :
    d * cHead + eRes ≤ eBatt - d * cTail := by
  have _ := Stored.Aero_Drone_ReserveSafe d cTail cHead eRes eBatt h
  omega""",
                ),
                StepSpec(
                    5, "Stored.Aero_Drone_MissionCert", "UAV 4 · Certified RTH flight envelope",
                    "Recipient certifies both asymmetric wind awareness and guaranteed landing reserve.",
                    "recipient", ("Stored.Aero_Drone_AsymCost", "Stored.Aero_Drone_TurnaroundGate"),
                    """theorem Stored.Aero_Drone_MissionCert (d cTail cHead eRes eBatt : Nat)
    (hd : 0 < d) (hw : cTail < cHead) (h : d * cTail + d * cHead + eRes ≤ eBatt) :
    d * cTail + d * cTail < d * cTail + d * cHead ∧ d * cHead + eRes ≤ eBatt - d * cTail := by
  exact ⟨Stored.Aero_Drone_AsymCost d cTail cHead hd hw,
         Stored.Aero_Drone_TurnaroundGate d cTail cHead eRes eBatt h⟩""",
                ),
                StepSpec(
                    6, "Stored.Aero_Drone_GpsFrameIndependent", "Independent · Telemetry packet length",
                    "Unrelated MAVLink header+payload length check; survives wind-model withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Aero_Drone_GpsFrameIndependent (hdr pay crc : Nat) :
    hdr + pay + crc = crc + pay + hdr := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="aero-cobot-iso",
            figure="Robotics · ISO 15066",
            category="aerospace",
            title="Cobot ISO/TS 15066 Collision Energy & Torque",
            subtitle="Kinetic energy ceiling + speed-separation distance vs. unguarded payload trap",
            description=(
                "Verifies human-robot collaborative (cobot) kinetic energy limits ($m_{\\text{eff}} v^2 \\le 2 E_{\\text{ISO}}$) "
                "and protective stopping distance, rejecting payload swaps that violate the energy ceiling."
            ),
            gigalean_query="robot collision kinetic energy safety distance bound",
            baseline_title="Unloaded Speed Calibration (Payload Over-Energy)",
            baseline_markdown=(
                "**Typical floor setup:** \"The arm passed ISO/TS 15066 at 0.5 m/s unloaded, so gripping a 5 kg tool "
                "at 0.5 m/s is also safe.\"\n\n"
                "- **Injury hazard:** Effective mass $m_{\\text{arm}} + m_{\\text{tool}}$ doubles impact energy "
                "$\\tfrac{1}{2} m_{\\text{eff}} v^2$, breaching the biomechanical threshold!"
            ),
            default_withdraw_const="Stored.Aero_Cobot_EnergyCap",
            steps=(
                StepSpec(
                    1, "Stored.Aero_Cobot_EnergyCap", "Cobot 1 · ISO kinetic energy cap",
                    "Proves $(m_{\\text{arm}} + m_{\\text{pay}}) v^2 \\le 2 E_{\\text{ISO}}$ bounds arm energy alone too.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Aero_Cobot_EnergyCap (mArm mPay v2 twoEiso : Nat)
    (h : (mArm + mPay) * v2 ≤ twoEiso) :
    mArm * v2 ≤ twoEiso ∧ mPay * v2 ≤ twoEiso := by
  rw [Nat.add_mul] at h
  omega""",
                ),
                StepSpec(
                    2, "Stored.Aero_Cobot_StopDistance", "Cobot 2 · Protective separation distance",
                    "Proves reaction + braking + human reach distances stay inside laser-curtain zone $d_{\\text{zone}}$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Aero_Cobot_StopDistance (dReact dBrake dHuman dZone : Nat)
    (h : dReact + dBrake + dHuman ≤ dZone) :
    dReact + dBrake ≤ dZone - dHuman := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Aero_Cobot_PayloadTrap", "Rejected · Unguarded payload trap",
                    "Claims unloaded energy safety $m_{\\text{arm}} v^2 \\le 2 E_{\\text{ISO}}$ holds for any payload $m_{\\text{pay}}$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Aero_Cobot_PayloadTrap (mArm mPay v2 twoEiso : Nat)
    (h : mArm * v2 ≤ twoEiso) :
    (mArm + mPay) * v2 ≤ twoEiso := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Aero_Cobot_SpeedDerate", "Cobot 3 · Speed-derated payload safety",
                    "Proves lowering $v^2$ to $v_{\\text{low}}^2 \\le v^2$ preserves the ISO energy ceiling.",
                    "GPT-6.3-Astra", ("Stored.Aero_Cobot_EnergyCap",),
                    """theorem Stored.Aero_Cobot_SpeedDerate (mArm mPay vLow2 v2 twoEiso : Nat)
    (hv : vLow2 ≤ v2) (h : (mArm + mPay) * v2 ≤ twoEiso) :
    (mArm + mPay) * vLow2 ≤ twoEiso := by
  have _ := Stored.Aero_Cobot_EnergyCap mArm mPay v2 twoEiso h
  exact Nat.le_trans (Nat.mul_le_mul_left (mArm + mPay) hv) h""",
                ),
                StepSpec(
                    5, "Stored.Aero_Cobot_CellCert", "Cobot 4 · Workcell safety certificate",
                    "Recipient certifies both speed-derated impact energy and protective separation distance.",
                    "recipient", ("Stored.Aero_Cobot_SpeedDerate", "Stored.Aero_Cobot_StopDistance"),
                    """theorem Stored.Aero_Cobot_CellCert (mArm mPay vLow2 v2 twoEiso dReact dBrake dHuman dZone : Nat)
    (hv : vLow2 ≤ v2) (he : (mArm + mPay) * v2 ≤ twoEiso)
    (hd : dReact + dBrake + dHuman ≤ dZone) :
    (mArm + mPay) * vLow2 ≤ twoEiso ∧ dReact + dBrake ≤ dZone - dHuman := by
  exact ⟨Stored.Aero_Cobot_SpeedDerate mArm mPay vLow2 v2 twoEiso hv he,
         Stored.Aero_Cobot_StopDistance dReact dBrake dHuman dZone hd⟩""",
                ),
                StepSpec(
                    6, "Stored.Aero_Cobot_EstopIndependent", "Independent · Dual-channel E-stop",
                    "Unrelated redundant E-stop latch logic; survives collision-energy withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Aero_Cobot_EstopIndependent (chA chB : Bool) (h : chA = false) :
    (chA && chB) = false := by
  subst h; rfl""",
                ),
            ),
        ),
        ScenarioSpec(
            id="aero-rocket-dv",
            figure="Aerospace · Launch",
            category="aerospace",
            title="Multi-Stage Rocket Mass Ratio & Liftoff TWR",
            subtitle="Liftoff thrust-to-weight > 1 + propellant mass fraction vs. engine-out trap",
            description=(
                "Certifies launch-vehicle liftoff thrust-to-weight ratio ($T > m_0 g$) under engine-out margin and "
                "verifies wet/dry mass budget conservation across two stages."
            ),
            gigalean_query="rocket mass ratio thrust weight inequality",
            baseline_title="All-Engines-Nominal TWR Check (Engine-Out Missed)",
            baseline_markdown=(
                "**Typical pad check:** \"9 engines produce $1.12\\times$ liftoff weight, so liftoff is guaranteed.\"\n\n"
                "- **Pad fallback:** Losing 1 engine drops thrust to $8/9 \\times 1.12 = 0.995 < 1.0$ — the vehicle "
                "cannot clear the tower!"
            ),
            default_withdraw_const="Stored.Aero_Rocket_LiftoffTwr",
            steps=(
                StepSpec(
                    1, "Stored.Aero_Rocket_LiftoffTwr", "Launch 1 · Liftoff TWR > 1",
                    "Proves $m_0 g < T$ gives strict positive net upward acceleration force $T - m_0 g > 0$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Aero_Rocket_LiftoffTwr (mDry mProp mPay g T : Nat)
    (h : (mDry + mProp + mPay) * g < T) :
    0 < T - (mDry + mProp + mPay) * g := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Aero_Rocket_MassFraction", "Launch 2 · Propellant mass ratio",
                    "Proves $k \\cdot (m_{\\text{dry}} + m_{\\text{pay}}) \\le m_{\\text{prop}}$ implies total wet mass $\\ge (k+1)(m_{\\text{dry}}+m_{\\text{pay}})$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Aero_Rocket_MassFraction (k mDry mProp mPay : Nat)
    (h : k * (mDry + mPay) ≤ mProp) :
    (k + 1) * (mDry + mPay) ≤ mDry + mProp + mPay := by
  rw [Nat.add_mul, Nat.one_mul]
  omega""",
                ),
                StepSpec(
                    3, "Stored.Aero_Rocket_EngineOutTrap", "Rejected · Engine-out TWR trap",
                    "Claims $n$ engines clearing liftoff guarantees $n - 1$ engines also clear liftoff — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Aero_Rocket_EngineOutTrap (n tEng m0 g : Nat)
    (hn : 1 ≤ n) (h : m0 * g < n * tEng) :
    m0 * g < (n - 1) * tEng := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Aero_Rocket_EngineOutSafe", "Launch 3 · Guarded engine-out liftoff",
                    "Adds $(n-1) t_{\\text{eng}} > m_0 g$ so liftoff succeeds even after losing one engine.",
                    "GPT-6.3-Astra", ("Stored.Aero_Rocket_LiftoffTwr",),
                    """theorem Stored.Aero_Rocket_EngineOutSafe (n tEng mDry mProp mPay g : Nat)
    (hn : 1 ≤ n) (h : (mDry + mProp + mPay) * g < (n - 1) * tEng) :
    0 < n * tEng - (mDry + mProp + mPay) * g := by
  have hle : (n - 1) * tEng ≤ n * tEng := Nat.mul_le_mul_right tEng (by omega)
  exact Stored.Aero_Rocket_LiftoffTwr mDry mProp mPay g (n * tEng) (by omega)""",
                ),
                StepSpec(
                    5, "Stored.Aero_Rocket_LaunchCert", "Launch 4 · Flight readiness cert",
                    "Recipient certifies engine-out liftoff capability and propellant mass fraction together.",
                    "recipient", ("Stored.Aero_Rocket_EngineOutSafe", "Stored.Aero_Rocket_MassFraction"),
                    """theorem Stored.Aero_Rocket_LaunchCert (n tEng k mDry mProp mPay g : Nat)
    (hn : 1 ≤ n) (ht : (mDry + mProp + mPay) * g < (n - 1) * tEng)
    (hf : k * (mDry + mPay) ≤ mProp) :
    0 < n * tEng - (mDry + mProp + mPay) * g ∧ (k + 1) * (mDry + mPay) ≤ mDry + mProp + mPay := by
  exact ⟨Stored.Aero_Rocket_EngineOutSafe n tEng mDry mProp mPay g hn ht,
         Stored.Aero_Rocket_MassFraction k mDry mProp mPay hf⟩""",
                ),
                StepSpec(
                    6, "Stored.Aero_Rocket_StageSumIndependent", "Independent · Fairing jettison mass",
                    "Unrelated post-jettison mass conservation; survives TWR withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Aero_Rocket_StageSumIndependent (mCore mFair : Nat)
    (h : mFair ≤ mCore) :
    (mCore - mFair) + mFair = mCore := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="aero-atc-separation",
            figure="Aerospace · ATC",
            category="aerospace",
            title="Air-Traffic Separation & Conflict Buffer",
            subtitle="Horizontal/vertical TCAS separation + closing-speed lookahead vs. single-speed trap",
            description=(
                "Proves aircraft remain outside the minimum separation cylinder over a lookahead horizon $\\Delta t$, "
                "catching the classic bug of accounting for only one aircraft's groundspeed during head-on closure."
            ),
            gigalean_query="separation distance closing speed conflict avoidance",
            baseline_title="Ownship-Only Lookahead (Head-On Closure Missed)",
            baseline_markdown=(
                "**Typical naive check:** \"We are 8 NM apart and ownship travels 3 NM in 30 s, leaving 5 NM separation.\"\n\n"
                "- **Loss of separation:** Head-on traffic closes at $v_A + v_B = 6\\,\\text{NM}$ in 30 s, shrinking "
                "separation to $2\\,\\text{NM} < 5\\,\\text{NM}$ minimum!"
            ),
            default_withdraw_const="Stored.Aero_Atc_ClosingSafe",
            steps=(
                StepSpec(
                    1, "Stored.Aero_Atc_ClosingSafe", "ATC 1 · Head-on closing bound",
                    "Proves $S_{\\min} + (v_A + v_B)\\Delta t \\le S_0$ preserves separation $\\ge S_{\\min}$ at $\\Delta t$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Aero_Atc_ClosingSafe (s0 sMin vA vB dt : Nat)
    (h : sMin + (vA + vB) * dt ≤ s0) :
    sMin ≤ s0 - (vA + vB) * dt := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Aero_Atc_VerticalSep", "ATC 2 · Vertical RVSM corridor",
                    "Proves 1000-ft vertical separation holds if $|z_A - z_B| \\ge S_v$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Aero_Atc_VerticalSep (zA zB sv : Int)
    (h : sv ≤ zA - zB ∨ sv ≤ zB - zA) :
    sv ≤ (zA - zB).natAbs := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Aero_Atc_OwnshipOnlyTrap", "Rejected · Ownship-only lookahead",
                    "Claims $S_{\\min} + v_A \\Delta t \\le S_0$ guarantees head-on separation — rejected by Lean.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Aero_Atc_OwnshipOnlyTrap (s0 sMin vA vB dt : Nat)
    (h : sMin + vA * dt ≤ s0) :
    sMin + (vA + vB) * dt ≤ s0 := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Aero_Atc_SubHorizon", "ATC 3 · All intermediate times safe",
                    "Proves separation holds at every intermediate timestamp $t \\le \\Delta t$.",
                    "GPT-6.3-Astra", ("Stored.Aero_Atc_ClosingSafe",),
                    """theorem Stored.Aero_Atc_SubHorizon (s0 sMin vA vB t dt : Nat)
    (ht : t ≤ dt) (h : sMin + (vA + vB) * dt ≤ s0) :
    sMin ≤ s0 - (vA + vB) * t := by
  have _ := Stored.Aero_Atc_ClosingSafe s0 sMin vA vB dt h
  have hm := Nat.mul_le_mul_left (vA + vB) ht
  omega""",
                ),
                StepSpec(
                    5, "Stored.Aero_Atc_CorridorCert", "ATC 4 · Conflict-free clearance",
                    "Recipient certifies horizontal lookahead separation and vertical corridor integrity.",
                    "recipient", ("Stored.Aero_Atc_SubHorizon", "Stored.Aero_Atc_VerticalSep"),
                    """theorem Stored.Aero_Atc_CorridorCert (s0 sMin vA vB t dt : Nat) (zA zB sv : Int)
    (ht : t ≤ dt) (hh : sMin + (vA + vB) * dt ≤ s0)
    (hv : sv ≤ zA - zB ∨ sv ≤ zB - zA) :
    sMin ≤ s0 - (vA + vB) * t ∧ sv ≤ (zA - zB).natAbs := by
  exact ⟨Stored.Aero_Atc_SubHorizon s0 sMin vA vB t dt ht hh,
         Stored.Aero_Atc_VerticalSep zA zB sv hv⟩""",
                ),
                StepSpec(
                    6, "Stored.Aero_Atc_SquawkIndependent", "Independent · Transponder range",
                    "Unrelated Mode-A 12-bit squawk modular wrap; survives separation withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Aero_Atc_SquawkIndependent (code : Nat) :
    code % 4096 < 4096 := by
  exact Nat.mod_lt code (by omega)""",
                ),
            ),
        ),
        ScenarioSpec(
            id="aero-wing-load",
            figure="Aerospace · Airframe",
            category="aerospace",
            title="Wing Load Factor & Structural Gust Envelope",
            subtitle="Maneuver + gust load ≤ n_limit and 1.5× FAA ultimate factor vs. gust-omission trap",
            description=(
                "Proves aircraft wing load factor remains inside both FAA limit-load ($n_{\\text{limit}}$) and "
                "$1.5\\times$ ultimate-load ($2 n_{\\text{ult}} \\ge 3 n_{\\text{limit}}$) envelopes under gusts."
            ),
            gigalean_query="load factor structural envelope ultimate margin",
            baseline_title="Calm-Air Load Check (Gust Load Ignored)",
            baseline_markdown=(
                "**Typical maneuver check:** \"A 2.2g turn is below our 2.5g limit load factor.\"\n\n"
                "- **Wing overstress:** A sharp $+0.6\\text{g}$ vertical gust during the turn pushes load to "
                "$2.8\\text{g} > 2.5\\text{g}$, exceeding limit load!"
            ),
            default_withdraw_const="Stored.Aero_Wing_LimitSum",
            steps=(
                StepSpec(
                    1, "Stored.Aero_Wing_LimitSum", "Airframe 1 · Combined maneuver + gust",
                    "Proves $n_{\\text{man}} + \\Delta n_{\\text{gust}} \\le n_{\\text{lim}}$ bounds maneuver and gust loads.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Aero_Wing_LimitSum (nMan dGust nLim : Nat)
    (h : nMan + dGust ≤ nLim) :
    nMan ≤ nLim ∧ dGust ≤ nLim := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Aero_Wing_FaaUltimate", "Airframe 2 · 1.5× FAA ultimate factor",
                    "Proves $3 n_{\\text{lim}} \\le 2 n_{\\text{ult}}$ implies strict ultimate margin whenever $n_{\\text{lim}} > 0$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Aero_Wing_FaaUltimate (nLim nUlt : Nat)
    (hpos : 0 < nLim) (hfaa : 3 * nLim ≤ 2 * nUlt) :
    nLim < nUlt := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Aero_Wing_GustOmitTrap", "Rejected · Calm-air maneuver trap",
                    "Claims $n_{\\text{man}} \\le n_{\\text{lim}}$ guarantees $n_{\\text{man}} + \\Delta n_{\\text{gust}} \\le n_{\\text{lim}}$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Aero_Wing_GustOmitTrap (nMan dGust nLim : Nat)
    (h : nMan ≤ nLim) :
    nMan + dGust ≤ nLim := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Aero_Wing_UltimateClear", "Airframe 3 · Combined load vs. ultimate",
                    "Composes `LimitSum` and `FaaUltimate` to prove $3(n_{\\text{man}} + \\Delta n_{\\text{gust}}) \\le 2 n_{\\text{ult}}$.",
                    "GPT-6.3-Astra", ("Stored.Aero_Wing_LimitSum", "Stored.Aero_Wing_FaaUltimate"),
                    """theorem Stored.Aero_Wing_UltimateClear (nMan dGust nLim nUlt : Nat)
    (hpos : 0 < nLim) (hl : nMan + dGust ≤ nLim) (hfaa : 3 * nLim ≤ 2 * nUlt) :
    3 * (nMan + dGust) ≤ 2 * nUlt ∧ nMan + dGust < nUlt := by
  have _ := Stored.Aero_Wing_LimitSum nMan dGust nLim hl
  have hu := Stored.Aero_Wing_FaaUltimate nLim nUlt hpos hfaa
  omega""",
                ),
                StepSpec(
                    5, "Stored.Aero_Wing_Cert", "Airframe 4 · V-n envelope certificate",
                    "Recipient certifies combined gust load stays strictly below ultimate failure.",
                    "recipient", ("Stored.Aero_Wing_UltimateClear",),
                    """theorem Stored.Aero_Wing_Cert (nMan dGust nLim nUlt : Nat)
    (hpos : 0 < nLim) (hl : nMan + dGust ≤ nLim) (hfaa : 3 * nLim ≤ 2 * nUlt) :
    nMan + dGust ≤ nLim ∧ nMan + dGust < nUlt := by
  have hc := Stored.Aero_Wing_UltimateClear nMan dGust nLim nUlt hpos hl hfaa
  omega""",
                ),
                StepSpec(
                    6, "Stored.Aero_Wing_FuelTankIndependent", "Independent · Wing-tank symmetry",
                    "Unrelated left/right fuel tank balance identity; survives load-limit withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Aero_Wing_FuelTankIndependent (fL fR : Nat) (h : fL = fR) :
    fL + fR = 2 * fL := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="aero-landing-runway",
            figure="Aerospace · Runway",
            category="aerospace",
            title="Runway Stopping Distance & Wet-Braking Margin",
            subtitle="Air + 1.5× wet rollout + margin ≤ L_runway vs. dry-runway dispatch trap",
            description=(
                "Proves aircraft landing distance with regulatory $1.5\\times$ wet-runway braking factor and safety "
                "margin fits inside available runway length, blocking dry-only dispatch."
            ),
            gigalean_query="braking stopping distance runway safety margin",
            baseline_title="Dry-Runway Dispatch (Wet Overrun Missed)",
            baseline_markdown=(
                "**Typical dry dispatch:** \"Dry landing distance is 1,800 m on a 2,100 m runway — 300 m to spare.\"\n\n"
                "- **Runway overrun:** On a wet runway ($1.5\\times$ rollout factor), stopping distance expands past "
                "2,100 m into the overrun zone!"
            ),
            default_withdraw_const="Stored.Aero_Runway_WetFactor",
            steps=(
                StepSpec(
                    1, "Stored.Aero_Runway_WetFactor", "Runway 1 · Wet braking expansion",
                    "Proves $2 d_{\\text{wet}} = 3 d_{\\text{dry}}$ implies $d_{\\text{dry}} < d_{\\text{wet}}$ whenever $d_{\\text{dry}} > 0$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Aero_Runway_WetFactor (dDry dWet : Nat)
    (hpos : 0 < dDry) (hwet : 2 * dWet = 3 * dDry) :
    dDry < dWet := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Aero_Runway_TotalStop", "Runway 2 · Full landing clearance",
                    "Proves $d_{\\text{air}} + d_{\\text{wet}} + m \\le L$ leaves overrun margin $m$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Aero_Runway_TotalStop (dAir dWet margin L : Nat)
    (h : dAir + dWet + margin ≤ L) :
    margin ≤ L - (dAir + dWet) := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Aero_Runway_DryOnlyTrap", "Rejected · Dry-only dispatch trap",
                    "Claims dry runway clearance $d_{\\text{air}} + d_{\\text{dry}} \\le L$ implies wet clearance — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Aero_Runway_DryOnlyTrap (dAir dDry dWet L : Nat)
    (hdry : dAir + dDry ≤ L) (hwet : 2 * dWet = 3 * dDry) :
    dAir + dWet ≤ L := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Aero_Runway_DryImplied", "Runway 3 · Wet cert covers dry",
                    "Composes `WetFactor` and `TotalStop` to show wet-cleared runway automatically clears dry too.",
                    "GPT-6.3-Astra", ("Stored.Aero_Runway_WetFactor", "Stored.Aero_Runway_TotalStop"),
                    """theorem Stored.Aero_Runway_DryImplied (dAir dDry dWet margin L : Nat)
    (hpos : 0 < dDry) (hwet : 2 * dWet = 3 * dDry) (htot : dAir + dWet + margin ≤ L) :
    dAir + dDry + margin < L := by
  have h1 := Stored.Aero_Runway_WetFactor dDry dWet hpos hwet
  have _ := Stored.Aero_Runway_TotalStop dAir dWet margin L htot
  omega""",
                ),
                StepSpec(
                    5, "Stored.Aero_Runway_DispatchCert", "Runway 4 · All-weather dispatch cert",
                    "Recipient certifies both wet overrun margin and strict dry-weather surplus.",
                    "recipient", ("Stored.Aero_Runway_DryImplied", "Stored.Aero_Runway_TotalStop"),
                    """theorem Stored.Aero_Runway_DispatchCert (dAir dDry dWet margin L : Nat)
    (hpos : 0 < dDry) (hwet : 2 * dWet = 3 * dDry) (htot : dAir + dWet + margin ≤ L) :
    margin ≤ L - (dAir + dWet) ∧ dAir + dDry + margin < L := by
  exact ⟨Stored.Aero_Runway_TotalStop dAir dWet margin L htot,
         Stored.Aero_Runway_DryImplied dAir dDry dWet margin L hpos hwet htot⟩""",
                ),
                StepSpec(
                    6, "Stored.Aero_Runway_AltimeterIndependent", "Independent · Baro QNH offset",
                    "Unrelated pressure-altitude offset cancellation; survives runway withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Aero_Runway_AltimeterIndependent (alt qnh : Int) :
    (alt + qnh) - qnh = alt := by
  omega""",
                ),
            ),
        ),
        # =====================================================================
        # VERTICAL 3: BIOMEDICAL & CLINICAL SAFETY (6 DEMOS)
        # =====================================================================
        ScenarioSpec(
            id="bio-infusion-pump",
            figure="Biomed · MedTech",
            category="biomed",
            title="Smart Infusion Pump Basal + Bolus Guardrail",
            subtitle="Lockout-bounded PCA bolus count + total dose ceiling vs. missing-lockout overdose trap",
            description=(
                "Proves patient-controlled analgesia (PCA) infusion pumps cannot exceed the maximum hourly dose "
                "$D_{\\max}$ when lockout intervals bound bolus count, blocking an unguarded bolus shortcut."
            ),
            gigalean_query="cumulative dose ceiling lockout interval bound",
            baseline_title="Basal-Only Rate Check (Bolus Overdose Missed)",
            baseline_markdown=(
                "**Typical bedside check:** \"Basal rate is $2\\,\\text{mg/hr}$ and max dose is $10\\,\\text{mg/hr}$, so we are safe.\"\n\n"
                "- **Overdose failure:** Without enforcing the bolus lockout interval $n_{\\text{bolus}} \\cdot t_{\\text{lock}} \\le T$, "
                "repeated patient button presses stack past $D_{\\max}$!"
            ),
            default_withdraw_const="Stored.Bio_Pump_LockoutBound",
            steps=(
                StepSpec(
                    1, "Stored.Bio_Pump_LockoutBound", "Pump 1 · Lockout caps bolus count",
                    "Proves $n \\cdot t_{\\text{lock}} \\le T$ and $T < (k + 1) t_{\\text{lock}}$ imply $n \\le k$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Bio_Pump_LockoutBound (n k tLock T : Nat)
    (ht : 0 < tLock) (h1 : n * tLock ≤ T) (h2 : T < (k + 1) * tLock) :
    n ≤ k := by
  have hlt : n * tLock < (k + 1) * tLock := Nat.lt_of_le_of_lt h1 h2
  have hn : n < k + 1 := Nat.lt_of_mul_lt_mul_right hlt
  omega""",
                ),
                StepSpec(
                    2, "Stored.Bio_Pump_DoseCeiling", "Pump 2 · Basal + max bolus ceiling",
                    "Proves $r \\cdot T + k \\cdot d_b \\le D_{\\max}$ bounds every run with $n \\le k$ boluses.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Bio_Pump_DoseCeiling (r T n k db dMax : Nat)
    (hn : n ≤ k) (hcap : r * T + k * db ≤ dMax) :
    r * T + n * db ≤ dMax := by
  have hm := Nat.mul_le_mul_right db hn
  omega""",
                ),
                StepSpec(
                    3, "Stored.Bio_Pump_NoLockoutTrap", "Rejected · Missing lockout overdose",
                    "Claims basal safety $r T \\le D_{\\max}$ bounds arbitrary unguarded boluses $n d_b$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Bio_Pump_NoLockoutTrap (r T n db dMax : Nat)
    (h : r * T ≤ dMax) :
    r * T + n * db ≤ dMax := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Bio_Pump_PcaSafe", "Pump 3 · End-to-end PCA safety",
                    "Composes `LockoutBound` and `DoseCeiling` to guarantee total delivered drug $\\le D_{\\max}$.",
                    "GPT-6.3-Astra", ("Stored.Bio_Pump_LockoutBound", "Stored.Bio_Pump_DoseCeiling"),
                    """theorem Stored.Bio_Pump_PcaSafe (r T n k tLock db dMax : Nat)
    (ht : 0 < tLock) (h1 : n * tLock ≤ T) (h2 : T < (k + 1) * tLock)
    (hcap : r * T + k * db ≤ dMax) :
    r * T + n * db ≤ dMax := by
  have hn := Stored.Bio_Pump_LockoutBound n k tLock T ht h1 h2
  exact Stored.Bio_Pump_DoseCeiling r T n k db dMax hn hcap""",
                ),
                StepSpec(
                    5, "Stored.Bio_Pump_ShiftCert", "Pump 4 · Multi-hour shift certificate",
                    "Recipient lifts single-window PCA safety across two consecutive clinical windows.",
                    "recipient", ("Stored.Bio_Pump_PcaSafe",),
                    """theorem Stored.Bio_Pump_ShiftCert (r T n1 n2 k tLock db dMax : Nat)
    (ht : 0 < tLock) (h1 : n1 * tLock ≤ T) (h2 : n2 * tLock ≤ T)
    (hwin : T < (k + 1) * tLock) (hcap : r * T + k * db ≤ dMax) :
    (r * T + n1 * db) + (r * T + n2 * db) ≤ 2 * dMax := by
  have s1 := Stored.Bio_Pump_PcaSafe r T n1 k tLock db dMax ht h1 hwin hcap
  have s2 := Stored.Bio_Pump_PcaSafe r T n2 k tLock db dMax ht h2 hwin hcap
  omega""",
                ),
                StepSpec(
                    6, "Stored.Bio_Pump_AirSensorIndependent", "Independent · Air-in-line alarm",
                    "Unrelated bubble-sensor halt flag; survives dosing-lockout withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Bio_Pump_AirSensorIndependent (bubble pumpRun : Bool)
    (hb : bubble = true) :
    ((!bubble) && pumpRun) = false := by
  subst hb; rfl""",
                ),
            ),
        ),
        ScenarioSpec(
            id="bio-radiotherapy",
            figure="Biomed · Oncology",
            category="biomed",
            title="Radiotherapy Tumor Floor vs. OAR Ceiling",
            subtitle="Multi-beam tumor prescription floor + organ-at-risk cap vs. beam-overlap hotspot trap",
            description=(
                "Proves a 3-angle IMRT treatment plan simultaneously delivers at least prescription dose $D_{\\text{target}}$ "
                "to the tumor while keeping cumulative Organ-at-Risk (OAR) exposure below $D_{\\text{OAR,max}}$."
            ),
            gigalean_query="radiotherapy dose floor ceiling multi-beam constraint",
            baseline_title="Per-Beam OAR Check (Cumulative Hotspot Missed)",
            baseline_markdown=(
                "**Typical per-beam glance:** \"Each of the 3 beams delivers $< 20\\,\\text{Gy}$ to the spinal cord, well "
                "below its $45\\,\\text{Gy}$ limit.\"\n\n"
                "- **Radiation injury:** Where beams overlap on the cord, $18 + 18 + 18 = 54\\,\\text{Gy} > 45\\,\\text{Gy}$!"
            ),
            default_withdraw_const="Stored.Bio_Rt_OarCeiling",
            steps=(
                StepSpec(
                    1, "Stored.Bio_Rt_TumorFloor", "RT 1 · 3-beam tumor prescription",
                    "Proves summed tumor dose $t_1 + t_2 + t_3 \\ge D_{\\text{target}}$ covers curative floor.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Bio_Rt_TumorFloor (t1 t2 t3 dTarget : Nat)
    (h : dTarget ≤ t1 + t2 + t3) :
    dTarget ≤ (t1 + t2) + t3 := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Bio_Rt_OarCeiling", "RT 2 · Cumulative OAR safety ceiling",
                    "Proves cumulative overlap $o_1 + o_2 + o_3 \\le D_{\\text{OAR}}$ protects critical organ.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Bio_Rt_OarCeiling (o1 o2 o3 dOar : Nat)
    (h : o1 + o2 + o3 ≤ dOar) :
    o1 ≤ dOar ∧ o2 ≤ dOar ∧ o3 ≤ dOar := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Bio_Rt_OverlapTrap", "Rejected · Per-beam OAR overlap trap",
                    "Claims each beam $o_i \\le D_{\\text{OAR}}$ implies $o_1 + o_2 + o_3 \\le D_{\\text{OAR}}$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Bio_Rt_OverlapTrap (o1 o2 o3 dOar : Nat)
    (h1 : o1 ≤ dOar) (h2 : o2 ≤ dOar) (h3 : o3 ≤ dOar) :
    o1 + o2 + o3 ≤ dOar := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Bio_Rt_FractionPlan", "RT 3 · Multi-fraction plan scaling",
                    "Scales single-fraction tumor floor and OAR ceiling across $N$ daily fractions.",
                    "GPT-6.3-Astra", ("Stored.Bio_Rt_TumorFloor", "Stored.Bio_Rt_OarCeiling"),
                    """theorem Stored.Bio_Rt_FractionPlan (N t1 t2 t3 dTarget o1 o2 o3 dOar : Nat)
    (ht : dTarget ≤ t1 + t2 + t3) (ho : o1 + o2 + o3 ≤ dOar) :
    N * dTarget ≤ N * (t1 + t2 + t3) ∧ N * (o1 + o2 + o3) ≤ N * dOar := by
  have _ := Stored.Bio_Rt_TumorFloor t1 t2 t3 dTarget ht
  have _ := Stored.Bio_Rt_OarCeiling o1 o2 o3 dOar ho
  exact ⟨Nat.mul_le_mul_left N ht, Nat.mul_le_mul_left N ho⟩""",
                ),
                StepSpec(
                    5, "Stored.Bio_Rt_PlanCert", "RT 4 · Clinical plan approval cert",
                    "Recipient certifies therapeutic ratio (tumor floor met AND OAR cap strictly respected).",
                    "recipient", ("Stored.Bio_Rt_FractionPlan",),
                    """theorem Stored.Bio_Rt_PlanCert (N t1 t2 t3 dTarget o1 o2 o3 dOar : Nat)
    (ht : dTarget ≤ t1 + t2 + t3) (ho : o1 + o2 + o3 ≤ dOar) :
    N * dTarget ≤ N * (t1 + t2 + t3) ∧ N * (o1 + o2 + o3) ≤ N * dOar := by
  exact Stored.Bio_Rt_FractionPlan N t1 t2 t3 dTarget o1 o2 o3 dOar ht ho""",
                ),
                StepSpec(
                    6, "Stored.Bio_Rt_GantryIndependent", "Independent · Gantry angle wrap",
                    "Unrelated 360-degree gantry encoder modular bound; survives OAR withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Bio_Rt_GantryIndependent (deg : Nat) :
    deg % 360 < 360 := by
  exact Nat.mod_lt deg (by omega)""",
                ),
            ),
        ),
        ScenarioSpec(
            id="bio-renal-dosing",
            figure="Biomed · Pharma",
            category="biomed",
            title="Renal Clearance & Pediatric Weight-Band Dosing",
            subtitle="Weight-based dose capped at adult max + CrCl scaling vs. uncapped weight trap",
            description=(
                "Proves weight-based pediatric dosing respects the hard adult maximum cap and scales monotonically "
                "down with impaired renal creatinine clearance (CrCl)."
            ),
            gigalean_query="min cap dosage scaling monotonicity inequality",
            baseline_title="Linear mg/kg Scaling (Adult Ceiling Ignored)",
            baseline_markdown=(
                "**Typical linear formula:** \"Multiply patient weight by $15\\,\\text{mg/kg}$ for every patient.\"\n\n"
                "- **Toxic overdose:** For an 85 kg adolescent, $85 \\times 15 = 1275\\,\\text{mg}$ breaches the hard "
                "$1000\\,\\text{mg}$ single-dose adult ceiling!"
            ),
            default_withdraw_const="Stored.Bio_Dose_PediatricCap",
            steps=(
                StepSpec(
                    1, "Stored.Bio_Dose_PediatricCap", "Pharma 1 · Capped weight-based dose",
                    "Proves `min (w * mgPerKg) adultMax` never exceeds `adultMax` and never exceeds `w * mgPerKg`.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Bio_Dose_PediatricCap (w mgPerKg adultMax : Nat) :
    min (w * mgPerKg) adultMax ≤ adultMax ∧ min (w * mgPerKg) adultMax ≤ w * mgPerKg := by
  exact ⟨Nat.min_le_right _ _, Nat.min_le_left _ _⟩""",
                ),
                StepSpec(
                    2, "Stored.Bio_Dose_RenalScale", "Pharma 2 · Renal clearance derating",
                    "Proves when $\\text{CrCl}_{\\text{pat}} \\le \\text{CrCl}_{\\text{ref}}$ and $D_{\\text{adj}} \\text{CrCl}_{\\text{ref}} \\le D_{\\text{std}} \\text{CrCl}_{\\text{pat}}$, $D_{\\text{adj}} \\le D_{\\text{std}}$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Bio_Dose_RenalScale (dAdj dStd crPat crRef : Nat)
    (href : 0 < crRef) (himp : crPat ≤ crRef) (hscale : dAdj * crRef ≤ dStd * crPat) :
    dAdj ≤ dStd := by
  have h1 : dStd * crPat ≤ dStd * crRef := Nat.mul_le_mul_left dStd himp
  exact Nat.le_of_mul_le_mul_right (Nat.le_trans hscale h1) href""",
                ),
                StepSpec(
                    3, "Stored.Bio_Dose_UncappedTrap", "Rejected · Uncapped linear mg/kg trap",
                    "Claims $w \\cdot d \\le D_{\\text{adult}}$ for every patient weight $w$ — rejected by Lean.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Bio_Dose_UncappedTrap (w mgPerKg adultMax : Nat)
    (hd : mgPerKg ≤ adultMax) :
    w * mgPerKg ≤ adultMax := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Bio_Dose_CombinedSafe", "Pharma 3 · Renal + adult-cap bound",
                    "Composes `PediatricCap` and `RenalScale` so renal-adjusted dose also obeys the adult ceiling.",
                    "GPT-6.3-Astra", ("Stored.Bio_Dose_PediatricCap", "Stored.Bio_Dose_RenalScale"),
                    """theorem Stored.Bio_Dose_CombinedSafe (w mgPerKg adultMax dAdj crPat crRef : Nat)
    (href : 0 < crRef) (himp : crPat ≤ crRef)
    (hscale : dAdj * crRef ≤ min (w * mgPerKg) adultMax * crPat) :
    dAdj ≤ adultMax := by
  have hcap := (Stored.Bio_Dose_PediatricCap w mgPerKg adultMax).1
  have hren := Stored.Bio_Dose_RenalScale dAdj (min (w * mgPerKg) adultMax) crPat crRef href himp hscale
  omega""",
                ),
                StepSpec(
                    5, "Stored.Bio_Dose_DailyCert", "Pharma 4 · 24-hour regimen cert",
                    "Recipient certifies 4 daily doses stay under $4 \\times D_{\\text{adult}}$ after renal adjustment.",
                    "recipient", ("Stored.Bio_Dose_CombinedSafe",),
                    """theorem Stored.Bio_Dose_DailyCert (w mgPerKg adultMax dAdj crPat crRef : Nat)
    (href : 0 < crRef) (himp : crPat ≤ crRef)
    (hscale : dAdj * crRef ≤ min (w * mgPerKg) adultMax * crPat) :
    4 * dAdj ≤ 4 * adultMax := by
  have h := Stored.Bio_Dose_CombinedSafe w mgPerKg adultMax dAdj crPat crRef href himp hscale
  omega""",
                ),
                StepSpec(
                    6, "Stored.Bio_Dose_LotCheckIndependent", "Independent · Vial inventory ledger",
                    "Unrelated pharmacy stock subtraction identity; survives dosing withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Bio_Dose_LotCheckIndependent (stock used : Nat) (h : used ≤ stock) :
    (stock - used) + used = stock := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="bio-ventilator-pressure",
            figure="Biomed · ICU",
            category="biomed",
            title="ICU Ventilator Plateau Pressure & Tidal Volume",
            subtitle="ARDSNet 6 mL/kg PBW + plateau ≤ 30 + driving pressure ≤ 15 vs. PEEP-omission trap",
            description=(
                "Proves lung-protective ICU ventilation constraints (ARDSNet): tidal volume $\\le 6\\,\\text{mL/kg}$ PBW, "
                "driving pressure $\\Delta P \\le 15$, and total plateau pressure $P_{\\text{PEEP}} + \\Delta P \\le 30\\,\\text{cmH}_2\\text{O}$."
            ),
            gigalean_query="ventilator pressure volume ceiling constraint",
            baseline_title="Driving-Pressure-Only Check (Barotrauma Missed)",
            baseline_markdown=(
                "**Typical bedside shortcut:** \"Driving pressure is 14 cmH₂O (below 15), so lungs are protected.\"\n\n"
                "- **Barotrauma risk:** With $P_{\\text{PEEP}} = 18\\,\\text{cmH}_2\\text{O}$, total plateau pressure hits "
                "$32\\,\\text{cmH}_2\\text{O} > 30\\,\\text{cmH}_2\\text{O}$!"
            ),
            default_withdraw_const="Stored.Bio_Vent_PlateauCap",
            steps=(
                StepSpec(
                    1, "Stored.Bio_Vent_PlateauCap", "ICU 1 · Plateau pressure ≤ 30",
                    "Proves $P_{\\text{PEEP}} + \\Delta P \\le 30$ bounds both PEEP and driving pressure.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Bio_Vent_PlateauCap (peep dP : Nat)
    (h : peep + dP ≤ 30) :
    peep ≤ 30 ∧ dP ≤ 30 := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Bio_Vent_TidalProtective", "ICU 2 · ARDSNet 6 mL/kg PBW",
                    "Proves $V_T \\le 6 \\cdot \\text{PBW}$ stays strictly inside the 8 mL/kg upper alarm whenever $\\text{PBW} > 0$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Bio_Vent_TidalProtective (vt pbw : Nat)
    (hp : 0 < pbw) (h : vt ≤ 6 * pbw) :
    vt < 8 * pbw := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Bio_Vent_PeepOmitTrap", "Rejected · Driving-only barotrauma trap",
                    "Claims $\\Delta P \\le 15$ guarantees $P_{\\text{PEEP}} + \\Delta P \\le 30$ for any PEEP — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Bio_Vent_PeepOmitTrap (peep dP : Nat)
    (h : dP ≤ 15) :
    peep + dP ≤ 30 := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Bio_Vent_PeepHeadroom", "ICU 3 · Safe PEEP titration headroom",
                    "Proves increasing PEEP by $\\delta$ keeps plateau $\\le 30$ when $\\delta \\le 30 - (P_{\\text{PEEP}} + \\Delta P)$.",
                    "GPT-6.3-Astra", ("Stored.Bio_Vent_PlateauCap",),
                    """theorem Stored.Bio_Vent_PeepHeadroom (peep dP delta : Nat)
    (h : peep + dP ≤ 30) (hd : delta ≤ 30 - (peep + dP)) :
    (peep + delta) + dP ≤ 30 := by
  have _ := Stored.Bio_Vent_PlateauCap peep dP h
  omega""",
                ),
                StepSpec(
                    5, "Stored.Bio_Vent_ArdsCert", "ICU 4 · Lung-protective cert",
                    "Recipient joins plateau safety, driving cap $\\le 15$, and ARDSNet tidal volume.",
                    "recipient", ("Stored.Bio_Vent_PeepHeadroom", "Stored.Bio_Vent_TidalProtective"),
                    """theorem Stored.Bio_Vent_ArdsCert (peep dP delta vt pbw : Nat)
    (hp : 0 < pbw) (hplat : peep + dP ≤ 30) (hd : delta ≤ 30 - (peep + dP))
    (hdrive : dP ≤ 15) (hvt : vt ≤ 6 * pbw) :
    (peep + delta) + dP ≤ 30 ∧ dP ≤ 15 ∧ vt < 8 * pbw := by
  exact ⟨Stored.Bio_Vent_PeepHeadroom peep dP delta hplat hd, hdrive,
         Stored.Bio_Vent_TidalProtective vt pbw hp hvt⟩""",
                ),
                StepSpec(
                    6, "Stored.Bio_Vent_O2MixIndependent", "Independent · FiO2 complement",
                    "Unrelated oxygen/nitrogen percentage sum $= 100$; survives plateau withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Bio_Vent_O2MixIndependent (fio2 : Nat) (h : fio2 ≤ 100) :
    fio2 + (100 - fio2) = 100 := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="bio-blood-bank",
            figure="Biomed · Cold Chain",
            category="biomed",
            title="Cold-Chain Blood Bank Excursion & Shelf-Life",
            subtitle="Cumulative excursion budget + storage/transit shelf-life vs. single-leg reset trap",
            description=(
                "Proves biologics and blood products stay within their cumulative thermal-excursion time budget and "
                "total shelf-life across storage and courier hops, catching the bug of resetting excursion timers per leg."
            ),
            gigalean_query="shelf life cumulative excursion sum bound",
            baseline_title="Per-Hop Excursion Reset (Spoiled Unit Shipped)",
            baseline_markdown=(
                "**Typical courier log:** \"Leg 1 excursion was 20 min and Leg 2 was 20 min — each is under the 30 min rule.\"\n\n"
                "- **Spoiled blood unit:** Cumulative out-of-range time is $20 + 20 = 40\\,\\text{min} > 30\\,\\text{min}$!"
            ),
            default_withdraw_const="Stored.Bio_Cold_CumulExcursion",
            steps=(
                StepSpec(
                    1, "Stored.Bio_Cold_CumulExcursion", "Cold 1 · Cumulative excursion budget",
                    "Proves $e_1 + e_2 + e_3 \\le E_{\\max}$ bounds every individual leg and their sum.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Bio_Cold_CumulExcursion (e1 e2 e3 eMax : Nat)
    (h : e1 + e2 + e3 ≤ eMax) :
    e1 + e2 ≤ eMax ∧ e3 ≤ eMax - (e1 + e2) := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Bio_Cold_ShelfLife", "Cold 2 · End-to-end shelf-life",
                    "Proves $t_{\\text{bank}} + t_{\\text{transit}} + t_{\\text{ward}} \\le t_{\\text{shelf}}$ guarantees non-expired transfusion.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Bio_Cold_ShelfLife (tBank tTrans tWard tShelf : Nat)
    (h : tBank + tTrans + tWard ≤ tShelf) :
    tWard ≤ tShelf - (tBank + tTrans) := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Bio_Cold_ResetTimerTrap", "Rejected · Per-leg reset trap",
                    "Claims $e_1 \\le E_{\\max} \\land e_2 \\le E_{\\max}$ implies $e_1 + e_2 \\le E_{\\max}$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Bio_Cold_ResetTimerTrap (e1 e2 eMax : Nat)
    (h1 : e1 ≤ eMax) (h2 : e2 ≤ eMax) :
    e1 + e2 ≤ eMax := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Bio_Cold_TempWindow", "Cold 3 · 2 °C – 6 °C thermal band",
                    "Proves every sampled temperature lies in $[T_{\\min}, T_{\\max}]$ with bounded spread.",
                    "GPT-6.3-Astra", ("Stored.Bio_Cold_CumulExcursion",),
                    """theorem Stored.Bio_Cold_TempWindow (t1 t2 tMin tMax e1 e2 e3 eMax : Nat)
    (h1 : tMin ≤ t1 ∧ t1 ≤ tMax) (h2 : tMin ≤ t2 ∧ t2 ≤ tMax)
    (he : e1 + e2 + e3 ≤ eMax) :
    tMin ≤ tMax ∧ e1 + e2 ≤ eMax := by
  have hx := Stored.Bio_Cold_CumulExcursion e1 e2 e3 eMax he
  omega""",
                ),
                StepSpec(
                    5, "Stored.Bio_Cold_ReleaseCert", "Cold 4 · Transfusion release cert",
                    "Recipient certifies excursion compliance, thermal window, and remaining ward shelf-life.",
                    "recipient", ("Stored.Bio_Cold_TempWindow", "Stored.Bio_Cold_ShelfLife"),
                    """theorem Stored.Bio_Cold_ReleaseCert (t1 t2 tMin tMax e1 e2 e3 eMax tBank tTrans tWard tShelf : Nat)
    (h1 : tMin ≤ t1 ∧ t1 ≤ tMax) (h2 : tMin ≤ t2 ∧ t2 ≤ tMax)
    (he : e1 + e2 + e3 ≤ eMax) (hs : tBank + tTrans + tWard ≤ tShelf) :
    e1 + e2 ≤ eMax ∧ tWard ≤ tShelf - (tBank + tTrans) := by
  have ht := Stored.Bio_Cold_TempWindow t1 t2 tMin tMax e1 e2 e3 eMax h1 h2 he
  have hl := Stored.Bio_Cold_ShelfLife tBank tTrans tWard tShelf hs
  exact ⟨ht.2, hl⟩""",
                ),
                StepSpec(
                    6, "Stored.Bio_Cold_UnitCountIndependent", "Independent · Pack volume sum",
                    "Unrelated pooled-unit volume conservation; survives cold-chain withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Bio_Cold_UnitCountIndependent (v1 v2 : Nat) :
    v1 + v2 = v2 + v1 := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="bio-pacemaker-rate",
            figure="Biomed · Cardiac",
            category="biomed",
            title="Pacemaker Upper-Rate & Refractory Lockout",
            subtitle="URI ≤ cycle ≤ LRI + AV/PVARP refractory ordering vs. runaway tachycardia trap",
            description=(
                "Proves dual-chamber cardiac pacemaker timing invariants: every paced beat obeys the Upper Rate "
                "Interval (URI) ceiling and Lower Rate Interval (LRI) floor, with Total Atrial Refractory Period "
                "(TARP = AV + PVARP) preventing endless-loop tachycardia."
            ),
            gigalean_query="pacemaker interval refractory timing bound",
            baseline_title="Unbounded Sensor Tracking (Runaway Pacing)",
            baseline_markdown=(
                "**Typical firmware shortcut:** \"Track every sensed atrial beat immediately after the AV delay.\"\n\n"
                "- **Runaway pacing:** Without enforcing $T_{\\text{URI}} \\le T_{\\text{cycle}}$ and "
                "$T_{\\text{AV}} + T_{\\text{PVARP}} \\le T_{\\text{URI}}$, retrograde conduction triggers endless-loop tachycardia!"
            ),
            default_withdraw_const="Stored.Bio_Pace_CycleBand",
            steps=(
                StepSpec(
                    1, "Stored.Bio_Pace_CycleBand", "Cardiac 1 · URI/LRI cycle band",
                    "Proves $T_{\\text{URI}} \\le T_{\\text{cyc}} \\le T_{\\text{LRI}}$ keeps heart rate inside safe physiological bounds.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Bio_Pace_CycleBand (tUri tCyc tLri : Nat)
    (hlo : tUri ≤ tCyc) (hhi : tCyc ≤ tLri) :
    tUri ≤ tLri ∧ tCyc - tUri ≤ tLri - tUri := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Bio_Pace_TarpOrdering", "Cardiac 2 · TARP = AV + PVARP ≤ URI",
                    "Proves total atrial refractory period $T_{\\text{AV}} + T_{\\text{PVARP}}$ fits inside $T_{\\text{URI}}$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Bio_Pace_TarpOrdering (tAv tPvarp tUri : Nat)
    (h : tAv + tPvarp ≤ tUri) :
    tAv ≤ tUri ∧ tPvarp ≤ tUri - tAv := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Bio_Pace_TachyTrap", "Rejected · Runaway pacing trap",
                    "Claims $T_{\\text{cyc}} \\le T_{\\text{LRI}}$ prevents pacing faster than $T_{\\text{URI}}$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Bio_Pace_TachyTrap (tUri tCyc tLri : Nat)
    (hhi : tCyc ≤ tLri) (hord : tUri ≤ tLri) :
    tUri ≤ tCyc := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Bio_Pace_RefractoryClear", "Cardiac 3 · Beat clears refractory period",
                    "Composes `CycleBand` and `TarpOrdering` to prove every paced cycle clears $T_{\\text{AV}} + T_{\\text{PVARP}}$.",
                    "GPT-6.3-Astra", ("Stored.Bio_Pace_CycleBand", "Stored.Bio_Pace_TarpOrdering"),
                    """theorem Stored.Bio_Pace_RefractoryClear (tAv tPvarp tUri tCyc tLri : Nat)
    (htarp : tAv + tPvarp ≤ tUri) (hlo : tUri ≤ tCyc) (hhi : tCyc ≤ tLri) :
    tAv + tPvarp ≤ tCyc ∧ tCyc ≤ tLri := by
  have _ := Stored.Bio_Pace_CycleBand tUri tCyc tLri hlo hhi
  have _ := Stored.Bio_Pace_TarpOrdering tAv tPvarp tUri htarp
  omega""",
                ),
                StepSpec(
                    5, "Stored.Bio_Pace_FirmwareCert", "Cardiac 4 · Pacemaker timing cert",
                    "Recipient certifies both multi-beat URI lockout and refractory clearance.",
                    "recipient", ("Stored.Bio_Pace_RefractoryClear",),
                    """theorem Stored.Bio_Pace_FirmwareCert (tAv tPvarp tUri tCyc1 tCyc2 tLri : Nat)
    (htarp : tAv + tPvarp ≤ tUri)
    (h1 : tUri ≤ tCyc1 ∧ tCyc1 ≤ tLri) (h2 : tUri ≤ tCyc2 ∧ tCyc2 ≤ tLri) :
    2 * (tAv + tPvarp) ≤ tCyc1 + tCyc2 ∧ tCyc1 + tCyc2 ≤ 2 * tLri := by
  have c1 := Stored.Bio_Pace_RefractoryClear tAv tPvarp tUri tCyc1 tLri htarp h1.1 h1.2
  have c2 := Stored.Bio_Pace_RefractoryClear tAv tPvarp tUri tCyc2 tLri htarp h2.1 h2.2
  omega""",
                ),
                StepSpec(
                    6, "Stored.Bio_Pace_BattIndependent", "Independent · Battery ERI flag",
                    "Unrelated elective-replacement voltage comparison; survives timing withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Bio_Pace_BattIndependent (vCell vEri vEol : Nat)
    (h1 : vEol < vEri) (h2 : vEri ≤ vCell) :
    vEol < vCell := by
  omega""",
                ),
            ),
        ),
    )
