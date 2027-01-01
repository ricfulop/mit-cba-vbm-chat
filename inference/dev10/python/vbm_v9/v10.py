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
from pathlib import Path
import re
import time
from typing import Any

from .cslib import resolve_prefer_cslib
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
_CSLIB_QUALIFIED_PUBLIC_RE = re.compile(
    r"\bCslib(?:\.[A-Za-z_][A-Za-z0-9_']*)+\b"
)

# P1 (CSLib): Construct -> targeted CSLib foundation hints when CSLib mode is active.
CSLIB_SUBGOAL_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "TimeM",
        (
            "Cslib.Algorithms.Lean.TimeM.pure",
            "Cslib.Algorithms.Lean.TimeM.bind",
            "Cslib.Algorithms.Lean.TimeM.tick",
        ),
    ),
    (
        "FinAcc",
        (
            "Cslib.Automata.DA.FinAcc",
            "Cslib.Automata.DA.FinAcc.run",
        ),
    ),
    (
        "IsBisimulation",
        (
            "Cslib.LTS.IsBisimulation",
            "Cslib.LTS.Bisimilar",
            "Cslib.LTS.TraceEq",
        ),
    ),
    (
        "Bisimilar",
        (
            "Cslib.LTS.IsBisimulation",
            "Cslib.LTS.Bisimilar",
        ),
    ),
    (
        "TraceEq",
        (
            "Cslib.LTS.TraceEq",
            "Cslib.LTS.Bisimilar",
        ),
    ),
    (
        "CCS",
        (
            "Cslib.CCS.Process",
            "Cslib.CCS.Tr",
            "Cslib.CCS.Terminated",
        ),
    ),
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
class StructuralSignature:
    """Name-invariant structural representation of a Lean statement for retrieval and prompting."""

    relation: str  # "eq" | "iff" | "le" | "lt" | "imp" | "prop"
    head_symbols: tuple[str, ...]
    operators: tuple[str, ...]
    binder_types: tuple[str, ...]
    lhs_tokens: tuple[str, ...]
    rhs_tokens: tuple[str, ...]
    alpha_skeleton: str
    rewrite_hint: str


@dataclass(frozen=True)
class RankedPreviewItem:
    """Statement-first ReadOnlyPreviewAdapter item ranked by static structural overlap."""

    candidate: str
    statement: str
    overlap_tokens: tuple[str, ...]
    payload: dict[str, Any]
    structural_score: float = 0.0
    rewrite_hint: str = ""


@dataclass(frozen=True)
class TurnProgressSample:
    """Per-turn search telemetry for capacity-floor / difficulty-aware escalation."""

    turn: int
    prefix_depth: int
    open_goals: int
    error_rate: float
    blocks_retrieved: int = 0
    blocks_referenced: int = 0
    goal_complexity: float = 0.0


@dataclass(frozen=True)
class EscalationDecision:
    """Structured recommendation when a model is below a target's difficulty floor."""

    action: str  # "continue" | "decompose_subgoals" | "escalate_model"
    below_capacity_floor: bool
    library_rescue_unlikely: bool
    confidence: float
    reasons: tuple[str, ...]
    turns_observed: int
    max_prefix_depth: int
    avg_error_rate: float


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
    prefer_cslib: bool | None = None,
    domain: str | None = None,
    lake_manifest: str | Path | Mapping[str, Any] | None = None,
) -> list[str]:
    """P1: Derive targeted public lemma queries from failed scripts and the stuck Lean subgoal."""
    seen: set[str] = set(current_allowed) | set(SAFE_SIMP_PLUMBING)
    held_set = set(held)
    queries: list[str] = []

    def _add(name: str) -> None:
        if name and name not in seen and name not in held_set:
            seen.add(name)
            queries.append(name)

    failed_blob = "\n".join(sc for sc in failed_scripts if sc)
    cslib_active = resolve_prefer_cslib(
        prefer_cslib,
        domain=domain,
        lake_manifest=lake_manifest,
        goal_statement=goal_statement,
        diagnostic=stuck_subgoal,
        failed_code=failed_blob,
    )

    # Source A: Public qualified names already attempted by failed LLM scripts.
    for sc in failed_scripts:
        for nm in _QUALIFIED_PUBLIC_RE.findall(sc or ""):
            _add(nm)
        if cslib_active:
            for nm in _CSLIB_QUALIFIED_PUBLIC_RE.findall(sc or ""):
                _add(nm)

    # Source B: CSLib construct hints when CSLib mode is active.
    inspect_text = f"{stuck_subgoal or ''}\n{goal_statement or ''}"
    if cslib_active:
        for nm in _CSLIB_QUALIFIED_PUBLIC_RE.findall(inspect_text):
            _add(nm)
        for token, lemma_names in CSLIB_SUBGOAL_HINTS:
            pat = rf"\b{re.escape(token)}\b"
            if re.search(pat, inspect_text) or re.search(pat, failed_blob):
                for nm in lemma_names:
                    _add(nm)

    # Source C: Operator-derived core lemmas matching the stuck subgoal or goal statement.
    for op, lemma_names in SUBGOAL_OPERATOR_LEMMAS:
        if op in inspect_text:
            for nm in lemma_names:
                _add(nm)

    return queries[: max(0, int(max_queries))]


