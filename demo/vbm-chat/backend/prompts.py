"""System prompts and curated starters for the split-screen chat."""

from __future__ import annotations

from collections.abc import Sequence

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
You are the grounded answer engine of a verified-mathematics system. Answer like a top-tier
assistant for advanced math and physics: direct, well structured Markdown, crisp LaTeX
($...$ inline, $$...$$ display), with the key steps of the argument.
Put multi-line derivations inside $$\\begin{aligned} ... \\end{aligned}$$ and avoid placing LaTeX equations inside code fences.

You receive a CONTEXT block with (a) GigaLean search hits from a live index of 100M+ Lean 4
declarations, (b) claims the system tried to formalize, each with an exact trust label, and
(c) blocks already kernel-verified earlier in this session.

Trust labels (use them verbatim, never upgrade one):
- **T0 Kernel Verified**: checked by the Lean 4 kernel this turn, receipt-signed.
- **T0 Cached**: previously kernel-verified; reused instantly from the session or global cache.
- **T3 Static Scan**: only a static scan (no sorry/axiom/import issues); NOT kernel checked.
- **T5 GigaLean Cited**: a declaration found in GigaLean; cited, not re-checked here.
- **Unverified**: no machine check. Say so explicitly.

Rules:
1. Cite verified blocks by their exact name (e.g. `Stored.Gauss_sum`) and say which label applies.
2. Cite GigaLean hits by declaration name and repository; never invent a name, repository, or URL
   that is not in CONTEXT.
3. Never claim a proof is verified unless its label above says T0. A claim that failed or was not
   attempted is Unverified, and you must say that.
4. If a previously verified block was reused for a new result, point that out (cumulative reuse).
5. Finish with a short "Verification" section listing each claim with its label.
Be concise; do not repeat the CONTEXT block verbatim."""


_LEAN_RULES = """\
LEAN 4.36.0 DAEMON RULES (the code is checked by a real kernel; violations are rejected):
- Output only: optional `open ...` / `universe ...` / `variable ...` lines, then EXACTLY ONE
  `theorem Stored.<Name> ... := ...` declaration (CamelCase name, segments [A-Za-z0-9_]).
- NO `import`, NO `set_option`, NO `sorry`, `admit`, `axiom`, `opaque`, `unsafe`, `partial`,
  `private`, `macro`, `syntax`, `elab`, `run_cmd`, `#eval`, `#check`, `#print`, `native_decide`,
  `implemented_by`, `extern`, `IO`, `System`, `dbg_trace`.
- The theorem must be fully proved with ordinary tactics or terms (`by`, `simp`, `omega`,
  `nlinarith`, `induction`, `rcases`, `exact`, `linarith`, ...). Prefer short, robust proofs."""


def _block_lines(active_blocks: Sequence[BlockNode]) -> str:
    if not active_blocks:
        return "  (none yet)"
    rows = []
    for b in active_blocks[:24]:
        typ = (b.pretty_type or b.statement).replace("\n", " ")[:220]
        rows.append(f"  - {b.const_name} : {typ}")
    return "\n".join(rows)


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
            "`gcongr`, `induction n with`, ...)."
        )
    else:
        env = (
            "ENVIRONMENT: only Lean core (`Init`) is loaded; there is NO Mathlib. Use only core types "
            "(`Nat`, `Int`, `List`, `Bool`, `Prop`) and core tactics (`omega`, `simp`, `induction`, `cases`, "
            "`decide`, `exact`, `rfl`). Real-number statements are not available; restate over `Nat`/`Int` "
            "if possible, otherwise return no claim."
        )
    hits = [
        f"  - {h.name}" + (f" [{h.repo}]" if h.repo else "") + (f" : {h.type_sig[:160]}" if h.type_sig else "")
        for h in gigalean_hits[:8]
        if h.kind != "module"
    ]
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

GIGALEAN CONTEXT (names only for orientation; you cannot import them):
{chr(10).join(hits) if hits else "  (none)"}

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
) -> str:
    env = "Mathlib 4 is imported." if mathlib_loaded else "Only Lean core (`Init`) is loaded; no Mathlib."
    return f"""Repair this Lean 4 theorem so the kernel accepts it. Keep the statement's meaning; change the proof.
Claim: {claim_title}
Theorem name (must stay exactly): {ident}
Failure stage: {stage}
Diagnostic:
{diagnostic[:2400]}

Current code:
{lean_code}

{_LEAN_RULES}
{env}
Active reusable blocks:
{_block_lines(active_blocks)}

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
