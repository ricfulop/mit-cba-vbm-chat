"""VBM v8 trial telemetry schema, monotonic span timer, JSONL writer, and conservation audit.

Conforms verbatim to v8-Benchmark-Plan.md section 2 (schema_version = "vbm.trial_telemetry.v8").
All durations use single-host time.monotonic_ns() (int nanoseconds).
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
import json
from pathlib import Path
import socket
import time
from typing import Any
import uuid

from .protocol import LEAN_COMMIT

SCHEMA_VERSION = "vbm.trial_telemetry.v8"
CONTROLLER_POLICY_V8 = "lean-json-dev8-both-v1"

STOP_REASONS = frozenset(
    {
        "verified",
        "checks",
        "turns",
        "duplicate_loop",
        "no_progress",
        "output_truncated",
        "format_or_proof_language",
        "lean_rejected",
        "missing_reply_boundary",
        "deadline_exceeded",
        "dispatch_withdrawn",
        "transport_interrupted",
    }
)

ATTRIBUTED_SPAN_FIELDS = (
    "bank_open_ns",
    "rank_private_ns",
    "rank_public_ns",
    "probe_batch_ns",
    "rpc_wall_ns",
    "parse_ns",
    "audit_kernel_ns",
    "olean_emit_ns",
    "sqlite_commit_ns",
    "ledger_fsync_ns",
    "search_exec_ns",
)

ALL_SPAN_FIELDS = ATTRIBUTED_SPAN_FIELDS + (
    "rpc_ttft_ns",
    "parallel_overlap_ns",
    "residual_unattributed_ns",
)

SUB_SECOND_NS = 1_000_000_000
SUB_SECOND_RESIDUAL_TOLERANCE_NS = 50_000_000  # 50 ms on sub-second trials
RESIDUAL_RATIO_LIMIT = 0.05  # 5% max unattributed span residual
DELIVERY_CAP_NS = 600 * 1_000_000_000


class TelemetryValidationError(ValueError):
    """Raised when a trial telemetry row violates v8 schema or span conservation."""


@dataclass
class SpansNs:
    """Monotonic nanosecond duration breakdown for one trial."""

    bank_open_ns: int = 0
    rank_private_ns: int = 0
    rank_public_ns: int = 0
    probe_batch_ns: int = 0
    rpc_wall_ns: int = 0
    rpc_ttft_ns: int | None = None
    parse_ns: int = 0
    audit_kernel_ns: int = 0
    olean_emit_ns: int = 0
    sqlite_commit_ns: int = 0
    ledger_fsync_ns: int = 0
    search_exec_ns: int = 0
    parallel_overlap_ns: int = 0
    residual_unattributed_ns: int = 0

    def attributed_sum_ns(self) -> int:
        return (
            self.bank_open_ns
            + self.rank_private_ns
            + self.rank_public_ns
            + self.probe_batch_ns
            + self.rpc_wall_ns
            + self.parse_ns
            + self.audit_kernel_ns
            + self.olean_emit_ns
            + self.sqlite_commit_ns
            + self.ledger_fsync_ns
            + self.search_exec_ns
        )

    def to_dict(self) -> dict[str, int | None]:
        return asdict(self)


@dataclass
class CacheAndServing:
    """Cache hit/miss and serving statistics for one trial."""

    bank_open_cache_hit: bool = False
    probe_daemon_warm: bool = False
    audit_baseke_warm: bool = False
    answer_cache_hit: bool = False
    public_catalog_cache_hit_count: int = 0
    public_catalog_cache_miss_count: int = 0
    search_zero_novelty_skipped: int = 0
    exact_resolve_hits: int = 0
    exact_resolve_misses: int = 0
    prefix_cache_reuse_ratio: float | None = None
    prefix_cache_source: str = "unavailable"
    prompt_tokens_total: int = 0
    prompt_tokens_cached: int | None = None
    output_tokens_total: int = 0
    provider_output_tokens: int | None = None
    length_clipped_calls: int = 0
    length_clipped_tokens: int = 0
    max_concurrent_children: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TrialCounts:
    """Discrete work counters for one trial."""

    calls: int = 0
    child_calls: int = 0
    checks: int = 0
    queries: int = 0
    checked_dependencies: int = 0
    masked_fields: int = 0
    rate_limit_retries: int = 0

    def to_dict(self) -> dict[str, int]:
        return asdict(self)


@dataclass(frozen=True)
class CallDetail:
    """Per-model-call latency and token breakdown."""

    call_idx: int
    frame_id: str
    depth: int
    dispatch_idx: int
    action_kind: str
    rpc_wall_ns: int
    rpc_ttft_ns: int | None
    decode_ns: int | None
    prompt_tokens: int
    cached_tokens: int | None
    output_tokens: int
    finish_reason: str
    search_exec_ns: int = 0
    search_new_names: int = 0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class TrialTelemetryV8:
    """Canonical trial telemetry row matching schema_version = 'vbm.trial_telemetry.v8'."""

    run_id: str
    fid: str
    goal_id: str
    condition: str
    arm: str
    scope_sha256: str
    ok: bool
    stop_reason: str
    arrival_ns: int
    delivery_ns: int
    total_delivery_ns: int
    spans_ns: SpansNs = field(default_factory=SpansNs)
    cache_and_serving: CacheAndServing = field(default_factory=CacheAndServing)
    counts: TrialCounts = field(default_factory=TrialCounts)
    calls_detail: tuple[CallDetail, ...] = ()
    schema_version: str = SCHEMA_VERSION
    controller_policy: str = CONTROLLER_POLICY_V8
    controller_git_sha: str = "0" * 40
    lean_commit: str = LEAN_COMMIT
    model: str = "local"
    serving_profile_sha256: str = "0" * 64
    host_id: str = field(default_factory=socket.gethostname)
    concurrency_width: int = 1
    trial_order: int = 0
    bank_eligible_count: int = 0
    bank_visible_count: int = 0
    related_available: int = 0
    related_shown: int = 0
    related_used: int = 0
    public_catalog_sha256: str = "0" * 64
    public_directory_sha256: str = "0" * 64
    receipt_sha256: str | None = None
    delivered_by_600: bool = True
    route: str = "automatic"
    zero_call_solve: bool = False
    telemetry_complete: bool = True

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "run_id": self.run_id,
            "controller_policy": self.controller_policy,
            "controller_git_sha": self.controller_git_sha,
            "lean_commit": self.lean_commit,
            "model": self.model,
            "serving_profile_sha256": self.serving_profile_sha256,
            "host_id": self.host_id,
            "concurrency_width": self.concurrency_width,
            "trial_order": self.trial_order,
            "fid": self.fid,
            "goal_id": self.goal_id,
            "condition": self.condition,
            "arm": self.arm,
            "bank_eligible_count": self.bank_eligible_count,
            "bank_visible_count": self.bank_visible_count,
            "related_available": self.related_available,
            "related_shown": self.related_shown,
            "related_used": self.related_used,
            "scope_sha256": self.scope_sha256,
            "public_catalog_sha256": self.public_catalog_sha256,
            "public_directory_sha256": self.public_directory_sha256,
            "receipt_sha256": self.receipt_sha256,
            "ok": self.ok,
            "stop_reason": self.stop_reason,
            "delivered_by_600": self.delivered_by_600,
            "route": self.route,
            "zero_call_solve": self.zero_call_solve,
            "arrival_ns": self.arrival_ns,
            "delivery_ns": self.delivery_ns,
            "total_delivery_ns": self.total_delivery_ns,
            "spans_ns": self.spans_ns.to_dict(),
            "cache_and_serving": self.cache_and_serving.to_dict(),
            "counts": self.counts.to_dict(),
            "calls_detail": [c.to_dict() for c in self.calls_detail],
            "telemetry_complete": self.telemetry_complete,
        }

    def to_jsonl_line(self) -> str:
        return json.dumps(
            self.to_dict(),
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )

    def audit_conservation(self) -> list[str]:
        """Return list of validation errors (empty list means valid)."""
        return validate_telemetry(self)


def validate_telemetry(record: TrialTelemetryV8) -> list[str]:
    """Validate schema invariants and <= 5% span conservation (v8-Benchmark-Plan 2.3)."""
    errors: list[str] = []
    if record.schema_version != SCHEMA_VERSION:
        errors.append(f"unexpected schema_version: {record.schema_version!r}")
    if record.stop_reason not in STOP_REASONS:
        errors.append(f"invalid stop_reason: {record.stop_reason!r}")
    if type(record.arrival_ns) is not int or type(record.delivery_ns) is not int:
        errors.append("arrival_ns and delivery_ns must be ints")
        return errors
    if record.delivery_ns < record.arrival_ns:
        errors.append("delivery_ns < arrival_ns")
    if record.total_delivery_ns != record.delivery_ns - record.arrival_ns:
        errors.append(
            f"total_delivery_ns ({record.total_delivery_ns}) != "
            f"delivery_ns - arrival_ns ({record.delivery_ns - record.arrival_ns})"
        )

    spans = record.spans_ns
    for name in ATTRIBUTED_SPAN_FIELDS:
        val = getattr(spans, name)
        if type(val) is not int or val < 0:
            errors.append(f"span {name} must be non-negative int, got {val!r}")
    if spans.rpc_ttft_ns is not None and (
        type(spans.rpc_ttft_ns) is not int or spans.rpc_ttft_ns < 0
    ):
        errors.append(f"rpc_ttft_ns must be non-negative int or None, got {spans.rpc_ttft_ns!r}")
    if type(spans.parallel_overlap_ns) is not int or spans.parallel_overlap_ns < 0:
        errors.append("parallel_overlap_ns must be non-negative int")

    attributed = spans.attributed_sum_ns()
    parallel = record.cache_and_serving.max_concurrent_children > 1
    effective_attributed = attributed - spans.parallel_overlap_ns if parallel else attributed
    expected_residual = record.total_delivery_ns - effective_attributed

    if spans.residual_unattributed_ns != expected_residual:
        errors.append(
            f"residual_unattributed_ns ({spans.residual_unattributed_ns}) != "
            f"expected ({expected_residual})"
        )

    ratio_limit = int(RESIDUAL_RATIO_LIMIT * record.total_delivery_ns)
    tolerance = (
        max(ratio_limit, SUB_SECOND_RESIDUAL_TOLERANCE_NS)
        if record.total_delivery_ns < SUB_SECOND_NS
        else ratio_limit
    )
    if expected_residual < 0:
        errors.append(
            f"negative residual_unattributed_ns ({expected_residual}); spans exceed total_delivery_ns"
        )
    elif expected_residual > tolerance:
        errors.append(
            f"residual_unattributed_ns ({expected_residual} ns) exceeds limit "
            f"({tolerance} ns for total_delivery_ns={record.total_delivery_ns} ns)"
        )

    cs = record.cache_and_serving
    if cs.prefix_cache_source == "unavailable":
        if cs.prefix_cache_reuse_ratio is not None or cs.prompt_tokens_cached is not None:
            errors.append(
                "prefix_cache_source=='unavailable' requires null reuse_ratio and prompt_tokens_cached"
            )
    if record.zero_call_solve and record.counts.calls != 0:
        errors.append("zero_call_solve=True contradicts counts.calls > 0")

    return errors


class SpanRecorder:
    """Low-overhead monotonic nanosecond span timer for one trial."""

    __slots__ = ("arrival_ns", "spans", "_parallel_overlap_ns")

    def __init__(self, *, arrival_ns: int | None = None) -> None:
        self.arrival_ns: int = (
            time.monotonic_ns() if arrival_ns is None else int(arrival_ns)
        )
        self.spans = SpansNs()

    @contextmanager
    def span(self, name: str) -> Iterator[None]:
        if name not in ATTRIBUTED_SPAN_FIELDS:
            raise ValueError(f"unknown attributed span field: {name!r}")
        start = time.monotonic_ns()
        try:
            yield
        finally:
            elapsed = time.monotonic_ns() - start
            setattr(self.spans, name, getattr(self.spans, name) + elapsed)

    def add_ns(self, name: str, delta_ns: int) -> None:
        if name not in ALL_SPAN_FIELDS or name == "residual_unattributed_ns":
            raise ValueError(f"cannot manually add to span field: {name!r}")
        if type(delta_ns) is not int or delta_ns < 0:
            raise ValueError(f"delta_ns must be non-negative int, got {delta_ns!r}")
        cur = getattr(self.spans, name)
        setattr(self.spans, name, (0 if cur is None else cur) + delta_ns)

    def finalize(
        self,
        *,
        fid: str,
        goal_id: str,
        condition: str,
        arm: str,
        scope_sha256: str,
        ok: bool,
        stop_reason: str,
        run_id: str | None = None,
        cache_and_serving: CacheAndServing | None = None,
        counts: TrialCounts | None = None,
        calls_detail: tuple[CallDetail, ...] = (),
        delivery_ns: int | None = None,
        strict: bool = False,
        **extra: Any,
    ) -> TrialTelemetryV8:
        end_ns = time.monotonic_ns() if delivery_ns is None else int(delivery_ns)
        total_ns = max(0, end_ns - self.arrival_ns)
        cs = cache_and_serving if cache_and_serving is not None else CacheAndServing()
        cnt = counts if counts is not None else TrialCounts()
        attributed = self.spans.attributed_sum_ns()
        effective = (
            attributed - self.spans.parallel_overlap_ns
            if cs.max_concurrent_children > 1
            else attributed
        )
        self.spans.residual_unattributed_ns = total_ns - effective
        delivered_by_600 = extra.pop(
            "delivered_by_600", bool(ok and total_ns <= DELIVERY_CAP_NS)
        )
        zero_call_solve = extra.pop("zero_call_solve", bool(ok and cnt.calls == 0))
        record = TrialTelemetryV8(
            run_id=run_id or str(uuid.uuid4()),
            fid=fid,
            goal_id=goal_id,
            condition=condition,
            arm=arm,
            scope_sha256=scope_sha256,
            ok=ok,
            stop_reason=stop_reason,
            arrival_ns=self.arrival_ns,
            delivery_ns=end_ns,
            total_delivery_ns=total_ns,
            spans_ns=self.spans,
            cache_and_serving=cs,
            counts=cnt,
            calls_detail=calls_detail,
            delivered_by_600=delivered_by_600,
            zero_call_solve=zero_call_solve,
            **extra,
        )
        errs = validate_telemetry(record)
        if errs:
            record.telemetry_complete = False
            if strict:
                raise TelemetryValidationError("; ".join(errs))
        return record


class TelemetryWriter:
    """Append-only JSONL writer for trials_v8.jsonl with optional conservation validation."""

    def __init__(self, path: str | Path, *, validate: bool = True) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._validate = validate

    def append(self, record: TrialTelemetryV8) -> str:
        if self._validate:
            errs = validate_telemetry(record)
            if errs:
                raise TelemetryValidationError("; ".join(errs))
        line = record.to_jsonl_line()
        with self.path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")
        return line

    def read_all(self) -> list[dict[str, Any]]:
        if not self.path.exists():
            return []
        rows: list[dict[str, Any]] = []
        with self.path.open("r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
        return rows
