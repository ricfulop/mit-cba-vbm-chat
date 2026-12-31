"""Monotone GigaLean feedback loop: usefulness-gated promotion of T0 VBM blocks.

Promotes verified intermediate lemmas, synthesized definitions, cross-model relay
foundations, and solved final theorems back into:
1. The local shared global `.olean` cache (for zero-dep self-contained blocks).
2. GigaLean's public submission intake queue (``POST /api/v1/submissions``).
3. GigaLean's Layer 3 VBM registry (``POST /api/v1/vbm/blocks``) when ``X-GigaLean-Key``
   is available.

Every promotion passes strict soundness, deduplication, and usefulness gates so the
shared mathematical foundation grows monotonically without flooding it with dead ends
or trivial one-off leaves.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import hashlib
import re
from typing import TYPE_CHECKING, Any

from .gigalean import GigaLeanBridge
from .job_store import JobStore
from .models import BlockNode, DagSnapshot, LeverAction, PromotionRecord
from .store_manager import SessionStoreManager
from .turbo_lean import promotion_spec_check

if TYPE_CHECKING:
    from .autoresearch import _RunState

ALLOWED_PROMOTION_AXIOMS = frozenset({"propext", "Classical.choice", "Quot.sound"})
_PROMOTED_STATUSES = frozenset({"submitted", "registered", "global_cached"})
_UNSOUND_TOKEN_RE = re.compile(r"\b(?:sorry|admit)\b")


def _statement_sha256(node: BlockNode) -> str:
    canonical = " ".join((node.pretty_type or node.statement or node.const_name).split())
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _topo_order(nodes: list[BlockNode], edges: list[tuple[str, str]]) -> list[BlockNode]:
    by_id = {n.block_id: n for n in nodes}
    indeg = {n.block_id: 0 for n in nodes}
    kids: dict[str, list[str]] = {n.block_id: [] for n in nodes}
    for src, dst in edges:
        if src in by_id and dst in by_id:
            kids[src].append(dst)
            indeg[dst] += 1
    ready = sorted(
        (n for n in nodes if indeg[n.block_id] == 0),
        key=lambda n: (n.slot, n.const_name, n.block_id),
    )
    out: list[BlockNode] = []
    seen: set[str] = set()
    while ready:
        cur = ready.pop(0)
        if cur.block_id in seen:
            continue
        seen.add(cur.block_id)
        out.append(cur)
        for cid in kids.get(cur.block_id, ()):
            indeg[cid] -= 1
            if indeg[cid] == 0:
                ready.append(by_id[cid])
                ready.sort(key=lambda n: (n.slot, n.const_name, n.block_id))
    for n in sorted(nodes, key=lambda x: (x.slot, x.const_name, x.block_id)):
        if n.block_id not in seen:
            out.append(n)
    return out


def _sub_dag_for_closure(dag: DagSnapshot, root_id: str) -> DagSnapshot:
    active_by_id = {n.block_id: n for n in dag.nodes if n.status == "active"}
    if root_id not in active_by_id:
        return DagSnapshot(session_id=dag.session_id, scope_sha256=dag.scope_sha256)
    keep: set[str] = set()
    stack = [root_id]
    while stack:
        cur = stack.pop()
        if cur in keep or cur not in active_by_id:
            continue
        keep.add(cur)
        for dep_id in active_by_id[cur].direct_dep_ids:
            if dep_id in active_by_id and dep_id not in keep:
                stack.append(dep_id)
    sub_nodes = [active_by_id[bid] for bid in keep]
    sub_edges = [e for e in dag.edges if e.source_id in keep and e.target_id in keep]
    return DagSnapshot(
        session_id=dag.session_id,
        scope_sha256=dag.scope_sha256,
        active_count=len(sub_nodes),
        withdrawn_count=0,
        nodes=sub_nodes,
        edges=sub_edges,
    )


def _node_model(node: BlockNode, model_by_const: dict[str, str] | None) -> str:
    if model_by_const and node.const_name in model_by_const:
        return str(model_by_const[node.const_name] or "").strip()
    return str(node.proved_by_model or "").strip()


def evaluate_promotion_candidates(
    dag: DagSnapshot,
    *,
    team_solved: bool = False,
    already_promoted_shas: set[str] | None = None,
    model_by_const: dict[str, str] | None = None,
) -> list[tuple[BlockNode, str, str]]:
    """Return ``[(node, statement_sha256, reason), ...]`` passing all promotion gates."""
    active_nodes = [n for n in dag.nodes if n.status == "active"]
    active_by_id = {n.block_id: n for n in active_nodes}
    dependents_by_id: dict[str, list[BlockNode]] = {n.block_id: [] for n in active_nodes}
    edge_pairs: list[tuple[str, str]] = []
    seen_edges: set[tuple[str, str]] = set()

    for edge in dag.edges:
        if edge.source_id in active_by_id and edge.target_id in active_by_id:
            pair = (edge.source_id, edge.target_id)
            if pair not in seen_edges:
                seen_edges.add(pair)
                edge_pairs.append(pair)
                dependents_by_id[edge.source_id].append(active_by_id[edge.target_id])

    for node in active_nodes:
        for dep_id in node.direct_dep_ids:
            if dep_id in active_by_id:
                pair = (dep_id, node.block_id)
                if pair not in seen_edges:
                    seen_edges.add(pair)
                    edge_pairs.append(pair)
                    dependents_by_id[dep_id].append(node)

    seen_shas = set(already_promoted_shas or ())
    candidates: list[tuple[BlockNode, str, str]] = []

    for node in _topo_order(active_nodes, edge_pairs):
        # 1. Soundness gate
        if not node.olean_sha256 or not node.lean_code.strip():
            continue
        if _UNSOUND_TOKEN_RE.search(node.lean_code):
            continue
        if not set(node.axioms).issubset(ALLOWED_PROMOTION_AXIOMS):
            continue
        # 1b. Anti-narrowing / anti-vacuity gate (turbo-lean audit-spec, ~12 ms when installed)
        if node.decl_kind == "theorem":
            spec_ok, _spec_reason = promotion_spec_check(node.lean_code)
            if not spec_ok:
                continue

        # 2. Deduplication gate
        stmt_sha = _statement_sha256(node)
        if stmt_sha in seen_shas:
            continue

        # 3. Usefulness gate
        deps = dependents_by_id.get(node.block_id, [])
        src_model = _node_model(node, model_by_const)
        cross_relay = bool(
            src_model
            and any(
                (dst_model := _node_model(d, model_by_const)) and dst_model != src_model
                for d in deps
            )
        )
        reason = ""
        if len(deps) >= 2:
            reason = f"reused by {len(deps)} downstream T0 blocks"
        elif cross_relay:
            reason = "cross-model relay foundation"
        elif node.decl_kind == "definition" and len(deps) >= 1:
            reason = "synthesized definition cited by T0 theorem"
        elif team_solved and node.decl_kind == "theorem" and len(deps) == 0:
            reason = "final solved theorem"

        if not reason:
            continue
        seen_shas.add(stmt_sha)
        candidates.append((node, stmt_sha, reason))

    return candidates


async def promote_job_blocks(
    run: _RunState,
    *,
    stores: SessionStoreManager,
    gigalean: GigaLeanBridge,
    job_store: JobStore,
    gigalean_key: str | None = None,
    owner_handle: str = "",
    owner_display_name: str = "",
    owner_affiliation: str = "",
    auth_token: str | None = None,
    emit_event: Callable[..., Awaitable[None]] | None = None,
    dry_run: bool = False,
) -> list[PromotionRecord]:
    """Evaluate and promote qualifying T0 blocks for a run; never raises on upstream errors."""
    from .autoresearch import build_topological_lean_bundle

    seen_shas = await asyncio.to_thread(job_store.promoted_shas)
    teams = [t for t in run.teams if not t.is_solo] or list(run.teams)
    promoted: list[PromotionRecord] = []

    for ts in teams:
        dag = await asyncio.to_thread(stores.get_dag, ts.session_id)
        if dag.active_count == 0:
            continue
        candidates = evaluate_promotion_candidates(
            dag,
            team_solved=ts.solved,
            already_promoted_shas=seen_shas,
            model_by_const=ts.model_by_const,
        )
        for node, stmt_sha, base_reason in candidates:
            cached_local = False
            if not node.direct_dep_ids:
                cached_local = await asyncio.to_thread(
                    stores.promote_block_to_global, ts.session_id, node.block_id
                )

            if node.direct_dep_ids:
                sub_dag = _sub_dag_for_closure(dag, node.block_id)
                bundle = build_topological_lean_bundle(
                    sub_dag, title=f"{run.challenge.title}: {node.const_name}"
                )
            else:
                bundle = node.lean_code.strip()

            status = "skipped_offline"
            submission_id = ""
            vbm_block_id = ""
            reason = base_reason

            if dry_run or gigalean.offline:
                status = "global_cached" if cached_local else "skipped_offline"
            else:
                norm_handle = (owner_handle or "").strip().lstrip("@").lower()
                if norm_handle:
                    submit_author = (
                        f"{owner_display_name} (@{norm_handle})"
                        if owner_display_name.strip()
                        else f"@{norm_handle}"
                    )
                    submit_affil = owner_affiliation.strip() or "MIT CBA VBM Autoresearch"
                    submit_notes = (
                        f"run_id={run.run_id} | researcher=@{norm_handle} | reason={base_reason} "
                        f"| olean={node.olean_sha256[:16]}"
                    )
                else:
                    submit_author = node.proved_by_model or "VBM Autoresearch"
                    submit_affil = "MIT CBA VBM Autoresearch"
                    submit_notes = (
                        f"run_id={run.run_id} | reason={base_reason} "
                        f"| olean={node.olean_sha256[:16]}"
                    )
                try:
                    resp = await gigalean.submit_proof(
                        title=f"{run.challenge.title}: {node.const_name}",
                        author=submit_author,
                        lean_code=bundle,
                        affiliation=submit_affil,
                        notes=submit_notes,
                        lean_toolchain=node.lean_toolchain,
                        gigalean_key=gigalean_key,
                        auth_token=auth_token,
                        handle=norm_handle or None,
                    )
                    status = "submitted"
                    submission_id = str(resp.get("submission_id") or resp.get("id") or "")
                except Exception as exc:
                    err_msg = f"{type(exc).__name__}: {exc}"[:160]
                    if cached_local:
                        status = "global_cached"
                        reason = f"{base_reason} (local cache; upstream error: {err_msg})"
                    else:
                        status = "failed"
                        reason = f"{base_reason} (upstream error: {err_msg})"

                if status == "submitted" and gigalean_key:
                    try:
                        reg = await gigalean.register_vbm_block(
                            statement_title=f"{run.challenge.title}: {node.const_name}",
                            lean_statement=node.pretty_type or node.statement or node.const_name,
                            dependencies=[{"const_name": d} for d in node.direct_dep_names],
                            block_id=node.block_id,
                            lean_toolchain=node.lean_toolchain,
                            gigalean_key=gigalean_key,
                            auth_token=auth_token,
                            handle=norm_handle or None,
                        )
                        status = "registered"
                        vbm_block_id = str(reg.get("block_id") or reg.get("id") or node.block_id)
                    except Exception:
                        # Keep 'submitted' status when Layer 3 registration fails.
                        pass

            rec_dict = await asyncio.to_thread(
                job_store.record_promotion,
                run_id=run.run_id,
                const_name=node.const_name,
                statement_sha256=stmt_sha,
                status=status,
                submission_id=submission_id,
                vbm_block_id=vbm_block_id,
                reason=reason,
            )
            if status in _PROMOTED_STATUSES:
                seen_shas.add(stmt_sha)
                if emit_event is not None:
                    await emit_event(
                        ts,
                        action=LeverAction.PROMOTE,
                        model=node.proved_by_model or "VBM Promoter",
                        title=f"Promoted {node.const_name} ({status})",
                        detail=reason,
                        const_name=node.const_name,
                        lean_code=node.lean_code,
                        trust_level="T0_KERNEL",
                    )
            promoted.append(PromotionRecord.model_validate(rec_dict))

    return promoted


def is_promoted_status(status: str) -> bool:
    return status in _PROMOTED_STATUSES
