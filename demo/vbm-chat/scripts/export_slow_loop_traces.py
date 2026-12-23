#!/usr/bin/env python3
"""Export T0 kernel-verified VBM session/global blocks into Band 5 Slow-Loop JSONL traces.

Reads ``store.db`` stores created by ``vbm.gigalean.org`` (session stores and/or the
cross-session ``_global`` cache), enforces the four T0 soundness gates before export:
  1. Active (non-withdrawn) status
  2. Non-empty ``olean_sha256`` receipt
  3. Zero ``sorry`` / ``admit`` in stripped Lean source
  4. Axioms restricted to Lean 4's standard allowlist (``propext``, ``Classical.choice``, ``Quot.sound``)

Deduplicates by ``(statement_sha256, lean_code_sha256)`` and writes quarantine-ready JSONL
records for Band 5 (3-family quorum + dual-anchor KL consolidation in ``mit-cba-vbm/vbm/``).
"""

from __future__ import annotations

import argparse
import dataclasses
import hashlib
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

_CHAT_ROOT = Path(__file__).resolve().parent.parent
_REPO_ROOT = _CHAT_ROOT.parent.parent
for _p in (str(_CHAT_ROOT), str(_REPO_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from backend.config import Settings
from backend.models import BlockNode
from backend.store_manager import GLOBAL_KEY, SessionStoreManager, normalize_statement, strip_comments

ALLOWED_AXIOMS: frozenset[str] = frozenset({"propext", "Classical.choice", "Quot.sound"})
_SORRY_RE = re.compile(r"\b(sorry|admit)\b")


def _sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def is_slow_loop_eligible(node: BlockNode) -> tuple[bool, str]:
    """Return ``(eligible, reason)`` enforcing T0 soundness gates for Band 5 consolidation."""
    if node.status != "active":
        return False, f"status={node.status}"
    if node.decl_kind != "theorem":
        return False, f"decl_kind={node.decl_kind}"
    if not (node.olean_sha256 or "").strip():
        return False, "missing_olean_sha256"
    code = (node.lean_code or "").strip()
    stmt = (node.statement or "").strip()
    if not code or not stmt:
        return False, "empty_source_or_statement"
    if _SORRY_RE.search(strip_comments(code)):
        return False, "contains_sorry_or_admit"
    disallowed = [ax for ax in (node.axioms or []) if ax not in ALLOWED_AXIOMS]
    if disallowed:
        return False, f"disallowed_axioms={','.join(sorted(disallowed))}"
    return True, "ok"


def build_trace_record(node: BlockNode, *, session_id: str, exported_at_utc: str) -> dict[str, Any]:
    """Build one canonical Band 5 Slow-Loop quarantine JSONL record from a T0 BlockNode."""
    stmt = node.statement.strip()
    code = node.lean_code.strip()
    deps = list(node.direct_dep_names or [])
    dep_ctx = (
        "Available verified Stored.* lemmas:\n" + "\n".join(f"- {d}" for d in deps) + "\n\n"
        if deps
        else ""
    )
    prompt = (
        f"{dep_ctx}Prove the following Lean 4 theorem cleanly without sorry or custom axioms:\n"
        f"```lean\n{stmt}\n```"
    )
    return {
        "schema_version": "vbm.slow_loop.trace.v1",
        "exported_at_utc": exported_at_utc,
        "quarantine_state": "pending_quorum",
        "trust_tier": "T0_KERNEL",
        "block_id": node.block_id,
        "const_name": node.const_name,
        "title": node.title or node.const_name,
        "statement": stmt,
        "statement_sha256": _sha256_hex(normalize_statement(stmt)),
        "lean_code": code,
        "lean_code_sha256": _sha256_hex(code),
        "pretty_type": node.pretty_type,
        "olean_sha256": node.olean_sha256,
        "axioms": list(node.axioms or []),
        "direct_dep_ids": list(node.direct_dep_ids or []),
        "direct_dep_names": deps,
        "proved_by_model": node.proved_by_model,
        "kernel_ms": node.kernel_ms,
        "source_session_id": session_id,
        "prompt": prompt,
        "completion": f"```lean\n{code}\n```",
    }


def export_slow_loop_traces(
    data_dir: Path,
    out_path: Path,
    *,
    include_global: bool = True,
    session_ids: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Scan ``data_dir/sessions`` (and optional ``_global``), filter by T0 gates, and emit JSONL."""
    settings = dataclasses.replace(Settings.from_env(), data_dir=Path(data_dir))
    mgr = SessionStoreManager(settings)
    exported_at_utc = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    targets: list[str] = []
    if session_ids:
        targets.extend(session_ids)
    else:
        if include_global and (settings.global_store_dir / "store.db").is_file():
            targets.append(GLOBAL_KEY)
        if settings.sessions_dir.is_dir():
            for child in sorted(settings.sessions_dir.iterdir()):
                if child.is_dir() and child != settings.global_store_dir and (child / "store.db").is_file():
                    targets.append(child.name)

    seen_keys: set[tuple[str, str]] = set()
    records: list[dict[str, Any]] = []
    skipped_reasons: dict[str, int] = {}
    scanned_blocks = 0

    for sid in targets:
        if sid == GLOBAL_KEY:
            if not (settings.global_store_dir / "store.db").is_file():
                continue
            with mgr._open(GLOBAL_KEY) as store:  # noqa: SLF001 - intentional internal read-only scan
                blocks = mgr._all_blocks(store)  # noqa: SLF001
                nodes = [mgr._to_node(b, blocks) for b in blocks.values()]  # noqa: SLF001
        else:
            if not mgr.exists(sid):
                continue
            nodes = mgr.list_active_blocks(sid)

        for node in nodes:
            scanned_blocks += 1
            ok, reason = is_slow_loop_eligible(node)
            if not ok:
                skipped_reasons[reason] = skipped_reasons.get(reason, 0) + 1
                continue
            rec = build_trace_record(node, session_id=sid, exported_at_utc=exported_at_utc)
            dedup_key = (rec["statement_sha256"], rec["lean_code_sha256"])
            if dedup_key in seen_keys:
                skipped_reasons["duplicate"] = skipped_reasons.get("duplicate", 0) + 1
                continue
            seen_keys.add(dedup_key)
            records.append(rec)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    return {
        "ok": True,
        "exported_at_utc": exported_at_utc,
        "data_dir": str(data_dir),
        "out_path": str(out_path),
        "stores_scanned": len(targets),
        "blocks_scanned": scanned_blocks,
        "traces_exported": len(records),
        "skipped": skipped_reasons,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export T0 kernel-verified VBM session traces for Band 5 Slow-Loop consolidation."
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=_CHAT_ROOT / "data",
        help="Path to vbm-chat data directory containing sessions/ (default: demo/vbm-chat/data).",
    )
    parser.add_argument(
        "--out",
        type=Path,
        required=True,
        help="Destination JSONL file path for quarantine-ready Slow-Loop traces.",
    )
    parser.add_argument(
        "--no-global",
        action="store_true",
        help="Exclude the cross-session _global cache store.",
    )
    parser.add_argument(
        "--session",
        action="append",
        dest="sessions",
        help="Optional specific session_id(s) to export (repeatable).",
    )
    args = parser.parse_args(argv)
    summary = export_slow_loop_traces(
        args.data_dir,
        args.out,
        include_global=not args.no_global,
        session_ids=args.sessions,
    )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
