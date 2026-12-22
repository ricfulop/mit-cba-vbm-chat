"""Immutable domain types for the optional VBM v9 read-only preview package.

Hypothetical previews and reuse handoffs are explicit types that cannot
represent or grant proof acceptance.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import Enum
import hashlib
import hmac
import json
from typing import Any, Literal

from vbm_v9.protocol import ALLOWED_AXIOMS, LEAN_COMMIT, StoredRef, is_block_id, is_hex64

ADAPTER_SCHEMA_VERSION = "vbm-v9-preview-v1"

PREVIEW_STATUSES = frozenset(
    {
        "closed",
        "partial",
        "no_match",
        "unresolved",
        "unavailable",
        "wrong_module",
        "not_theorem",
        "not_imported",
        "unauthorized_axiom",
        "ambiguous",
        "invalid",
        "abstained",
    }
)

_PREVIEW_KEY_FIELDS = frozenset(
    {
        "candidate_const_name",
        "candidate_block_id",
        "candidate_mod_name",
        "family_id",
        "max_slot",
        "scope_sha256",
        "closure_digest",
        "held_digest",
        "build_digest",
        "session_digest",
        "context_digest",
        "key_sha256",
    }
)

_CACHE_BODY_FIELDS = frozenset(
    {
        "schema",
        "key",
        "candidate_const_name",
        "candidate_mod_name",
        "status",
        "target_goal",
        "step",
        "failure_reason",
        "used_hyps",
        "remaining_goals",
        "created_at_ns",
        "grants_proof_acceptance",
    }
)

_CACHE_ENTRY_FIELDS = _CACHE_BODY_FIELDS | {"entry_sha256"}


class RejectionCode(str, Enum):
    """Structured fail-closed rejection codes for preview authorization."""

    STORE_MUTATED = "store_mutated"
    STORE_INTEGRITY_ERROR = "store_integrity_error"
    RECEIPT_TAMPERED = "receipt_tampered"
    BLOCK_MISSING = "block_missing"
    BLOCK_INACTIVE = "block_inactive"
    BLOCK_IDENTITY_MISMATCH = "block_identity_mismatch"
    DEPENDENCY_MISSING = "dependency_missing"
    DEPENDENCY_INACTIVE = "dependency_inactive"
    DEPENDENCY_CYCLE = "dependency_cycle"
    FAMILY_MISMATCH = "family_mismatch"
    DEPENDENCY_FAMILY_MISMATCH = "dependency_family_mismatch"
    SLOT_OUT_OF_RANGE = "slot_out_of_range"
    DEPENDENCY_SLOT_OUT_OF_RANGE = "dependency_slot_out_of_range"
    HELD_CANDIDATE = "held_candidate"
    HELD_DEPENDENCY = "held_dependency"
    HELD_STATEMENT_ALIAS = "held_statement_alias"
    HELD_SCRIPT_MENTION = "held_script_mention"
    LEAN_COMMIT_MISMATCH = "lean_commit_mismatch"
    AXIOM_DISALLOWED = "axiom_disallowed"
    VERDICT_INVALID = "verdict_invalid"
    STATEMENT_DIGEST_MISMATCH = "statement_digest_mismatch"
    OLEAN_MISSING = "olean_missing"
    OLEAN_DIGEST_MISMATCH = "olean_digest_mismatch"
    OLEAN_PATH_OUTSIDE_STORE = "olean_path_outside_store"
    BUILD_IDENTITY_MISMATCH = "build_identity_mismatch"
    SESSION_MISMATCH = "session_mismatch"
    CONTEXT_MISMATCH = "context_mismatch"
    POLICY_MISMATCH = "policy_mismatch"
    SCOPE_MISMATCH = "scope_mismatch"
    CLOSURE_DIGEST_MISMATCH = "closure_digest_mismatch"
    PREVIEW_KEY_TAMPERED = "preview_key_tampered"
    WORKER_STALE = "worker_stale"
    INVALID_INPUT = "invalid_input"


REVOCATION_OR_STALE_CODES = frozenset(
    {
        RejectionCode.STORE_INTEGRITY_ERROR,
        RejectionCode.RECEIPT_TAMPERED,
        RejectionCode.BLOCK_MISSING,
        RejectionCode.BLOCK_INACTIVE,
        RejectionCode.BLOCK_IDENTITY_MISMATCH,
        RejectionCode.DEPENDENCY_MISSING,
        RejectionCode.DEPENDENCY_INACTIVE,
        RejectionCode.DEPENDENCY_CYCLE,
        RejectionCode.OLEAN_MISSING,
        RejectionCode.OLEAN_DIGEST_MISMATCH,
        RejectionCode.OLEAN_PATH_OUTSIDE_STORE,
        RejectionCode.STATEMENT_DIGEST_MISMATCH,
        RejectionCode.SCOPE_MISMATCH,
        RejectionCode.CLOSURE_DIGEST_MISMATCH,
        RejectionCode.PREVIEW_KEY_TAMPERED,
    }
)


def canonical_sha256(obj: Any) -> str:
    """Deterministic SHA-256 over canonical JSON."""
    raw = json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _require_non_empty_str(value: Any, field_name: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return value


def _require_optional_str(value: Any, field_name: str) -> str | None:
    if value is not None and type(value) is not str:
        raise ValueError(f"{field_name} must be a string or None")
    return value


def _require_str_tuple(value: Any, field_name: str) -> tuple[str, ...]:
    if not isinstance(value, tuple) or any(type(x) is not str for x in value):
        raise ValueError(f"{field_name} must be a tuple of strings")
    return value


def _require_json_str_list(value: Any, field_name: str) -> tuple[str, ...]:
    if not isinstance(value, list) or any(type(x) is not str for x in value):
        raise ValueError(f"{field_name} must be a list of strings")
    return tuple(value)


def _normalize_str_pairs(
    pairs: Sequence[tuple[str, str]], field_name: str
) -> tuple[tuple[str, str], ...]:
    out: list[tuple[str, str]] = []
    for item in pairs:
        if not isinstance(item, tuple) or len(item) != 2:
            raise ValueError(f"{field_name} entries must be (str, str) tuples")
        k, v = item
        if type(k) is not str or type(v) is not str:
            raise ValueError(f"{field_name} entries must contain strings")
        out.append((k, v))
    return tuple(out)


@dataclass(frozen=True)
class BuildIdentity:
    """Pinned Lean toolchain, base manifest, imported builds, and axiom policy."""

    lean_commit: str = LEAN_COMMIT
    toolchain: str = "leanprover/lean4:v4.36.0"
    base_manifest_sha256: str = "0" * 64
    imported_builds: tuple[tuple[str, str], ...] = ()
    allowed_axioms: frozenset[str] = ALLOWED_AXIOMS

    def __post_init__(self) -> None:
        _require_non_empty_str(self.lean_commit, "lean_commit")
        _require_non_empty_str(self.toolchain, "toolchain")
        if not is_hex64(self.base_manifest_sha256):
            raise ValueError(
                f"base_manifest_sha256 must be 64 lowercase hex chars, got {self.base_manifest_sha256!r}"
            )
        _normalize_str_pairs(self.imported_builds, "imported_builds")
        if not isinstance(self.allowed_axioms, frozenset):
            object.__setattr__(self, "allowed_axioms", frozenset(self.allowed_axioms))
        if "sorryAx" in self.allowed_axioms or not self.allowed_axioms.issubset(ALLOWED_AXIOMS):
            raise ValueError(
                f"allowed_axioms must be a subset of {sorted(ALLOWED_AXIOMS)}: {sorted(self.allowed_axioms)}"
            )

    def digest(self) -> str:
        return canonical_sha256(
            {
                "schema": ADAPTER_SCHEMA_VERSION,
                "kind": "build_identity",
                "lean_commit": self.lean_commit,
                "toolchain": self.toolchain,
                "base_manifest_sha256": self.base_manifest_sha256,
                "imported_builds": sorted([list(p) for p in self.imported_builds]),
                "allowed_axioms": sorted(self.allowed_axioms),
            }
        )


@dataclass(frozen=True)
class SessionContext:
    """Isolated session, recipient, goal, local context, instances, and options."""

    session_id: str
    recipient_id: str
    goal_type: str
    local_decls: tuple[tuple[str, str], ...] = ()
    local_instances: tuple[str, ...] = ()
    options: tuple[tuple[str, str], ...] = ()
    checkpoint_id: str = "initial"

    def __post_init__(self) -> None:
        _require_non_empty_str(self.session_id, "session_id")
        _require_non_empty_str(self.recipient_id, "recipient_id")
        _require_non_empty_str(self.goal_type, "goal_type")
        _require_non_empty_str(self.checkpoint_id, "checkpoint_id")
        _normalize_str_pairs(self.local_decls, "local_decls")
        _normalize_str_pairs(self.options, "options")
        if any(type(x) is not str for x in self.local_instances):
            raise ValueError("local_instances must contain only strings")

    def session_digest(self) -> str:
        return canonical_sha256(
            {
                "schema": ADAPTER_SCHEMA_VERSION,
                "kind": "session_identity",
                "session_id": self.session_id,
                "recipient_id": self.recipient_id,
            }
        )

    def context_digest(self) -> str:
        return canonical_sha256(
            {
                "schema": ADAPTER_SCHEMA_VERSION,
                "kind": "session_context",
                "session_id": self.session_id,
                "recipient_id": self.recipient_id,
                "checkpoint_id": self.checkpoint_id,
                "goal_type": self.goal_type,
                "local_decls": [list(p) for p in self.local_decls],
                "local_instances": list(self.local_instances),
                "options": sorted([list(p) for p in self.options]),
            }
        )


@dataclass(frozen=True)
class ScopePolicy:
    """Strict authorization policy for one read-only preview boundary.

    Disk .olean verification and stored_dir root containment are mandatory
    and cannot be disabled.
    """

    family_id: str
    max_slot: int
    held_names: frozenset[str] = frozenset()
    held_block_ids: frozenset[str] = frozenset()
    held_mod_names: frozenset[str] = frozenset()
    held_statement_sha256s: frozenset[str] = frozenset()
    extra_allowed_dep_families: frozenset[str] = frozenset()
    verify_olean_on_disk: Literal[True] = True
    require_olean_within_stored_dir: Literal[True] = True
    reject_held_script_mentions: bool = True

    def __post_init__(self) -> None:
        _require_non_empty_str(self.family_id, "family_id")
        if type(self.max_slot) is not int or self.max_slot < 1:
            raise ValueError(f"max_slot must be an int >= 1, got {self.max_slot!r}")
        if self.verify_olean_on_disk is not True:
            raise ValueError("verify_olean_on_disk is mandatory and must be True")
        if self.require_olean_within_stored_dir is not True:
            raise ValueError("require_olean_within_stored_dir is mandatory and must be True")
        if type(self.reject_held_script_mentions) is not bool:
            raise ValueError("reject_held_script_mentions must be a bool")
        for attr in (
            "held_names",
            "held_block_ids",
            "held_mod_names",
            "held_statement_sha256s",
            "extra_allowed_dep_families",
        ):
            val = getattr(self, attr)
            if not isinstance(val, frozenset):
                val = frozenset(val)
                object.__setattr__(self, attr, val)
            if any(type(x) is not str for x in val):
                raise ValueError(f"{attr} must contain only strings")

    @property
    def authorized_families(self) -> frozenset[str]:
        return frozenset({self.family_id, *self.extra_allowed_dep_families})

    def held_digest(self) -> str:
        return canonical_sha256(
            {
                "schema": ADAPTER_SCHEMA_VERSION,
                "kind": "held_policy",
                "held_names": sorted(self.held_names),
                "held_block_ids": sorted(self.held_block_ids),
                "held_mod_names": sorted(self.held_mod_names),
                "held_statement_sha256s": sorted(self.held_statement_sha256s),
                "extra_allowed_dep_families": sorted(self.extra_allowed_dep_families),
                "verify_olean_on_disk": True,
                "require_olean_within_stored_dir": True,
                "reject_held_script_mentions": bool(self.reject_held_script_mentions),
            }
        )


@dataclass(frozen=True)
class ClosureBlockStamp:
    """Verified immutable record of one block in an authorized transitive closure."""

    block_id: str
    const_name: str
    mod_name: str
    family_id: str
    slot: int
    lean_commit: str
    statement_sha256: str
    olean_path: str
    olean_sha256: str
    direct_dep_ids: tuple[str, ...]
    axioms: tuple[str, ...]

    def to_stored_ref(self) -> StoredRef:
        return StoredRef(
            block_id=self.block_id,
            mod_name=self.mod_name,
            const_name=self.const_name,
            olean_path=self.olean_path,
            sha256=self.olean_sha256,
        )

    def digest_tuple(self) -> list[Any]:
        return [
            self.block_id,
            self.const_name,
            self.mod_name,
            self.family_id,
            self.slot,
            self.lean_commit,
            self.statement_sha256,
            self.olean_sha256,
            list(self.direct_dep_ids),
            list(self.axioms),
        ]


def compute_closure_digest(closure: Sequence[ClosureBlockStamp]) -> str:
    return canonical_sha256(
        {
            "schema": ADAPTER_SCHEMA_VERSION,
            "kind": "closure_digest",
            "blocks": [b.digest_tuple() for b in closure],
        }
    )


@dataclass(frozen=True)
class PreviewKey:
    """Content-addressed authorization key binding store scope, closure, policy, build, and context."""

    candidate_const_name: str
    candidate_block_id: str
    candidate_mod_name: str
    family_id: str
    max_slot: int
    scope_sha256: str
    closure_digest: str
    held_digest: str
    build_digest: str
    session_digest: str
    context_digest: str
    key_sha256: str

    @staticmethod
    def _compute_key_sha256(
        *,
        candidate_const_name: str,
        candidate_block_id: str,
        candidate_mod_name: str,
        family_id: str,
        max_slot: int,
        scope_sha256: str,
        closure_digest: str,
        held_digest: str,
        build_digest: str,
        session_digest: str,
        context_digest: str,
    ) -> str:
        return canonical_sha256(
            {
                "schema": ADAPTER_SCHEMA_VERSION,
                "kind": "preview_key",
                "candidate_const_name": candidate_const_name,
                "candidate_block_id": candidate_block_id,
                "candidate_mod_name": candidate_mod_name,
                "family_id": family_id,
                "max_slot": max_slot,
                "scope_sha256": scope_sha256,
                "closure_digest": closure_digest,
                "held_digest": held_digest,
                "build_digest": build_digest,
                "session_digest": session_digest,
                "context_digest": context_digest,
            }
        )

    @classmethod
    def build(
        cls,
        *,
        candidate_const_name: str,
        candidate_block_id: str,
        candidate_mod_name: str,
        family_id: str,
        max_slot: int,
        scope_sha256: str,
        closure_digest: str,
        held_digest: str,
        build_digest: str,
        session_digest: str,
        context_digest: str,
    ) -> PreviewKey:
        key_sha = cls._compute_key_sha256(
            candidate_const_name=candidate_const_name,
            candidate_block_id=candidate_block_id,
            candidate_mod_name=candidate_mod_name,
            family_id=family_id,
            max_slot=max_slot,
            scope_sha256=scope_sha256,
            closure_digest=closure_digest,
            held_digest=held_digest,
            build_digest=build_digest,
            session_digest=session_digest,
            context_digest=context_digest,
        )
        return cls(
            candidate_const_name=candidate_const_name,
            candidate_block_id=candidate_block_id,
            candidate_mod_name=candidate_mod_name,
            family_id=family_id,
            max_slot=max_slot,
            scope_sha256=scope_sha256,
            closure_digest=closure_digest,
            held_digest=held_digest,
            build_digest=build_digest,
            session_digest=session_digest,
            context_digest=context_digest,
            key_sha256=key_sha,
        )

    def verify_self_digest(self) -> bool:
        if (
            type(self.candidate_const_name) is not str
            or type(self.candidate_mod_name) is not str
            or type(self.family_id) is not str
        ):
            return False
        if not is_block_id(self.candidate_block_id):
            return False
        for h in (
            self.scope_sha256,
            self.closure_digest,
            self.held_digest,
            self.build_digest,
            self.session_digest,
            self.context_digest,
            self.key_sha256,
        ):
            if not is_hex64(h):
                return False
        if type(self.max_slot) is not int or self.max_slot < 1:
            return False
        expected = self._compute_key_sha256(
            candidate_const_name=self.candidate_const_name,
            candidate_block_id=self.candidate_block_id,
            candidate_mod_name=self.candidate_mod_name,
            family_id=self.family_id,
            max_slot=self.max_slot,
            scope_sha256=self.scope_sha256,
            closure_digest=self.closure_digest,
            held_digest=self.held_digest,
            build_digest=self.build_digest,
            session_digest=self.session_digest,
            context_digest=self.context_digest,
        )
        return hmac.compare_digest(expected, self.key_sha256)

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_const_name": self.candidate_const_name,
            "candidate_block_id": self.candidate_block_id,
            "candidate_mod_name": self.candidate_mod_name,
            "family_id": self.family_id,
            "max_slot": self.max_slot,
            "scope_sha256": self.scope_sha256,
            "closure_digest": self.closure_digest,
            "held_digest": self.held_digest,
            "build_digest": self.build_digest,
            "session_digest": self.session_digest,
            "context_digest": self.context_digest,
            "key_sha256": self.key_sha256,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> PreviewKey:
        if not isinstance(raw, Mapping):
            raise ValueError("PreviewKey payload must be a mapping")
        if set(raw.keys()) != _PREVIEW_KEY_FIELDS:
            raise ValueError("PreviewKey payload has unexpected or missing fields")
        max_slot = raw["max_slot"]
        if type(max_slot) is not int:
            raise ValueError("PreviewKey.max_slot must be an int")
        str_fields: dict[str, str] = {}
        for name in _PREVIEW_KEY_FIELDS - {"max_slot"}:
            val = raw[name]
            if type(val) is not str:
                raise ValueError(f"PreviewKey.{name} must be a string")
            str_fields[name] = val
        return cls(max_slot=max_slot, **str_fields)


@dataclass(frozen=True)
class HypotheticalPreview:
    """One hypothetical local proof-step preview bound to a PreviewKey.

    Separate type from a checked proof solution. Always carries
    grants_proof_acceptance=False so callers cannot treat a preview as proof credit.
    Carries no theorem statement and no raw display shortcut; all display must
    pass through ReadOnlyPreviewAdapter.serve() or SharedPreviewCache.serve().
    """

    key: PreviewKey
    candidate_const_name: str
    candidate_mod_name: str
    status: str | None = None
    target_goal: str | None = None
    step: str | None = None
    failure_reason: str | None = None
    used_hyps: tuple[str, ...] = ()
    remaining_goals: tuple[str, ...] = ()
    created_at_ns: int = 0
    grants_proof_acceptance: Literal[False] = False

    def __post_init__(self) -> None:
        if self.grants_proof_acceptance is not False:
            raise ValueError("HypotheticalPreview cannot grant proof acceptance")
        if not isinstance(self.key, PreviewKey) or not self.key.verify_self_digest():
            raise ValueError("PreviewKey failed self-digest verification")
        if self.candidate_const_name != self.key.candidate_const_name:
            raise ValueError("candidate_const_name does not match PreviewKey")
        if self.candidate_mod_name != self.key.candidate_mod_name:
            raise ValueError("candidate_mod_name does not match PreviewKey")
        if self.status is not None and (
            type(self.status) is not str or self.status not in PREVIEW_STATUSES
        ):
            raise ValueError(f"unsupported preview status: {self.status!r}")
        _require_optional_str(self.target_goal, "target_goal")
        _require_optional_str(self.step, "step")
        _require_optional_str(self.failure_reason, "failure_reason")
        _require_str_tuple(self.used_hyps, "used_hyps")
        _require_str_tuple(self.remaining_goals, "remaining_goals")
        if type(self.created_at_ns) is not int:
            raise ValueError("created_at_ns must be an int")

    def to_cache_dict(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "schema": ADAPTER_SCHEMA_VERSION,
            "key": self.key.to_dict(),
            "candidate_const_name": self.candidate_const_name,
            "candidate_mod_name": self.candidate_mod_name,
            "status": self.status,
            "target_goal": self.target_goal,
            "step": self.step,
            "failure_reason": self.failure_reason,
            "used_hyps": list(self.used_hyps),
            "remaining_goals": list(self.remaining_goals),
            "created_at_ns": self.created_at_ns,
            "grants_proof_acceptance": False,
        }
        return {**body, "entry_sha256": canonical_sha256(body)}

    @classmethod
    def from_cache_dict(cls, raw: Mapping[str, Any]) -> HypotheticalPreview:
        if not isinstance(raw, Mapping):
            raise ValueError("cache payload must be a mapping")
        if set(raw.keys()) != _CACHE_ENTRY_FIELDS:
            raise ValueError("cache payload has unexpected or missing fields")
        if raw["schema"] != ADAPTER_SCHEMA_VERSION:
            raise ValueError(f"unsupported cache schema: {raw['schema']!r}")
        if raw["grants_proof_acceptance"] is not False:
            raise ValueError("cached preview attempted to set grants_proof_acceptance")
        entry_sha = raw["entry_sha256"]
        if not is_hex64(entry_sha):
            raise ValueError("cache entry_sha256 must be 64 lowercase hex chars")
        body = {k: raw[k] for k in _CACHE_BODY_FIELDS}
        expected_sha = canonical_sha256(body)
        if not hmac.compare_digest(entry_sha, expected_sha):
            raise ValueError("cache entry_sha256 mismatch")

        for field_name in ("candidate_const_name", "candidate_mod_name"):
            if type(raw[field_name]) is not str:
                raise ValueError(f"cached {field_name} must be a string")
        created_at_ns = raw["created_at_ns"]
        if type(created_at_ns) is not int:
            raise ValueError("cached created_at_ns must be an int")

        return cls(
            key=PreviewKey.from_dict(raw["key"]),
            candidate_const_name=raw["candidate_const_name"],
            candidate_mod_name=raw["candidate_mod_name"],
            status=_require_optional_str(raw["status"], "status"),
            target_goal=_require_optional_str(raw["target_goal"], "target_goal"),
            step=_require_optional_str(raw["step"], "step"),
            failure_reason=_require_optional_str(raw["failure_reason"], "failure_reason"),
            used_hyps=_require_json_str_list(raw["used_hyps"], "used_hyps"),
            remaining_goals=_require_json_str_list(raw["remaining_goals"], "remaining_goals"),
            created_at_ns=created_at_ns,
            grants_proof_acceptance=False,
        )


@dataclass(frozen=True)
class ReuseHandoff:
    """Atomic reuse authorization handoff carrying verified closure StoredRefs.

    Still not a checked proof solution; independent trust-level-0 replay
    remains mandatory for proof acceptance and store admission.
    """

    key: PreviewKey
    closure_refs: tuple[StoredRef, ...]
    closure_stamps: tuple[ClosureBlockStamp, ...]
    scope_sha256: str
    store_data_version: int
    verified_at_ns: int
    grants_proof_acceptance: Literal[False] = False

    def __post_init__(self) -> None:
        if self.grants_proof_acceptance is not False:
            raise ValueError("ReuseHandoff cannot grant proof acceptance")
        if not self.closure_refs or len(self.closure_refs) != len(self.closure_stamps):
            raise ValueError("ReuseHandoff requires matching non-empty closure refs and stamps")


@dataclass(frozen=True)
class AuthorizationVerdict:
    """Structured fail-closed outcome of one authorization boundary check."""

    authorized: bool
    stage: Literal["freeze", "serve", "reuse", "worker_check"]
    reasons: tuple[RejectionCode, ...]
    detail: str
    key: PreviewKey | None
    closure: tuple[ClosureBlockStamp, ...]
    scope_sha256: str
    store_data_version: int
    store_sql_changes: int
    statement: str | None = None

    def __post_init__(self) -> None:
        if self.authorized:
            if self.reasons:
                raise ValueError("authorized verdict cannot include rejection reasons")
            if self.store_sql_changes != 0:
                raise ValueError("authorized verdict cannot report SQL mutations")
            if self.stage == "worker_check":
                if self.statement is not None:
                    raise ValueError("worker_check verdict cannot carry a candidate statement")
            elif type(self.statement) is not str or not self.statement.strip():
                raise ValueError("authorized verdict requires a non-empty statement")
        else:
            if not self.reasons:
                raise ValueError("rejected verdict must include at least one RejectionCode")
            if self.statement is not None:
                raise ValueError("rejected verdict cannot carry a statement")


@dataclass(frozen=True)
class AuditEvent:
    """Private audit record kept separate from model-visible preview outputs."""

    timestamp_ns: int
    stage: Literal["freeze", "serve", "reuse", "worker_check", "cache_evict"]
    worker_id: str
    session_id: str
    recipient_id: str
    family_id: str
    candidate_const_name: str
    authorized: bool
    reasons: tuple[RejectionCode, ...]
    scope_sha256: str
    key_sha256: str | None
    store_data_version: int
    store_sql_changes: int
    detail: str
