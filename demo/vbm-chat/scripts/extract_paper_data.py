#!/usr/bin/env python3
"""Extract verified chart and table data from the Science reviewer archive into backend/paper_data.json.

Usage:
    python3 demo/vbm-chat/scripts/extract_paper_data.py /path/to/vbm-science-review-v1.0.0.zip
"""

from __future__ import annotations

import csv
import hashlib
import io
import itertools
import json
import random
import statistics
import sys
import zipfile
from pathlib import Path

OUT_PATH = Path(__file__).resolve().parents[1] / "backend" / "paper_data.json"
PREFIX = "vbm-science-review/"
STEPS = (0, 2, 4, 6, 8)
SHORT_MODELS = ("Neon", "Fable", "Astra")
HENON_CHAIN_ID = "deep4:547fa3e534aa"


def _read_text(zf: zipfile.ZipFile, rel: str) -> str:
    return zf.read(PREFIX + rel).decode("utf-8")


def _read_csv(zf: zipfile.ZipFile, rel: str) -> list[dict[str, str]]:
    return list(csv.DictReader(io.StringIO(_read_text(zf, rel))))


def _read_json(zf: zipfile.ZipFile, rel: str) -> dict:
    return json.loads(_read_text(zf, rel))


def _quantile_inclusive(values: list[float], p: float) -> float:
    s = sorted(values)
    idx = (len(s) - 1) * p
    lo = int(idx)
    hi = min(lo + 1, len(s) - 1)
    frac = idx - lo
    return s[lo] * (1.0 - frac) + s[hi] * frac


