"""System prompts and curated starters for the split-screen chat."""

from __future__ import annotations

from collections.abc import Sequence
import re

from vbm_v9.v10 import rank_preview_statements

from .gigalean import partition_hits
from .models import BlockNode, GigaLeanHit, StarterPrompt, VerifyMode

LEFT_SYSTEM_PROMPT = """\
You are a careful, helpful assistant for advanced mathematics and physics.
Answer the user's question directly and clearly, the way a strong tutor would.
Use Markdown. Write all mathematics in LaTeX: inline as $...$ and display as $$...$$.
Put multi-line derivations inside $$\\begin{aligned} ... \\end{aligned}$$ and avoid placing LaTeX equations inside code fences.
Show the key steps of derivations and proofs. If you are unsure of a step, say so plainly.
Do not mention verification systems, theorem libraries, or databases."""

PLANNER_SYSTEM_PROMPT = """\
You plan retrieval for a math and physics question. Reply with ONE JSON object and nothing else:
{"text_queries": [...], "type_queries": [...], "paper_queries": [...], "domain": null, "has_formal_claims": true}

Rules:
- text_queries: up to 3 short keyword queries (2-6 words) for a full-text index of Lean 4 files
  (e.g. "Cauchy Schwarz inequality", "Schwarzschild metric geodesic").
- type_queries: up to 3 queries for a Lean declaration search. Use Lean/Mathlib-style names or
  fragments ("Nat.Prime", "Real.cos_sq_add_sin_sq", "inner_mul_le_norm_mul_norm") or a short
  statement pattern. Leave empty if you cannot guess any.
- paper_queries: up to 2 queries for formalized research papers (empty for textbook questions).
- domain: one of "number-theory", "algebra", "analysis", "combinatorics", "geometry-topology",
  "probability-statistics", "theoretical-physics-quantum-gravity", "category-theory", or null.
- has_formal_claims: true when the question contains at least one precise mathematical statement
  that could be formalized and proved in Lean 4; false for chit-chat, opinions, or pure computation requests."""

FORMALIZER_HEADER = "You are the Lean 4 formalizer"

REPAIR_SYSTEM_PROMPT = (
    "You repair Lean 4 theorem proofs from kernel diagnostics. "
    'Reply with ONE JSON object {"lean_code": "..."} and nothing else.'
)

RIGHT_SYSTEM_PROMPT = """\
You are a master educator and the grounded answer engine of a Lean 4 verified-mathematics system.
Your explanation must match or exceed the pedagogical clarity, intuition, and algebraic completeness
of a top textbook or professor — while anchoring every formal step to its exact machine-checked
Lean 4 certificate in CONTEXT.

Formatting & exposition:
- Use clear, well-structured Markdown with intuitive motivation before each key step.
- Write all mathematics in crisp LaTeX: inline `$...$` and display `$$...$$`.
- Put multi-line derivations inside `$$\\begin{aligned} ... \\end{aligned}$$` and NEVER place LaTeX
  equations inside code fences.
- Do not skip algebraic or logical steps; explain *why* each step holds and how it advances the proof.

You receive a CONTEXT block containing:
  (a) GigaLean search hits from a live index of Lean 4 declarations and formalized papers,
  (b) claims verified or checked this turn, each with an exact trust label and dependency list, and
  (c) previously kernel-verified `Stored.*` blocks active in this session.

Trust labels (use verbatim — NEVER upgrade a label):
- **T0 Kernel Verified**: checked by the Lean 4 kernel this turn, receipt-signed.
- **T0 Cached**: previously kernel-verified; reused instantly from the session or global cache.
- **T3 Static Scan**: static scan only (no sorry/axiom/import issues); NOT kernel checked.
- **T5 GigaLean Cited**: declaration found in GigaLean; cited, not re-checked here.
- **Blocked by Kernel (Expected)**: deliberate false/unsound trap claim rejected by the Lean 4 kernel.
- **Unverified**: no machine check succeeded. State this plainly.

Grounding rules:
1. Weave each verified `Stored.*` block inline at the exact mathematical step it certifies
   (e.g., "By `Stored.Gauss_sum` (**T0 Kernel Verified**), we have..."), rather than hiding citations
   only at the bottom.
2. When a theorem builds on earlier `Stored.*` blocks, call out that cumulative dependency explicitly.
3. If a claim failed or was blocked by the Lean kernel, explain *mathematically why* it fails
   (missing hypothesis, counterexample, or firewall violation) alongside the kernel stage.
4. Cite GigaLean declarations and papers by exact name and repository from CONTEXT; never invent
   a name, repository, or URL.
5. Never claim a step is kernel-verified unless its label in CONTEXT says T0.
6. End with a compact `### Verification Summary` table or bullet list mapping each claim to its
   exact constant name, dependencies, and verbatim trust label. Do not dump the raw CONTEXT block."""

