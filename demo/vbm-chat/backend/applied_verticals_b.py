"""18 zero-key Lean 4.37.1 Core (`Init`) Applied Vertical demos — Part B.

Verticals included (6 demos each):
4. Energy, Grid & Batteries (`energy`)
5. Agentic AI Safety (`ai-safety`)
6. ZK, Insurance & Telecom (`zk-finance-rf`)

Every theorem is pure Lean 4.37.1 Core (`Init`) with zero external dependencies and
conforms strictly to the `VbmChat/Verifier.lean` firewall.
"""

from __future__ import annotations

from typing import Any

APPLIED_EQ_BLOCKS_B: dict[str, str] = {
    # 4. Energy, Grid & Batteries (6)
    "eng-grid-n1": (
        "$$\\begin{aligned} \\sum_i G_i - G_{\\max} + R_{\\text{spin}} &\\ge L_{\\text{peak}} \\\\ "
        "R_{\\text{spin}} \\ge G_{\\max} \\;\\land\\; \\sum_i G_i \\ge L_{\\text{peak}} &\\implies N{-}1\\text{ secure} \\end{aligned}$$"
    ),
    "eng-tieline-thermal": (
        "$$\\begin{aligned} f_1 + f_2 &= L_{\\text{sub}}, \\quad f_1 \\le C_1,\\; f_2 \\le C_2 \\\\ "
        "f_1 + f_2 &\\le C_1 + C_2 \\;\\land\\; f_1 + \\Delta f \\le C_1 \\end{aligned}$$"
    ),
    "eng-bms-thermal": (
        "$$\\begin{aligned} V_{\\min} \\le V_{\\text{cell}} \\le V_{\\max}, &\\quad I_{\\text{chg}} \\le I_{\\text{cold}} \\le I_{\\text{nom}} \\\\ "
        "T_{\\text{cell}} + \\Delta T_{\\text{run}} &\\le T_{\\text{cutoff}} \\end{aligned}$$"
    ),
    "eng-ev-pack-balance": (
        "$$\\begin{aligned} (q_1 - \\delta) + (q_2 + \\delta) &= q_1 + q_2 \\quad (\\delta \\le q_1) \\\\ "
        "q_{\\max} - q_{\\min} &\\le \\Delta_{\\text{tol}} \\implies \\text{balanced pack} \\end{aligned}$$"
    ),
    "eng-microgrid-island": (
        "$$\\begin{aligned} L_{\\text{crit}} + L_{\\text{shed}} &= L_{\\text{total}}, \\quad L_{\\text{crit}} \\le P_{\\text{gen}} + P_{\\text{batt}} \\\\ "
        "L_{\\text{crit}} \\cdot t_{\\text{outage}} &\\le E_{\\text{batt}} + E_{\\text{solar}} \\end{aligned}$$"
    ),
    "eng-solar-inverter": (
        "$$\\begin{aligned} P_{\\text{ac}} &= \\min(P_{\\text{dc}},\\; P_{\\text{rated}}) \\le P_{\\text{rated}} \\\\ "
        "|P(t+1) - P(t)| &\\le R_{\\max} \\implies \\text{grid-code ramp safe} \\end{aligned}$$"
    ),
    # 5. Agentic AI Safety (6)
    "ai-perm-lattice": (
        "$$\\begin{aligned} p_{\\text{child}} &\\le p_{\\text{parent}} \\le p_{\\text{root}} \\\\ "
        "p_{\\text{eff}} &= \\min(p_{\\text{req}},\\; p_{\\text{grant}}) \\le p_{\\text{grant}} \\end{aligned}$$"
    ),
    "ai-spend-tree": (
        "$$\\begin{aligned} c_{\\text{parent}} + \\sum_{i=1}^k b_i &\\le B_{\\text{root}} \\\\ "
        "\\forall i,\\; s_i \\le b_i &\\implies c_{\\text{parent}} + \\sum_{i=1}^k s_i \\le B_{\\text{root}} \\end{aligned}$$"
    ),
    "ai-tool-sandbox": (
        "$$\\begin{aligned} \\text{allow}(t) &= (t \\in \\text{RO}) \\land \\neg\\text{write}(t) \\\\ "
        "\\text{write}(t) = \\text{true} &\\implies \\text{allow}(t) = \\text{false} \\end{aligned}$$"
    ),
    "ai-context-window": (
        "$$\\begin{aligned} T_{\\text{sys}} + T_{\\text{hist}} + T_{\\text{user}} + T_{\\text{out}} &\\le W_{\\max} \\\\ "
        "T_{\\text{comp}} \\le T_{\\text{hist}} &\\implies T_{\\text{sys}} + T_{\\text{comp}} + T_{\\text{user}} + T_{\\text{out}} \\le W_{\\max} \\end{aligned}$$"
    ),
    "ai-rate-burst": (
        "$$\\begin{aligned} \\text{tok}' &= \\min(\\text{tok} + r,\\; B_{\\max}) - c \\le B_{\\max} \\\\ "
        "\\sum_{k=1}^n c_k &\\le B_{\\max} + n\\cdot r \\quad (\\text{token-bucket envelope}) \\end{aligned}$$"
    ),
    "ai-quorum-approval": (
        "$$\\begin{aligned} a_{\\text{valid}} \\ge m \\;\\land\\; v_{\\text{veto}} = 0 &\\implies \\text{exec permitted} \\\\ "
        "2m > n \\;\\land\\; |Q_1| \\ge m \\;\\land\\; |Q_2| \\ge m &\\implies |Q_1 \\cap Q_2| \\ge 1 \\end{aligned}$$"
    ),
    # 6. ZK, Insurance & Telecom (6)
    "zk-r1cs-range": (
        "$$\\begin{aligned} b_k(1 - b_k) = 0 &\\iff b_k \\in \\{0, 1\\} \\\\ "
        "x = b_0 + 2 b_1 + 4 b_2 + 8 b_3 &\\implies 0 \\le x \\le 15 \\end{aligned}$$"
    ),
    "zk-merkle-depth": (
        "$$\\begin{aligned} \\text{idx} < 2^d &\\implies \\text{idx} / 2 < 2^{d-1} \\\\ "
        "\\text{nullifier}_1 \\ne \\text{nullifier}_2 &\\implies \\text{no double-spend replay} \\end{aligned}$$"
    ),
    "ins-reinsurance-layers": (
        "$$\\begin{aligned} L &= L_{\\text{ret}} + L_{\\text{layer1}} + L_{\\text{excess}} \\\\ "
        "L_{\\text{ret}} \\le A_1, &\\quad L_{\\text{layer1}} \\le C_1 \\implies \\text{zero coverage gap} \\end{aligned}$$"
    ),
    "ins-solvency-ratio": (
        "$$\\begin{aligned} 100 \\cdot E_{\\text{own}} &\\ge 150 \\cdot \\text{SCR} \\quad (\\text{150\\% solvency floor}) \\\\ "
        "E_{\\text{own}} - L_{\\text{cat}} &\\ge \\text{SCR} \\implies \\text{post-catastrophe solvent} \\end{aligned}$$"
    ),
    "rf-link-budget": (
        "$$\\begin{aligned} P_{\\text{rx}} &= P_{\\text{tx}} + G_{\\text{tx}} + G_{\\text{rx}} - L_{\\text{path}} - L_{\\text{rain}} \\\\ "
        "P_{\\text{rx}} - N_0 &\\ge \\text{SNR}_{\\min} + M_{\\text{fade}} \\end{aligned}$$"
    ),
    "rf-spectrum-guard": (
        "$$\\begin{aligned} f_{1,\\text{hi}} + g_{\\text{band}} &\\le f_{2,\\text{lo}} \\\\ "
        "f_{1,\\text{hi}} < f_{2,\\text{lo}} &\\implies [f_{1,\\text{lo}}, f_{1,\\text{hi}}] \\cap [f_{2,\\text{lo}}, f_{2,\\text{hi}}] = \\emptyset \\end{aligned}$$"
    ),
}