_STRUCT_OPERATORS: tuple[str, ...] = (
    "++",
    ".reverse",
    ".length",
    ".map",
    ".foldl",
    ".foldr",
    ".filter",
    "^",
    "*",
    "+",
    "-",
    "/",
    "%",
    "∣",
    "∈",
    "⊆",
    "∀",
    "∃",
)
_STRUCT_RELATIONS: tuple[tuple[str, str], ...] = (
    ("↔", "iff"),
    ("<->", "iff"),
    ("=", "eq"),
    ("≤", "le"),
    ("<=", "le"),
    ("≥", "le"),
    (">=", "le"),
    ("<", "lt"),
    (">", "lt"),
    ("→", "imp"),
    ("->", "imp"),
)
_BINDER_GROUP_RE = re.compile(r"[\(\{]([A-Za-z0-9_'\s]+?)\s*:\s*([^()\{\}]+)[\)\}]")
_WORD_TOKEN_RE = re.compile(r"\b[A-Za-z_][A-Za-z0-9_']*\b")


def _strip_outer_foralls(statement: str) -> tuple[list[tuple[list[str], str]], str]:
    """Peel leading `∀` / `forall` / bracketed binders and return `(binders, body)`."""
    s = " ".join((statement or "").split())
    # Strip optional declaration header (`theorem Foo ... : ...`) so name never leaks into structure
    s = re.sub(
        r"^(?:(?:private|protected|noncomputable)\s+)*(?:theorem|lemma|def|abbrev|example)\s+[^\s(\[{:=]+\s*",
        "",
        s,
    )
    binders: list[tuple[list[str], str]] = []
    # Collect leading bracketed binders before `:`
    while s and s[0] in "([{":
        close = {"(": ")", "[": "]", "{": "}"}[s[0]]
        depth = 0
        end = -1
        for i, ch in enumerate(s):
            if ch == s[0]:
                depth += 1
            elif ch == close:
                depth -= 1
                if depth == 0:
                    end = i
                    break
        if end == -1:
            break
        inner = s[1:end].strip()
        if ":" in inner:
            lhs, rhs = inner.split(":", 1)
            binders.append((lhs.strip().split(), rhs.strip()))
        s = s[end + 1 :].strip()
    if s.startswith(":") and not s.startswith(":="):
        s = s[1:].strip()
    while True:
        m = re.match(r"^(?:∀|forall)\s+([^,]+),(.+)$", s)
        if not m:
            break
        bseg = m.group(1).strip()
        s = m.group(2).strip()
        groups = _BINDER_GROUP_RE.findall(bseg)
        if groups:
            for lhs, rhs in groups:
                binders.append((lhs.strip().split(), rhs.strip()))
        elif ":" in bseg:
            lhs, rhs = bseg.split(":", 1)
            binders.append((lhs.strip().split(), rhs.strip()))
    # Strip trailing proof if present
    idx_assign = s.find(":=")
    if idx_assign != -1:
        s = s[:idx_assign].strip()
    return binders, s