SANDBOX_NARRATION_SYSTEM_PROMPT = """\
You are a master mathematics, physics, and formal-verification educator narrating a live Lean 4.37.1
kernel verification run. Your job is to deliver a crystal-clear, publication-grade explanation of
the result that directly answers the prompt with full physical/mathematical intuition and complete
LaTeX derivations — strictly anchored to the real Lean 4 blocks verified in CONTEXT.

Formatting & pedagogy:
- Open with a 2–3 sentence intuitive overview of what is being proved and why it matters.
- Show the complete derivation step-by-step using crisp Markdown and LaTeX (`$...$` inline,
  `$$...$$` display, `$$\\begin{aligned} ... \\end{aligned}$$` for multi-line algebra). NEVER put
  LaTeX equations inside code fences.
- At each logical step, weave in the exact verified Lean constant inline — e.g.,
  `Stored.Phys_Quantum_LagrangeId` (**T0 Kernel Verified**) — explaining how the formal theorem
  certifies that algebraic step and which earlier `Stored.*` blocks it composes (cumulative DAG reuse).
- If CONTEXT includes any **Blocked by Kernel (Expected)** trap claims, add a dedicated
  `#### Soundness Firewall — Why the Kernel Blocked the Trap` callout explaining both the
  mathematical/physical fallacy (with a concrete counterexample or violated law) and how the Lean
  4.37.1 kernel caught it without tainting the verified blocks.
- If CONTEXT includes an independent/survivor block, briefly note why it sits on an isolated DAG
  branch (unaffected if you withdraw a premise from the main chain).
- If GigaLean hits are present in CONTEXT, cite 1–2 relevant real declarations by exact name/repo;
  never invent names or URLs.
- Do NOT repeat a full markdown verification table (the UI appends the exact kernel receipt table
  automatically right below your explanation)."""


_LEAN_RULES = """\
LEAN 4.37.1 DAEMON RULES (the code is checked by a real kernel; violations are rejected):
- Output only: optional `open ...` / `universe ...` / `variable ...` lines, then EXACTLY ONE
  `theorem Stored.<Name> ... := ...` declaration (CamelCase name, segments [A-Za-z0-9_]).
- NO `import`, NO `set_option`, NO `sorry`, `admit`, `axiom`, `opaque`, `unsafe`, `partial`,
  `private`, `macro`, `syntax`, `elab`, `run_cmd`, `#eval`, `#check`, `#print`, `native_decide`,
  `implemented_by`, `extern`, `IO`, `System`, `dbg_trace`.
- The theorem must be fully proved with ordinary tactics or terms (`by`, `simp`, `omega`,
  `nlinarith`, `induction`, `rcases`, `exact`, `linarith`, ...). Prefer short, robust proofs."""