def build_applied_verticals_b(StepSpec: Any, ScenarioSpec: Any) -> tuple[Any, ...]:
    """Return 18 applied-vertical scenarios (6 Energy, 6 AI Safety, 6 ZK/Insurance/RF)."""
    return (
        # =====================================================================
        # VERTICAL 4: ENERGY, GRID & BATTERIES (6 DEMOS)
        # =====================================================================
        ScenarioSpec(
            id="eng-grid-n1",
            figure="Energy · Grid",
            category="energy",
            title="Grid N−1 Contingency & Spinning Reserve",
            subtitle="Surviving loss of the largest generator vs. unbacked nameplate capacity trap",
            description=(
                "Proves NERC N−1 grid security: even if the single largest generating unit trips offline at peak "
                "load, remaining online capacity plus spinning reserve meets demand. Rejects the blackout trap "
                "that assumes total nameplate generation ≥ peak load guarantees N−1 survival."
            ),
            gigalean_query="grid contingency reserve capacity bound",
            baseline_title="Nameplate Margin Review (Blackout Trap)",
            baseline_markdown=(
                "**Typical dispatch prose:** \"We have 12,400 MW online for a 12,000 MW peak — 400 MW of surplus, "
                "so the grid is secure.\"\n\n"
                "- **Blackout risk:** If a 1,100 MW nuclear or CCGT unit trips offline, 400 MW of surplus leaves a "
                "**700 MW frequency-collapse deficit** unless spinning reserve covers the largest single unit!"
            ),
            default_withdraw_const="Stored.Eng_Grid_ReserveCoversLargest",
            steps=(
                StepSpec(
                    1, "Stored.Eng_Grid_ReserveCoversLargest", "Grid 1 · Spinning reserve ≥ largest unit",
                    "Proves $R_{\\text{spin}} \\ge G_{\\max}$ absorbs the sudden loss of the single largest generator.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Eng_Grid_ReserveCoversLargest (gTot gMax rSpin : Nat)
    (hmax : gMax ≤ gTot) (hres : gMax ≤ rSpin) :
    gTot ≤ (gTot - gMax) + rSpin := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Eng_Grid_PeakAdequacy", "Grid 2 · Normal peak adequacy",
                    "Proves normal dispatch covers peak demand plus frequency regulation headroom $M_{\\text{reg}}$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Eng_Grid_PeakAdequacy (gTot loadPeak mReg : Nat)
    (h : loadPeak + mReg ≤ gTot) :
    loadPeak ≤ gTot ∧ mReg ≤ gTot - loadPeak := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Eng_Grid_NameplateTrap", "Rejected · Nameplate-only N−1 trap",
                    "Claims $G_{\\text{tot}} \\ge L_{\\text{peak}}$ alone guarantees $G_{\\text{tot}} - G_{\\max} \\ge L_{\\text{peak}}$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Eng_Grid_NameplateTrap (gTot gMax loadPeak : Nat)
    (h : loadPeak ≤ gTot) (hmax : gMax ≤ gTot) :
    loadPeak ≤ gTot - gMax := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Eng_Grid_N1Secure", "Grid 3 · Composed N−1 survival",
                    "Composes `ReserveCoversLargest` and `PeakAdequacy` into full N−1 contingency security.",
                    "GPT-6.3-Astra", ("Stored.Eng_Grid_ReserveCoversLargest", "Stored.Eng_Grid_PeakAdequacy"),
                    """theorem Stored.Eng_Grid_N1Secure (gTot gMax rSpin loadPeak mReg : Nat)
    (hmax : gMax ≤ gTot) (hres : gMax ≤ rSpin) (hpeak : loadPeak + mReg ≤ gTot) :
    loadPeak + mReg ≤ (gTot - gMax) + rSpin := by
  have h1 := Stored.Eng_Grid_ReserveCoversLargest gTot gMax rSpin hmax hres
  have _ := Stored.Eng_Grid_PeakAdequacy gTot loadPeak mReg hpeak
  omega""",
                ),
                StepSpec(
                    5, "Stored.Eng_Grid_DispatchCert", "Grid 4 · ISO dispatch certificate",
                    "Recipient certifies both N−1 demand coverage and positive post-trip headroom.",
                    "recipient", ("Stored.Eng_Grid_N1Secure",),
                    """theorem Stored.Eng_Grid_DispatchCert (gTot gMax rSpin loadPeak mReg : Nat)
    (hmax : gMax ≤ gTot) (hres : gMax ≤ rSpin) (hpeak : loadPeak + mReg ≤ gTot) (hreg : 0 < mReg) :
    loadPeak < (gTot - gMax) + rSpin := by
  have h := Stored.Eng_Grid_N1Secure gTot gMax rSpin loadPeak mReg hmax hres hpeak
  omega""",
                ),
                StepSpec(
                    6, "Stored.Eng_Grid_FreqBandIndependent", "Independent · 60 Hz deadband",
                    "Unrelated frequency deadband enclosure (59.95–60.05 Hz in mHz); survives reserve withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Eng_Grid_FreqBandIndependent (fMhz : Nat)
    (hlo : 59950 ≤ fMhz) (hhi : fMhz ≤ 60050) :
    fMhz - 59950 ≤ 100 := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="eng-tieline-thermal",
            figure="Energy · Substation",
            category="energy",
            title="Substation Tie-Line Thermal & Flow Conservation",
            subtitle="Kirchhoff flow conservation + thermal conductor ampacity vs. overload reroute trap",
            description=(
                "Verifies two-feeder substation power-flow conservation and per-line thermal ampacity limits, "
                "proving safe load shifting without line sag or cascading relay trips. Blocks the trap that "
                "assumes aggregate corridor capacity prevents single-line thermal overload."
            ),
            gigalean_query="kirchhoff flow conservation capacity thermal bound",
            baseline_title="Corridor Sum Check (Single-Line Overload)",
            baseline_markdown=(
                "**Typical planning shortcut:** \"Total corridor capacity is 1,000 MVA and load is 800 MVA, so "
                "both tie lines are thermally safe.\"\n\n"
                "- **Cascading trip:** If Feeder 1 carries 620 MVA on a 550 MVA conductor while Feeder 2 carries "
                "180 MVA on a 450 MVA conductor, aggregate capacity looks fine while Feeder 1 sags into trees and trips!"
            ),
            default_withdraw_const="Stored.Eng_Tie_FlowConserved",
            steps=(
                StepSpec(
                    1, "Stored.Eng_Tie_FlowConserved", "Line 1 · Transfer conserves total flow",
                    "Proves shifting $\\Delta$ MVA from feeder 1 to feeder 2 preserves total delivered load $f_1 + f_2$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Eng_Tie_FlowConserved (f1 f2 delta : Nat) (h : delta ≤ f1) :
    (f1 - delta) + (f2 + delta) = f1 + f2 := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Eng_Tie_ThermalBounds", "Line 2 · Per-feeder thermal headroom",
                    "Proves individual feeder limits $f_1 \\le C_1$ and $f_2 \\le C_2$ bound aggregate corridor load.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Eng_Tie_ThermalBounds (f1 f2 c1 c2 : Nat)
    (h1 : f1 ≤ c1) (h2 : f2 ≤ c2) :
    f1 + f2 ≤ c1 + c2 ∧ (c1 - f1) + (c2 - f2) = (c1 + c2) - (f1 + f2) := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Eng_Tie_CorridorSumTrap", "Rejected · Aggregate capacity trap",
                    "Claims $f_1 + f_2 \\le C_1 + C_2$ guarantees $f_1 \\le C_1$ — rejected by Lean kernel.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Eng_Tie_CorridorSumTrap (f1 f2 c1 c2 : Nat)
    (hsum : f1 + f2 ≤ c1 + c2) :
    f1 ≤ c1 := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Eng_Tie_SafeShift", "Line 3 · Thermal-safe load reroute",
                    "Composes `FlowConserved` and `ThermalBounds` to prove a bounded shift keeps both lines within ampacity.",
                    "GPT-6.3-Astra", ("Stored.Eng_Tie_FlowConserved", "Stored.Eng_Tie_ThermalBounds"),
                    """theorem Stored.Eng_Tie_SafeShift (f1 f2 c1 c2 delta : Nat)
    (h1 : f1 ≤ c1) (h2 : f2 + delta ≤ c2) (hd : delta ≤ f1) :
    f1 - delta ≤ c1 ∧ f2 + delta ≤ c2 ∧ (f1 - delta) + (f2 + delta) = f1 + f2 := by
  have hcons := Stored.Eng_Tie_FlowConserved f1 f2 delta hd
  have _ := Stored.Eng_Tie_ThermalBounds f1 f2 c1 c2 h1 (by omega)
  omega""",
                ),
                StepSpec(
                    5, "Stored.Eng_Tie_SubstationCert", "Line 4 · Substation thermal cert",
                    "Recipient certifies post-reroute total load equals demand and neither line violates emergency rating.",
                    "recipient", ("Stored.Eng_Tie_SafeShift",),
                    """theorem Stored.Eng_Tie_SubstationCert (f1 f2 c1 c2 delta load : Nat)
    (hload : f1 + f2 = load) (h1 : f1 ≤ c1) (h2 : f2 + delta ≤ c2) (hd : delta ≤ f1) :
    (f1 - delta) + (f2 + delta) = load ∧ (f1 - delta) + (f2 + delta) ≤ c1 + c2 := by
  have hs := Stored.Eng_Tie_SafeShift f1 f2 c1 c2 delta h1 h2 hd
  omega""",
                ),
                StepSpec(
                    6, "Stored.Eng_Tie_TapIndependent", "Independent · Transformer tap range",
                    "Unrelated LTC tap-changer step index bound; survives tie-line withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Eng_Tie_TapIndependent (tap : Nat) (h : tap ≤ 32) :
    tap + 1 ≤ 33 := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="eng-bms-thermal",
            figure="Energy · Batteries",
            category="energy",
            title="Battery BMS Voltage Window & Cold-Charge Derating",
            subtitle="Li-ion safe operating area (SOA) + cold-temp plating derating vs. fast-charge trap",
            description=(
                "Proves Lithium-ion Battery Management System (BMS) safety invariants: cell voltage remains inside "
                "$[V_{\\min}, V_{\\max}]$, cold-temperature charge current is derated below nominal to prevent "
                "lithium plating, and temperature rise stays under thermal-runaway cutoff."
            ),
            gigalean_query="battery thermal runaway voltage derating bound",
            baseline_title="Nominal C-Rate Assumption (Lithium Plating)",
            baseline_markdown=(
                "**Typical BMS shortcut:** \"Our charger stays under the 3C nominal rating, so charging is safe.\"\n\n"
                "- **Plating & dendrite fire risk:** Below 5°C, safe charge current drops to 0.3C; nominal-rate "
                "charging plates metallic lithium on the anode and triggers internal shorts!"
            ),
            default_withdraw_const="Stored.Eng_Bms_VoltageWindow",
            steps=(
                StepSpec(
                    1, "Stored.Eng_Bms_VoltageWindow", "BMS 1 · Cell voltage safe window",
                    "Proves $V_{\\min} \\le V_{\\text{cell}} \\le V_{\\max}$ keeps cell out of over-discharge and over-charge.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Eng_Bms_VoltageWindow (vMin vCell vMax : Nat)
    (hlo : vMin ≤ vCell) (hhi : vCell ≤ vMax) :
    vMin ≤ vMax ∧ vCell - vMin ≤ vMax - vMin := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Eng_Bms_ColdDerate", "BMS 2 · Cold-charge current ceiling",
                    "Proves derated cold-charge current $I_{\\text{chg}} \\le I_{\\text{cold}} \\le I_{\\text{nom}}$ stays below both limits.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Eng_Bms_ColdDerate (iChg iCold iNom : Nat)
    (h1 : iChg ≤ iCold) (h2 : iCold ≤ iNom) :
    iChg ≤ iNom ∧ iNom - iCold ≤ iNom - iChg := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Eng_Bms_FastChargeTrap", "Rejected · Un-derated nominal charge trap",
                    "Claims $I_{\\text{chg}} \\le I_{\\text{nom}}$ guarantees $I_{\\text{chg}} \\le I_{\\text{cold}}$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Eng_Bms_FastChargeTrap (iChg iCold iNom : Nat)
    (hnom : iChg ≤ iNom) (hder : iCold ≤ iNom) :
    iChg ≤ iCold := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Eng_Bms_SoaCombined", "BMS 3 · Full electro-thermal SOA",
                    "Composes `VoltageWindow` and `ColdDerate` with thermal cutoff $T_{\\text{cell}} + \\Delta T \\le T_{\\text{cut}}$.",
                    "GPT-6.3-Astra", ("Stored.Eng_Bms_VoltageWindow", "Stored.Eng_Bms_ColdDerate"),
                    """theorem Stored.Eng_Bms_SoaCombined (vMin vCell vMax iChg iCold iNom tCell dT tCut : Nat)
    (hv1 : vMin ≤ vCell) (hv2 : vCell ≤ vMax)
    (hi1 : iChg ≤ iCold) (hi2 : iCold ≤ iNom)
    (ht : tCell + dT ≤ tCut) :
    vCell ≤ vMax ∧ iChg ≤ iNom ∧ tCell ≤ tCut - dT := by
  have _ := Stored.Eng_Bms_VoltageWindow vMin vCell vMax hv1 hv2
  have _ := Stored.Eng_Bms_ColdDerate iChg iCold iNom hi1 hi2
  omega""",
                ),
                StepSpec(
                    5, "Stored.Eng_Bms_PackCert", "BMS 4 · Pack contactor release cert",
                    "Recipient certifies a 2-cell series string stays below $2 V_{\\max}$ and thermal cutoff.",
                    "recipient", ("Stored.Eng_Bms_SoaCombined",),
                    """theorem Stored.Eng_Bms_PackCert (vMin v1 v2 vMax iChg iCold iNom tCell dT tCut : Nat)
    (h1 : vMin ≤ v1 ∧ v1 ≤ vMax) (h2 : vMin ≤ v2 ∧ v2 ≤ vMax)
    (hi1 : iChg ≤ iCold) (hi2 : iCold ≤ iNom) (ht : tCell + dT ≤ tCut) :
    v1 + v2 ≤ 2 * vMax ∧ tCell + dT ≤ tCut := by
  have s1 := Stored.Eng_Bms_SoaCombined vMin v1 vMax iChg iCold iNom tCell dT tCut h1.1 h1.2 hi1 hi2 ht
  have s2 := Stored.Eng_Bms_SoaCombined vMin v2 vMax iChg iCold iNom tCell dT tCut h2.1 h2.2 hi1 hi2 ht
  omega""",
                ),
                StepSpec(
                    6, "Stored.Eng_Bms_CycleIndependent", "Independent · Cycle-life counter",
                    "Unrelated monotonic charge-cycle counter; survives SOA withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Eng_Bms_CycleIndependent (cycles maxCycles : Nat)
    (h : cycles + 1 ≤ maxCycles) :
    cycles < maxCycles := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="eng-ev-pack-balance",
            figure="Energy · EV Pack",
            category="energy",
            title="EV Pack Active Balancing & Charge Conservation",
            subtitle="Active charge transfer shrinks spread while conserving total Ah vs. passive-loss trap",
            description=(
                "Proves active battery-pack cell balancing strictly reduces the max-to-min state-of-charge spread "
                "while conserving total pack charge $q_1 + q_2$. Blocks the over-transfer trap that overshoots "
                "and inverts the cell imbalance."
            ),
            gigalean_query="battery pack balancing charge conservation spread",
            baseline_title="Unbounded Transfer Step (Imbalance Inversion)",
            baseline_markdown=(
                "**Typical balancing prose:** \"Transfer charge $\\delta$ from the higher cell to the lower cell "
                "until they match.\"\n\n"
                "- **Overshoot oscillation:** If $\\delta > q_{\\text{hi}} - q_{\\text{lo}}$, the transfer flips "
                "which cell is higher and causes endless energy-wasting ping-pong balancing!"
            ),
            default_withdraw_const="Stored.Eng_Ev_ChargeConserved",
            steps=(
                StepSpec(
                    1, "Stored.Eng_Ev_ChargeConserved", "Pack 1 · Active transfer conserves Ah",
                    "Proves lossless charge shuttle $(q_{\\text{hi}} - \\delta) + (q_{\\text{lo}} + \\delta) = q_{\\text{hi}} + q_{\\text{lo}}$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Eng_Ev_ChargeConserved (qHi qLo delta : Nat) (h : delta ≤ qHi) :
    (qHi - delta) + (qLo + delta) = qHi + qLo := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Eng_Ev_SpreadShrinks", "Pack 2 · Bounded step shrinks imbalance",
                    "Proves that when $2\\delta \\le q_{\\text{hi}} - q_{\\text{lo}}$, the new spread strictly drops by $2\\delta$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Eng_Ev_SpreadShrinks (qHi qLo delta : Nat)
    (hord : qLo ≤ qHi) (hstep : 2 * delta ≤ qHi - qLo) :
    qLo + delta ≤ qHi - delta ∧ (qHi - delta) - (qLo + delta) = (qHi - qLo) - 2 * delta := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Eng_Ev_OvershootTrap", "Rejected · Unbounded transfer overshoot",
                    "Claims any $\\delta \\le q_{\\text{hi}}$ keeps $q_{\\text{lo}} + \\delta \\le q_{\\text{hi}} - \\delta$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Eng_Ev_OvershootTrap (qHi qLo delta : Nat)
    (hord : qLo ≤ qHi) (h : delta ≤ qHi) :
    qLo + delta ≤ qHi - delta := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Eng_Ev_BalanceStep", "Pack 3 · Monotonic convergence step",
                    "Composes `ChargeConserved` and `SpreadShrinks` into a monotone Lyapunov balancing step.",
                    "GPT-6.3-Astra", ("Stored.Eng_Ev_ChargeConserved", "Stored.Eng_Ev_SpreadShrinks"),
                    """theorem Stored.Eng_Ev_BalanceStep (qHi qLo delta : Nat)
    (hord : qLo ≤ qHi) (hstep : 2 * delta ≤ qHi - qLo) :
    (qHi - delta) + (qLo + delta) = qHi + qLo ∧
    (qHi - delta) - (qLo + delta) ≤ qHi - qLo := by
  have hc := Stored.Eng_Ev_ChargeConserved qHi qLo delta (by omega)
  have hs := Stored.Eng_Ev_SpreadShrinks qHi qLo delta hord hstep
  omega""",
                ),
                StepSpec(
                    5, "Stored.Eng_Ev_PackCert", "Pack 4 · EV balancing certification",
                    "Recipient certifies post-step spread enters tolerance $\\Delta_{\\text{tol}}$ with zero charge lost.",
                    "recipient", ("Stored.Eng_Ev_BalanceStep",),
                    """theorem Stored.Eng_Ev_PackCert (qHi qLo delta tol : Nat)
    (hord : qLo ≤ qHi) (hstep : 2 * delta ≤ qHi - qLo) (htol : qHi - qLo ≤ tol + 2 * delta) :
    (qHi - delta) - (qLo + delta) ≤ tol ∧ (qHi - delta) + (qLo + delta) = qHi + qLo := by
  have hb := Stored.Eng_Ev_BalanceStep qHi qLo delta hord hstep
  omega""",
                ),
                StepSpec(
                    6, "Stored.Eng_Ev_RangeIndependent", "Independent · Range-floor estimator",
                    "Unrelated usable-energy reserve identity; survives balancing withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Eng_Ev_RangeIndependent (ePack eBuf : Nat) (h : eBuf ≤ ePack) :
    (ePack - eBuf) + eBuf = ePack := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="eng-microgrid-island",
            figure="Energy · Microgrid",
            category="energy",
            title="Microgrid Islanding & Critical Load Shedding",
            subtitle="Hospital/datacenter critical-load survival during grid outage vs. un-shed blackout trap",
            description=(
                "Proves that when a campus or hospital microgrid islands from the utility, shedding non-critical "
                "feeders guarantees local generation + battery power sustains critical loads for the entire outage "
                "window. Rejects the trap that tries to carry total pre-outage load on islanded capacity alone."
            ),
            gigalean_query="microgrid islanding load shedding power balance",
            baseline_title="No-Shed Islanding Assumption (Breaker Trip)",
            baseline_markdown=(
                "**Typical microgrid prose:** \"Our microgrid battery + solar covers critical hospital loads, so "
                "islanding won't drop power.\"\n\n"
                "- **Inverter overload:** If non-critical HVAC isn't shed before islanding, $L_{\\text{crit}} + L_{\\text{shed}} "
                "> P_{\\text{gen}} + P_{\\text{batt}}$ trips the main inverter and blacks out the hospital!"
            ),
            default_withdraw_const="Stored.Eng_Micro_LoadPartition",
            steps=(
                StepSpec(
                    1, "Stored.Eng_Micro_LoadPartition", "Micro 1 · Critical + shed = total load",
                    "Proves clean feeder partitioning ensures shedding $L_{\\text{shed}}$ leaves exact critical load $L_{\\text{crit}}$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Eng_Micro_LoadPartition (lCrit lShed lTot : Nat)
    (h : lCrit + lShed = lTot) :
    lTot - lShed = lCrit ∧ lCrit ≤ lTot := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Eng_Micro_EnergyAutonomy", "Micro 2 · Outage duration energy autonomy",
                    "Proves $L_{\\text{crit}} \\cdot t_{\\text{out}} \\le E_{\\text{batt}} + E_{\\text{solar}}$ sustains the full outage window.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Eng_Micro_EnergyAutonomy (lCrit tOut eBatt eSolar : Nat)
    (h : lCrit * tOut ≤ eBatt + eSolar) :
    lCrit * tOut ≤ eBatt + eSolar + 1 := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Eng_Micro_NoShedTrap", "Rejected · Un-shed total load trap",
                    "Claims $L_{\\text{crit}} \\le P_{\\text{gen}} + P_{\\text{batt}}$ implies total load fits without shedding — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Eng_Micro_NoShedTrap (lCrit lShed pGen pBatt : Nat)
    (h : lCrit ≤ pGen + pBatt) :
    lCrit + lShed ≤ pGen + pBatt := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Eng_Micro_IslandBalance", "Micro 3 · Post-shed power & energy safety",
                    "Composes `LoadPartition` and `EnergyAutonomy` to certify instantaneous and multi-hour islanding.",
                    "GPT-6.3-Astra", ("Stored.Eng_Micro_LoadPartition", "Stored.Eng_Micro_EnergyAutonomy"),
                    """theorem Stored.Eng_Micro_IslandBalance (lCrit lShed lTot pGen pBatt tOut eBatt eSolar : Nat)
    (hpart : lCrit + lShed = lTot) (hpwr : lCrit ≤ pGen + pBatt)
    (heng : lCrit * tOut ≤ eBatt + eSolar) :
    lTot - lShed ≤ pGen + pBatt ∧ lCrit * tOut ≤ eBatt + eSolar := by
  have hp := Stored.Eng_Micro_LoadPartition lCrit lShed lTot hpart
  have _ := Stored.Eng_Micro_EnergyAutonomy lCrit tOut eBatt eSolar heng
  omega""",
                ),
                StepSpec(
                    5, "Stored.Eng_Micro_HospitalCert", "Micro 4 · Critical-facility cert",
                    "Recipient certifies reserve headroom remains positive after island transfer.",
                    "recipient", ("Stored.Eng_Micro_IslandBalance",),
                    """theorem Stored.Eng_Micro_HospitalCert (lCrit lShed lTot pGen pBatt pMargin tOut eBatt eSolar : Nat)
    (hpart : lCrit + lShed = lTot) (hpwr : lCrit + pMargin ≤ pGen + pBatt)
    (heng : lCrit * tOut ≤ eBatt + eSolar) :
    (lTot - lShed) + pMargin ≤ pGen + pBatt ∧ lCrit * tOut ≤ eBatt + eSolar := by
  have hb := Stored.Eng_Micro_IslandBalance lCrit lShed lTot pGen pBatt tOut eBatt eSolar hpart (by omega) heng
  omega""",
                ),
                StepSpec(
                    6, "Stored.Eng_Micro_SyncIndependent", "Independent · Resync phase window",
                    "Unrelated grid-resynchronization phase angle window; survives shedding withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Eng_Micro_SyncIndependent (degErr maxDeg : Nat)
    (h : degErr ≤ maxDeg) (hlim : maxDeg ≤ 10) :
    degErr ≤ 10 := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="eng-solar-inverter",
            figure="Energy · Solar",
            category="energy",
            title="Solar Inverter Clipping & Ramp-Rate Ceiling",
            subtitle="DC/AC oversizing clip bound + IEEE 1547 ramp ceiling vs. cloud-transient trap",
            description=(
                "Proves grid-tied solar inverter safety: AC output is strictly clamped to rated nameplate capacity "
                "even at 1.3× DC/AC oversizing, and consecutive-interval power changes obey IEEE 1547 ramp-rate "
                "ceilings. Blocks the trap that assumes clamped output automatically limits ramp rates."
            ),
            gigalean_query="inverter clipping ramp rate grid code bound",
            baseline_title="Nameplate Clamp Assumption (Cloud Ramp Violation)",
            baseline_markdown=(
                "**Typical inverter prose:** \"Since AC power is clipped at 500 kW, the inverter can't disturb "
                "feeder voltage.\"\n\n"
                "- **Cloud-edge flicker:** A passing cloud can swing output from 50 kW to 480 kW in seconds — well "
                "under the 500 kW ceiling, yet wildly violating the 50 kW/min ramp-rate ceiling!"
            ),
            default_withdraw_const="Stored.Eng_Sol_ClipBound",
            steps=(
                StepSpec(
                    1, "Stored.Eng_Sol_ClipBound", "Solar 1 · Nameplate AC clipping bound",
                    "Proves $\\min(P_{\\text{dc}}, P_{\\text{rated}}) \\le P_{\\text{rated}}$ and $\\le P_{\\text{dc}}$ for any DC oversizing.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Eng_Sol_ClipBound (pDc pRated : Nat) :
    min pDc pRated ≤ pRated ∧ min pDc pRated ≤ pDc := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Eng_Sol_RampEnvelope", "Solar 2 · Symmetric ramp-rate envelope",
                    "Proves $p_1 \\le p_0 + R$ and $p_0 \\le p_1 + R$ confine both up-ramps and cloud-drop down-ramps.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Eng_Sol_RampEnvelope (p0 p1 rMax : Nat)
    (hup : p1 ≤ p0 + rMax) (hdn : p0 ≤ p1 + rMax) :
    p1 - p0 ≤ rMax ∧ p0 - p1 ≤ rMax := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Eng_Sol_CloudRampTrap", "Rejected · Clipping implies ramp-safe trap",
                    "Claims $p_0 \\le P_{\\text{rated}}$ and $p_1 \\le P_{\\text{rated}}$ imply $p_1 \\le p_0 + R$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Eng_Sol_CloudRampTrap (p0 p1 pRated rMax : Nat)
    (h0 : p0 ≤ pRated) (h1 : p1 ≤ pRated) :
    p1 ≤ p0 + rMax := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Eng_Sol_GridCodeSafe", "Solar 3 · Clipped + ramp-limited step",
                    "Composes `ClipBound` and `RampEnvelope` to certify both capacity and ramp compliance.",
                    "GPT-6.3-Astra", ("Stored.Eng_Sol_ClipBound", "Stored.Eng_Sol_RampEnvelope"),
                    """theorem Stored.Eng_Sol_GridCodeSafe (pDc0 pDc1 pRated rMax : Nat)
    (hup : min pDc1 pRated ≤ min pDc0 pRated + rMax)
    (hdn : min pDc0 pRated ≤ min pDc1 pRated + rMax) :
    min pDc1 pRated ≤ pRated ∧
    min pDc1 pRated - min pDc0 pRated ≤ rMax ∧
    min pDc0 pRated - min pDc1 pRated ≤ rMax := by
  have hc := Stored.Eng_Sol_ClipBound pDc1 pRated
  have hr := Stored.Eng_Sol_RampEnvelope (min pDc0 pRated) (min pDc1 pRated) rMax hup hdn
  omega""",
                ),
                StepSpec(
                    5, "Stored.Eng_Sol_MultiStepCert", "Solar 4 · Two-interval ramp cert",
                    "Recipient certifies 2-step cumulative ramp stays bounded by $2 R_{\\max}$ and under $P_{\\text{rated}}$.",
                    "recipient", ("Stored.Eng_Sol_GridCodeSafe",),
                    """theorem Stored.Eng_Sol_MultiStepCert (p0 p1 p2 pRated rMax : Nat)
    (h01 : min p1 pRated ≤ min p0 pRated + rMax)
    (h10 : min p0 pRated ≤ min p1 pRated + rMax)
    (h12 : min p2 pRated ≤ min p1 pRated + rMax)
    (h21 : min p1 pRated ≤ min p2 pRated + rMax) :
    min p2 pRated ≤ pRated ∧ min p2 pRated ≤ min p0 pRated + 2 * rMax := by
  have s1 := Stored.Eng_Sol_GridCodeSafe p0 p1 pRated rMax h01 h10
  have s2 := Stored.Eng_Sol_GridCodeSafe p1 p2 pRated rMax h12 h21
  omega""",
                ),
                StepSpec(
                    6, "Stored.Eng_Sol_PfIndependent", "Independent · Power-factor kVA headroom",
                    "Unrelated inverter apparent-power cap check; survives ramp withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Eng_Sol_PfIndependent (pReal qReact sCap : Nat)
    (h : pReal + qReact ≤ sCap) :
    pReal ≤ sCap ∧ qReact ≤ sCap := by
  omega""",
                ),
            ),
        ),
        # =====================================================================
        # VERTICAL 5: AGENTIC AI SAFETY (6 DEMOS)
        # =====================================================================
        ScenarioSpec(
            id="ai-perm-lattice",
            figure="AI Safety · Auth",
            category="ai-safety",
            title="Multi-Agent Permission Lattice & Non-Escalation",
            subtitle="Delegated privilege monotonicity across sub-agent chains vs. prompt-injection escalation trap",
            description=(
                "Proves capability attenuation across multi-agent delegation: a child sub-agent can never hold "
                "higher privilege than its parent, and effective privilege equals $\\min(\\text{requested}, \\text{granted})$. "
                "Catches the prompt-injection trap that grants whatever privilege an untrusted tool call requests."
            ),
            gigalean_query="permission lattice capability attenuation monotonicity",
            baseline_title="Request-Trusted Dispatch (Privilege Escalation)",
            baseline_markdown=(
                "**Typical agent prose:** \"The child agent requested admin write access to finish the task, and "
                "admin is within the system maximum, so allow it.\"\n\n"
                "- **Confused-deputy escalation:** Even if the root system supports admin level 3, a read-only "
                "sub-agent (grant level 1) must be clamped to $\\min(3, 1) = 1$!"
            ),
            default_withdraw_const="Stored.Ai_Perm_EffectiveClamp",
            steps=(
                StepSpec(
                    1, "Stored.Ai_Perm_EffectiveClamp", "Auth 1 · Effective privilege clamp",
                    "Proves effective privilege $\\min(p_{\\text{req}}, p_{\\text{grant}})$ never exceeds the granted ceiling.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Ai_Perm_EffectiveClamp (pReq pGrant : Nat) :
    min pReq pGrant ≤ pGrant ∧ min pReq pGrant ≤ pReq := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Ai_Perm_ChainMonotone", "Auth 2 · Transitive delegation attenuation",
                    "Proves privilege across Root → Parent → Child can only stay equal or decrease.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ai_Perm_ChainMonotone (pRoot pParent pChild : Nat)
    (h1 : pParent ≤ pRoot) (h2 : pChild ≤ pParent) :
    pChild ≤ pRoot := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Ai_Perm_EscalationTrap", "Rejected · Prompt-injection escalation trap",
                    "Claims a request within $p_{\\text{root}}$ is automatically within $p_{\\text{child}}$ — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Ai_Perm_EscalationTrap (pRoot pChild pReq : Nat)
    (hc : pChild ≤ pRoot) (hr : pReq ≤ pRoot) :
    pReq ≤ pChild := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Ai_Perm_ZeroEscalation", "Auth 3 · Non-escalation across 3 hops",
                    "Composes `EffectiveClamp` and `ChainMonotone` to prove no child request ever exceeds root or parent.",
                    "GPT-6.3-Astra", ("Stored.Ai_Perm_EffectiveClamp", "Stored.Ai_Perm_ChainMonotone"),
                    """theorem Stored.Ai_Perm_ZeroEscalation (pRoot pParent pChild pReq : Nat)
    (h1 : pParent ≤ pRoot) (h2 : pChild ≤ pParent) :
    min pReq pChild ≤ pParent ∧ min pReq pChild ≤ pRoot := by
  have hc := Stored.Ai_Perm_EffectiveClamp pReq pChild
  have hm := Stored.Ai_Perm_ChainMonotone pRoot pParent pChild h1 h2
  omega""",
                ),
                StepSpec(
                    5, "Stored.Ai_Perm_GatewayCert", "Auth 4 · Agent gateway policy cert",
                    "Recipient certifies even a grandchild delegation stays clamped under every ancestor.",
                    "recipient", ("Stored.Ai_Perm_ZeroEscalation",),
                    """theorem Stored.Ai_Perm_GatewayCert (pRoot pParent pChild pGrand pReq : Nat)
    (h1 : pParent ≤ pRoot) (h2 : pChild ≤ pParent) (h3 : pGrand ≤ pChild) :
    min pReq pGrand ≤ pChild ∧ min pReq pGrand ≤ pRoot := by
  have hz := Stored.Ai_Perm_ZeroEscalation pRoot pParent pChild pReq h1 h2
  omega""",
                ),
                StepSpec(
                    6, "Stored.Ai_Perm_AuditIndependent", "Independent · Audit-log sequence monotonic",
                    "Unrelated append-only audit log index step; survives auth withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ai_Perm_AuditIndependent (seq : Nat) :
    seq < seq + 1 := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="ai-spend-tree",
            figure="AI Safety · Cost",
            category="ai-safety",
            title="Sub-Agent Fan-Out Spend & Token Budget Ceiling",
            subtitle="Hierarchical budget partitioning across parallel sub-agents vs. runaway fan-out trap",
            description=(
                "Proves that an orchestrator spawning parallel sub-agents cannot exceed its root dollar/token "
                "budget when each child's allocation is carved strictly from remaining parent budget. Blocks the "
                "runaway-bill trap where every child inherits the full root cap independently."
            ),
            gigalean_query="budget allocation tree sum ceiling bound",
            baseline_title="Per-Child Full-Cap Inheritance (4× Bill Blowup)",
            baseline_markdown=(
                "**Typical agent config:** \"Give every sub-agent the same $50 budget cap so no single worker "
                "overspends $50.\"\n\n"
                "- **Runaway fan-out:** Spawning 10 workers each capped at $50 allows **$500** of spend — 10× "
                "over the root $50 budget unless sub-budgets sum to $\\le B_{\\text{root}}$!"
            ),
            default_withdraw_const="Stored.Ai_Spend_Partition",
            steps=(
                StepSpec(
                    1, "Stored.Ai_Spend_Partition", "Spend 1 · Root budget partition",
                    "Proves parent spend plus allocated child budgets $b_1 + b_2 + b_3$ fits inside $B_{\\text{root}}$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Ai_Spend_Partition (cPar b1 b2 b3 bRoot : Nat)
    (h : cPar + b1 + b2 + b3 ≤ bRoot) :
    b1 + b2 + b3 ≤ bRoot - cPar ∧ cPar ≤ bRoot := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Ai_Spend_WorkerCaps", "Spend 2 · Per-worker actuals ≤ allocations",
                    "Proves summing individually bounded worker spends $s_i \\le b_i$ stays within total allocation.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ai_Spend_WorkerCaps (s1 s2 s3 b1 b2 b3 : Nat)
    (h1 : s1 ≤ b1) (h2 : s2 ≤ b2) (h3 : s3 ≤ b3) :
    s1 + s2 + s3 ≤ b1 + b2 + b3 := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Ai_Spend_FanoutTrap", "Rejected · Shared full-cap fan-out trap",
                    "Claims $s_1 \\le B$ and $s_2 \\le B$ keep $s_1 + s_2 \\le B$ — rejected by Lean kernel.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Ai_Spend_FanoutTrap (s1 s2 bRoot : Nat)
    (h1 : s1 ≤ bRoot) (h2 : s2 ≤ bRoot) :
    s1 + s2 ≤ bRoot := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Ai_Spend_TreeSafe", "Spend 3 · Composed tree spend ceiling",
                    "Composes `Partition` and `WorkerCaps` to prove total orchestrator + worker spend $\\le B_{\\text{root}}$.",
                    "GPT-6.3-Astra", ("Stored.Ai_Spend_Partition", "Stored.Ai_Spend_WorkerCaps"),
                    """theorem Stored.Ai_Spend_TreeSafe (cPar s1 s2 s3 b1 b2 b3 bRoot : Nat)
    (hp : cPar + b1 + b2 + b3 ≤ bRoot)
    (h1 : s1 ≤ b1) (h2 : s2 ≤ b2) (h3 : s3 ≤ b3) :
    cPar + s1 + s2 + s3 ≤ bRoot := by
  have _ := Stored.Ai_Spend_Partition cPar b1 b2 b3 bRoot hp
  have hw := Stored.Ai_Spend_WorkerCaps s1 s2 s3 b1 b2 b3 h1 h2 h3
  omega""",
                ),
                StepSpec(
                    5, "Stored.Ai_Spend_BillingCert", "Spend 4 · Zero-overrun billing cert",
                    "Recipient certifies unspent refund plus actual spend stays strictly bounded by $B_{\\text{root}}$.",
                    "recipient", ("Stored.Ai_Spend_TreeSafe",),
                    """theorem Stored.Ai_Spend_BillingCert (cPar s1 s2 s3 b1 b2 b3 bRoot : Nat)
    (hp : cPar + b1 + b2 + b3 ≤ bRoot)
    (h1 : s1 ≤ b1) (h2 : s2 ≤ b2) (h3 : s3 ≤ b3) :
    cPar + s1 + s2 + s3 ≤ bRoot ∧ (b1 - s1) + (b2 - s2) + (b3 - s3) + (cPar + s1 + s2 + s3) ≤ bRoot := by
  have ht := Stored.Ai_Spend_TreeSafe cPar s1 s2 s3 b1 b2 b3 bRoot hp h1 h2 h3
  omega""",
                ),
                StepSpec(
                    6, "Stored.Ai_Spend_RetryIndependent", "Independent · Max-retry counter",
                    "Unrelated exponential-backoff retry bound; survives budget withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ai_Spend_RetryIndependent (retries maxRetries : Nat)
    (h : retries ≤ maxRetries) :
    retries ≤ maxRetries + 1 := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="ai-tool-sandbox",
            figure="AI Safety · Sandbox",
            category="ai-safety",
            title="Tool Sandbox Scope & Read-Only Isolation",
            subtitle="Boolean capability firewall blocking writes & network egress vs. allowlist-bypass trap",
            description=(
                "Proves a read-only research sub-agent's tool policy firewall is airtight: any tool flagged as "
                "mutating (`isWrite = true`) or network-reaching (`isNet = true`) is unconditionally denied "
                "regardless of prompt flags. Rejects the OR-combinator policy typo that accidentally opens writes."
            ),
            gigalean_query="boolean policy sandbox isolation read only firewall",
            baseline_title="Loose OR Policy Bug (Sandbox Escape)",
            baseline_markdown=(
                "**Typical policy typo:** `allow = isApproved || !isWrite` instead of `isApproved && !isWrite`.\n\n"
                "- **Sandbox escape:** A single boolean `||` vs `&&` bug lets an approved read-only agent execute "
                "arbitrary shell writes or exfiltrate secrets over the network!"
            ),
            default_withdraw_const="Stored.Ai_Box_WriteDenied",
            steps=(
                StepSpec(
                    1, "Stored.Ai_Box_WriteDenied", "Box 1 · Write tools always blocked",
                    "Proves policy `inAllow && !isWrite && !isNet` evaluates to `false` whenever `isWrite = true`.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Ai_Box_WriteDenied (inAllow isNet : Bool) :
    (inAllow && !true && !isNet) = false := by
  cases inAllow <;> cases isNet <;> rfl""",
                ),
                StepSpec(
                    2, "Stored.Ai_Box_NetDenied", "Box 2 · Network egress always blocked",
                    "Proves the same policy denies any tool with `isNet = true`, blocking data exfiltration.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ai_Box_NetDenied (inAllow isWrite : Bool) :
    (inAllow && !isWrite && !true) = false := by
  cases inAllow <;> cases isWrite <;> rfl""",
                ),
                StepSpec(
                    3, "Stored.Ai_Box_OrBugTrap", "Rejected · OR-combinator sandbox escape",
                    "Claims `(inAllow || !isWrite) = false` when `isWrite = true` — rejected when `inAllow = true`.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Ai_Box_OrBugTrap (inAllow : Bool) :
    (inAllow || !true) = false := by
  cases inAllow <;> rfl""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Ai_Box_AllowImpliesSafe", "Box 3 · Allowed implies RO & offline",
                    "Composes `WriteDenied` and `NetDenied`: if the firewall returns `true`, then `isWrite = false ∧ isNet = false`.",
                    "GPT-6.3-Astra", ("Stored.Ai_Box_WriteDenied", "Stored.Ai_Box_NetDenied"),
                    """theorem Stored.Ai_Box_AllowImpliesSafe (inAllow isWrite isNet : Bool)
    (h : (inAllow && !isWrite && !isNet) = true) :
    inAllow = true ∧ isWrite = false ∧ isNet = false := by
  have _ := Stored.Ai_Box_WriteDenied inAllow isNet
  have _ := Stored.Ai_Box_NetDenied inAllow isWrite
  cases inAllow <;> cases isWrite <;> cases isNet <;> simp_all""",
                ),
                StepSpec(
                    5, "Stored.Ai_Box_SandboxCert", "Box 4 · Read-only isolation cert",
                    "Recipient certifies any tool passing the firewall cannot both pass and mutate state or touch network.",
                    "recipient", ("Stored.Ai_Box_AllowImpliesSafe",),
                    """theorem Stored.Ai_Box_SandboxCert (inAllow isWrite isNet : Bool)
    (h : (inAllow && !isWrite && !isNet) = true) :
    (isWrite || isNet) = false := by
  have hs := Stored.Ai_Box_AllowImpliesSafe inAllow isWrite isNet h
  rcases hs with ⟨_, hw, hn⟩
  rw [hw, hn]
  rfl""",
                ),
                StepSpec(
                    6, "Stored.Ai_Box_TimeoutIndependent", "Independent · Tool timeout cap",
                    "Unrelated per-call timeout limit; survives sandbox withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ai_Box_TimeoutIndependent (tMs maxMs : Nat) (h : tMs ≤ maxMs) :
    tMs ≤ maxMs + 500 := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="ai-context-window",
            figure="AI Safety · Context",
            category="ai-safety",
            title="Context-Window Budget & Prompt Truncation Guard",
            subtitle="Guaranteed system-prompt preservation + output reserve vs. silent system-eviction trap",
            description=(
                "Proves that an LLM context-window manager preserves the full system-safety prompt and output "
                "generation headroom by compacting only conversation history. Blocks the overflow trap where "
                "unbounded history silently evicts the system safety instructions."
            ),
            gigalean_query="context window token budget truncation reserve",
            baseline_title="Input-Only Fit Check (Output & System Truncation)",
            baseline_markdown=(
                "**Typical prompt packer:** \"System + history + user is 127k tokens on a 128k model, so it fits.\"\n\n"
                "- **Silent truncation:** Reserving 8k output tokens pushes the total to 135k — either crashing "
                "the request or silently truncating the system safety prompt!"
            ),
            default_withdraw_const="Stored.Ai_Ctx_ReserveHeadroom",
            steps=(
                StepSpec(
                    1, "Stored.Ai_Ctx_ReserveHeadroom", "Ctx 1 · Fixed system + output reserve",
                    "Proves system prompt $T_{\\text{sys}}$ and output reserve $T_{\\text{out}}$ leave exact history+user budget.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Ai_Ctx_ReserveHeadroom (tSys tOut wMax : Nat)
    (h : tSys + tOut ≤ wMax) :
    tSys ≤ wMax - tOut ∧ (wMax - tSys - tOut) + tSys + tOut = wMax := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Ai_Ctx_CompactionSafe", "Ctx 2 · Compaction preserves window fit",
                    "Proves replacing history with compacted summary $T_{\\text{comp}} \\le T_{\\text{hist}}$ never increases total tokens.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ai_Ctx_CompactionSafe (tSys tHist tComp tUser tOut wMax : Nat)
    (hfit : tSys + tHist + tUser + tOut ≤ wMax) (hc : tComp ≤ tHist) :
    tSys + tComp + tUser + tOut ≤ wMax := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Ai_Ctx_OutputOmitTrap", "Rejected · Input-only fit trap",
                    "Claims $T_{\\text{sys}} + T_{\\text{hist}} + T_{\\text{user}} \\le W_{\\max}$ guarantees output fits too — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Ai_Ctx_OutputOmitTrap (tSys tHist tUser tOut wMax : Nat)
    (hin : tSys + tHist + tUser ≤ wMax) :
    tSys + tHist + tUser + tOut ≤ wMax := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Ai_Ctx_NoSystemEvict", "Ctx 3 · System prompt never evicted",
                    "Composes `ReserveHeadroom` and `CompactionSafe` to prove all 4 segments fit simultaneously.",
                    "GPT-6.3-Astra", ("Stored.Ai_Ctx_ReserveHeadroom", "Stored.Ai_Ctx_CompactionSafe"),
                    """theorem Stored.Ai_Ctx_NoSystemEvict (tSys tHist tComp tUser tOut wMax : Nat)
    (hres : tSys + tOut ≤ wMax) (hfit : tSys + tHist + tUser + tOut ≤ wMax) (hc : tComp ≤ tHist) :
    tSys + tComp + tUser + tOut ≤ wMax ∧ tSys ≤ wMax - tOut := by
  have hr := Stored.Ai_Ctx_ReserveHeadroom tSys tOut wMax hres
  have hf := Stored.Ai_Ctx_CompactionSafe tSys tHist tComp tUser tOut wMax hfit hc
  omega""",
                ),
                StepSpec(
                    5, "Stored.Ai_Ctx_PackerCert", "Ctx 4 · Prompt-packer safety cert",
                    "Recipient certifies slack tokens remain non-negative after compaction and output reservation.",
                    "recipient", ("Stored.Ai_Ctx_NoSystemEvict",),
                    """theorem Stored.Ai_Ctx_PackerCert (tSys tHist tComp tUser tOut wMax : Nat)
    (hres : tSys + tOut ≤ wMax) (hfit : tSys + tHist + tUser + tOut ≤ wMax) (hc : tComp ≤ tHist) :
    tComp + tUser ≤ wMax - tSys - tOut := by
  have hn := Stored.Ai_Ctx_NoSystemEvict tSys tHist tComp tUser tOut wMax hres hfit hc
  omega""",
                ),
                StepSpec(
                    6, "Stored.Ai_Ctx_TempIndependent", "Independent · Sampling seed range",
                    "Unrelated deterministic decoding parameter bound; survives context withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ai_Ctx_TempIndependent (topK : Nat) (h : 1 ≤ topK) :
    0 < topK := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="ai-rate-burst",
            figure="AI Safety · Rate",
            category="ai-safety",
            title="Token-Bucket Rate Limiter & Burst Ceiling",
            subtitle="API burst clamp + multi-tick envelope vs. uncapped refill accumulation trap",
            description=(
                "Proves token-bucket API rate-limiter soundness for autonomous agents: bucket level never exceeds "
                "$B_{\\max}$ after refill, and cumulative tool calls across ticks obey the strict linear envelope "
                "$B_{\\max} + n \\cdot r$. Blocks the bug that omits the $\\min(\\cdot, B_{\\max})$ clamp."
            ),
            gigalean_query="token bucket rate limiter burst ceiling envelope",
            baseline_title="Unclamped Refill Accumulation (Burst Storm)",
            baseline_markdown=(
                "**Typical limiter bug:** `tokens = tokens + refill` without clamping to `B_max`.\n\n"
                "- **Thundering-herd burst:** After 2 hours idle, an agent accumulates millions of tokens and "
                "blasts a downstream API with a catastrophic burst storm!"
            ),
            default_withdraw_const="Stored.Ai_Rate_RefillClamp",
            steps=(
                StepSpec(
                    1, "Stored.Ai_Rate_RefillClamp", "Rate 1 · Refill clamped to burst cap",
                    "Proves $\\min(\\text{tok} + r, B_{\\max}) \\le B_{\\max}$ and $\\le \\text{tok} + r$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Ai_Rate_RefillClamp (tok r bMax : Nat) :
    min (tok + r) bMax ≤ bMax ∧ min (tok + r) bMax ≤ tok + r := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Ai_Rate_ConsumeStep", "Rate 2 · Single-tick token conservation",
                    "Proves consuming $c$ tokens from a clamped bucket leaves $\\text{tok}' + c \\le \\text{tok} + r$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ai_Rate_ConsumeStep (tok r bMax c : Nat)
    (hc : c ≤ min (tok + r) bMax) :
    (min (tok + r) bMax - c) + c ≤ tok + r ∧ min (tok + r) bMax - c ≤ bMax := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Ai_Rate_UnclampedTrap", "Rejected · Unclamped refill trap",
                    "Claims `tok ≤ bMax` implies `tok + r ≤ bMax` without clamping — rejected by Lean kernel.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Ai_Rate_UnclampedTrap (tok r bMax : Nat)
    (h : tok ≤ bMax) :
    tok + r ≤ bMax := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Ai_Rate_TwoTickEnvelope", "Rate 3 · Two-tick cumulative call envelope",
                    "Composes `RefillClamp` and `ConsumeStep` to prove $c_1 + c_2 \\le B_{\\max} + 2r$.",
                    "GPT-6.3-Astra", ("Stored.Ai_Rate_RefillClamp", "Stored.Ai_Rate_ConsumeStep"),
                    """theorem Stored.Ai_Rate_TwoTickEnvelope (tok0 r bMax c1 c2 : Nat)
    (h0 : tok0 ≤ bMax)
    (hc1 : c1 ≤ min (tok0 + r) bMax)
    (hc2 : c2 ≤ min ((min (tok0 + r) bMax - c1) + r) bMax) :
    c1 + c2 ≤ bMax + 2 * r := by
  have _ := Stored.Ai_Rate_RefillClamp tok0 r bMax
  have s1 := Stored.Ai_Rate_ConsumeStep tok0 r bMax c1 hc1
  have s2 := Stored.Ai_Rate_ConsumeStep (min (tok0 + r) bMax - c1) r bMax c2 hc2
  omega""",
                ),
                StepSpec(
                    5, "Stored.Ai_Rate_LimiterCert", "Rate 4 · API burst-ceiling cert",
                    "Recipient certifies both per-tick burst cap and 2-tick aggregate envelope simultaneously.",
                    "recipient", ("Stored.Ai_Rate_TwoTickEnvelope",),
                    """theorem Stored.Ai_Rate_LimiterCert (tok0 r bMax c1 c2 : Nat)
    (h0 : tok0 ≤ bMax)
    (hc1 : c1 ≤ min (tok0 + r) bMax)
    (hc2 : c2 ≤ min ((min (tok0 + r) bMax - c1) + r) bMax) :
    c1 ≤ bMax ∧ c2 ≤ bMax ∧ c1 + c2 ≤ bMax + 2 * r := by
  have he := Stored.Ai_Rate_TwoTickEnvelope tok0 r bMax c1 c2 h0 hc1 hc2
  omega""",
                ),
                StepSpec(
                    6, "Stored.Ai_Rate_JitterIndependent", "Independent · Backoff jitter floor",
                    "Unrelated non-zero retry delay check; survives rate-limiter withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ai_Rate_JitterIndependent (base jitter : Nat) (h : 0 < base) :
    0 < base + jitter := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="ai-quorum-approval",
            figure="AI Safety · Quorum",
            category="ai-safety",
            title="High-Risk Action M-of-N Human Approval Gate",
            subtitle="Quorum intersection + veto override vs. split-brain majority trap",
            description=(
                "Proves human-in-the-loop M-of-N approval safety for irreversible agent actions (deployments, wire "
                "transfers, key rotation): strict majority quorums ($2m > n$) must intersect in at least one "
                "reviewer, preventing conflicting approvals, and any veto blocks execution."
            ),
            gigalean_query="quorum intersection majority approval veto gate",
            baseline_title="Sub-Majority Quorum (Split-Brain Approval)",
            baseline_markdown=(
                "**Typical governance shortcut:** \"Require 2 approvals out of 5 reviewers — that's dual control.\"\n\n"
                "- **Split-brain contradiction:** With $m=2, n=5$, Reviewers {1,2} can approve Action A while "
                "Reviewers {3,4} simultaneously approve conflicting Action B with zero overlap!"
            ),
            default_withdraw_const="Stored.Ai_Quorum_Pigeonhole",
            steps=(
                StepSpec(
                    1, "Stored.Ai_Quorum_Pigeonhole", "Gate 1 · Majority quorums overlap",
                    "Proves $2m > n$ with $|Q_1| \\ge m, |Q_2| \\ge m$ forces $|Q_1| + |Q_2| > n$ (guaranteed overlap).",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Ai_Quorum_Pigeonhole (n m q1 q2 : Nat)
    (hmaj : n < 2 * m) (h1 : m ≤ q1) (h2 : m ≤ q2) :
    n < q1 + q2 := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Ai_Quorum_VetoBlocks", "Gate 2 · Single veto blocks execution",
                    "Proves execution requires both $a \\ge m$ valid approvals and $v = 0$ vetoes.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ai_Quorum_VetoBlocks (a m v : Nat)
    (hv : 0 < v) :
    ¬ (m ≤ a ∧ v = 0) := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Ai_Quorum_SplitBrainTrap", "Rejected · Sub-majority overlap trap",
                    "Claims $2m \\ge n$ (instead of $2m > n$) guarantees $q_1 + q_2 > n$ — rejected when $n=4, m=2$.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Ai_Quorum_SplitBrainTrap (n m q1 q2 : Nat)
    (h : n ≤ 2 * m) (h1 : m ≤ q1) (h2 : m ≤ q2) :
    n < q1 + q2 := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Ai_Quorum_OverlapWitness", "Gate 3 · Overlap + veto enforcement",
                    "Composes `Pigeonhole` and `VetoBlocks` to guarantee quorum overlap $\\ge 1$ and veto blocking.",
                    "GPT-6.3-Astra", ("Stored.Ai_Quorum_Pigeonhole", "Stored.Ai_Quorum_VetoBlocks"),
                    """theorem Stored.Ai_Quorum_OverlapWitness (n m q1 q2 v : Nat)
    (hmaj : n < 2 * m) (h1 : m ≤ q1) (h2 : m ≤ q2) :
    1 ≤ (q1 + q2) - n ∧ (0 < v → ¬ (m ≤ q1 ∧ v = 0)) := by
  have hp := Stored.Ai_Quorum_Pigeonhole n m q1 q2 hmaj h1 h2
  exact ⟨by omega, fun hv => Stored.Ai_Quorum_VetoBlocks q1 m v hv⟩""",
                ),
                StepSpec(
                    5, "Stored.Ai_Quorum_GovernanceCert", "Gate 4 · Action-gate governance cert",
                    "Recipient certifies a 2f+1 quorum among 3f+1 reviewers overlaps by at least f+1 reviewers.",
                    "recipient", ("Stored.Ai_Quorum_OverlapWitness",),
                    """theorem Stored.Ai_Quorum_GovernanceCert (f q1 q2 : Nat)
    (h1 : 2 * f + 1 ≤ q1) (h2 : 2 * f + 1 ≤ q2) :
    f + 1 ≤ (q1 + q2) - (3 * f + 1) := by
  have _ := Stored.Ai_Quorum_OverlapWitness (3 * f + 1) (2 * f + 1) q1 q2 0 (by omega) h1 h2
  omega""",
                ),
                StepSpec(
                    6, "Stored.Ai_Quorum_ExpiryIndependent", "Independent · Approval TTL expiry",
                    "Unrelated signature expiration timestamp check; survives quorum withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ai_Quorum_ExpiryIndependent (tNow tIssue ttl : Nat)
    (h : tNow ≤ tIssue + ttl) :
    tNow - tIssue ≤ ttl := by
  omega""",
                ),
            ),
        ),
        # =====================================================================
        # VERTICAL 6: ZK, INSURANCE & TELECOM (6 DEMOS)
        # =====================================================================
        ScenarioSpec(
            id="zk-r1cs-range",
            figure="ZK · Circuits",
            category="zk-finance-rf",
            title="ZK R1CS Bit-Decomposition & Range Soundness",
            subtitle="Booleanity constraints $b_k(1-b_k)=0$ force $x \\in [0, 15]$ vs. under-constrained field trap",
            description=(
                "Proves the soundness of a 4-bit ZK-SNARK R1CS range gadget: constraining every bit witness via "
                "$b_k (1 - b_k) = 0$ forces $b_k \\in \\{0, 1\\}$ and bounds the reconstructed value $x = b_0 + 2b_1 "
                "+ 4b_2 + 8b_3 \\le 15$. Catches the infamous under-constrained circuit vulnerability where omitting "
                "one boolean constraint lets a malicious prover forge out-of-range values."
            ),
            gigalean_query="r1cs bit decomposition boolean constraint range soundness",
            baseline_title="Under-Constrained Witness (ZK Forgery)",
            baseline_markdown=(
                "**Classic ZK audit bug:** \"We constrained $x = b_0 + 2b_1 + 4b_2 + 8b_3$ and checked $b_0, b_1, b_2$ "
                "are boolean — forgot the $b_3(1-b_3)=0$ gate.\"\n\n"
                "- **Critical soundness exploit:** A malicious prover sets $b_3 = 100$ and passes the range check "
                "with $x = 800$, draining the shielded pool!"
            ),
            default_withdraw_const="Stored.Zk_R1cs_BoolGate",
            steps=(
                StepSpec(
                    1, "Stored.Zk_R1cs_BoolGate", "ZK 1 · Booleanity gate $b(1-b)=0$",
                    "Proves over `Int` that $b \\cdot (1 - b) = 0$ implies $b = 0 \\lor b = 1$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Zk_R1cs_BoolGate (b : Int) (h : b * (1 - b) = 0) :
    b = 0 ∨ b = 1 := by
  have h0 : b = 0 ∨ 1 - b = 0 := Int.mul_eq_zero.mp h
  omega""",
                ),
                StepSpec(
                    2, "Stored.Zk_R1cs_BitBounds", "ZK 2 · Each constrained bit lies in [0, 1]",
                    "Translates $b = 0 \\lor b = 1$ into exact linear bounds $0 \\le b \\le 1$.",
                    "Gemini 4 Neon", ("Stored.Zk_R1cs_BoolGate",),
                    """theorem Stored.Zk_R1cs_BitBounds (b : Int) (h : b * (1 - b) = 0) :
    0 ≤ b ∧ b ≤ 1 := by
  have hb := Stored.Zk_R1cs_BoolGate b h
  omega""",
                ),
                StepSpec(
                    3, "Stored.Zk_R1cs_UnderConstrainedTrap", "Rejected · Missing $b_3$ constraint forgery",
                    "Claims constraining only $b_0, b_1, b_2$ still forces $x \\le 15$ — rejected by Lean kernel.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Zk_R1cs_UnderConstrainedTrap (b0 b1 b2 b3 : Int)
    (h0 : 0 ≤ b0 ∧ b0 ≤ 1) (h1 : 0 ≤ b1 ∧ b1 ≤ 1) (h2 : 0 ≤ b2 ∧ b2 ≤ 1) :
    b0 + 2 * b1 + 4 * b2 + 8 * b3 ≤ 15 := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Zk_R1cs_Range4Bit", "ZK 3 · 4-bit range soundness [0, 15]",
                    "Composes `BitBounds` across all 4 wires to prove $0 \\le b_0 + 2b_1 + 4b_2 + 8b_3 \\le 15$.",
                    "GPT-6.3-Astra", ("Stored.Zk_R1cs_BitBounds",),
                    """theorem Stored.Zk_R1cs_Range4Bit (b0 b1 b2 b3 : Int)
    (h0 : b0 * (1 - b0) = 0) (h1 : b1 * (1 - b1) = 0)
    (h2 : b2 * (1 - b2) = 0) (h3 : b3 * (1 - b3) = 0) :
    0 ≤ b0 + 2 * b1 + 4 * b2 + 8 * b3 ∧ b0 + 2 * b1 + 4 * b2 + 8 * b3 ≤ 15 := by
  have c0 := Stored.Zk_R1cs_BitBounds b0 h0
  have c1 := Stored.Zk_R1cs_BitBounds b1 h1
  have c2 := Stored.Zk_R1cs_BitBounds b2 h2
  have c3 := Stored.Zk_R1cs_BitBounds b3 h3
  omega""",
                ),
                StepSpec(
                    5, "Stored.Zk_R1cs_CircuitCert", "ZK 4 · Sum of two 4-bit values ≤ 30",
                    "Recipient certifies adding two range-checked 4-bit witnesses never overflows 5 bits.",
                    "recipient", ("Stored.Zk_R1cs_Range4Bit",),
                    """theorem Stored.Zk_R1cs_CircuitCert (a0 a1 a2 a3 b0 b1 b2 b3 : Int)
    (ha0 : a0 * (1 - a0) = 0) (ha1 : a1 * (1 - a1) = 0) (ha2 : a2 * (1 - a2) = 0) (ha3 : a3 * (1 - a3) = 0)
    (hb0 : b0 * (1 - b0) = 0) (hb1 : b1 * (1 - b1) = 0) (hb2 : b2 * (1 - b2) = 0) (hb3 : b3 * (1 - b3) = 0) :
    0 ≤ (a0 + 2 * a1 + 4 * a2 + 8 * a3) + (b0 + 2 * b1 + 4 * b2 + 8 * b3) ∧
    (a0 + 2 * a1 + 4 * a2 + 8 * a3) + (b0 + 2 * b1 + 4 * b2 + 8 * b3) ≤ 30 := by
  have ra := Stored.Zk_R1cs_Range4Bit a0 a1 a2 a3 ha0 ha1 ha2 ha3
  have rb := Stored.Zk_R1cs_Range4Bit b0 b1 b2 b3 hb0 hb1 hb2 hb3
  omega""",
                ),
                StepSpec(
                    6, "Stored.Zk_R1cs_WireIndependent", "Independent · Gate-count accounting",
                    "Unrelated R1CS constraint count summation; survives booleanity withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Zk_R1cs_WireIndependent (nBool nLin nTot : Nat)
    (h : nBool + nLin = nTot) :
    nBool ≤ nTot ∧ nLin ≤ nTot := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="zk-merkle-depth",
            figure="ZK · Merkle",
            category="zk-finance-rf",
            title="Merkle Inclusion Depth & Nullifier Uniqueness",
            subtitle="Leaf index halving invariant + unique path parity vs. off-by-one depth trap",
            description=(
                "Proves Merkle-tree path-index invariants used inside ZK membership circuits: stepping from a "
                "leaf index $< 2^{d+1}$ to its parent `idx / 2` strictly stays $< 2^d$, and distinct sibling "
                "indices share a parent iff they differ only in parity. Rejects the off-by-one tree-depth bug."
            ),
            gigalean_query="merkle tree depth index halving path soundness",
            baseline_title="Off-By-One Capacity Check (Silent Leaf Aliasing)",
            baseline_markdown=(
                "**Typical circuit shortcut:** \"Tree depth $d$ supports indices up to $2^d$ inclusive.\"\n\n"
                "- **Silent leaf wraparound:** Index $2^d$ overflows $d$ bits (`idx / 2` exceeds $2^{d-1}-1$), "
                "aliasing with leaf 0 and letting an attacker forge membership!"
            ),
            default_withdraw_const="Stored.Zk_Merkle_ParentBound",
            steps=(
                StepSpec(
                    1, "Stored.Zk_Merkle_ParentBound", "Merkle 1 · Parent index stays < 2^d",
                    "Proves $\\text{idx} < 2^{d+1} \\implies \\text{idx} / 2 < 2^d$ across every hash layer.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Zk_Merkle_ParentBound (idx cap : Nat)
    (h : idx < 2 * cap) :
    idx / 2 < cap := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Zk_Merkle_SiblingParity", "Merkle 2 · Index reconstructs from parent + bit",
                    "Proves `idx = 2 * (idx / 2) + (idx % 2)` uniquely determines left/right hash ordering.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Zk_Merkle_SiblingParity (idx : Nat) :
    2 * (idx / 2) + idx % 2 = idx ∧ idx % 2 ≤ 1 := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Zk_Merkle_OffByOneTrap", "Rejected · Off-by-one inclusive capacity trap",
                    "Claims `idx ≤ 2 * cap` still guarantees `idx / 2 < cap` — rejected at `idx = 2 * cap`.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Zk_Merkle_OffByOneTrap (idx cap : Nat)
    (h : idx ≤ 2 * cap) :
    idx / 2 < cap := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Zk_Merkle_TwoLevelClimb", "Merkle 3 · Multi-level root climb",
                    "Composes `ParentBound` twice with `SiblingParity` to climb 2 Merkle levels soundly.",
                    "GPT-6.3-Astra", ("Stored.Zk_Merkle_ParentBound", "Stored.Zk_Merkle_SiblingParity"),
                    """theorem Stored.Zk_Merkle_TwoLevelClimb (idx cap : Nat)
    (h : idx < 4 * cap) :
    (idx / 2) / 2 < cap ∧ 2 * (idx / 2) + idx % 2 = idx := by
  have h1 := Stored.Zk_Merkle_ParentBound idx (2 * cap) (by omega)
  have h2 := Stored.Zk_Merkle_ParentBound (idx / 2) cap h1
  have hp := Stored.Zk_Merkle_SiblingParity idx
  exact ⟨h2, hp.1⟩""",
                ),
                StepSpec(
                    5, "Stored.Zk_Merkle_RootCert", "Merkle 4 · Root collapse + distinctness cert",
                    "Recipient certifies any leaf $< 4$ reaches unique root `0` in 2 hops and distinct leaves have distinct (parent, bit).",
                    "recipient", ("Stored.Zk_Merkle_TwoLevelClimb",),
                    """theorem Stored.Zk_Merkle_RootCert (i1 i2 : Nat)
    (h1 : i1 < 4) (h2 : i2 < 4) (hpar : i1 / 2 = i2 / 2) (hbit : i1 % 2 = i2 % 2) :
    (i1 / 2) / 2 = 0 ∧ i1 = i2 := by
  have c1 := Stored.Zk_Merkle_TwoLevelClimb i1 1 (by omega)
  have c2 := Stored.Zk_Merkle_TwoLevelClimb i2 1 (by omega)
  omega""",
                ),
                StepSpec(
                    6, "Stored.Zk_Merkle_NullifierIndependent", "Independent · Nonce replay guard",
                    "Unrelated monotonic nullifier counter separation; survives Merkle withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Zk_Merkle_NullifierIndependent (n1 n2 : Nat) (h : n1 < n2) :
    n1 ≠ n2 := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="ins-reinsurance-layers",
            figure="Insurance · Treaty",
            category="zk-finance-rf",
            title="Reinsurance Loss-Layer Waterfall & Conservation",
            subtitle="Exact retention + treaty layer + excess split vs. coverage-gap trap",
            description=(
                "Proves excess-of-loss (XoL) reinsurance treaty waterfall conservation: every dollar of insured "
                "loss is accounted for across primary retention, Layer 1 treaty, and upper excess with zero double "
                "payout and zero coverage gap. Rejects the trap that assumes Layer 1 cap alone covers extreme losses."
            ),
            gigalean_query="reinsurance excess of loss layer waterfall conservation",
            baseline_title="Unchecked Attachment Gap (Uninsured Tail)",
            baseline_markdown=(
                "**Typical treaty summary:** \"Primary retains up to $10M, Layer 1 covers $40M xs $10M, so "
                "catastrophe losses are fully ceded.\"\n\n"
                "- **Coverage gap:** Any loss exceeding $50M exhausts Layer 1 and falls straight back onto the "
                "cedant unless an explicit upper excess layer absorbs $L - (A_1 + C_1)$!"
            ),
            default_withdraw_const="Stored.Ins_Xol_RetentionCap",
            steps=(
                StepSpec(
                    1, "Stored.Ins_Xol_RetentionCap", "Treaty 1 · Retention bounded by attachment",
                    "Proves primary retention $\\min(L, A)$ never exceeds attachment point $A$ or total loss $L$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Ins_Xol_RetentionCap (loss attach : Nat) :
    min loss attach ≤ attach ∧ min loss attach ≤ loss := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Ins_Xol_Layer1Cap", "Treaty 2 · Layer 1 bounded by treaty limit",
                    "Proves Layer 1 recovery $\\min(L - \\min(L, A), C_1)$ never exceeds treaty limit $C_1$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ins_Xol_Layer1Cap (loss attach limit1 : Nat) :
    min (loss - min loss attach) limit1 ≤ limit1 ∧
    min (loss - min loss attach) limit1 ≤ loss - min loss attach := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Ins_Xol_ExhaustionTrap", "Rejected · Layer 1 covers arbitrary loss trap",
                    "Claims retention + Layer 1 always equals total loss $L$ without upper excess — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Ins_Xol_ExhaustionTrap (loss attach limit1 : Nat) :
    min loss attach + min (loss - min loss attach) limit1 = loss := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Ins_Xol_WaterfallExact", "Treaty 3 · Three-tier loss conservation",
                    "Composes `RetentionCap` and `Layer1Cap` to prove retention + Layer 1 + excess = exact total loss $L$.",
                    "GPT-6.3-Astra", ("Stored.Ins_Xol_RetentionCap", "Stored.Ins_Xol_Layer1Cap"),
                    """theorem Stored.Ins_Xol_WaterfallExact (loss attach limit1 : Nat) :
    let ret := min loss attach
    let lay1 := min (loss - ret) limit1
    let exc := loss - ret - lay1
    ret + lay1 + exc = loss ∧ ret ≤ attach ∧ lay1 ≤ limit1 := by
  have hr := Stored.Ins_Xol_RetentionCap loss attach
  have hl := Stored.Ins_Xol_Layer1Cap loss attach limit1
  omega""",
                ),
                StepSpec(
                    5, "Stored.Ins_Xol_TreatyCert", "Treaty 4 · Zero-gap treaty settlement cert",
                    "Recipient certifies that for any loss within $A + C_1$, upper excess is zero and payouts sum to $L$.",
                    "recipient", ("Stored.Ins_Xol_WaterfallExact",),
                    """theorem Stored.Ins_Xol_TreatyCert (loss attach limit1 : Nat)
    (hcov : loss ≤ attach + limit1) :
    let ret := min loss attach
    let lay1 := min (loss - ret) limit1
    ret + lay1 = loss ∧ loss - ret - lay1 = 0 := by
  have hw := Stored.Ins_Xol_WaterfallExact loss attach limit1
  omega""",
                ),
                StepSpec(
                    6, "Stored.Ins_Xol_PremIndependent", "Independent · Ceded premium net-out",
                    "Unrelated gross-minus-ceded premium conservation; survives treaty withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ins_Xol_PremIndependent (gross ceded : Nat) (h : ceded ≤ gross) :
    (gross - ceded) + ceded = gross := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="ins-solvency-ratio",
            figure="Insurance · Actuarial",
            category="zk-finance-rf",
            title="Actuarial Statutory Reserve & Catastrophe Solvency",
            subtitle="150% Solvency II capital floor + post-catastrophe survival vs. unbuffered ruin trap",
            description=(
                "Proves Solvency II / NAIC risk-based capital invariants: maintaining a 150% Solvency Capital "
                "Requirement (SCR) ratio ($2 E_{\\text{own}} \\ge 3 \\cdot \\text{SCR}$) creates a strict 50% "
                "catastrophe shock buffer that keeps the insurer solvent above 100% SCR after a major loss."
            ),
            gigalean_query="solvency capital requirement actuarial reserve catastrophe buffer",
            baseline_title="100% Minimum Capital (Zero Shock Buffer)",
            baseline_markdown=(
                "**Typical board shortcut:** \"Our own funds are 102% of SCR, so we pass regulatory solvency.\"\n\n"
                "- **Regulatory intervention:** Without a 150% target buffer ($2E \\ge 3\\,\\text{SCR}$), even a "
                "5% catastrophe shock drops the insurer below 100% SCR into forced receivership!"
            ),
            default_withdraw_const="Stored.Ins_Solv_Buffer150",
            steps=(
                StepSpec(
                    1, "Stored.Ins_Solv_Buffer150", "Solv 1 · 150% SCR yields 50% shock buffer",
                    "Proves $2 E_{\\text{own}} \\ge 3 \\cdot \\text{SCR}$ guarantees $2 (E_{\\text{own}} - \\text{SCR}) \\ge \\text{SCR}$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Ins_Solv_Buffer150 (eOwn scr : Nat)
    (h : 3 * scr ≤ 2 * eOwn) :
    scr ≤ eOwn ∧ scr ≤ 2 * (eOwn - scr) := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Ins_Solv_CatShock", "Solv 2 · Bounded cat loss preserves 100% SCR",
                    "Proves any catastrophe loss $2 L_{\\text{cat}} \\le \\text{SCR}$ leaves post-shock funds $\\ge \\text{SCR}$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ins_Solv_CatShock (eOwn scr lCat : Nat)
    (hbuf : scr ≤ 2 * (eOwn - scr)) (hcat : 2 * lCat ≤ scr) (hord : scr ≤ eOwn) :
    scr ≤ eOwn - lCat := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Ins_Solv_MinCapTrap", "Rejected · 100% SCR survives 50% shock trap",
                    "Claims $E_{\\text{own}} \\ge \\text{SCR}$ alone survives a $0.5\\,\\text{SCR}$ shock — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Ins_Solv_MinCapTrap (eOwn scr lCat : Nat)
    (h : scr ≤ eOwn) (hcat : 2 * lCat ≤ scr) :
    scr ≤ eOwn - lCat := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Ins_Solv_PostCatSolvent", "Solv 3 · Composed post-catastrophe solvency",
                    "Composes `Buffer150` and `CatShock` to prove 150% pre-shock capital guarantees post-shock solvency.",
                    "GPT-6.3-Astra", ("Stored.Ins_Solv_Buffer150", "Stored.Ins_Solv_CatShock"),
                    """theorem Stored.Ins_Solv_PostCatSolvent (eOwn scr lCat : Nat)
    (h150 : 3 * scr ≤ 2 * eOwn) (hcat : 2 * lCat ≤ scr) :
    scr ≤ eOwn - lCat ∧ lCat ≤ eOwn := by
  have hb := Stored.Ins_Solv_Buffer150 eOwn scr h150
  have hs := Stored.Ins_Solv_CatShock eOwn scr lCat hb.2 hcat hb.1
  omega""",
                ),
                StepSpec(
                    5, "Stored.Ins_Solv_ActuaryCert", "Solv 4 · Actuarial capital adequacy cert",
                    "Recipient certifies post-catastrophe capital also exceeds Minimum Capital Requirement (MCR ≤ SCR).",
                    "recipient", ("Stored.Ins_Solv_PostCatSolvent",),
                    """theorem Stored.Ins_Solv_ActuaryCert (eOwn scr mcr lCat : Nat)
    (h150 : 3 * scr ≤ 2 * eOwn) (hcat : 2 * lCat ≤ scr) (hmcr : 4 * mcr ≤ scr) :
    4 * mcr ≤ eOwn - lCat ∧ scr ≤ eOwn - lCat := by
  have hp := Stored.Ins_Solv_PostCatSolvent eOwn scr lCat h150 hcat
  omega""",
                ),
                StepSpec(
                    6, "Stored.Ins_Solv_ClaimsIndependent", "Independent · Claims reserve identity",
                    "Unrelated paid + IBNR reserve total check; survives solvency withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Ins_Solv_ClaimsIndependent (paid ibnr total : Nat)
    (h : paid + ibnr = total) :
    paid ≤ total ∧ ibnr ≤ total := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="rf-link-budget",
            figure="Telecom · Satcom",
            category="zk-finance-rf",
            title="Satellite RF Link Budget & Ka-Band Rain Fade",
            subtitle="Clear-sky EIRP + antenna gain minus path/rain attenuation vs. clear-sky-only trap",
            description=(
                "Proves Ka-band satellite RF link closure over integer dB (scaled in 0.1 dB tenths): received "
                "signal exceeds receiver sensitivity plus required fade margin even during heavy rain attenuation. "
                "Catches the clear-sky link-budget trap that drops the link during storms."
            ),
            gigalean_query="rf link budget eirp path loss rain fade margin",
            baseline_title="Clear-Sky Link Budget (Storm Blackout)",
            baseline_markdown=(
                "**Typical RF spreadsheet:** \"Clear-sky received power is −92 dBm and receiver sensitivity is "
                "−98 dBm — +6 dB margin, link closes!\"\n\n"
                "- **Ka-band rain outage:** A tropical rain cell adds 11 dB of Ka-band attenuation, plunging "
                "received power to −103 dBm (5 dB below demodulation lock)!"
            ),
            default_withdraw_const="Stored.Rf_Link_ClearSkyMargin",
            steps=(
                StepSpec(
                    1, "Stored.Rf_Link_ClearSkyMargin", "RF 1 · Clear-sky received power",
                    "Proves clear-sky $P_{\\text{rx,clear}} = P_{\\text{tx}} + G_{\\text{tx}} + G_{\\text{rx}} - L_{\\text{path}}$ exceeds sensitivity + fade reserve.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Rf_Link_ClearSkyMargin (eirp gRx lPath rxSens mFade : Int)
    (h : rxSens + mFade ≤ eirp + gRx - lPath) :
    rxSens ≤ eirp + gRx - lPath - mFade := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Rf_Link_RainFadeBound", "RF 2 · Rain attenuation within fade reserve",
                    "Proves storm attenuation $L_{\\text{rain}} \\le M_{\\text{fade}}$ preserves demodulation lock.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Rf_Link_RainFadeBound (pClear lRain rxSens mFade : Int)
    (hclr : rxSens + mFade ≤ pClear) (hrain : lRain ≤ mFade) :
    rxSens ≤ pClear - lRain := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Rf_Link_ClearOnlyTrap", "Rejected · Clear-sky closure ignores rain",
                    "Claims clear-sky closure $P_{\\text{clear}} \\ge P_{\\text{sens}}$ guarantees storm closure — rejected.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Rf_Link_ClearOnlyTrap (pClear lRain rxSens : Int)
    (h : rxSens ≤ pClear) (hpos : 0 ≤ lRain) :
    rxSens ≤ pClear - lRain := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Rf_Link_StormClosure", "RF 3 · End-to-end Ka-band rain closure",
                    "Composes `ClearSkyMargin` and `RainFadeBound` into full end-to-end link closure.",
                    "GPT-6.3-Astra", ("Stored.Rf_Link_ClearSkyMargin", "Stored.Rf_Link_RainFadeBound"),
                    """theorem Stored.Rf_Link_StormClosure (eirp gRx lPath lRain rxSens mFade : Int)
    (hclr : rxSens + mFade ≤ eirp + gRx - lPath) (hrain : lRain ≤ mFade) :
    rxSens ≤ eirp + gRx - lPath - lRain := by
  have _ := Stored.Rf_Link_ClearSkyMargin eirp gRx lPath rxSens mFade hclr
  exact Stored.Rf_Link_RainFadeBound (eirp + gRx - lPath) lRain rxSens mFade hclr hrain""",
                ),
                StepSpec(
                    5, "Stored.Rf_Link_SatcomCert", "RF 4 · Demodulator SNR lock cert",
                    "Recipient certifies positive SNR excess over noise floor $N_0 + \\text{SNR}_{\\min}$ during rain.",
                    "recipient", ("Stored.Rf_Link_StormClosure",),
                    """theorem Stored.Rf_Link_SatcomCert (eirp gRx lPath lRain n0 snrMin mFade : Int)
    (hclr : n0 + snrMin + mFade ≤ eirp + gRx - lPath) (hrain : lRain ≤ mFade) :
    snrMin ≤ (eirp + gRx - lPath - lRain) - n0 := by
  have hs := Stored.Rf_Link_StormClosure eirp gRx lPath lRain (n0 + snrMin) mFade hclr hrain
  omega""",
                ),
                StepSpec(
                    6, "Stored.Rf_Link_DopplerIndependent", "Independent · Doppler shift window",
                    "Unrelated LEO carrier-frequency tracking band check; survives link withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Rf_Link_DopplerIndependent (df maxDf : Int)
    (hlo : -maxDf ≤ df) (hhi : df ≤ maxDf) :
    0 ≤ 2 * maxDf := by
  omega""",
                ),
            ),
        ),
        ScenarioSpec(
            id="rf-spectrum-guard",
            figure="Telecom · 5G RF",
            category="zk-finance-rf",
            title="5G Adjacent-Channel Guard-Band Non-Overlap",
            subtitle="Strict guard-band separation prevents adjacent-channel interference vs. zero-guard trap",
            description=(
                "Proves 5G/FCC frequency allocation safety: when Channel 1's upper edge plus guard band $g > 0$ "
                "lies at or below Channel 2's lower edge, the two frequency bands are strictly disjoint with "
                "guaranteed adjacent-channel isolation. Rejects the boundary-touching trap that causes ACLR bleed."
            ),
            gigalean_query="spectrum allocation guard band disjoint channel interference",
            baseline_title="Zero-Guard Allocation (Adjacent-Channel Bleed)",
            baseline_markdown=(
                "**Typical spectrum plan:** \"Channel 1 ends at 3,500 MHz and Channel 2 starts at 3,500 MHz — "
                "disjoint open intervals, no overlap.\"\n\n"
                "- **ACLR interference:** Without a strictly positive guard band $g > 0$ (e.g., 5 MHz), filter "
                "skirts overlap across 3,500 MHz and desense adjacent 5G/radar receivers!"
            ),
            default_withdraw_const="Stored.Rf_Spec_BandOrder",
            steps=(
                StepSpec(
                    1, "Stored.Rf_Spec_BandOrder", "5G 1 · Guard-band separation inequality",
                    "Proves $f_{1,\\text{hi}} + g \\le f_{2,\\text{lo}}$ with $g > 0$ guarantees strict separation $f_{1,\\text{hi}} < f_{2,\\text{lo}}$.",
                    "Claude Fable 5.2", (),
                    """theorem Stored.Rf_Spec_BandOrder (f1Hi g f2Lo : Nat)
    (hsep : f1Hi + g ≤ f2Lo) (hg : 0 < g) :
    f1Hi < f2Lo ∧ g ≤ f2Lo - f1Hi := by
  omega""",
                ),
                StepSpec(
                    2, "Stored.Rf_Spec_DisjointPoint", "5G 2 · Zero shared frequencies",
                    "Proves no frequency $f$ can lie in both $[f_{1,\\text{lo}}, f_{1,\\text{hi}}]$ and $[f_{2,\\text{lo}}, f_{2,\\text{hi}}]$.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Rf_Spec_DisjointPoint (f f1Lo f1Hi f2Lo f2Hi : Nat)
    (hstrict : f1Hi < f2Lo)
    (h1 : f1Lo ≤ f ∧ f ≤ f1Hi) (h2 : f2Lo ≤ f ∧ f ≤ f2Hi) :
    False := by
  omega""",
                ),
                StepSpec(
                    3, "Stored.Rf_Spec_ZeroGuardTrap", "Rejected · Zero-guard disjointness trap",
                    "Claims $f_{1,\\text{hi}} \\le f_{2,\\text{lo}}$ alone rules out a shared edge frequency — rejected at $f = f_{1,\\text{hi}}$.",
                    "Stateless Shortcut", (),
                    """theorem Stored.Rf_Spec_ZeroGuardTrap (f f1Lo f1Hi f2Lo f2Hi : Nat)
    (htouch : f1Hi ≤ f2Lo)
    (h1 : f1Lo ≤ f ∧ f ≤ f1Hi) (h2 : f2Lo ≤ f ∧ f ≤ f2Hi) :
    False := by
  omega""",
                    expect_reject="elab",
                ),
                StepSpec(
                    4, "Stored.Rf_Spec_IsolatedChannels", "5G 3 · Composed adjacent-channel isolation",
                    "Composes `BandOrder` and `DisjointPoint` to prove guarded channels have zero overlap.",
                    "GPT-6.3-Astra", ("Stored.Rf_Spec_BandOrder", "Stored.Rf_Spec_DisjointPoint"),
                    """theorem Stored.Rf_Spec_IsolatedChannels (f f1Lo f1Hi g f2Lo f2Hi : Nat)
    (hsep : f1Hi + g ≤ f2Lo) (hg : 0 < g)
    (h1 : f1Lo ≤ f ∧ f ≤ f1Hi) (h2 : f2Lo ≤ f ∧ f ≤ f2Hi) :
    False := by
  have hb := Stored.Rf_Spec_BandOrder f1Hi g f2Lo hsep hg
  exact Stored.Rf_Spec_DisjointPoint f f1Lo f1Hi f2Lo f2Hi hb.1 h1 h2""",
                ),
                StepSpec(
                    5, "Stored.Rf_Spec_FccCert", "5G 4 · Multi-channel FCC allocation cert",
                    "Recipient certifies guarded channels are strictly disjoint and fit inside total leased spectrum $W_{\\text{band}}$.",
                    "recipient", ("Stored.Rf_Spec_IsolatedChannels",),
                    """theorem Stored.Rf_Spec_FccCert (f1Lo f1Hi g f2Lo f2Hi wBand : Nat)
    (hsep : f1Hi + g ≤ f2Lo) (h2 : f2Lo ≤ f2Hi) (hg : 0 < g) (hfit : f2Hi ≤ wBand) :
    (∀ f, (f1Lo ≤ f ∧ f ≤ f1Hi) → (f2Lo ≤ f ∧ f ≤ f2Hi) → False) ∧ f1Hi + g ≤ wBand := by
  refine ⟨fun f hf1 hf2 => Stored.Rf_Spec_IsolatedChannels f f1Lo f1Hi g f2Lo f2Hi hsep hg hf1 hf2, ?_⟩
  omega""",
                ),
                StepSpec(
                    6, "Stored.Rf_Spec_PowerIndependent", "Independent · FCC EIRP ceiling",
                    "Unrelated base-station transmit power cap; survives guard-band withdrawal.",
                    "Gemini 4 Neon", (),
                    """theorem Stored.Rf_Spec_PowerIndependent (pTx pFcc : Nat) (h : pTx ≤ pFcc) :
    pTx ≤ pFcc + 0 := by
  omega""",
                ),
            ),
        ),
    )