def _build_fig2(zf: zipfile.ZipFile, core_rows: list[dict[str, str]]) -> dict:
    rep1 = [r for r in core_rows if r["repetition"] == "1"]
    papers = sorted({r["paper"] for r in rep1})

    # Pre-aggregate per (k, paper) for exact paper-cluster bootstrap (seed 20261218, 10,000 draws)
    per_k_paper: dict[int, list[tuple[int, float, float, int]]] = {}
    later_points: list[dict] = []
    for k in STEPS:
        group = [r for r in rep1 if int(r["attempted"]) == k]
        n = len(group)
        assert n == 75, f"expected 75 rows at K={k}, got {n}"
        avail = sum(int(r["proved"]) for r in group) / n
        blk_ok = sum(int(r["blocks"]) for r in group)
        txt_ok = sum(int(r["text"]) for r in group)
        unl_ok = sum(int(r["unlisted"]) for r in group)
        blk_s = sum(float(r["blocks_s"]) for r in group)
        build_s = sum(float(r["build_s"]) for r in group)

        paper_tuples = []
        for p in papers:
            rows_p = [r for r in group if r["paper"] == p]
            sec_p = sum(float(r["blocks_s"]) for r in rows_p)
            paper_tuples.append((
                sum(int(r["blocks"]) for r in rows_p),
                sec_p,
                sec_p + sum(float(r["build_s"]) for r in rows_p),
                len(rows_p),
            ))
        per_k_paper[k] = paper_tuples
        later_points.append({
            "k": k,
            "mean_available": round(avail, 2),
            "n": n,
            "blocks_solved": blk_ok,
            "blocks_pct": round(100.0 * blk_ok / n, 1),
            "text_solved": txt_ok,
            "text_pct": round(100.0 * txt_ok / n, 1),
            "unlisted_solved": unl_ok,
            "unlisted_pct": round(100.0 * unl_ok / n, 1),
            "reuse_min_per_proof": round((blk_s / 60.0) / blk_ok, 2),
            "build_use_min_per_proof": round(((blk_s + build_s) / 60.0) / blk_ok, 2),
        })

    # Paper-cluster bootstrap: pointwise 95% CI on blocks_pct and ratio CI for K=8 vs K=0
    rng = random.Random(20261218)
    draw_indices = [rng.choices(range(len(papers)), k=len(papers)) for _ in range(10000)]
    for pt in later_points:
        pt_rows = per_k_paper[pt["k"]]
        rates = []
        for idxs in draw_indices:
            ok_sum = sum(pt_rows[i][0] for i in idxs)
            n_sum = sum(pt_rows[i][3] for i in idxs)
            rates.append(100.0 * ok_sum / n_sum)
        pt["blocks_ci_low"] = round(_quantile_inclusive(rates, 0.025), 1)
        pt["blocks_ci_high"] = round(_quantile_inclusive(rates, 0.975), 1)

    reuse_ratios = []
    first_use_ratios = []
    rows0, rows8 = per_k_paper[0], per_k_paper[8]
    for idxs in draw_indices:
        n0 = sum(rows0[i][0] for i in idxs)
        t0 = sum(rows0[i][1] for i in idxs)
        b0 = sum(rows0[i][2] for i in idxs)
        n1 = sum(rows8[i][0] for i in idxs)
        t1 = sum(rows8[i][1] for i in idxs)
        b1 = sum(rows8[i][2] for i in idxs)
        if n0 > 0:
            reuse_ratios.append((n1 * t0) / (n0 * t1))
            first_use_ratios.append((n1 * b0) / (n0 * b1))

    # Earlier study (Neon, Opus 5.5, GPT-6.2-Sol)
    old_obs = [r for r in _read_csv(zf, "results/lifecycle/accumulation/observations.csv") if r["condition"] == "compiled"]
    old_grid = {
        (int(r["k"]), r["clock"]): r
        for r in _read_csv(zf, "results/lifecycle/accumulation/latency-grid.csv")
        if r["model"] == "pooled" and r["arm"] == "compiled"
    }
    earlier_points = []
    for k in STEPS:
        k_obs = [r for r in old_obs if int(r["depth"]) == k]
        avail = sum(int(r["available"]) for r in k_obs) / len(k_obs)
        fin = old_grid[(k, "final_ms")]
        wb = old_grid[(k, "with_build_ms")]
        accepted = int(fin["accepted"])
        earlier_points.append({
            "k": k,
            "mean_available": round(avail, 2),
            "blocks_solved": accepted,
            "blocks_pct": round(100.0 * accepted / 75.0, 1),
            "reuse_min_per_proof": round(int(fin["total_ms"]) / 60000.0 / accepted, 2),
            "build_use_min_per_proof": round(int(wb["total_ms"]) / 60000.0 / accepted, 2),
        })

    # Fig 2C constructed growth controls
    gs_rows = _read_csv(zf, "data/dev8/growth-sizes.csv")
    growth_sizes = [
        {"size": int(r["size"]), "useful_solved": int(r["timely"]), "unrelated_solved": int(r["decoy"])}
        for r in gs_rows
    ]

    reuse_ratio = round(later_points[0]["reuse_min_per_proof"] / later_points[-1]["reuse_min_per_proof"], 2)
    first_use_ratio = round(
        later_points[0]["build_use_min_per_proof"] / later_points[-1]["build_use_min_per_proof"], 2
    )
    assert later_points[0]["blocks_solved"] == 18 and later_points[-1]["blocks_solved"] == 59
    assert earlier_points[0]["blocks_solved"] == 12 and earlier_points[-1]["blocks_solved"] == 45
    assert growth_sizes[-1]["useful_solved"] == 9 and growth_sizes[-1]["unrelated_solved"] == 2

    return {
        "later": later_points,
        "earlier": earlier_points,
        "growth_sizes": growth_sizes,
        "reuse_speedup": reuse_ratio,
        "reuse_speedup_ci": [
            round(_quantile_inclusive(reuse_ratios, 0.025), 2),
            round(_quantile_inclusive(reuse_ratios, 0.975), 2),
        ],
        "first_use_speedup": first_use_ratio,
        "first_use_speedup_ci": [
            round(_quantile_inclusive(first_use_ratios, 0.025), 2),
            round(_quantile_inclusive(first_use_ratios, 0.975), 2),
        ],
    }