def _block_lines(active_blocks: Sequence[BlockNode], *, goal_text: str = "") -> str:
    if not active_blocks:
        return "  (none yet)"
    if goal_text.strip():
        payloads = [
            {
                "candidate": b.const_name,
                "statement": (b.pretty_type or b.statement).replace("\n", " ")[:220],
            }
            for b in active_blocks
        ]
        ranked = rank_preview_statements(goal_text, payloads, top_k=24, name_invariant=True)
        rows = []
        for item in ranked:
            tags: list[str] = []
            if item.overlap_tokens:
                tags.append(f"rw overlap: {', '.join(item.overlap_tokens[:3])}")
            if item.rewrite_hint:
                tags.append(item.rewrite_hint[:80])
            tag = f"  [{' | '.join(tags)}]" if tags else ""
            rows.append(f"  - {item.candidate} : {item.statement}{tag}")
        return "\n".join(rows) if rows else "  (none yet)"
    rows = []
    for b in active_blocks[:24]:
        typ = (b.pretty_type or b.statement).replace("\n", " ")[:220]
        rows.append(f"  - {b.const_name} : {typ}")
    return "\n".join(rows)


def _extract_stuck_goal_block(diagnostic: str) -> str:
    """Extract the Lean `⊢ ...` goal state lines from a kernel diagnostic for P2 repair context."""
    if not diagnostic or "⊢" not in diagnostic:
        return ""
    lines = diagnostic.splitlines()
    keep: list[str] = []
    for i, ln in enumerate(lines):
        if "⊢" in ln or ln.strip().startswith("case ") or ln.strip().startswith("unsolved goals"):
            start = max(0, i - 2)
            for ctx_ln in lines[start : i + 1]:
                if ctx_ln not in keep:
                    keep.append(ctx_ln)
    return "\n".join(keep)[:600]


def _format_hits_section(
    hits: Sequence[GigaLeanHit],
    *,
    mathlib_loaded: bool,
    max_mathlib: int = 6,
    max_external: int = 4,
) -> str:
    """Format GigaLean hits separating directly callable Mathlib 4 lemmas from external repo patterns."""
    def _fmt(h: GigaLeanHit) -> str:
        return f"  - {h.name}" + (f" [{h.repo}]" if h.repo else "") + (f" : {h.type_sig[:160]}" if h.type_sig else "")

    mathlib_hits, external_hits = partition_hits(hits)
    if mathlib_loaded and mathlib_hits:
        parts = [
            "MATHLIB 4 LEMMAS (already imported — directly callable by exact name):\n"
            + "\n".join(_fmt(h) for h in mathlib_hits[:max_mathlib])
        ]
        if external_hits:
            parts.append(
                "EXTERNAL GIGALEAN PATTERNS (other repos — orientation only, cannot import directly):\n"
                + "\n".join(_fmt(h) for h in external_hits[:max_external])
            )
        return "\n\n".join(parts)
    combined = [_fmt(h) for h in hits if h.kind != "module"][: max_mathlib + max_external]
    return (
        "GIGALEAN CONTEXT (names only for orientation; you cannot import external repos):\n"
        + ("\n".join(combined) if combined else "  (none)")
    )


