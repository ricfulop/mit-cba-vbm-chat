"""Cross-worker preview cache and warm Lean worker scope invalidation.

All sidecar cache and invalidation files live in a separate directory outside
the VBM SQLite database so the VBM store stays strictly read-only.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import time
from typing import Any, Literal

from vbm_v9.protocol import is_hex64

from .adapter import (
    ReadOnlyPreviewAdapter,
    _add_reason,
    _evaluate_block,
    _validate_preview_instance,
)
from .models import (
    ADAPTER_SCHEMA_VERSION,
    REVOCATION_OR_STALE_CODES,
    AuthorizationVerdict,
    BuildIdentity,
    HypotheticalPreview,
    RejectionCode,
    ReuseHandoff,
    ScopePolicy,
    SessionContext,
)

_SAFE_FAMILY_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp"
    data = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode(
        "utf-8"
    )
    try:
        with tmp.open("wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _family_marker_name(family_id: str) -> str:
    safe = _SAFE_FAMILY_RE.sub("_", family_id).strip("_") or "family"
    return f"{safe}.json"


class SharedPreviewCache:
    """Atomic filesystem-backed preview cache shared across worker processes.

    Never trusts cached entries on its own: every read re-authorizes against
    the live VBM store, reads displayed statements only from the live authorized
    stored row, and evicts stale, revoked, or tampered entries atomically.
    """

    def __init__(self, cache_dir: str | Path) -> None:
        self.cache_dir = Path(cache_dir).resolve()
        self.entries_dir = self.cache_dir / "entries"
        self.invalidations_dir = self.cache_dir / "invalidations"
        self.entries_dir.mkdir(parents=True, exist_ok=True)
        self.invalidations_dir.mkdir(parents=True, exist_ok=True)

    def entry_path(self, key_sha256: str) -> Path:
        if not is_hex64(key_sha256):
            raise ValueError(f"invalid preview key_sha256: {key_sha256!r}")
        return self.entries_dir / f"{key_sha256}.json"

    def invalidation_path(self, family_id: str) -> Path:
        return self.invalidations_dir / _family_marker_name(family_id)

    def put(self, preview: HypotheticalPreview) -> Path:
        if not isinstance(preview, HypotheticalPreview):
            raise TypeError(f"expected HypotheticalPreview, got {type(preview).__name__}")
        tamper_err = _validate_preview_instance(preview)
        if tamper_err is not None:
            raise ValueError(f"refusing to cache invalid preview: {tamper_err}")
        target = self.entry_path(preview.key.key_sha256)
        _atomic_write_json(target, preview.to_cache_dict())
        return target

    def has_entry(self, key_sha256: str) -> bool:
        return self.entry_path(key_sha256).is_file()

    def evict(
        self,
        key_sha256: str,
        *,
        family_id: str,
        live_scope_sha256: str,
        store_data_version: int,
        worker_id: str,
        reasons: tuple[RejectionCode, ...],
    ) -> bool:
        path = self.entry_path(key_sha256)
        existed = path.is_file()
        path.unlink(missing_ok=True)
        marker = {
            "schema": ADAPTER_SCHEMA_VERSION,
            "family_id": family_id,
            "evicted_key_sha256": key_sha256,
            "live_scope_sha256": live_scope_sha256,
            "store_data_version": store_data_version,
            "worker_id": worker_id,
            "reasons": [r.value for r in reasons],
            "invalidated_at_ns": time.monotonic_ns(),
        }
        _atomic_write_json(self.invalidation_path(family_id), marker)
        return existed

    def read_invalidation_marker(self, family_id: str) -> dict[str, Any] | None:
        path = self.invalidation_path(family_id)
        if not path.is_file():
            return None
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return obj if isinstance(obj, dict) else None

    def _load_cached_preview(
        self,
        key_sha256: str,
        *,
        stage: Literal["serve", "reuse"],
        evict_on_revocation: bool,
    ) -> tuple[HypotheticalPreview | None, AuthorizationVerdict | None]:
        try:
            path = self.entry_path(key_sha256)
        except ValueError as exc:
            return None, AuthorizationVerdict(
                authorized=False,
                stage=stage,
                reasons=(RejectionCode.INVALID_INPUT,),
                detail=str(exc),
                key=None,
                closure=(),
                scope_sha256="",
                store_data_version=0,
                store_sql_changes=0,
                statement=None,
            )

        if not path.is_file():
            return None, AuthorizationVerdict(
                authorized=False,
                stage=stage,
                reasons=(RejectionCode.BLOCK_MISSING,),
                detail=f"preview cache miss for {key_sha256}",
                key=None,
                closure=(),
                scope_sha256="",
                store_data_version=0,
                store_sql_changes=0,
                statement=None,
            )

        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            preview = HypotheticalPreview.from_cache_dict(raw)
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            if evict_on_revocation:
                path.unlink(missing_ok=True)
            return None, AuthorizationVerdict(
                authorized=False,
                stage=stage,
                reasons=(RejectionCode.PREVIEW_KEY_TAMPERED,),
                detail=f"corrupt or tampered cache entry: {exc}",
                key=None,
                closure=(),
                scope_sha256="",
                store_data_version=0,
                store_sql_changes=0,
                statement=None,
            )

        if preview.key.key_sha256 != key_sha256:
            if evict_on_revocation:
                path.unlink(missing_ok=True)
            return None, AuthorizationVerdict(
                authorized=False,
                stage=stage,
                reasons=(RejectionCode.PREVIEW_KEY_TAMPERED,),
                detail="cache filename digest does not match PreviewKey.key_sha256",
                key=None,
                closure=(),
                scope_sha256="",
                store_data_version=0,
                store_sql_changes=0,
                statement=None,
            )

        return preview, None

    def _evict_if_revoked(
        self,
        adapter: ReadOnlyPreviewAdapter,
        key_sha256: str,
        preview: HypotheticalPreview,
        verdict: AuthorizationVerdict,
        *,
        policy: ScopePolicy,
        build: BuildIdentity,
        context: SessionContext,
        evict_on_revocation: bool,
    ) -> None:
        if not evict_on_revocation:
            return
        bindings_match = (
            preview.key.family_id == policy.family_id
            and preview.key.max_slot == policy.max_slot
            and preview.key.held_digest == policy.held_digest()
            and preview.key.build_digest == build.digest()
            and preview.key.session_digest == context.session_digest()
            and preview.key.context_digest == context.context_digest()
        )
        should_evict = RejectionCode.PREVIEW_KEY_TAMPERED in verdict.reasons or (
            bindings_match
            and any(r in REVOCATION_OR_STALE_CODES for r in verdict.reasons)
        )
        if should_evict:
            self.evict(
                key_sha256,
                family_id=preview.key.family_id,
                live_scope_sha256=verdict.scope_sha256,
                store_data_version=verdict.store_data_version,
                worker_id=adapter.worker_id,
                reasons=verdict.reasons,
            )
            adapter.record_audit(
                stage="cache_evict",
                policy=policy,
                context=context,
                candidate_const_name=preview.candidate_const_name,
                verdict=verdict,
            )

    def serve(
        self,
        adapter: ReadOnlyPreviewAdapter,
        key_sha256: str,
        *,
        policy: ScopePolicy,
        build: BuildIdentity,
        context: SessionContext,
        details: bool = False,
        evict_on_revocation: bool = True,
    ) -> tuple[AuthorizationVerdict, dict[str, Any] | None]:
        """Load a cached preview, re-authorize live, and return a safe display payload dict."""
        if type(details) is not bool:
            return (
                AuthorizationVerdict(
                    authorized=False,
                    stage="serve",
                    reasons=(RejectionCode.INVALID_INPUT,),
                    detail="details must be a bool",
                    key=None,
                    closure=(),
                    scope_sha256="",
                    store_data_version=0,
                    store_sql_changes=0,
                    statement=None,
                ),
                None,
            )

        preview, load_err = self._load_cached_preview(
            key_sha256, stage="serve", evict_on_revocation=evict_on_revocation
        )
        if load_err is not None:
            return load_err, None
        if preview is None:
            return (
                AuthorizationVerdict(
                    authorized=False,
                    stage="serve",
                    reasons=(RejectionCode.BLOCK_MISSING,),
                    detail=f"preview cache miss for {key_sha256}",
                    key=None,
                    closure=(),
                    scope_sha256="",
                    store_data_version=0,
                    store_sql_changes=0,
                    statement=None,
                ),
                None,
            )

        verdict, payload = adapter.serve(
            preview,
            policy=policy,
            build=build,
            context=context,
            details=details,
        )
        if verdict.authorized and payload is not None:
            return verdict, payload

        self._evict_if_revoked(
            adapter,
            key_sha256,
            preview,
            verdict,
            policy=policy,
            build=build,
            context=context,
            evict_on_revocation=evict_on_revocation,
        )
        return verdict, None

    def get_authorized(
        self,
        adapter: ReadOnlyPreviewAdapter,
        key_sha256: str,
        *,
        policy: ScopePolicy,
        build: BuildIdentity,
        context: SessionContext,
        stage: Literal["serve", "reuse"] = "serve",
        evict_on_revocation: bool = True,
    ) -> tuple[AuthorizationVerdict, HypotheticalPreview | None, ReuseHandoff | None]:
        """Load a cached preview and re-authorize it against the live VBM store."""
        preview, load_err = self._load_cached_preview(
            key_sha256, stage=stage, evict_on_revocation=evict_on_revocation
        )
        if load_err is not None:
            return load_err, None, None
        if preview is None:
            return (
                AuthorizationVerdict(
                    authorized=False,
                    stage=stage,
                    reasons=(RejectionCode.BLOCK_MISSING,),
                    detail=f"preview cache miss for {key_sha256}",
                    key=None,
                    closure=(),
                    scope_sha256="",
                    store_data_version=0,
                    store_sql_changes=0,
                    statement=None,
                ),
                None,
                None,
            )

        handoff: ReuseHandoff | None = None
        if stage == "reuse":
            verdict, handoff = adapter.authorize_reuse(
                preview, policy=policy, build=build, context=context
            )
        else:
            verdict = adapter.authorize_serve(
                preview, policy=policy, build=build, context=context
            )

        if verdict.authorized:
            return verdict, preview, handoff

        self._evict_if_revoked(
            adapter,
            key_sha256,
            preview,
            verdict,
            policy=policy,
            build=build,
            context=context,
            evict_on_revocation=evict_on_revocation,
        )
        return verdict, None, None


@dataclass(frozen=True)
class WorkerLease:
    """Recorded authorization scope held by a warm Lean worker process.

    worker_pid is passive audit metadata only; WorkerScopeGuard never signals
    or terminates arbitrary PIDs.
    """

    worker_id: str
    worker_pid: int | None
    family_id: str
    max_slot: int
    scope_sha256: str
    build_digest: str
    held_digest: str
    session_digest: str
    context_digest: str
    loaded_block_ids: tuple[str, ...]
    loaded_mod_names: tuple[str, ...]
    store_data_version: int
    issued_at_ns: int

    def __post_init__(self) -> None:
        if not self.loaded_block_ids or len(self.loaded_block_ids) != len(self.loaded_mod_names):
            raise ValueError("WorkerLease requires matching non-empty loaded block and module tuples")
        for digest_name, digest_val in (
            ("scope_sha256", self.scope_sha256),
            ("build_digest", self.build_digest),
            ("held_digest", self.held_digest),
            ("session_digest", self.session_digest),
            ("context_digest", self.context_digest),
        ):
            if not is_hex64(digest_val):
                raise ValueError(f"WorkerLease.{digest_name} must be 64 lowercase hex chars")


class WorkerScopeGuard:
    """Detects when a warm Lean worker's loaded environment became stale across workers.

    Because VBM leaves .olean files intact on disk after SQLite withdrawal, a
    warm Lean worker still has withdrawn constants loaded in memory until
    recycled. This guard checks every loaded block, the live scope digest,
    build, held policy, session, and context authoritatively against the live
    store snapshot and marks the worker stale on any withdrawal, tampering, or
    binding drift without signaling any OS PID. Any cache invalidation marker
    is strictly diagnostic and never overrides a valid live snapshot.
    """

    @staticmethod
    def create_lease(
        verdict: AuthorizationVerdict,
        *,
        worker_id: str,
        policy: ScopePolicy,
        build: BuildIdentity,
        worker_pid: int | None = None,
    ) -> WorkerLease:
        if not verdict.authorized or verdict.key is None or not verdict.closure:
            raise ValueError("cannot issue WorkerLease from an unauthorized verdict")
        key = verdict.key
        if key.family_id != policy.family_id or key.max_slot != policy.max_slot:
            raise ValueError("WorkerLease policy does not match verdict key")
        if key.held_digest != policy.held_digest():
            raise ValueError("WorkerLease held policy digest does not match verdict key")
        if key.build_digest != build.digest():
            raise ValueError("WorkerLease build identity does not match verdict key")
        if key.scope_sha256 != verdict.scope_sha256:
            raise ValueError("WorkerLease scope_sha256 does not match verdict key")
        return WorkerLease(
            worker_id=worker_id,
            worker_pid=worker_pid,
            family_id=policy.family_id,
            max_slot=policy.max_slot,
            scope_sha256=verdict.scope_sha256,
            build_digest=key.build_digest,
            held_digest=key.held_digest,
            session_digest=key.session_digest,
            context_digest=key.context_digest,
            loaded_block_ids=tuple(s.block_id for s in verdict.closure),
            loaded_mod_names=tuple(s.mod_name for s in verdict.closure),
            store_data_version=verdict.store_data_version,
            issued_at_ns=time.monotonic_ns(),
        )

    @staticmethod
    def check_lease(
        adapter: ReadOnlyPreviewAdapter,
        lease: WorkerLease,
        *,
        policy: ScopePolicy,
        build: BuildIdentity,
        context: SessionContext,
        cache: SharedPreviewCache | None = None,
    ) -> AuthorizationVerdict:
        reasons: list[RejectionCode] = []
        details: list[str] = []

        if lease.family_id != policy.family_id:
            _add_reason(reasons, RejectionCode.FAMILY_MISMATCH)
            details.append(f"worker lease family {lease.family_id!r} != {policy.family_id!r}")
        if lease.max_slot != policy.max_slot:
            _add_reason(reasons, RejectionCode.SLOT_OUT_OF_RANGE)
            details.append(f"worker lease max_slot {lease.max_slot} != {policy.max_slot}")
        if lease.held_digest != policy.held_digest():
            _add_reason(reasons, RejectionCode.POLICY_MISMATCH)
            details.append("worker lease held policy changed")
        if lease.build_digest != build.digest():
            _add_reason(reasons, RejectionCode.BUILD_IDENTITY_MISMATCH)
            details.append("worker lease build identity changed")
        if lease.session_digest != context.session_digest():
            _add_reason(reasons, RejectionCode.SESSION_MISMATCH)
            details.append("worker lease session/recipient identity changed")
        elif lease.context_digest != context.context_digest():
            _add_reason(reasons, RejectionCode.CONTEXT_MISMATCH)
            details.append("worker lease goal/local context changed")

        snapshot = adapter.view.read_snapshot(
            authorized_families=policy.authorized_families,
            primary_family_id=policy.family_id,
            max_slot=policy.max_slot,
            block_ids=lease.loaded_block_ids,
        )

        if snapshot.sql_changes_delta != 0:
            _add_reason(reasons, RejectionCode.STORE_MUTATED)
            details.append(f"worker check recorded {snapshot.sql_changes_delta} SQL changes")
        if snapshot.integrity_error is not None:
            _add_reason(reasons, snapshot.integrity_error[0])
            details.append(snapshot.integrity_error[1])
        if snapshot.store_lean_commit != build.lean_commit:
            _add_reason(reasons, RejectionCode.LEAN_COMMIT_MISMATCH)
            details.append(
                f"store lean_commit {snapshot.store_lean_commit!r} != build {build.lean_commit!r}"
            )
        if snapshot.scope_sha256 != lease.scope_sha256:
            _add_reason(reasons, RejectionCode.SCOPE_MISMATCH)
            details.append(
                f"store scope changed from {lease.scope_sha256!r} to {snapshot.scope_sha256!r}"
            )

        if snapshot.integrity_error is None:
            root_id = lease.loaded_block_ids[-1]
            for bid in lease.loaded_block_ids:
                blk = snapshot.blocks_by_id.get(bid)
                if blk is None:
                    _add_reason(reasons, RejectionCode.BLOCK_MISSING)
                    details.append(f"loaded block {bid} missing from store")
                    continue
                _evaluate_block(
                    blk,
                    is_root=(bid == root_id),
                    policy=policy,
                    build=build,
                    stored_dir=snapshot.stored_dir,
                    reasons=reasons,
                    details=details,
                )

        if reasons and RejectionCode.WORKER_STALE not in reasons:
            reasons.insert(0, RejectionCode.WORKER_STALE)

        verdict = AuthorizationVerdict(
            authorized=(len(reasons) == 0),
            stage="worker_check",
            reasons=tuple(reasons),
            detail="; ".join(details) if details else "worker lease fresh",
            key=None,
            closure=(),
            scope_sha256=snapshot.scope_sha256,
            store_data_version=snapshot.data_version,
            store_sql_changes=snapshot.sql_changes_delta,
            statement=None,
        )
        adapter.record_audit(
            stage="worker_check",
            policy=policy,
            context=context,
            candidate_const_name=f"worker:{lease.worker_id}",
            verdict=verdict,
        )
        return verdict
