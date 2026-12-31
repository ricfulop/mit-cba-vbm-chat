"""Evaluation Rigor, Dual-Scope Reporting, Anonymization & Contamination Controls for VBM.

Directly addresses key empirical limitations of theorem-proving library evaluations:
1. **Dual-scope reporting**: separates *reuse-possible* subsets (targets whose reference
   proof depends on withheld lemmas — conditional lift) from *unselected arbitrary*
   targets (unconditional corpus-wide lift and overhead on non-reuse targets).
2. **Multi-run statistical rigor**: Wilson 95% CIs, multi-seed mean/std/CI, unbiased
   pass@k, exact two-sided McNemar p-values, paired bootstrap 95% CIs, and automatic
   ``single_run_warning`` flags whenever ``n_runs < 2``.
3. **Identifier-anonymization ablations**: quantifies descriptive-vs-opaque block-name
   gaps (pp + paired CI) so statement-level reuse is separated from identifier hints.
4. **Contamination & memorization controls**: normalized n-gram overlap against public
   corpora, source-date vs model-cutoff provenance tagging, and deterministic
   alpha-renamed fresh-symbol control variant generation.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
import math
import random
import re
from typing import Any

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_']*|[0-9]+|[∀∃→↔≤≥≠∧∨¬+\-*/^=<>:.,()\[\]{}]")
_LEAN_KEYWORDS = frozenset(
    {
        "theorem", "lemma", "def", "abbrev", "example", "axiom", "forall", "exists",
        "by", "have", "show", "let", "in", "fun", "match", "with", "if", "then", "else",
        "Nat", "Int", "Rat", "Real", "Complex", "Prop", "Type", "Sort", "Bool", "List",
        "Array", "Option", "Fin", "True", "False", "And", "Or", "Not", "Eq", "Iff",
    }
)


def wilson_ci95(successes: int, total: int, z: float = 1.959963984540054) -> tuple[float, float]:
    """Return 95% Wilson score interval `(low, high)` in `[0, 1]`."""
    if total <= 0:
        return (0.0, 0.0)
    p = max(0.0, min(1.0, successes / total))
    denom = 1.0 + (z * z) / total
    center = (p + (z * z) / (2.0 * total)) / denom
    half = (z / denom) * math.sqrt((p * (1.0 - p)) / total + (z * z) / (4.0 * total * total))
    return (round(max(0.0, center - half), 4), round(min(1.0, center + half), 4))


def unbiased_pass_at_k(n: int, c: int, k: int) -> float:
    """Unbiased pass@k estimator `1 - C(n - c, k) / C(n, k)` (Chen et al., 2021)."""
    if n <= 0 or k <= 0:
        return 0.0
    k = min(k, n)
    if c <= 0:
        return 0.0
    if n - c < k:
        return 1.0
    return round(1.0 - (math.comb(n - c, k) / math.comb(n, k)), 6)


def mcnemar_exact_pvalue(b: int, c: int) -> float:
    """Exact two-sided McNemar test p-value for discordant paired counts `(b, c)`.

    `b` = baseline pass & treatment fail; `c` = baseline fail & treatment pass.
    """
    n = b + c
    if n <= 0:
        return 1.0
    k = min(b, c)
    # Two-sided exact binomial tail P(Bin(n, 0.5) <= k) * 2
    tail = sum(math.comb(n, i) for i in range(k + 1)) * (0.5**n)
    return round(min(1.0, 2.0 * tail), 6)


def paired_bootstrap_delta_ci(
    baseline: Sequence[bool | int],
    treatment: Sequence[bool | int],
    *,
    n_resamples: int = 2000,
    seed: int = 0,
) -> dict[str, Any]:
    """Compute paired delta (treatment - baseline) in percentage points with bootstrap 95% CI."""
    if len(baseline) != len(treatment):
        raise ValueError("baseline and treatment outcome lists must have equal length")
    n = len(baseline)
    if n == 0:
        return {
            "n_targets": 0,
            "baseline_rate": 0.0,
            "treatment_rate": 0.0,
            "delta_pp": 0.0,
            "ci95_pp": [0.0, 0.0],
            "discordant_b_only": 0,
            "discordant_t_only": 0,
            "mcnemar_p": 1.0,
        }
    base_i = [1 if bool(x) else 0 for x in baseline]
    trt_i = [1 if bool(x) else 0 for x in treatment]
    diffs = [t - b for b, t in zip(base_i, trt_i)]
    b_only = sum(1 for b, t in zip(base_i, trt_i) if b == 1 and t == 0)
    t_only = sum(1 for b, t in zip(base_i, trt_i) if b == 0 and t == 1)
    base_rate = sum(base_i) / n
    trt_rate = sum(trt_i) / n
    delta_pp = (trt_rate - base_rate) * 100.0

    rng = random.Random(seed)
    boot: list[float] = []
    for _ in range(max(100, int(n_resamples))):
        s = sum(diffs[rng.randrange(n)] for _ in range(n))
        boot.append((s / n) * 100.0)
    boot.sort()
    lo = boot[int(0.025 * len(boot))]
    hi = boot[min(len(boot) - 1, int(0.975 * len(boot)))]

    return {
        "n_targets": n,
        "baseline_solved": sum(base_i),
        "treatment_solved": sum(trt_i),
        "baseline_rate": round(base_rate, 4),
        "baseline_wilson_ci95": list(wilson_ci95(sum(base_i), n)),
        "treatment_rate": round(trt_rate, 4),
        "treatment_wilson_ci95": list(wilson_ci95(sum(trt_i), n)),
        "delta_pp": round(delta_pp, 2),
        "ci95_pp": [round(lo, 2), round(hi, 2)],
        "discordant_b_only": b_only,
        "discordant_t_only": t_only,
        "mcnemar_p": mcnemar_exact_pvalue(b_only, t_only),
    }


def multi_run_comparison(
    runs_baseline: Sequence[Sequence[bool | int]],
    runs_treatment: Sequence[Sequence[bool | int]],
    *,
    k_values: Sequence[int] = (1,),
    seed: int = 0,
) -> dict[str, Any]:
    """Aggregate multi-run paired evaluations and flag single-run comparisons explicitly.

    Each element of ``runs_baseline`` / ``runs_treatment`` is one independent seed/run's
    binary solved vector across the exact same ordered targets.
    """
    if not runs_baseline or not runs_treatment:
        raise ValueError("at least one run is required for baseline and treatment")
    n_runs = min(len(runs_baseline), len(runs_treatment))
    n_targets = len(runs_baseline[0])
    for r in (*runs_baseline[:n_runs], *runs_treatment[:n_runs]):
        if len(r) != n_targets:
            raise ValueError("all runs must cover the same number of targets")

    base_rates = [(sum(1 for x in r if bool(x)) / n_targets) if n_targets else 0.0 for r in runs_baseline[:n_runs]]
    trt_rates = [(sum(1 for x in r if bool(x)) / n_targets) if n_targets else 0.0 for r in runs_treatment[:n_runs]]
    deltas_pp = [(t - b) * 100.0 for b, t in zip(base_rates, trt_rates)]

    def _mean_std(xs: Sequence[float]) -> tuple[float, float]:
        if not xs:
            return 0.0, 0.0
        m = sum(xs) / len(xs)
        if len(xs) < 2:
            return round(m, 4), 0.0
        var = sum((x - m) ** 2 for x in xs) / (len(xs) - 1)
        return round(m, 4), round(math.sqrt(var), 4)

    b_mean, b_std = _mean_std(base_rates)
    t_mean, t_std = _mean_std(trt_rates)
    d_mean, d_std = _mean_std(deltas_pp)

    # Per-target pass@k across runs
    pass_k_baseline: dict[str, float] = {}
    pass_k_treatment: dict[str, float] = {}
    for k in sorted({int(kv) for kv in k_values if int(kv) >= 1}):
        if k > n_runs:
            continue
        if n_targets > 0:
            pb = sum(
                unbiased_pass_at_k(n_runs, sum(1 for r in runs_baseline[:n_runs] if bool(r[i])), k)
                for i in range(n_targets)
            ) / n_targets
            pt = sum(
                unbiased_pass_at_k(n_runs, sum(1 for r in runs_treatment[:n_runs] if bool(r[i])), k)
                for i in range(n_targets)
            ) / n_targets
        else:
            pb, pt = 0.0, 0.0
        pass_k_baseline[f"pass@{k}"] = round(pb, 4)
        pass_k_treatment[f"pass@{k}"] = round(pt, 4)

    # Paired bootstrap on per-target mean solve rate (or run-0 binary when n_runs == 1)
    if n_runs == 1:
        paired = paired_bootstrap_delta_ci(runs_baseline[0], runs_treatment[0], seed=seed)
    else:
        # Target-level majority / any-run McNemar + bootstrap over target-level mean deltas
        b_target_means = [sum(1 for r in runs_baseline[:n_runs] if bool(r[i])) / n_runs for i in range(n_targets)]
        t_target_means = [sum(1 for r in runs_treatment[:n_runs] if bool(r[i])) / n_runs for i in range(n_targets)]
        diffs = [t - b for b, t in zip(b_target_means, t_target_means)]
        rng = random.Random(seed)
        boot = []
        if n_targets > 0:
            for _ in range(2000):
                s = sum(diffs[rng.randrange(n_targets)] for _ in range(n_targets))
                boot.append((s / n_targets) * 100.0)
            boot.sort()
            ci95 = [round(boot[int(0.025 * len(boot))], 2), round(boot[min(len(boot) - 1, int(0.975 * len(boot)))], 2)]
        else:
            ci95 = [0.0, 0.0]
        b_maj = [m >= 0.5 for m in b_target_means]
        t_maj = [m >= 0.5 for m in t_target_means]
        b_only = sum(1 for b, t in zip(b_maj, t_maj) if b and not t)
        t_only = sum(1 for b, t in zip(b_maj, t_maj) if not b and t)
        paired = {
            "n_targets": n_targets,
            "delta_pp": round(d_mean, 2),
            "ci95_pp": ci95,
            "majority_discordant_b_only": b_only,
            "majority_discordant_t_only": t_only,
            "majority_mcnemar_p": mcnemar_exact_pvalue(b_only, t_only),
        }

    warnings: list[str] = []
    if n_runs < 2:
        warnings.append(
            "Single-run comparison (n_runs=1): run-to-run sampling variance is unmeasured; "
            "repeat with >=3 seeds before drawing strong comparative conclusions."
        )

    return {
        "n_runs": n_runs,
        "n_targets": n_targets,
        "single_run_warning": n_runs < 2,
        "warnings": warnings,
        "baseline": {"mean_rate": b_mean, "std_rate": b_std, "per_run_rates": [round(x, 4) for x in base_rates], **pass_k_baseline},
        "treatment": {"mean_rate": t_mean, "std_rate": t_std, "per_run_rates": [round(x, 4) for x in trt_rates], **pass_k_treatment},
        "delta_pp": {"mean": round(d_mean, 2), "std": round(d_std, 2), "per_run": [round(x, 2) for x in deltas_pp]},
        "paired_test": paired,
    }


def summarize_dual_scope_eval(
    records: Sequence[Mapping[str, Any]],
    *,
    seed: int = 0,
) -> dict[str, Any]:
    """Summarize VBM lift separately for conditional reuse-possible vs unselected arbitrary targets.

    Each record should contain:
      - ``target_id``: str
      - ``scope``: ``"reuse_possible"`` | ``"arbitrary_unselected"`` (also accepts ``"unselected"``)
      - ``baseline_solved``: bool
      - ``vbm_solved``: bool
      - Optional ``baseline_tokens``, ``vbm_tokens``, ``baseline_ms``, ``vbm_ms``.
    """
    by_scope: dict[str, list[Mapping[str, Any]]] = {
        "reuse_possible": [],
        "arbitrary_unselected": [],
    }
    for rec in records:
        raw_scope = str(rec.get("scope") or "reuse_possible").strip().lower()
        key = "arbitrary_unselected" if raw_scope in ("arbitrary_unselected", "unselected", "arbitrary") else "reuse_possible"
        by_scope[key].append(rec)

    def _agg_slice(items: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
        base = [bool(r.get("baseline_solved")) for r in items]
        vbm = [bool(r.get("vbm_solved")) for r in items]
        stats = paired_bootstrap_delta_ci(base, vbm, seed=seed)
        tok_overhead: list[float] = []
        lat_overhead: list[float] = []
        for r in items:
            if r.get("baseline_tokens") is not None and r.get("vbm_tokens") is not None:
                tok_overhead.append(float(r["vbm_tokens"]) - float(r["baseline_tokens"]))
            if r.get("baseline_ms") is not None and r.get("vbm_ms") is not None:
                lat_overhead.append(float(r["vbm_ms"]) - float(r["baseline_ms"]))
        stats["mean_token_overhead"] = round(sum(tok_overhead) / len(tok_overhead), 1) if tok_overhead else None
        stats["mean_latency_overhead_ms"] = round(sum(lat_overhead) / len(lat_overhead), 1) if lat_overhead else None
        return stats

    conditional = _agg_slice(by_scope["reuse_possible"])
    unconditional = _agg_slice(by_scope["arbitrary_unselected"])
    combined = _agg_slice(records)

    caveats: list[str] = []
    if not by_scope["arbitrary_unselected"]:
        caveats.append(
            "Only reuse-possible targets were supplied (targets whose reference proofs depend on withheld lemmas). "
            "Results quantify conditional reuse where reuse is possible, not how often arbitrary theorems benefit."
        )
    if not by_scope["reuse_possible"]:
        caveats.append("Only unselected arbitrary targets were supplied; conditional reuse-possible efficiency is unmeasured.")

    return {
        "total_targets": len(records),
        "conditional_reuse_possible": conditional,
        "unconditional_arbitrary": unconditional,
        "combined": combined,
        "has_unselected_control": len(by_scope["arbitrary_unselected"]) > 0,
        "scope_caveats": caveats,
    }


def compare_named_vs_anonymized(
    named_outcomes: Sequence[bool | int],
    anonymized_outcomes: Sequence[bool | int],
    *,
    seed: int = 0,
) -> dict[str, Any]:
    """Quantify identifier-name dependence (`named` vs `anonymized` opaque block names)."""
    comp = paired_bootstrap_delta_ci(anonymized_outcomes, named_outcomes, seed=seed)
    gap_pp = comp["delta_pp"]  # positive => descriptive names boosted success over anonymized
    return {
        "n_targets": comp["n_targets"],
        "named_rate": comp["treatment_rate"],
        "anonymized_rate": comp["baseline_rate"],
        "name_dependence_pp": gap_pp,
        "ci95_pp": comp["ci95_pp"],
        "mcnemar_p": comp["mcnemar_p"],
        "significant_name_leakage": bool(gap_pp > 0 and comp["mcnemar_p"] < 0.05),
    }


def _normalized_tokens(statement: str) -> list[str]:
    toks = _TOKEN_RE.findall(statement or "")
    out: list[str] = []
    for t in toks:
        if t in _LEAN_KEYWORDS or not t[0].isalpha():
            out.append(t)
        else:
            out.append(t.lower())
    return out


def _ngrams(tokens: Sequence[str], n: int) -> set[tuple[str, ...]]:
    if len(tokens) < n or n <= 0:
        return {tuple(tokens)} if tokens else set()
    return {tuple(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def audit_contamination_risk(
    statement: str,
    *,
    reference_corpus: Sequence[str] = (),
    source_date_iso: str | None = None,
    model_cutoff_iso: str | None = None,
    ngram_n: int = 4,
    high_overlap_threshold: float = 0.6,
) -> dict[str, Any]:
    """Estimate public-source contamination risk via n-gram overlap & training-cutoff provenance."""
    q_toks = _normalized_tokens(statement)
    q_grams = _ngrams(q_toks, ngram_n)
    max_containment = 0.0
    best_match_index: int | None = None

    for idx, ref in enumerate(reference_corpus):
        r_grams = _ngrams(_normalized_tokens(ref), ngram_n)
        if not q_grams or not r_grams:
            continue
        inter = len(q_grams & r_grams)
        containment = inter / len(q_grams)
        if containment > max_containment:
            max_containment = containment
            best_match_index = idx

    pre_cutoff = False
    post_cutoff = False
    if source_date_iso and model_cutoff_iso:
        pre_cutoff = str(source_date_iso).strip() <= str(model_cutoff_iso).strip()
        post_cutoff = not pre_cutoff

    if max_containment >= high_overlap_threshold:
        status = "high_overlap_flagged"
    elif pre_cutoff:
        status = "pre_cutoff_possible_exposure"
    elif post_cutoff:
        status = "post_cutoff_clean"
    else:
        status = "unverified_provenance"

    return {
        "provenance_status": status,
        "max_ngram_containment": round(max_containment, 4),
        "best_match_index": best_match_index,
        "ngram_n": ngram_n,
        "source_date_iso": source_date_iso,
        "model_cutoff_iso": model_cutoff_iso,
        "fresh_symbol_control_recommended": status != "post_cutoff_clean",
    }


def generate_fresh_symbol_variant(
    statement: str,
    *,
    seed: int = 0,
    decl_prefix: str = "fresh_target",
) -> dict[str, Any]:
    """Deterministically alpha-rename bound variables and declaration name for memorization tests.

    Preserves mathematical meaning while stripping descriptive declaration & binder names so
    evaluations can distinguish genuine symbolic reasoning from surface-name memorization.
    """
    rng = random.Random(seed)
    src = (statement or "").strip()
    rename_map: dict[str, str] = {}

    # Rename declaration identifier if present
    m_decl = re.match(
        r"^((?:(?:private|protected|noncomputable)\s+)*(?:theorem|lemma|def|abbrev)\s+)([^\s(\[{:=]+)",
        src,
    )
    out = src
    if m_decl:
        old_decl = m_decl.group(2)
        new_decl = f"{decl_prefix}_{rng.randint(1000, 9999)}"
        rename_map[old_decl] = new_decl
        out = m_decl.group(1) + new_decl + out[m_decl.end() :]

    # Collect explicit bound variable names from `(x y : T)` and `∀ x : T,`
    bound_vars: list[str] = []
    for grp in re.findall(r"[\(\{]([A-Za-z_][A-Za-z0-9_'\s]*?)\s*:\s*[^()\{\}:]+[\)\}]", out):
        for v in grp.strip().split():
            if v not in _LEAN_KEYWORDS and v not in bound_vars and not v.startswith("h"):
                bound_vars.append(v)
    for grp in re.findall(r"(?:∀|forall)\s+([A-Za-z_][A-Za-z0-9_'\s]*?)\s*:", out):
        for v in grp.strip().split():
            if v not in _LEAN_KEYWORDS and v not in bound_vars:
                bound_vars.append(v)

    pool = [f"u_{i}" for i in range(1, max(20, len(bound_vars) + 5))]
    rng.shuffle(pool)
    for v, fresh in zip(bound_vars, pool):
        rename_map[v] = fresh
        out = re.sub(rf"(?<![A-Za-z0-9_.']){re.escape(v)}(?![A-Za-z0-9_'])", fresh, out)

    return {
        "original": src,
        "variant": out,
        "seed": seed,
        "rename_map": rename_map,
    }