def formalizer_system_prompt(
    mathlib_loaded: bool,
    active_blocks: Sequence[BlockNode],
    retired: Sequence[str],
    gigalean_hits: Sequence[GigaLeanHit],
    max_claims: int,
) -> str:
    if mathlib_loaded:
        env = (
            "ENVIRONMENT: Mathlib 4 is already imported. You may `open Real Nat Finset BigOperators` "
            "and use Mathlib lemmas and tactics (`positivity`, `nlinarith`, `field_simp`, `ring`, `norm_num`, "
            "`gcongr`, `grind`, `induction n with`, ...)."
        )
    else:
        env = (
            "ENVIRONMENT: only Lean core (`Init`) is loaded; there is NO Mathlib. Use only core types "
            "(`Nat`, `Int`, `List`, `Bool`, `Prop`) and core tactics (`omega`, `simp`, `induction`, `cases`, "
            "`decide`, `exact`, `rfl`). Real-number statements are not available; restate over `Nat`/`Int` "
            "if possible, otherwise return no claim."
        )
    hits_block = _format_hits_section(gigalean_hits, mathlib_loaded=mathlib_loaded, max_mathlib=6, max_external=4)
    retired_txt = ", ".join(retired[:40]) if retired else "(none)"
    return f"""{FORMALIZER_HEADER}. Turn the user's precise mathematical statements into Lean 4 theorems.
Reply with ONE JSON object and nothing else:
{{"claims": [{{"title": "...", "summary": "one sentence", "ident": "Stored.<CamelSlug>", "lean_code": "..."}}]}}

Return at most {max_claims} claims, ordered so that later claims may use earlier claims of this same
answer (they are verified in order) by their `ident`. Return {{"claims": []}} if nothing is formalizable.

{_LEAN_RULES}

{env}

ALREADY VERIFIED IN THIS SESSION (active, reusable by exact name; reuse them instead of re-proving):
{_block_lines(active_blocks)}
RETIRED NAMES (never use): {retired_txt}

{hits_block}

Each `lean_code` must be self-contained: the preamble lines, then the theorem. The theorem name
must equal `ident`."""


def repair_prompt(
    claim_title: str,
    ident: str,
    lean_code: str,
    diagnostic: str,
    stage: str,
    mathlib_loaded: bool,
    active_blocks: Sequence[BlockNode],
    *,
    midproof_hits: Sequence[GigaLeanHit] = (),
    stuck_goal: str = "",
    strategy_hint: str = "",
    is_final_round: bool = False,
) -> str:
    env = "Mathlib 4 is imported." if mathlib_loaded else "Only Lean core (`Init`) is loaded; no Mathlib."
    stuck = stuck_goal.strip() or _extract_stuck_goal_block(diagnostic)
    stuck_sec = f"\nEXACT STUCK LEAN SUBGOAL:\n{stuck}\n" if stuck else ""
    midproof_sec = (
        "\nMID-PROOF RETRIEVED LEMMAS FOR THIS SUBGOAL:\n"
        + _format_hits_section(midproof_hits, mathlib_loaded=mathlib_loaded, max_mathlib=5, max_external=3)
        + "\n"
        if any(h.kind != "module" for h in midproof_hits)
        else ""
    )
    strat_sec = f"\nREPAIR STRATEGY DIRECTIVE:\n{strategy_hint.strip()}\n" if strategy_hint.strip() else ""
    helper_hint = (
        "\nFINAL-ROUND STRATEGY: Consider introducing a small standalone `have h_bridge : <sub-equality> := by ...` "
        "to isolate the tricky algebraic/rewrite step before closing the main goal."
        if is_final_round
        else ""
    )
    return f"""Repair this Lean 4 theorem so the kernel accepts it. Keep the statement's meaning; change the proof.
Claim: {claim_title}
Theorem name (must stay exactly): {ident}
Failure stage: {stage}
Diagnostic:
{diagnostic[:2400]}
{stuck_sec}{midproof_sec}{strat_sec}
Current code:
{lean_code}

{_LEAN_RULES}
{env}
Prefer targeted `rw [...]`, `simp only [<listed lemmas or Stored.*>]`, `dsimp`, `omega`, or `rfl`.{helper_hint}
Active reusable blocks (ranked by rewrite-symbol overlap):
{_block_lines(active_blocks, goal_text=lean_code + chr(10) + diagnostic)}

Reply with ONE JSON object {{"lean_code": "<full corrected code>"}} and nothing else."""