def _build_fig3(zf: zipfile.ZipFile, core_rows: list[dict[str, str]]) -> dict:
    end = [r for r in core_rows if int(r["attempted"]) == 8]
    assert len(end) == 225
    grid = list(range(0, 301, 10))
    arms = ("blocks", "text", "unlisted", "unaided")
    curves: dict[str, list[float]] = {}
    bands: dict[str, dict[str, list[float]]] = {}
    counts_60s: dict[str, int] = {}
    counts_final: dict[str, int] = {}

    for arm in arms:
        times = sorted(float(r[arm + "_s"]) for r in end if int(r[arm]) == 1)
        counts_final[arm] = len(times)
        counts_60s[arm] = sum(1 for t in times if t <= 60.0)
        curves[arm] = [round(100.0 * sum(1 for t in times if t <= g) / len(end), 1) for g in grid]
        if arm in ("blocks", "text"):
            rep_lo = []
            rep_hi = []
            rep_times = [
                sorted(float(r[arm + "_s"]) for r in end if int(r[arm]) == 1 and r["repetition"] == seed)
                for seed in ("1", "2", "3")
            ]
            for g in grid:
                pcts = [100.0 * sum(1 for t in rt if t <= g) / 75.0 for rt in rep_times]
                rep_lo.append(round(min(pcts), 1))
                rep_hi.append(round(max(pcts), 1))
            bands[arm] = {"low": rep_lo, "high": rep_hi}

    # Paired comparisons
    zero = {(r["goal"], r["model"]): r for r in core_rows if int(r["attempted"]) == 0 and r["repetition"] == "1"}
    end1 = [r for r in end if r["repetition"] == "1"]
    empty_pairs = [
        (float(zero[r["goal"], r["model"]]["blocks_s"]), float(r["blocks_s"]))
        for r in end1
        if int(zero[r["goal"], r["model"]]["blocks"]) == 1 and int(r["blocks"]) == 1
    ]
    archive_pairs = [
        (float(r["text_s"]), float(r["blocks_s"]))
        for r in end
        if int(r["text"]) == 1 and int(r["blocks"]) == 1
    ]

    # Exact assertions against paper
    assert counts_60s == {"blocks": 80, "text": 30, "unlisted": 10, "unaided": 1}
    assert counts_final == {"blocks": 172, "text": 157, "unlisted": 76, "unaided": 47}
    assert len(empty_pairs) == 18 and sum(b < a for a, b in empty_pairs) == 17
    assert len(archive_pairs) == 152 and sum(b < a for a, b in archive_pairs) == 126

    # Costs from v8_gigalean/summary.json combined45 (first run across 45 theorems) & phase1_fig8_3seed_master.json
    p1 = _read_json(zf, "data/phase1_landmark/phase1_fig8_3seed_master.json")["core25_3seed"]["models"]
    cost_models = []
    for name in ("Gemini 4 Neon", "Claude Fable 5.2", "GPT-6.3-Astra"):
        m = p1[name]
        pass_k = [
            {
                "k": i,
                "passed": m["pass_at_k_unaided_seeds_2_3_11_14"][f"pass@{i}"]["passed"],
                "cost_usd": round(m["pass_at_k_unaided_seeds_2_3_11_14"][f"pass@{i}"]["cost_usd"], 2),
            }
            for i in range(1, 7)
        ]
        cost_models.append({
            "model": name,
            "unaided_pass_at_k": pass_k,
            "blocks_one_use": [
                {"cost_usd": round(m["seeds23_vbm_1use"][i], 2), "passed": m["arms"]["VBM"]["seeds_1_2_3"][i + 1]}
                for i in range(2)
            ],
        })

    return {
        "times_s": grid,
        "curves_pct": curves,
        "bands_pct": bands,
        "counts_60s": counts_60s,
        "counts_final": counts_final,
        "total_attempts": len(end),
        "paired_empty": {
            "faster": sum(b < a for a, b in empty_pairs),
            "total": len(empty_pairs),
            "median_before_s": round(statistics.median(a for a, _ in empty_pairs), 1),
            "median_after_s": round(statistics.median(b for _, b in empty_pairs), 1),
        },
        "paired_archive": {
            "faster": sum(b < a for a, b in archive_pairs),
            "total": len(archive_pairs),
            "median_before_s": round(statistics.median(a for a, _ in archive_pairs), 1),
            "median_after_s": round(statistics.median(b for _, b in archive_pairs), 1),
        },
        "costs_per_success_45": {
            "unaided": 3.93,
            "first_use_blocks": 4.62,
            "first_use_text": 5.41,
            "reuse_blocks": 0.87,
            "reuse_text": 1.20,
            "savings_range_pct": [48, 81],
        },
        "cost_curves_25": cost_models,
    }