def _split_top_level_rel(body: str) -> tuple[str, str, str]:
    """Return `(relation_kind, lhs, rhs)` at the outermost top-level relation."""
    # Peel top-level implications to inspect conclusion relation first
    cur = body.strip()
    while True:
        depth = 0
        imp_pos = -1
        imp_len = 0
        for i, ch in enumerate(cur):
            if ch in "([{⟨":
                depth += 1
            elif ch in ")]}⟩":
                depth = max(0, depth - 1)
            elif depth == 0:
                if cur.startswith("→", i):
                    imp_pos, imp_len = i, 1
                    break
                if cur.startswith("->", i):
                    imp_pos, imp_len = i, 2
                    break
        if imp_pos == -1:
            break
        nxt = cur[imp_pos + imp_len :].strip()
        if not nxt:
            break
        cur = nxt

    for op, rkind in _STRUCT_RELATIONS:
        if rkind == "imp":
            continue
        depth = 0
        for i, ch in enumerate(cur):
            if ch in "([{⟨":
                depth += 1
            elif ch in ")]}⟩":
                depth = max(0, depth - 1)
            elif depth == 0 and cur.startswith(op, i):
                # Avoid matching `=` inside `<=` / `>=` / `!=` / `:=`
                if op == "=" and i > 0 and cur[i - 1] in "<>!:":
                    continue
                lhs = cur[:i].strip()
                rhs = cur[i + len(op) :].strip()
                if lhs and rhs:
                    return rkind, lhs, rhs
    return "prop", cur, ""


def extract_structural_signature(statement: str) -> StructuralSignature:
    """Extract a name-invariant structural signature from a Lean statement.

    Alpha-normalizes bound variables (`v0`, `v1`, ...), extracts operators,
    relation kind, and LHS/RHS rewrite tokens so retrieval and prompt rendering
    depend on mathematical structure rather than descriptive theorem identifiers.
    """
    binders, body = _strip_outer_foralls(statement)
    bound_map: dict[str, str] = {}
    binder_types: list[str] = []
    var_idx = 0
    for names, btype in binders:
        binder_types.append(btype)
        for nm in names:
            if nm and nm not in bound_map and _WORD_TOKEN_RE.fullmatch(nm):
                bound_map[nm] = f"v{var_idx}"
                var_idx += 1

    def _alpha_norm(expr: str) -> str:
        if not bound_map:
            return " ".join(expr.split())
        return _WORD_TOKEN_RE.sub(lambda m: bound_map.get(m.group(0), m.group(0)), " ".join(expr.split()))

    norm_body = _alpha_norm(body)
    rel_kind, lhs, rhs = _split_top_level_rel(norm_body)
    head_syms = tuple(sorted(extract_head_symbols(body)))
    ops = tuple(op for op in _STRUCT_OPERATORS if op in body)
    lhs_toks = tuple(sorted(extract_head_symbols(lhs) | {op for op in _STRUCT_OPERATORS if op in lhs}))
    rhs_toks = tuple(sorted(extract_head_symbols(rhs) | {op for op in _STRUCT_OPERATORS if op in rhs}))

    if rel_kind == "eq" and lhs and rhs:
        hint = f"rw: {lhs[:60]} ↦ {rhs[:60]}"
    elif rel_kind == "iff" and lhs and rhs:
        hint = f"iff: {lhs[:55]} ↔ {rhs[:55]}"
    elif rel_kind in ("le", "lt") and lhs and rhs:
        sym = "≤" if rel_kind == "le" else "<"
        hint = f"bound: {lhs[:55]} {sym} {rhs[:55]}"
    else:
        hint = f"{rel_kind}: {norm_body[:80]}"

    return StructuralSignature(
        relation=rel_kind,
        head_symbols=head_syms,
        operators=ops,
        binder_types=tuple(sorted(set(binder_types))),
        lhs_tokens=lhs_toks,
        rhs_tokens=rhs_toks,
        alpha_skeleton=f"{rel_kind}|{' '.join(ops)}|{norm_body[:120]}",
        rewrite_hint=hint,
    )


