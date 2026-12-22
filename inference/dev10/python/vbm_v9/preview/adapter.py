"""Read-only preview authorization adapter for VBM v0.1.0-dev.9.

Enforces fail-closed authorization across:
- active status on candidate and full transitive dependency closure
- authorized family (including transitive ancestor family containment)
- strict slot cutoff (0 <= slot < max_slot) on candidate and all ancestors
- held names, block IDs, module names, statement SHA-256 aliases, and recipe mentions
- Lean commit, axiom policy, statement digest, HMAC receipts, mandatory stored_dir
  root containment, and mandatory .olean disk SHA-256 verification
- build identity, session identity, and goal/context identity
- live re-authorization on every display (serve) and reuse boundary with zero store
  mutations, obtaining displayed statements only from the current authorized stored row
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Sequence
import heapq
import hmac
from pathlib import Path
import time
from typing import Any, Literal

from vbm_v9.protocol import ALLOWED_AXIOMS, file_sha256
from vbm_v9.store import (
    ACTIVE_STATUS,
    IncrementalVbmStore,
    StoredBlock,
    _compile_lean_name_pattern,
    compute_statement_sha256,
)

from .models import (
    PREVIEW_STATUSES,
    AuditEvent,
    AuthorizationVerdict,
    BuildIdentity,
    ClosureBlockStamp,
    HypotheticalPreview,
    PreviewKey,
    RejectionCode,
    ReuseHandoff,
    ScopePolicy,
    SessionContext,
    compute_closure_digest,
)
from .store_view import LiveStoreView, StoreSnapshot, VbmStoreView


def _add_reason(reasons: list[RejectionCode], code: RejectionCode) -> None:
    if code not in reasons:
        reasons.append(code)


def _validate_preview_instance(preview: HypotheticalPreview) -> str | None:
    """Re-verify immutable invariants on a HypotheticalPreview at trust boundaries."""
    if preview.grants_proof_acceptance is not False:
        return "HypotheticalPreview attempted to grant proof acceptance"
    if not isinstance(preview.key, PreviewKey) or not preview.key.verify_self_digest():
        return "HypotheticalPreview key failed self-digest verification"
    if preview.candidate_const_name != preview.key.candidate_const_name:
        return "HypotheticalPreview candidate_const_name does not match PreviewKey"
    if preview.candidate_mod_name != preview.key.candidate_mod_name:
        return "HypotheticalPreview candidate_mod_name does not match PreviewKey"
    if preview.status is not None and (
        type(preview.status) is not str or preview.status not in PREVIEW_STATUSES
    ):
        return f"HypotheticalPreview has unsupported status: {preview.status!r}"
    for field_name in ("target_goal", "step", "failure_reason"):
        val = getattr(preview, field_name)
        if val is not None and type(val) is not str:
            return f"HypotheticalPreview.{field_name} must be a string or None"
    for field_name in ("used_hyps", "remaining_goals"):
        val = getattr(preview, field_name)
        if not isinstance(val, tuple) or any(type(x) is not str for x in val):
            return f"HypotheticalPreview.{field_name} must be a tuple of strings"
    return None


def _check_held_script_mentions(
    blk: StoredBlock, held_names: frozenset[str]
) -> list[str]:
    if not held_names:
        return []
    texts: list[str] = []
    for key in ("script", "proof"):
        val = blk.recipe.get(key)
        if type(val) is str and val:
            texts.append(val)
    if not texts:
        return []
    joined = "\n".join(texts)
    hits: list[str] = []
    for name in sorted(held_names):
        if _compile_lean_name_pattern(name).search(joined):
            hits.append(name)
    return hits


def _check_olean_integrity(
    blk: StoredBlock,
    *,
    stored_dir: Path | None,
) -> tuple[RejectionCode, str] | None:
    """Enforce mandatory stored_dir root containment and on-disk .olean SHA-256."""
    if stored_dir is None:
        return (
            RejectionCode.OLEAN_PATH_OUTSIDE_STORE,
            f"stored_dir is not configured; cannot verify .olean containment for {blk.block_id} ({blk.const_name})",
        )
    path = Path(blk.olean_path)
    try:
        resolved_dir = stored_dir.resolve(strict=False)
        if not resolved_dir.is_dir():
            return (
                RejectionCode.OLEAN_PATH_OUTSIDE_STORE,
                f"configured stored_dir is missing or not a directory: {stored_dir}",
            )
        resolved_file = path.resolve(strict=False)
    except OSError as exc:
        return (
            RejectionCode.STORE_INTEGRITY_ERROR,
            f"failed to resolve .olean path for {blk.block_id} ({blk.const_name}): {exc}",
        )
    try:
        resolved_file.relative_to(resolved_dir)
    except ValueError:
        return (
            RejectionCode.OLEAN_PATH_OUTSIDE_STORE,
            f".olean path {path} escapes stored_dir {stored_dir}",
        )

    try:
        if not resolved_file.exists():
            return (
                RejectionCode.OLEAN_MISSING,
                f"missing .olean file for {blk.block_id} ({blk.const_name}): {path}",
            )
        if not resolved_file.is_file():
            return (
                RejectionCode.STORE_INTEGRITY_ERROR,
                f".olean path is not a regular file for {blk.block_id} ({blk.const_name}): {path}",
            )
        actual_sha = file_sha256(resolved_file)
    except FileNotFoundError:
        return (
            RejectionCode.OLEAN_MISSING,
            f"missing .olean file for {blk.block_id} ({blk.const_name}): {path}",
        )
    except OSError as exc:
        return (
            RejectionCode.STORE_INTEGRITY_ERROR,
            f"failed to read .olean file for {blk.block_id} ({blk.const_name}): {exc}",
        )

    if not hmac.compare_digest(actual_sha, blk.olean_sha256):
        return (
            RejectionCode.OLEAN_DIGEST_MISMATCH,
            f".olean SHA-256 mismatch for {blk.block_id} ({blk.const_name})",
        )
    return None


def _evaluate_block(
    blk: StoredBlock,
    *,
    is_root: bool,
    policy: ScopePolicy,
    build: BuildIdentity,
    stored_dir: Path | None,
    reasons: list[RejectionCode],
    details: list[str],
) -> None:
    if blk.status != ACTIVE_STATUS:
        _add_reason(
            reasons,
            RejectionCode.BLOCK_INACTIVE if is_root else RejectionCode.DEPENDENCY_INACTIVE,
        )
        details.append(f"{blk.const_name} ({blk.block_id}) status={blk.status!r}")

    if is_root:
        if blk.family_id != policy.family_id:
            _add_reason(reasons, RejectionCode.FAMILY_MISMATCH)
            details.append(
                f"candidate family {blk.family_id!r} != authorized {policy.family_id!r}"
            )
    elif blk.family_id not in policy.authorized_families:
        _add_reason(reasons, RejectionCode.DEPENDENCY_FAMILY_MISMATCH)
        details.append(
            f"dependency {blk.const_name} ({blk.block_id}) family {blk.family_id!r} not in {sorted(policy.authorized_families)}"
        )

    if blk.slot < 0 or blk.slot >= policy.max_slot:
        _add_reason(
            reasons,
            RejectionCode.SLOT_OUT_OF_RANGE
            if is_root
            else RejectionCode.DEPENDENCY_SLOT_OUT_OF_RANGE,
        )
        details.append(
            f"{blk.const_name} ({blk.block_id}) slot={blk.slot} outside [0, {policy.max_slot})"
        )

    held_hit = (
        blk.const_name in policy.held_names
        or blk.block_id in policy.held_block_ids
        or blk.mod_name in policy.held_mod_names
    )
    if held_hit:
        _add_reason(
            reasons,
            RejectionCode.HELD_CANDIDATE if is_root else RejectionCode.HELD_DEPENDENCY,
        )
        details.append(f"{blk.const_name} ({blk.block_id}) matched held policy")

    if blk.statement_sha256 in policy.held_statement_sha256s:
        _add_reason(reasons, RejectionCode.HELD_STATEMENT_ALIAS)
        details.append(f"{blk.const_name} ({blk.block_id}) matched held statement_sha256")

    if policy.reject_held_script_mentions:
        mention_hits = _check_held_script_mentions(blk, policy.held_names)
        if mention_hits:
            _add_reason(reasons, RejectionCode.HELD_SCRIPT_MENTION)
            details.append(
                f"{blk.const_name} ({blk.block_id}) recipe mentions held {mention_hits}"
            )

    if blk.lean_commit != build.lean_commit:
        _add_reason(reasons, RejectionCode.LEAN_COMMIT_MISMATCH)
        details.append(
            f"{blk.const_name} lean_commit {blk.lean_commit!r} != {build.lean_commit!r}"
        )

    if not isinstance(blk.verdict, dict) or blk.verdict.get("ok") is not True:
        _add_reason(reasons, RejectionCode.VERDICT_INVALID)
        details.append(f"{blk.const_name} ({blk.block_id}) verdict.ok is not True")

    axioms_set = set(blk.axioms)
    if (
        "sorryAx" in axioms_set
        or not axioms_set.issubset(ALLOWED_AXIOMS)
        or not axioms_set.issubset(build.allowed_axioms)
    ):
        _add_reason(reasons, RejectionCode.AXIOM_DISALLOWED)
        details.append(
            f"{blk.const_name} axioms={sorted(axioms_set)} outside {sorted(build.allowed_axioms)}"
        )

    if type(blk.statement) is not str or not blk.statement.strip():
        _add_reason(reasons, RejectionCode.STATEMENT_DIGEST_MISMATCH)
        details.append(f"{blk.const_name} statement is empty")
    else:
        expected_stmt_sha = compute_statement_sha256(blk.statement)
        if not hmac.compare_digest(expected_stmt_sha, blk.statement_sha256):
            _add_reason(reasons, RejectionCode.STATEMENT_DIGEST_MISMATCH)
            details.append(f"{blk.const_name} statement_sha256 does not match statement")

    olean_err = _check_olean_integrity(blk, stored_dir=stored_dir)
    if olean_err is not None:
        _add_reason(reasons, olean_err[0])
        details.append(olean_err[1])


def _walk_and_order_closure(
    root_block_id: str,
    blocks_by_id: dict[str, StoredBlock],
    reasons: list[RejectionCode],
    details: list[str],
) -> tuple[StoredBlock, ...]:
    """Collect full transitive ancestor closure iteratively in deterministic topological order."""
    visited: set[str] = set()
    missing: set[str] = set()
    stack: list[str] = [root_block_id]
    while stack:
        bid = stack.pop()
        if bid in visited or bid in missing:
            continue
        blk = blocks_by_id.get(bid)
        if blk is None:
            missing.add(bid)
            _add_reason(
                reasons,
                RejectionCode.BLOCK_MISSING
                if bid == root_block_id
                else RejectionCode.DEPENDENCY_MISSING,
            )
            details.append(f"missing block {bid}")
            continue
        visited.add(bid)
        for parent_id in blk.direct_dep_ids:
            if parent_id not in visited and parent_id not in missing:
                stack.append(parent_id)

    if not visited:
        return ()

    in_degree: dict[str, int] = {}
    children: dict[str, list[str]] = defaultdict(list)
    for bid in visited:
        blk = blocks_by_id[bid]
        deps = [p for p in blk.direct_dep_ids if p in visited]
        in_degree[bid] = len(deps)
        for p in deps:
            children[p].append(bid)

    ready: list[tuple[int, str, str]] = [
        (blocks_by_id[bid].slot, blocks_by_id[bid].const_name, bid)
        for bid, deg in in_degree.items()
        if deg == 0
    ]
    heapq.heapify(ready)
    ordered: list[StoredBlock] = []
    while ready:
        _slot, _const_name, bid = heapq.heappop(ready)
        ordered.append(blocks_by_id[bid])
        for cid in children.get(bid, ()):
            in_degree[cid] -= 1
            if in_degree[cid] == 0:
                cblk = blocks_by_id[cid]
                heapq.heappush(ready, (cblk.slot, cblk.const_name, cid))

    if len(ordered) != len(visited):
        _add_reason(reasons, RejectionCode.DEPENDENCY_CYCLE)
        details.append("topological sort detected cycle in dependency closure")
        return ()
    return tuple(ordered)


def _block_to_stamp(blk: StoredBlock) -> ClosureBlockStamp:
    return ClosureBlockStamp(
        block_id=blk.block_id,
        const_name=blk.const_name,
        mod_name=blk.mod_name,
        family_id=blk.family_id,
        slot=blk.slot,
        lean_commit=blk.lean_commit,
        statement_sha256=blk.statement_sha256,
        olean_path=blk.olean_path,
        olean_sha256=blk.olean_sha256,
        direct_dep_ids=blk.direct_dep_ids,
        axioms=blk.axioms,
    )


def _check_key_bindings(
    key: PreviewKey,
    *,
    policy: ScopePolicy,
    build: BuildIdentity,
    context: SessionContext,
    reasons: list[RejectionCode],
    details: list[str],
) -> None:
    if not key.verify_self_digest():
        _add_reason(reasons, RejectionCode.PREVIEW_KEY_TAMPERED)
        details.append("PreviewKey self-digest check failed")
    if key.family_id != policy.family_id:
        _add_reason(reasons, RejectionCode.FAMILY_MISMATCH)
        details.append(f"key family {key.family_id!r} != policy {policy.family_id!r}")
    if key.max_slot != policy.max_slot:
        _add_reason(reasons, RejectionCode.SLOT_OUT_OF_RANGE)
        details.append(f"key max_slot {key.max_slot} != policy {policy.max_slot}")
    if key.held_digest != policy.held_digest():
        _add_reason(reasons, RejectionCode.POLICY_MISMATCH)
        details.append("held policy digest changed since preview key was frozen")
    if key.build_digest != build.digest():
        _add_reason(reasons, RejectionCode.BUILD_IDENTITY_MISMATCH)
        details.append("build identity digest changed since preview key was frozen")
    if key.session_digest != context.session_digest():
        _add_reason(reasons, RejectionCode.SESSION_MISMATCH)
        details.append("session/recipient identity changed since preview key was frozen")
    elif key.context_digest != context.context_digest():
        _add_reason(reasons, RejectionCode.CONTEXT_MISMATCH)
        details.append("goal/local context changed since preview key was frozen")


class ReadOnlyPreviewAdapter:
    """Optional read-only preview authorization adapter layered over VBM v0.1.0-dev.9."""

    def __init__(
        self,
        store_or_view: IncrementalVbmStore | VbmStoreView,
        *,
        worker_id: str = "worker-main",
        audit_sink: list[AuditEvent] | Callable[[AuditEvent], None] | None = None,
    ) -> None:
        if isinstance(store_or_view, IncrementalVbmStore):
            self.view: VbmStoreView = LiveStoreView(store_or_view)
        else:
            self.view = store_or_view
        self.worker_id = worker_id
        self._audit_sink = audit_sink
        self._audit_log: list[AuditEvent] = []

    @property
    def audit_log(self) -> tuple[AuditEvent, ...]:
        """Private audit trail kept separate from model-visible outputs."""
        return tuple(self._audit_log)

    def record_audit(
        self,
        *,
        stage: Literal["freeze", "serve", "reuse", "worker_check", "cache_evict"],
        policy: ScopePolicy,
        context: SessionContext,
        candidate_const_name: str,
        verdict: AuthorizationVerdict,
    ) -> None:
        ev = AuditEvent(
            timestamp_ns=time.monotonic_ns(),
            stage=stage,
            worker_id=self.worker_id,
            session_id=context.session_id,
            recipient_id=context.recipient_id,
            family_id=policy.family_id,
            candidate_const_name=candidate_const_name,
            authorized=verdict.authorized,
            reasons=verdict.reasons,
            scope_sha256=verdict.scope_sha256,
            key_sha256=verdict.key.key_sha256 if verdict.key is not None else None,
            store_data_version=verdict.store_data_version,
            store_sql_changes=verdict.store_sql_changes,
            detail=verdict.detail,
        )
        self._audit_log.append(ev)
        if callable(self._audit_sink):
            self._audit_sink(ev)
        elif isinstance(self._audit_sink, list):
            self._audit_sink.append(ev)

    def _reject_input(
        self,
        *,
        stage: Literal["freeze", "serve", "reuse"],
        policy: ScopePolicy,
        context: SessionContext,
        candidate_const_name: str,
        reason: RejectionCode,
        detail: str,
    ) -> AuthorizationVerdict:
        verdict = AuthorizationVerdict(
            authorized=False,
            stage=stage,
            reasons=(reason,),
            detail=detail,
            key=None,
            closure=(),
            scope_sha256="",
            store_data_version=0,
            store_sql_changes=0,
            statement=None,
        )
        self.record_audit(
            stage=stage,
            policy=policy,
            context=context,
            candidate_const_name=candidate_const_name,
            verdict=verdict,
        )
        return verdict

    def _resolve_root_block(
        self,
        snapshot: StoreSnapshot,
        *,
        candidate_const_name: str,
        policy: ScopePolicy,
        expected_block_id: str | None,
        expected_mod_name: str | None,
        reasons: list[RejectionCode],
        details: list[str],
    ) -> StoredBlock | None:
        if expected_block_id is not None:
            blk = snapshot.blocks_by_id.get(expected_block_id)
            if blk is None:
                _add_reason(reasons, RejectionCode.BLOCK_MISSING)
                details.append(f"expected block_id {expected_block_id!r} not found")
                return None
            if blk.const_name != candidate_const_name:
                _add_reason(reasons, RejectionCode.BLOCK_IDENTITY_MISMATCH)
                details.append(
                    f"block {expected_block_id} const_name {blk.const_name!r} != {candidate_const_name!r}"
                )
            if expected_mod_name is not None and blk.mod_name != expected_mod_name:
                _add_reason(reasons, RejectionCode.BLOCK_IDENTITY_MISMATCH)
                details.append(
                    f"block {expected_block_id} mod_name {blk.mod_name!r} != {expected_mod_name!r}"
                )
            active_id = snapshot.active_by_family_const.get(
                (policy.family_id, candidate_const_name)
            )
            if active_id is not None and active_id != expected_block_id:
                _add_reason(reasons, RejectionCode.BLOCK_IDENTITY_MISMATCH)
                details.append(
                    f"active block for {candidate_const_name!r} changed to {active_id!r} (expected {expected_block_id!r})"
                )
            return blk

        active_id = snapshot.active_by_family_const.get((policy.family_id, candidate_const_name))
        if active_id is not None and active_id in snapshot.blocks_by_id:
            blk = snapshot.blocks_by_id[active_id]
            if expected_mod_name is not None and blk.mod_name != expected_mod_name:
                _add_reason(reasons, RejectionCode.BLOCK_IDENTITY_MISMATCH)
                details.append(
                    f"active mod_name {blk.mod_name!r} != expected {expected_mod_name!r}"
                )
            return blk

        same_family_rows = [
            r for r in snapshot.candidate_rows if r.family_id == policy.family_id
        ]
        if same_family_rows:
            return same_family_rows[-1]
        if snapshot.candidate_rows:
            _add_reason(reasons, RejectionCode.FAMILY_MISMATCH)
            details.append(
                f"{candidate_const_name!r} exists only in families "
                f"{sorted({r.family_id for r in snapshot.candidate_rows})}, not {policy.family_id!r}"
            )
            return snapshot.candidate_rows[0]

        _add_reason(reasons, RejectionCode.BLOCK_MISSING)
        details.append(f"candidate {candidate_const_name!r} not found in store")
        return None

    def _authorize_core(
        self,
        *,
        stage: Literal["freeze", "serve", "reuse"],
        candidate_const_name: str,
        policy: ScopePolicy,
        build: BuildIdentity,
        context: SessionContext,
        expected_key: PreviewKey | None = None,
        expected_block_id: str | None = None,
        expected_mod_name: str | None = None,
        expected_scope_sha256: str | None = None,
    ) -> AuthorizationVerdict:
        reasons: list[RejectionCode] = []
        details: list[str] = []

        if type(candidate_const_name) is not str or not candidate_const_name.strip():
            return self._reject_input(
                stage=stage,
                policy=policy,
                context=context,
                candidate_const_name=str(candidate_const_name),
                reason=RejectionCode.INVALID_INPUT,
                detail="candidate_const_name must be a non-empty string",
            )

        if expected_key is not None:
            _check_key_bindings(
                expected_key,
                policy=policy,
                build=build,
                context=context,
                reasons=reasons,
                details=details,
            )
            if expected_block_id is None:
                expected_block_id = expected_key.candidate_block_id
            elif expected_block_id != expected_key.candidate_block_id:
                _add_reason(reasons, RejectionCode.BLOCK_IDENTITY_MISMATCH)
                details.append("expected_block_id does not match PreviewKey")
            if expected_mod_name is None:
                expected_mod_name = expected_key.candidate_mod_name
            elif expected_mod_name != expected_key.candidate_mod_name:
                _add_reason(reasons, RejectionCode.BLOCK_IDENTITY_MISMATCH)
                details.append("expected_mod_name does not match PreviewKey")
            if expected_scope_sha256 is None:
                expected_scope_sha256 = expected_key.scope_sha256
            elif expected_scope_sha256 != expected_key.scope_sha256:
                _add_reason(reasons, RejectionCode.SCOPE_MISMATCH)
                details.append("expected_scope_sha256 does not match PreviewKey")

        block_ids = [expected_block_id] if expected_block_id is not None else []
        snapshot = self.view.read_snapshot(
            authorized_families=policy.authorized_families,
            primary_family_id=policy.family_id,
            max_slot=policy.max_slot,
            candidate_const_name=candidate_const_name,
            block_ids=block_ids,
        )

        if snapshot.sql_changes_delta != 0:
            _add_reason(reasons, RejectionCode.STORE_MUTATED)
            details.append(f"store recorded {snapshot.sql_changes_delta} SQL changes")

        if snapshot.integrity_error is not None:
            _add_reason(reasons, snapshot.integrity_error[0])
            details.append(snapshot.integrity_error[1])

        if snapshot.store_lean_commit != build.lean_commit:
            _add_reason(reasons, RejectionCode.LEAN_COMMIT_MISMATCH)
            details.append(
                f"store lean_commit {snapshot.store_lean_commit!r} != build {build.lean_commit!r}"
            )

        same_policy_scope = expected_key is None or (
            expected_key.family_id == policy.family_id
            and expected_key.max_slot == policy.max_slot
            and expected_key.held_digest == policy.held_digest()
        )
        if (
            same_policy_scope
            and expected_scope_sha256 is not None
            and snapshot.scope_sha256 != expected_scope_sha256
        ):
            _add_reason(reasons, RejectionCode.SCOPE_MISMATCH)
            details.append(
                f"live scope_sha256 {snapshot.scope_sha256!r} != expected {expected_scope_sha256!r}"
            )

        closure_stamps: tuple[ClosureBlockStamp, ...] = ()
        live_key: PreviewKey | None = None
        live_statement: str | None = None

        if snapshot.integrity_error is None:
            root = self._resolve_root_block(
                snapshot,
                candidate_const_name=candidate_const_name,
                policy=policy,
                expected_block_id=expected_block_id,
                expected_mod_name=expected_mod_name,
                reasons=reasons,
                details=details,
            )
            if root is not None:
                ordered_blocks = _walk_and_order_closure(
                    root.block_id, snapshot.blocks_by_id, reasons, details
                )
                for blk in ordered_blocks:
                    _evaluate_block(
                        blk,
                        is_root=(blk.block_id == root.block_id),
                        policy=policy,
                        build=build,
                        stored_dir=snapshot.stored_dir,
                        reasons=reasons,
                        details=details,
                    )
                if ordered_blocks:
                    closure_stamps = tuple(_block_to_stamp(b) for b in ordered_blocks)
                    closure_digest = compute_closure_digest(closure_stamps)
                    if (
                        expected_key is not None
                        and closure_digest != expected_key.closure_digest
                    ):
                        _add_reason(reasons, RejectionCode.CLOSURE_DIGEST_MISMATCH)
                        details.append("live closure digest differs from PreviewKey")
                    if not reasons:
                        live_key = PreviewKey.build(
                            candidate_const_name=root.const_name,
                            candidate_block_id=root.block_id,
                            candidate_mod_name=root.mod_name,
                            family_id=policy.family_id,
                            max_slot=policy.max_slot,
                            scope_sha256=snapshot.scope_sha256,
                            closure_digest=closure_digest,
                            held_digest=policy.held_digest(),
                            build_digest=build.digest(),
                            session_digest=context.session_digest(),
                            context_digest=context.context_digest(),
                        )
                        if (
                            expected_key is not None
                            and live_key.key_sha256 != expected_key.key_sha256
                        ):
                            _add_reason(reasons, RejectionCode.PREVIEW_KEY_TAMPERED)
                            details.append("recomputed PreviewKey does not match expected key")
                            live_key = None
                        else:
                            live_statement = root.statement

        authorized = len(reasons) == 0 and live_key is not None and live_statement is not None
        verdict = AuthorizationVerdict(
            authorized=authorized,
            stage=stage,
            reasons=tuple(reasons),
            detail="; ".join(details) if details else "authorized",
            key=live_key if authorized else None,
            closure=closure_stamps if authorized else (),
            scope_sha256=snapshot.scope_sha256,
            store_data_version=snapshot.data_version,
            store_sql_changes=snapshot.sql_changes_delta,
            statement=live_statement if authorized else None,
        )
        self.record_audit(
            stage=stage,
            policy=policy,
            context=context,
            candidate_const_name=candidate_const_name,
            verdict=verdict,
        )
        return verdict

    def authorize_freeze(
        self,
        candidate_const_name: str,
        *,
        policy: ScopePolicy,
        build: BuildIdentity,
        context: SessionContext,
        expected_block_id: str | None = None,
        expected_mod_name: str | None = None,
        expected_scope_sha256: str | None = None,
    ) -> AuthorizationVerdict:
        """Authorize a candidate and freeze its canonical PreviewKey before preview probing."""
        return self._authorize_core(
            stage="freeze",
            candidate_const_name=candidate_const_name,
            policy=policy,
            build=build,
            context=context,
            expected_block_id=expected_block_id,
            expected_mod_name=expected_mod_name,
            expected_scope_sha256=expected_scope_sha256,
        )

    @staticmethod
    def build_hypothetical_preview(
        verdict: AuthorizationVerdict,
        *,
        status: str | None = None,
        target_goal: str | None = None,
        step: str | None = None,
        failure_reason: str | None = None,
        used_hyps: Sequence[str] = (),
        remaining_goals: Sequence[str] = (),
    ) -> HypotheticalPreview:
        """Bind optional hypothetical step diagnostics to an authorized freeze verdict."""
        if not verdict.authorized or verdict.key is None:
            raise ValueError("cannot build HypotheticalPreview from an unauthorized verdict")
        return HypotheticalPreview(
            key=verdict.key,
            candidate_const_name=verdict.key.candidate_const_name,
            candidate_mod_name=verdict.key.candidate_mod_name,
            status=status,
            target_goal=target_goal,
            step=step,
            failure_reason=failure_reason,
            used_hyps=tuple(used_hyps),
            remaining_goals=tuple(remaining_goals),
            created_at_ns=time.monotonic_ns(),
            grants_proof_acceptance=False,
        )

    def authorize_serve(
        self,
        preview_or_key: HypotheticalPreview | PreviewKey,
        *,
        policy: ScopePolicy,
        build: BuildIdentity,
        context: SessionContext,
    ) -> AuthorizationVerdict:
        """Re-authorize a saved or cached preview or key immediately before serving it."""
        if isinstance(preview_or_key, HypotheticalPreview):
            tamper_err = _validate_preview_instance(preview_or_key)
            if tamper_err is not None:
                return self._reject_input(
                    stage="serve",
                    policy=policy,
                    context=context,
                    candidate_const_name=str(preview_or_key.candidate_const_name),
                    reason=RejectionCode.PREVIEW_KEY_TAMPERED,
                    detail=tamper_err,
                )
            key = preview_or_key.key
        elif isinstance(preview_or_key, PreviewKey):
            key = preview_or_key
        else:
            return self._reject_input(
                stage="serve",
                policy=policy,
                context=context,
                candidate_const_name=str(preview_or_key),
                reason=RejectionCode.INVALID_INPUT,
                detail="preview_or_key must be a HypotheticalPreview or PreviewKey",
            )
        return self._authorize_core(
            stage="serve",
            candidate_const_name=key.candidate_const_name,
            policy=policy,
            build=build,
            context=context,
            expected_key=key,
        )

    def serve(
        self,
        preview_or_key: HypotheticalPreview | PreviewKey | str,
        *,
        policy: ScopePolicy,
        build: BuildIdentity,
        context: SessionContext,
        details: bool = False,
        expected_block_id: str | None = None,
        expected_mod_name: str | None = None,
        expected_scope_sha256: str | None = None,
    ) -> tuple[AuthorizationVerdict, dict[str, Any] | None]:
        """Re-authorize live and return a display payload dict with 'statement' from the stored row.

        Accepts a HypotheticalPreview, a frozen PreviewKey, or a candidate_const_name string.
        Application details are omitted by default (details=False) and attached only when
        details=True on a HypotheticalPreview. The full verified statement is always read
        from the current authorized stored row, including on no_match previews.
        """
        if type(details) is not bool:
            verdict = self._reject_input(
                stage="serve",
                policy=policy,
                context=context,
                candidate_const_name=(
                    preview_or_key.candidate_const_name
                    if isinstance(preview_or_key, (HypotheticalPreview, PreviewKey))
                    else str(preview_or_key)
                ),
                reason=RejectionCode.INVALID_INPUT,
                detail="details must be a bool",
            )
            return verdict, None

        preview_obj: HypotheticalPreview | None = None
        if isinstance(preview_or_key, HypotheticalPreview):
            tamper_err = _validate_preview_instance(preview_or_key)
            if tamper_err is not None:
                verdict = self._reject_input(
                    stage="serve",
                    policy=policy,
                    context=context,
                    candidate_const_name=str(preview_or_key.candidate_const_name),
                    reason=RejectionCode.PREVIEW_KEY_TAMPERED,
                    detail=tamper_err,
                )
                return verdict, None
            preview_obj = preview_or_key
            verdict = self._authorize_core(
                stage="serve",
                candidate_const_name=preview_obj.key.candidate_const_name,
                policy=policy,
                build=build,
                context=context,
                expected_key=preview_obj.key,
                expected_block_id=expected_block_id,
                expected_mod_name=expected_mod_name,
                expected_scope_sha256=expected_scope_sha256,
            )
        elif isinstance(preview_or_key, PreviewKey):
            verdict = self._authorize_core(
                stage="serve",
                candidate_const_name=preview_or_key.candidate_const_name,
                policy=policy,
                build=build,
                context=context,
                expected_key=preview_or_key,
                expected_block_id=expected_block_id,
                expected_mod_name=expected_mod_name,
                expected_scope_sha256=expected_scope_sha256,
            )
        elif type(preview_or_key) is str:
            verdict = self._authorize_core(
                stage="serve",
                candidate_const_name=preview_or_key,
                policy=policy,
                build=build,
                context=context,
                expected_block_id=expected_block_id,
                expected_mod_name=expected_mod_name,
                expected_scope_sha256=expected_scope_sha256,
            )
        else:
            verdict = self._reject_input(
                stage="serve",
                policy=policy,
                context=context,
                candidate_const_name=str(preview_or_key),
                reason=RejectionCode.INVALID_INPUT,
                detail="preview_or_key must be a HypotheticalPreview, PreviewKey, or str",
            )
            return verdict, None

        if not verdict.authorized or verdict.key is None or verdict.statement is None:
            return verdict, None

        payload: dict[str, Any] = {
            "preview_key_sha256": verdict.key.key_sha256,
            "candidate": verdict.key.candidate_const_name,
            "module": verdict.key.candidate_mod_name,
            "statement": verdict.statement,
            "grants_proof_acceptance": False,
        }
        if details and preview_obj is not None:
            payload.update(
                {
                    "status": preview_obj.status,
                    "target": preview_obj.target_goal,
                    "step": preview_obj.step,
                    "failure_reason": preview_obj.failure_reason,
                    "used": list(preview_obj.used_hyps),
                    "remaining": list(preview_obj.remaining_goals),
                }
            )
        return verdict, payload

    def authorize_reuse(
        self,
        preview_or_key: HypotheticalPreview | PreviewKey,
        *,
        policy: ScopePolicy,
        build: BuildIdentity,
        context: SessionContext,
    ) -> tuple[AuthorizationVerdict, ReuseHandoff | None]:
        """Re-authorize a previously previewed candidate at execution handoff time."""
        if isinstance(preview_or_key, HypotheticalPreview):
            tamper_err = _validate_preview_instance(preview_or_key)
            if tamper_err is not None:
                verdict = self._reject_input(
                    stage="reuse",
                    policy=policy,
                    context=context,
                    candidate_const_name=str(preview_or_key.candidate_const_name),
                    reason=RejectionCode.PREVIEW_KEY_TAMPERED,
                    detail=tamper_err,
                )
                return verdict, None
            key = preview_or_key.key
        elif isinstance(preview_or_key, PreviewKey):
            key = preview_or_key
        else:
            verdict = self._reject_input(
                stage="reuse",
                policy=policy,
                context=context,
                candidate_const_name=str(preview_or_key),
                reason=RejectionCode.INVALID_INPUT,
                detail="preview_or_key must be a HypotheticalPreview or PreviewKey",
            )
            return verdict, None

        verdict = self._authorize_core(
            stage="reuse",
            candidate_const_name=key.candidate_const_name,
            policy=policy,
            build=build,
            context=context,
            expected_key=key,
        )
        if not verdict.authorized or verdict.key is None or not verdict.closure:
            return verdict, None
        handoff = ReuseHandoff(
            key=verdict.key,
            closure_refs=tuple(s.to_stored_ref() for s in verdict.closure),
            closure_stamps=verdict.closure,
            scope_sha256=verdict.scope_sha256,
            store_data_version=verdict.store_data_version,
            verified_at_ns=time.monotonic_ns(),
            grants_proof_acceptance=False,
        )
        return verdict, handoff

    def authorize_fresh_reuse(
        self,
        candidate_const_name: str,
        *,
        policy: ScopePolicy,
        build: BuildIdentity,
        context: SessionContext,
        expected_block_id: str | None = None,
        expected_mod_name: str | None = None,
        expected_scope_sha256: str | None = None,
    ) -> tuple[AuthorizationVerdict, ReuseHandoff | None]:
        """Perform a fresh live reuse authorization without relying on a prior PreviewKey."""
        verdict = self._authorize_core(
            stage="reuse",
            candidate_const_name=candidate_const_name,
            policy=policy,
            build=build,
            context=context,
            expected_block_id=expected_block_id,
            expected_mod_name=expected_mod_name,
            expected_scope_sha256=expected_scope_sha256,
        )
        if not verdict.authorized or verdict.key is None or not verdict.closure:
            return verdict, None
        handoff = ReuseHandoff(
            key=verdict.key,
            closure_refs=tuple(s.to_stored_ref() for s in verdict.closure),
            closure_stamps=verdict.closure,
            scope_sha256=verdict.scope_sha256,
            store_data_version=verdict.store_data_version,
            verified_at_ns=time.monotonic_ns(),
            grants_proof_acceptance=False,
        )
        return verdict, handoff