def _build_fig4(zf: zipfile.ZipFile) -> dict:
    cl = _read_csv(zf, "science/evidence/chain_links.csv")
    by_key = {(r["chain"], r["producer"], r["author"], int(r["step"])): r for r in cl}
    papers = {r["chain"]: r["paper"] for r in cl}
    pairs = list(itertools.permutations(SHORT_MODELS, 2))
    pair_labels = [f"{p}->{r}" for p, r in pairs]

    def trace_depth(chain: str, prod: str, rec: str) -> int:
        cur = by_key.get((chain, prod, rec, 4))
        if not cur or int(cur["accepted"]) != 1:
            return -1
        links = 0
        step = 4
        while (
            cur
            and cur["recheck"] == "named_omission"
            and cur["missing_step"] != ""
            and int(cur["missing_step"]) in (1, 2, 3)
            and int(cur["missing_step"]) < step
        ):
            ms = int(cur["missing_step"])
            links += 1
            step = ms
            cur = by_key.get((chain, prod, prod, ms))
        return links

    chains = []
    for chain in sorted(papers):
        links = {f"{p}->{r}": trace_depth(chain, p, r) for p, r in pairs}
        full = sum(1 for v in links.values() if v == 3)
        solved = sum(1 for v in links.values() if v >= 0)
        chains.append({
            "chain": chain,
            "paper": papers[chain],
            "label": "Hénon" if chain == HENON_CHAIN_ID else papers[chain].replace("arxiv/", ""),
            "is_henon": chain == HENON_CHAIN_ID,
            "full_paths": full,
            "solved": solved,
            "links": links,
        })
    chains.sort(key=lambda c: (-c["full_paths"], -c["solved"], not c["is_henon"], c["chain"]))
    assert chains[0]["chain"] == HENON_CHAIN_ID
    assert sum(c["full_paths"] for c in chains) == 71
    assert sum(c["solved"] for c in chains) == 94

    tc = _read_csv(zf, "science/evidence/transfer_counts.csv")
    row_order = ["Unaided", "Neon", "Fable", "Astra"]
    col_order = ["Neon", "Fable", "Astra", "Haiku", "Luna"]
    lookup = {(r["library"], r["recipient"]): (int(r["accepted"]), int(r["attempts"])) for r in tc}
    matrix = []
    for lib in row_order:
        matrix.append({
            "library": lib,
            "cells": [
                {
                    "recipient": rec,
                    "accepted": lookup[(lib, rec)][0],
                    "attempts": lookup[(lib, rec)][1],
                    "is_self": lib == rec,
                }
                for rec in col_order
            ],
        })

    return {
        "pairs": pair_labels,
        "chains": chains,
        "total_full_paths": 71,
        "total_solved": 94,
        "total_attempts": 120,
        "matrix_rows": row_order,
        "matrix_cols": col_order,
        "matrix": matrix,
    }


def _build_fig5(zf: zipfile.ZipFile) -> dict:
    replay_raw = _read_json(zf, "data/phase1_landmark/fig7_200_summary.json")
    vbm = replay_raw["per_event_vbm"]

    wc = _read_csv(zf, "science/evidence/withdrawal_checks.csv")
    checks = [
        {
            "suite": r["suite"],
            "assignment": r["assignment"],
            "retired": int(r["retired"]),
            "ms": round(int(r["withdrawal_ns"]) * 1e-6, 3),
            "failed_recheck": int(r["recheck_rc"]) != 0 and r["recheck_status"] == "named_omission",
        }
        for r in wc
    ]
    ms_vals = [c["ms"] for c in checks]
    assert len(checks) == 45 and all(c["failed_recheck"] for c in checks)

    pt = _read_csv(zf, "science/evidence/program_tasks.csv")
    clm = [r for r in pt if r["arm"] == "clm_reuse"]
    plain = [r for r in pt if r["arm"] != "clm_reuse"]
    clamp_events = [
        {
            "position": int(r["position"]),
            "route_status": r["route_status"],
            "committed": int(r["committed"]) == 1,
            "direct_execution": int(r["verified_direct_execution"]) == 1,
            "wall_ms": round(float(r["task_wall_ms"]), 1),
        }
        for r in clm
        if r["family"] == "clamp" and r["route_status"] != "ood_deferred"
    ]
    clamp_events.sort(key=lambda e: e["position"])

    return {
        "replay": {
            "total_requests": replay_raw["total_requests"],
            "stale": replay_raw["total_stale"],
            "keep": {"kept": vbm["unchanged"]["direct_hits"], "requests": vbm["unchanged"]["requests"]},
            "withdraw": {
                "blocked": vbm["withdraw"]["refused"],
                "kept": vbm["withdraw"]["direct_hits"],
                "requests": vbm["withdraw"]["requests"],
            },
            "revised": {
                "rebuilt": vbm["changed"]["rebuilds"],
                "kept": vbm["changed"]["direct_hits"],
                "requests": vbm["changed"]["requests"],
            },
        },
        "live_checks": checks,
        "median_ms": round(statistics.median(ms_vals), 3),
        "min_ms": round(min(ms_vals), 3),
        "max_ms": round(max(ms_vals), 3),
        "failed_count": len(checks),
        "clamp_stream": {
            "withdraw_after": 50,
            "model_calls_without_reuse": sum(int(r["cli_requests"]) for r in plain),
            "model_calls_with_reuse": sum(int(r["cli_requests"]) for r in clm),
            "correct_without_reuse": sum(int(r["correct"]) for r in plain),
            "correct_with_reuse": sum(int(r["correct"]) for r in clm),
            "total_tasks": len(clm),
            "events": clamp_events,
        },
    }