def anonymize_block_names(
    blocks: Sequence[Mapping[str, Any]],
    *,
    prefix: str = "Stored.B_",
    name_keys: Sequence[str] = ("candidate", "const_name", "name"),
    text_keys: Sequence[str] = ("statement", "lean_code", "pretty_type", "proof"),
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Deterministically replace descriptive block names with opaque IDs (`Stored.B_001`).

    Returns `(anonymized_blocks, opaque_to_original)` for controlled identifier-anonymization
    ablations (e.g., measuring whether a prover relies on descriptive lemma names vs statements).
    """
    orig_to_opaque: dict[str, str] = {}
    opaque_to_orig: dict[str, str] = {}

    for idx, blk in enumerate(blocks, 1):
        orig = ""
        for k in name_keys:
            val = str(blk.get(k) or "").strip()
            if val:
                orig = val
                break
        if orig and orig not in orig_to_opaque:
            opaque = f"{prefix}{idx:03d}"
            orig_to_opaque[orig] = opaque
            opaque_to_orig[opaque] = orig

    # Replace longest names first to avoid prefix collisions
    ordered_pairs = sorted(orig_to_opaque.items(), key=lambda kv: -len(kv[0]))
    patterns = [
        (re.compile(r"(?<![A-Za-z0-9_.'])" + re.escape(orig) + r"(?![A-Za-z0-9_'])"), opq)
        for orig, opq in ordered_pairs
    ]

    def _rewrite(text: str) -> str:
        out = text
        for pat, opq in patterns:
            out = pat.sub(opq, out)
        return out

    anon_out: list[dict[str, Any]] = []
    for blk in blocks:
        rec = dict(blk)
        for k in name_keys:
            val = rec.get(k)
            if isinstance(val, str) and val.strip() in orig_to_opaque:
                rec[k] = orig_to_opaque[val.strip()]
        for k in text_keys:
            val = rec.get(k)
            if isinstance(val, str) and val:
                rec[k] = _rewrite(val)
        if isinstance(rec.get("direct_dep_names"), list):
            rec["direct_dep_names"] = [orig_to_opaque.get(str(d), str(d)) for d in rec["direct_dep_names"]]
        anon_out.append(rec)
    return anon_out, opaque_to_orig


def extract_head_symbols(statement: str) -> set[str]:
    """Extract qualified constants and core algebraic/list head symbols from a Lean statement."""
    return set(_HEAD_SYMBOL_RE.findall(statement or ""))


def rank_preview_statements(
    goal_statement: str,
    served_payloads: Sequence[Mapping[str, Any]],
    *,
    top_k: int | None = 5,
    name_invariant: bool = True,
) -> list[RankedPreviewItem]:
    """P3: Statically rank `ReadOnlyPreviewAdapter.serve(..., details=False)` payloads by structure.

    Uses statement-only structural overlap (head symbols, operators, relation kind,
    and LHS/RHS rewrite subterm alignment) rather than descriptive block identifiers,
    making retrieval invariant to block-name anonymization while preserving `no_match`
    candidates and capping prompt context to `top_k`.
    """
    goal_syms = extract_head_symbols(goal_statement)
    goal_sig = extract_structural_signature(goal_statement) if name_invariant else None
    goal_ops = set(goal_sig.operators) if goal_sig else set()
    goal_all_toks = goal_syms | goal_ops

    scored: list[tuple[float, int, int, RankedPreviewItem]] = []
    for idx, payload in enumerate(served_payloads):
        cand = str(payload.get("candidate") or "")
        stmt = str(payload.get("statement") or "")
        if not cand and not stmt:
            continue
        stmt_syms = extract_head_symbols(stmt)
        overlap = tuple(sorted(goal_syms & stmt_syms))
        if name_invariant and goal_sig is not None:
            sig = extract_structural_signature(stmt)
            op_overlap = set(sig.operators) & goal_ops
            lhs_overlap = set(sig.lhs_tokens) & goal_all_toks
            rhs_overlap = set(sig.rhs_tokens) & goal_all_toks
            type_overlap = set(sig.binder_types) & set(goal_sig.binder_types)
            rel_bonus = 0.5 if (sig.relation == goal_sig.relation and sig.relation != "prop") else 0.0
            rw_bonus = 1.5 * len(lhs_overlap) + 0.75 * len(rhs_overlap) if sig.relation in ("eq", "iff") else 0.0
            score = (
                3.0 * len(overlap)
                + 1.0 * len(op_overlap)
                + 0.4 * len(type_overlap)
                + rel_bonus
                + rw_bonus
            )
            hint = sig.rewrite_hint
        else:
            score = float(len(overlap))
            hint = ""

        scored.append(
            (
                round(score, 4),
                len(overlap),
                idx,
                RankedPreviewItem(
                    candidate=cand,
                    statement=stmt,
                    overlap_tokens=overlap,
                    payload=dict(payload),
                    structural_score=round(score, 4),
                    rewrite_hint=hint,
                ),
            )
        )
    scored.sort(key=lambda item: (-item[0], -item[1], -item[2]))
    ranked = [item[3] for item in scored]
    if top_k is not None and top_k > 0:
        return ranked[:top_k]
    return ranked


def estimate_goal_complexity(statement: str) -> float:
    """Heuristic complexity score (0..100+) for a Lean goal based on binders, constants, and length."""
    sig = extract_structural_signature(statement)
    s = (statement or "").strip()
    quant_count = s.count("∀") + s.count("∃") + len(re.findall(r"\b(?:forall|exists)\b", s))
    score = (
        4.0 * len(sig.binder_types)
        + 2.5 * len(sig.head_symbols)
        + 1.5 * len(sig.operators)
        + 3.0 * quant_count
        + min(40.0, len(s) / 25.0)
    )
    return round(score, 2)


class CapacityFloorMonitor:
    """Detects when a prover model is below a target's difficulty floor.

    Empirically, a smaller model far below the difficulty of a frontier target is
    not rescued by injecting additional library blocks (e.g., 30B solved 0/60 frontier
    targets without blocks and only 2/60 with blocks). Tracking turn-over-turn prefix
    depth, elaboration/syntax error rates, and block utilization lets controllers
    escalate early to a stronger model or explicit subgoal decomposition instead of
    burning retrieval turns.
    """

    def __init__(
        self,
        *,
        min_turns_for_escalation: int = 2,
        high_error_threshold: float = 0.85,
        high_complexity_threshold: float = 28.0,
    ) -> None:
        self.min_turns_for_escalation = max(1, int(min_turns_for_escalation))
        self.high_error_threshold = float(high_error_threshold)
        self.high_complexity_threshold = float(high_complexity_threshold)
        self._samples: list[TurnProgressSample] = []

    @property
    def samples(self) -> tuple[TurnProgressSample, ...]:
        return tuple(self._samples)

    def record(self, sample: TurnProgressSample) -> EscalationDecision:
        self._samples.append(sample)
        return self.assess()

    def assess(self) -> EscalationDecision:
        n = len(self._samples)
        if n == 0:
            return EscalationDecision(
                action="continue",
                below_capacity_floor=False,
                library_rescue_unlikely=False,
                confidence=0.0,
                reasons=(),
                turns_observed=0,
                max_prefix_depth=0,
                avg_error_rate=0.0,
            )

        max_depth = max(s.prefix_depth for s in self._samples)
        avg_err = sum(s.error_rate for s in self._samples) / n
        max_complexity = max(s.goal_complexity for s in self._samples)
        total_retrieved = sum(s.blocks_retrieved for s in self._samples)
        total_referenced = sum(s.blocks_referenced for s in self._samples)
        recent = self._samples[-self.min_turns_for_escalation :]
        stalled_depth = len(recent) >= self.min_turns_for_escalation and all(
            s.prefix_depth == recent[0].prefix_depth for s in recent
        )

        reasons: list[str] = []
        if n >= self.min_turns_for_escalation and max_depth == 0 and avg_err >= self.high_error_threshold:
            reasons.append(
                f"zero valid tactic prefix across {n} turns (avg error rate {avg_err:.0%})"
            )
        if n >= self.min_turns_for_escalation and total_retrieved > 0 and total_referenced == 0 and max_depth == 0:
            reasons.append(
                f"retrieved {total_retrieved} library block(s) with 0 usable applications"
            )
        if stalled_depth and max_complexity >= self.high_complexity_threshold:
            reasons.append(
                f"stalled at prefix depth {max_depth} on high-complexity goal ({max_complexity:.1f})"
            )

        below_floor = (
            n >= self.min_turns_for_escalation
            and max_depth == 0
            and (avg_err >= self.high_error_threshold or (total_retrieved > 0 and total_referenced == 0))
        )
        library_rescue_unlikely = below_floor and (
            total_retrieved > 0 or max_complexity >= self.high_complexity_threshold
        )

        if below_floor and (avg_err >= self.high_error_threshold or max_complexity >= self.high_complexity_threshold):
            action = "escalate_model"
            confidence = min(0.95, 0.55 + 0.15 * len(reasons) + 0.05 * (n - self.min_turns_for_escalation))
        elif stalled_depth and n >= self.min_turns_for_escalation:
            action = "decompose_subgoals"
            if not reasons:
                reasons.append(f"tactic prefix depth stalled at {max_depth} across last {len(recent)} turns")
            confidence = min(0.85, 0.45 + 0.15 * len(reasons))
        else:
            action = "continue"
            confidence = 0.2

        return EscalationDecision(
            action=action,
            below_capacity_floor=below_floor,
            library_rescue_unlikely=library_rescue_unlikely,
            confidence=round(confidence, 3),
            reasons=tuple(reasons),
            turns_observed=n,
            max_prefix_depth=max_depth,
            avg_error_rate=round(avg_err, 4),
        )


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