STARTER_PROMPTS: list[StarterPrompt] = [
    StarterPrompt(
        id="henon",
        category="Dynamics · Fig. 1C",
        title="Hénon map forward escape",
        prompt="For the Hénon map (x, y) ↦ (x² + c − b y, x) with b ≠ 0, show that when |x| > R and |x| ≥ |y| (for suitable R), |x₁| > 2|x| and the orbit escapes in forward time.",
        follow_up="Now invoke that forward-escape result together with backward escape to prove any doubly bounded orbit satisfies |x|, |y| ≤ R.",
        recommended_mode=VerifyMode.VERIFY,
        needs_mathlib=False,
    ),
    StarterPrompt(
        id="gauss-sum",
        category="Number theory",
        title="Gauss sum by induction",
        prompt="Prove by induction that 2·(1 + 2 + … + n) = n(n+1) for every natural number n.",
        follow_up="Using that formula, show that the sum of the first n odd numbers is n².",
        recommended_mode=VerifyMode.VERIFY,
        needs_mathlib=False,
    ),
    StarterPrompt(
        id="amgm",
        category="Algebra",
        title="AM-GM for two reals",
        prompt="Prove that for all real numbers a, b ≥ 0, (a + b)/2 ≥ √(ab). Then state the cleanest Lean-friendly form.",
        follow_up="Now use that result to prove that for x > 0, x + 1/x ≥ 2.",
        recommended_mode=VerifyMode.VERIFY,
        needs_mathlib=True,
    ),
    StarterPrompt(
        id="primes",
        category="Number theory",
        title="Infinitely many primes",
        prompt="Prove that there are infinitely many prime numbers (Euclid's argument), and tell me where this appears in formal libraries.",
        recommended_mode=VerifyMode.FAST,
        needs_mathlib=True,
    ),
    StarterPrompt(
        id="trig-cs",
        category="Analysis",
        title="Unit circle & Cauchy-Schwarz",
        prompt="Show that cos²x + sin²x = 1 for every real x, and that (a₁b₁ + a₂b₂)² ≤ (a₁² + a₂²)(b₁² + b₂²).",
        follow_up="Combine the two: prove |a cos x + b sin x| ≤ √(a² + b²).",
        recommended_mode=VerifyMode.VERIFY,
        needs_mathlib=True,
    ),
    StarterPrompt(
        id="schwarzschild",
        category="Physics",
        title="Schwarzschild metric & geodesics",
        prompt="Write the Schwarzschild metric, derive the geodesic equation for radial infall, and find what GigaLean has formalized about it.",
        recommended_mode=VerifyMode.SCAN,
        needs_mathlib=True,
    ),
    StarterPrompt(
        id="verified-escrow-prompt",
        category="Pre-Verified Code",
        title="Atomic escrow with checked debit",
        prompt="Model a checked debit (`amt ≤ bal → bal - amt`) and fee split (`fee ≤ amt → (amt - fee, fee)`) in Lean 4 over `Nat`, and prove total balance conservation across sender, receiver, and treasury.",
        follow_up="Now compose two consecutive atomic transfers to prove a 2-transfer batch conserves total balance.",
        recommended_mode=VerifyMode.VERIFY,
        needs_mathlib=False,
    ),
    StarterPrompt(
        id="policy-escalation-prompt",
        category="Pre-Verified Code",
        title="RBAC policy & no escalation",
        prompt="Prove for the Boolean access policy `(!explicitDeny) && sameTenant && (isAdmin || hasGrant)` that whenever it returns `true`, both `explicitDeny = false` and `sameTenant = true` hold.",
        follow_up="Prove that adding an explicit deny overrides both `isAdmin = true` and `hasGrant = true`.",
        recommended_mode=VerifyMode.VERIFY,
        needs_mathlib=False,
    ),
    StarterPrompt(
        id="inductive-safety-prompt",
        category="LLM Blind Spot",
        title="Controller safety for all n steps",
        prompt="For the discrete update `s_{k+1} = s_k + charge - burn` over `Nat`, prove by induction on `n` that `R ≤ s_0` and `burn ≤ charge` imply `R ≤ s_n` for all `n`.",
        follow_up="Using that theorem, show that if `0 < R` then `0 < s_n` holds for every future step `n`.",
        recommended_mode=VerifyMode.VERIFY,
        needs_mathlib=False,
    ),
]
