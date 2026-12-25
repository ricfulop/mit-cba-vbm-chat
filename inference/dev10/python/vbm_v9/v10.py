"""VBM v10 Validated Proving Stack (P0 + P1 + P2 + P3) on top of VBM v9.

Encodes the empirically validated v10 capabilities without weakening any v9 S1-S4
operational soundness invariant:
  - P0: Adaptive strategy-diverse parallel PROBE_BATCH + free Lean-side amplification
        (raw + bounded zero-leak rw-finisher + safe `simp only` finisher) & error ranking.
  - P1: Mid-proof subgoal-triggered lemma extraction for dynamic non-held catalog expansion.
  - P2: Pure equality `simp`-plumbing whitelist (`SAFE_SIMP_PLUMBING`) + <15 ms
        `PROBE_BATCH` tactic-prefix goal-state bisection (`extract_prefix_goal_trace`).
  - P3: Static LHS/RHS subterm-overlap ranking on `ReadOnlyPreviewAdapter(details=False)`
        (retaining `no_match`!) + speculative helper-lemma pre-verification.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
import re
import time
from typing import Any

from .protocol import ProbeItem, StoredRef

# P2: Pure propositional/equality plumbing constants emitted by Lean 4.37.1 `simp only [...]`.
# Zero mathematical domain content; unlocks safe `simp only [<allowed_public + Stored.*>]`
# while preserving strict exposed-set and `held` isolation.
SAFE_SIMP_PLUMBING: tuple[str, ...] = (
    "of_eq_true",
    "eq_self",
    "eq_true",
    "congrFun'",
    "congrFun",
    "congrArg",
    "congr",
    "id_eq",
    "imp_self",
    "implies_true",
    "Eq.propIntro",
)

# Lemmas that cycle under repeated forward `rw [lemma]` passes.
CYCLIC_RW_LEMMAS: frozenset[str] = frozenset(
    {
        "Nat.add_comm",
        "Nat.mul_comm",
        "Nat.add_left_comm",
        "Nat.mul_left_comm",
        "Int.add_comm",
        "Int.mul_comm",
        "add_comm",
        "mul_comm",
        "add_left_comm",
        "mul_left_comm",
    }
)

# P1: Operator -> high-value core Init lemma queries when a subgoal is stuck.
SUBGOAL_OPERATOR_LEMMAS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        ".reverse",
        (
            "List.reverse_nil",
            "List.reverse_cons",
            "List.reverse_append",
            "List.reverse_reverse",
        ),
    ),
    (
        "++",
        (
            "List.nil_append",
            "List.append_nil",
            "List.cons_append",
            "List.append_assoc",
        ),
    ),
    (".length", ("List.length_nil", "List.length_cons", "List.length_append")),
    (".map", ("List.map_nil", "List.map_cons", "List.map_append")),
    ("^", ("Nat.pow_zero", "Nat.pow_succ", "Nat.pow_add", "Nat.pow_mul")),
    (
        "*",
        (
            "Nat.mul_zero",
            "Nat.zero_mul",
            "Nat.mul_one",
            "Nat.one_mul",
            "Nat.mul_assoc",
            "Nat.mul_comm",
            "Nat.mul_left_comm",
            "Nat.mul_add",
            "Nat.add_mul",
        ),
    ),
    (
        "+",
        (
            "Nat.add_zero",
            "Nat.zero_add",
            "Nat.add_assoc",
            "Nat.add_comm",
            "Nat.add_left_comm",
            "Nat.succ_add",
            "Nat.add_succ",
        ),
    ),
)

_QUALIFIED_PUBLIC_RE = re.compile(
    r"\b(?:List|Nat|Int|Array|String|Fin|Option|Bool|Prod|Sum|Eq|And|Or)\.[A-Za-z_][A-Za-z0-9_']*\b"
)
_HEAD_SYMBOL_RE = re.compile(
    r"(?:[A-Z][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_']*)|\b(?:reverse|length|map|append|foldl|foldr|filter|concat|pow|succ|pred)\b"
)


@dataclass(frozen=True)
class StrategySpec:
    """One proof-search strategy for parallel strategy-diverse candidate generation."""

    name: str
    temperature: float
    instruction: str


DEFAULT_STRATEGIES_8: tuple[StrategySpec, ...] = (
    StrategySpec(
        name="A_vbm_rewrite",
        temperature=0.0,
        instruction=(
            "STRATEGY A (VBM-REWRITE-FIRST): Directly leverage AUTHORIZED VBM MEMORY BLOCKS "
            "(`Stored.*`) via `rw [Stored.<name>]` / `rw [← Stored.<name>]` and `dsimp [...]` "
            "before falling back to induction."
        ),
    ),
    StrategySpec(
        name="B_structural_ind",
        temperature=0.25,
        instruction=(
            "STRATEGY B (STRUCTURAL INDUCTION WITH GENERALIZED ACCUMULATORS): For recursive "
            "functions, only `intro` the induction variable first (keep accumulators generalized "
            "in the goal BEFORE `induction`), then `intro` them inside each branch and close with "
            "explicit `rw [...]`, `ih`, and `rfl`."
        ),
    ),
    StrategySpec(
        name="C_stepwise_have",
        temperature=0.25,
        instruction=(
            "STRATEGY C (EXPLICIT STEPWISE / ORIENTED RW): Break tricky rewrites into explicit "
            "small `rw [...]` steps, checking forward vs `←` reverse orientation carefully and "
            "instantiating lemmas with explicit arguments when needed."
        ),
    ),
    StrategySpec(
        name="D_minimal_direct",
        temperature=0.35,
        instruction=(
            "STRATEGY D (MINIMAL DIRECT COMBINATOR): Write the shortest, cleanest Lean 4.37.1 "
            "tactic proof using `intro`, `induction`, `dsimp`, `rw [...]`, `exact`, and `rfl`."
        ),
    ),
    StrategySpec(
        name="E_safe_simp_only",
        temperature=0.15,
        instruction=(
            "STRATEGY E (EXPOSED SIMP ONLY): Use `intro` / `induction` and close branches cleanly "
            "with `simp only [<ONLY listed allowed_public and Stored.* names>]` (or `dsimp` + "
            "`simp only [...]`). Pure equality plumbing is enabled so `simp only` with listed "
            "lemmas is valid and concise."
        ),
    ),
    StrategySpec(
        name="F_rw_backwards",
        temperature=0.30,
        instruction=(
            "STRATEGY F (ORIENTED REVERSE-RW): Pay special attention to `←` reverse rewrites "
            "(`rw [← Nat.add_assoc]`, `rw [← List.append_assoc]`, `rw [← Stored.<name>]`). "
            "Rewrite both LHS and RHS toward a common normal form."
        ),
    ),
    StrategySpec(
        name="G_calc_or_have",
        temperature=0.30,
        instruction=(
            "STRATEGY G (EXPLICIT BRIDGE HAVE): Introduce 1-2 explicit `have h1 : ... := by ...` "
            "steps to isolate tricky sub-equalities before closing the main goal."
        ),
    ),
    StrategySpec(
        name="H_direct_ih_spec",
        temperature=0.35,
        instruction=(
            "STRATEGY H (EXPLICIT IH INSTANTIATION): Instantiate induction hypotheses `ih` with "
            "explicit arguments (`rw [ih (...)]` or `exact ih ...`) and unfold recursive definitions "
            "explicitly."
        ),
    ),
)


@dataclass(frozen=True)
class AmplifiedCandidate:
    """One raw or Lean-side amplified tactic candidate ready for PROBE_BATCH."""

    strategy: str
    variant: str  # "raw" | "rw_finisher" | "simp_finisher"
    script: str


@dataclass(frozen=True)
class PrefixGoalTrace:
    """Deepest valid tactic prefix and remaining Lean goal state from PROBE_BATCH bisection."""

    valid_prefix: str
    open_goal_state: str
    prefixes_probed: int
    elapsed_ms: float


@dataclass(frozen=True)
class RankedPreviewItem:
    """Statement-first ReadOnlyPreviewAdapter item ranked by static symbol overlap."""

    candidate: str
    statement: str
    overlap_tokens: tuple[str, ...]
    payload: dict[str, Any]


def select_turn_strategies(
    turn_index: int,
    *,
    initial_k: int = 4,
    escalated_k: int = 8,
    strategies: Sequence[StrategySpec] = DEFAULT_STRATEGIES_8,
) -> tuple[StrategySpec, ...]:
    """Adaptive P0 strategy fan-out: `initial_k` on turn 1, escalating to `escalated_k` on turn 2+."""
    k = initial_k if turn_index <= 1 else escalated_k
    k = max(1, min(k, len(strategies)))
    return tuple(strategies[:k])


def expand_allowed_public(
    allowed_public: Sequence[str],
    *,
    held: Iterable[str] = (),
    include_simp_plumbing: bool = True,
) -> tuple[str, ...]:
    """Return deduplicated allowed public names, optionally appending `SAFE_SIMP_PLUMBING` (never `held`)."""
    held_set = set(held)
    out: list[str] = []
    seen: set[str] = set()
    for name in allowed_public:
        if name and name not in seen and name not in held_set:
            seen.add(name)
            out.append(name)
    if include_simp_plumbing:
        for name in SAFE_SIMP_PLUMBING:
            if name not in seen and name not in held_set:
                seen.add(name)
                out.append(name)
    return tuple(out)


def _unwrap_tactic_parens(script: str) -> str:
    inner = script.strip()
    if inner.startswith("(") and inner.endswith(")"):
        depth = 0
        balanced_outer = True
        for i, ch in enumerate(inner):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and i < len(inner) - 1:
                    balanced_outer = False
                    break
        if balanced_outer and depth == 0:
            inner = inner[1:-1].strip()
    return inner


def make_zero_leak_rw_finisher(
    script: str,
    *,
    stored_names: Sequence[str] = (),
    allowed_public: Sequence[str] = (),
    max_lemmas: int = 14,
    passes: int = 3,
) -> str | None:
    """P0/P2: Wrap a tactic script with a bounded, zero-leak non-cyclic `rw` + `rfl` leaf finisher."""
    inner = _unwrap_tactic_parens(script)
    if not inner:
        return None
    safe_lemmas: list[str] = []
    seen: set[str] = set()
    for name in (*stored_names, *allowed_public):
        if (
            not name
            or name in seen
            or name in SAFE_SIMP_PLUMBING
            or name in CYCLIC_RW_LEMMAS
            or name.endswith("_comm")
        ):
            continue
        seen.add(name)
        safe_lemmas.append(name)
    if not safe_lemmas:
        return f"({inner}; all_goals (try rfl))"
    rw_step = "first | " + " | ".join(f"rw [{n}]" for n in safe_lemmas[:max_lemmas])
    rw_passes = "; ".join(f"all_goals (try ({rw_step}))" for _ in range(max(1, passes)))
    return f"({inner}; {rw_passes}; all_goals (try rfl))"


def make_safe_simp_finisher(
    script: str,
    *,
    stored_names: Sequence[str] = (),
    allowed_public: Sequence[str] = (),
    max_lemmas: int = 18,
) -> str | None:
    """P0/P2: Append a safe `simp only [<exposed + Stored.*>]` + `rfl` finisher."""
    inner = _unwrap_tactic_parens(script)
    if not inner:
        return None
    lemmas: list[str] = []
    seen: set[str] = set()
    for name in (*stored_names, *allowed_public):
        if (
            not name
            or name in seen
            or name in SAFE_SIMP_PLUMBING
            or name in CYCLIC_RW_LEMMAS
            or name.endswith("_comm")
        ):
            continue
        seen.add(name)
        lemmas.append(name)
    if not lemmas:
        return f"({inner}; all_goals (try rfl))"
    return f"({inner}; all_goals (try simp only [{', '.join(lemmas[:max_lemmas])}]); all_goals (try rfl))"


def amplify_candidates(
    candidates: Sequence[tuple[str, str]],
    *,
    stored_names: Sequence[str] = (),
    allowed_public: Sequence[str] = (),
    include_rw_finisher: bool = True,
    include_simp_finisher: bool = True,
) -> list[AmplifiedCandidate]:
    """Free Lean-side candidate amplification: deduplicated raw + rw_finisher + simp_finisher."""
    out: list[AmplifiedCandidate] = []
    seen_scripts: set[str] = set()

    def _add(strategy: str, variant: str, script: str | None) -> None:
        if not script:
            return
        norm = script.strip()
        if not norm or norm in seen_scripts:
            return
        seen_scripts.add(norm)
        out.append(AmplifiedCandidate(strategy=strategy, variant=variant, script=norm))

    for strat, sc in candidates:
        _add(strat, "raw", sc)
    if include_rw_finisher:
        for strat, sc in candidates:
            _add(
                strat,
                "rw_finisher",
                make_zero_leak_rw_finisher(
                    sc, stored_names=stored_names, allowed_public=allowed_public
                ),
            )
    if include_simp_finisher:
        for strat, sc in candidates:
            _add(
                strat,
                "simp_finisher",
                make_safe_simp_finisher(
                    sc, stored_names=stored_names, allowed_public=allowed_public
                ),
            )
    return out


def pick_best_feedback(
    scripts: Sequence[str], feedbacks: Sequence[str]
) -> tuple[str, str]:
    """Select the highest-signal failed candidate (preferring open-goal traces over syntax errors)."""
    if not scripts:
        return "", ""
    best_score = -999
    best_pair = (scripts[0], feedbacks[0] if feedbacks else "lean_rejected")
    for script, fb in zip(scripts, feedbacks):
        fb_l = (fb or "").lower()
        if "open goals" in fb_l or "unsolved goals" in fb_l:
            score = 100
        elif "tactic `rewrite` failed" in fb_l or "did not find" in fb_l:
            score = 70
        elif "type mismatch" in fb_l:
            score = 55
        elif "theorem outside exposed set" in fb_l:
            score = 35
        elif "unexpected token" in fb_l or "unknown identifier" in fb_l:
            score = 10
        else:
            score = 25
        if score > best_score:
            best_score = score
            best_pair = (script, fb or "lean_rejected")
    return best_pair


def _split_top_level_tactics(script: str) -> list[str]:
    """Split a tactic block into top-level statements on `;` / newline outside balanced delimiters."""
    inner = _unwrap_tactic_parens(script)
    parts: list[str] = []
    buf: list[str] = []
    depth = 0
    for ch in inner:
        if ch in "([{⟨":
            depth += 1
            buf.append(ch)
        elif ch in ")]}⟩":
            depth = max(0, depth - 1)
            buf.append(ch)
        elif depth == 0 and ch in ";\n":
            seg = "".join(buf).strip()
            if seg:
                parts.append(seg)
            buf.clear()
        else:
            buf.append(ch)
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def extract_prefix_goal_trace(
    pool: Any,
    *,
    raw: str,
    script: str,
    allowed_public: Sequence[str],
    held: Sequence[str] = (),
    authorized_stored: Sequence[StoredRef] = (),
    max_prefixes: int = 6,
    include_simp_plumbing: bool = True,
    deadline: float | None = None,
) -> PrefixGoalTrace:
    """P2: Bisect tactic prefixes in one ~15 ms PROBE_BATCH to recover the exact stuck Lean goal."""
    t0 = time.monotonic()
    parts = _split_top_level_tactics(script)
    if len(parts) <= 1:
        return PrefixGoalTrace(
            valid_prefix="",
            open_goal_state="",
            prefixes_probed=0,
            elapsed_ms=(time.monotonic() - t0) * 1000.0,
        )
    eff_allowed = expand_allowed_public(
        allowed_public, held=held, include_simp_plumbing=include_simp_plumbing
    )
    prefixes = [
        "(" + "; ".join(parts[:k]) + ")"
        for k in range(1, min(len(parts), max_prefixes + 1))
    ]
    items = [
        ProbeItem(raw=raw, script=pf, allowed=eff_allowed, held=tuple(held))
        for pf in prefixes
    ]
    results, _ = pool.probe_batch(
        items,
        authorized_stored=authorized_stored,
        stop_on_first_ok=False,
        deadline=deadline,
    )
    last_prefix = ""
    last_goal = ""
    for pf, res in zip(prefixes, results):
        fb = res.feedback or ""
        if "open goals" in fb.lower() or "unsolved goals" in fb.lower():
            last_prefix = pf
            last_goal = fb
    return PrefixGoalTrace(
        valid_prefix=last_prefix,
        open_goal_state=last_goal,
        prefixes_probed=len(prefixes),
        elapsed_ms=(time.monotonic() - t0) * 1000.0,
    )


def extract_missing_lemma_queries(
    *,
    goal_statement: str = "",
    stuck_subgoal: str = "",
    failed_scripts: Sequence[str] = (),
    current_allowed: Iterable[str] = (),
    held: Iterable[str] = (),
    max_queries: int = 10,
) -> list[str]:
    """P1: Derive targeted public lemma queries from failed scripts and the stuck Lean subgoal."""
    seen: set[str] = set(current_allowed) | set(SAFE_SIMP_PLUMBING)
    held_set = set(held)
    queries: list[str] = []

    def _add(name: str) -> None:
        if name and name not in seen and name not in held_set:
            seen.add(name)
            queries.append(name)

    # Source A: Public qualified names already attempted by failed LLM scripts.
    for sc in failed_scripts:
        for nm in _QUALIFIED_PUBLIC_RE.findall(sc or ""):
            _add(nm)

    # Source B: Operator-derived core lemmas matching the stuck subgoal or goal statement.
    inspect_text = f"{stuck_subgoal or ''}\n{goal_statement or ''}"
    for op, lemma_names in SUBGOAL_OPERATOR_LEMMAS:
        if op in inspect_text:
            for nm in lemma_names:
                _add(nm)

    return queries[: max(0, int(max_queries))]


def extract_head_symbols(statement: str) -> set[str]:
    """Extract qualified constants and core algebraic/list head symbols from a Lean statement."""
    return set(_HEAD_SYMBOL_RE.findall(statement or ""))


def rank_preview_statements(
    goal_statement: str,
    served_payloads: Sequence[Mapping[str, Any]],
    *,
    top_k: int | None = 5,
) -> list[RankedPreviewItem]:
    """P3: Statically rank `ReadOnlyPreviewAdapter.serve(..., details=False)` payloads by symbol overlap.

    Preserves `no_match` candidates while bubbling rewrite-relevant statements to the top
    and capping prompt context to `top_k`.
    """
    goal_syms = extract_head_symbols(goal_statement)
    scored: list[tuple[int, int, RankedPreviewItem]] = []
    for idx, payload in enumerate(served_payloads):
        cand = str(payload.get("candidate") or "")
        stmt = str(payload.get("statement") or "")
        if not cand and not stmt:
            continue
        overlap = tuple(sorted(goal_syms & extract_head_symbols(stmt)))
        scored.append(
            (
                len(overlap),
                idx,
                RankedPreviewItem(
                    candidate=cand,
                    statement=stmt,
                    overlap_tokens=overlap,
                    payload=dict(payload),
                ),
            )
        )
    scored.sort(key=lambda item: (-item[0], -item[1]))
    ranked = [item[2] for item in scored]
    if top_k is not None and top_k > 0:
        return ranked[:top_k]
    return ranked


def verify_speculative_helper(
    pool: Any,
    *,
    raw: str,
    helper_have_tactic: str,
    allowed_public: Sequence[str],
    held: Sequence[str] = (),
    authorized_stored: Sequence[StoredRef] = (),
    include_simp_plumbing: bool = True,
    deadline: float | None = None,
) -> tuple[bool, str]:
    """P3: Pre-verify a standalone `have h : <stmt> := by <proof>` tactic in `vbm-probe-daemon`.

    Returns `(True, feedback)` when the helper elaborates cleanly within the exposed set
    (either closing the goal outright or leaving `open goals` for the main goal with zero errors).
    """
    txt = helper_have_tactic.strip()
    if not txt.startswith("have "):
        return False, "helper tactic must begin with `have `"
    eff_allowed = expand_allowed_public(
        allowed_public, held=held, include_simp_plumbing=include_simp_plumbing
    )
    results, _ = pool.probe_batch(
        [
            ProbeItem(
                raw=raw,
                script=f"({txt})",
                allowed=eff_allowed,
                held=tuple(held),
            )
        ],
        authorized_stored=authorized_stored,
        stop_on_first_ok=False,
        deadline=deadline,
    )
    if not results:
        return False, "no probe result"
    fb = results[0].feedback or ""
    fb_l = fb.lower()
    if results[0].ok or "open goals" in fb_l or "unsolved goals" in fb_l:
        return True, fb
    return False, fb
