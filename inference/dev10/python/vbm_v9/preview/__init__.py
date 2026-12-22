"""Optional read-only preview authorization package for VBM v0.1.0-dev.9."""

from .adapter import ReadOnlyPreviewAdapter
from .invalidation import SharedPreviewCache, WorkerLease, WorkerScopeGuard
from .models import (
    ADAPTER_SCHEMA_VERSION,
    PREVIEW_STATUSES,
    REVOCATION_OR_STALE_CODES,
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
    canonical_sha256,
    compute_closure_digest,
)
from .store_view import (
    LiveStoreView,
    ReadOnlySqliteView,
    StoreSnapshot,
    VbmStoreView,
)

__all__ = [
    "ADAPTER_SCHEMA_VERSION",
    "PREVIEW_STATUSES",
    "REVOCATION_OR_STALE_CODES",
    "AuditEvent",
    "AuthorizationVerdict",
    "BuildIdentity",
    "ClosureBlockStamp",
    "HypotheticalPreview",
    "LiveStoreView",
    "PreviewKey",
    "ReadOnlyPreviewAdapter",
    "ReadOnlySqliteView",
    "RejectionCode",
    "ReuseHandoff",
    "ScopePolicy",
    "SessionContext",
    "SharedPreviewCache",
    "StoreSnapshot",
    "VbmStoreView",
    "WorkerLease",
    "WorkerScopeGuard",
    "canonical_sha256",
    "compute_closure_digest",
]