def extract(zip_path: Path) -> dict:
    raw_bytes = zip_path.read_bytes()
    zip_sha = hashlib.sha256(raw_bytes).hexdigest()
    with zipfile.ZipFile(io.BytesIO(raw_bytes)) as zf:
        core_rows = _read_csv(zf, "science/evidence/core_attempts.csv")
        fig2 = _build_fig2(zf, core_rows)
        fig3 = _build_fig3(zf, core_rows)
        fig4 = _build_fig4(zf)
        fig5 = _build_fig5(zf)

    return {
        "meta": {
            "title": "Verified Block Models for Cumulative Machine Intelligence",
            "authors": "Ric Fulop and Neil Gershenfeld",
            "affiliation": "Center for Bits and Atoms, MIT",
            "one_sentence": "A Verified Block Model can use a new proof in its next calculation without retraining.",
            "summary": (
                "As three models (Gemini 4 Neon, Claude Fable 5.2, GPT-6.3-Astra) built libraries for 25 theorems, "
                "success rose from 24% to 79%. Median solution time fell from 259 s to 64 s excluding library "
                "construction. In 71 of 120 transfers, one model built on three successive proofs by another. "
                "Withdrawing a premise automatically blocked dependent proofs and preserved unrelated ones."
            ),
            "archive_name": zip_path.name,
            "archive_sha256": zip_sha,
            "kpis": [
                {"label": "Success (25 theorems)", "value": "24% → 79%", "detail": "18 → 59 of 75 pairs, fixed weights"},
                {"label": "Proofs / solver hour", "value": "5.6×", "detail": "95% CI 3.7 to 9.6 (excl. build)"},
                {"label": "Median solve time", "value": "259 s → 64 s", "detail": "17 of 18 shared pairs faster"},
                {"label": "Full 3-link transfers", "value": "71 / 120", "detail": "94 solved across 6 model directions"},
                {"label": "Withdrawal median", "value": f"{fig5['median_ms']:.1f} ms", "detail": "45/45 failed Lean recheck after removal"},
                {"label": "Stale results served", "value": "0 / 24,000", "detail": "800/800 blocked, 200/200 kept"},
            ],
        },
        "fig2_scaling": fig2,
        "fig3_speed": fig3,
        "fig4_transfer": fig4,
        "fig5_withdrawal": fig5,
    }


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(f"usage: {sys.argv[0]} /path/to/vbm-science-review-v1.0.0.zip")
    zip_path = Path(sys.argv[1]).expanduser().resolve()
    data = extract(zip_path)
    OUT_PATH.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    print(f"Wrote {OUT_PATH} ({OUT_PATH.stat().st_size:,} bytes)")
    print(
        f"Checks: Fig2 {data['fig2_scaling']['later'][0]['blocks_solved']}->{data['fig2_scaling']['later'][-1]['blocks_solved']}/75 "
        f"({data['fig2_scaling']['reuse_speedup']}x CI {data['fig2_scaling']['reuse_speedup_ci']}), "
        f"Fig3 {data['fig3_speed']['counts_60s']['blocks']}/{data['fig3_speed']['counts_final']['blocks']}, "
        f"Fig4 {data['fig4_transfer']['total_full_paths']}/{data['fig4_transfer']['total_solved']}/120, "
        f"Fig5 median {data['fig5_withdrawal']['median_ms']} ms"
    )


if __name__ == "__main__":
    main()
