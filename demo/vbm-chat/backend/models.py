"""Typed domain models shared across backend, Lean daemon, and API responses."""

from __future__ import annotations

from enum import StrEnum
import re
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
SHARE_ID_RE = re.compile(r"^[a-f0-9]{12,32}$")
STORED_IDENT_RE = re.compile(r"^Stored\.[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*$")
MODEL_OVERRIDE_RE = re.compile(r"^[A-Za-z0-9._:/-]{1,120}$")


class ModelId(StrEnum):
    NEON = "neon"
    FABLE = "fable"
    ASTRA = "astra"


class VerifyMode(StrEnum):
    FAST = "fast"
    SCAN = "scan"
    VERIFY = "verify"


class TrustLevel(StrEnum):
    T0_KERNEL = "T0_KERNEL"
    T0_CACHED = "T0_CACHED"
    T3_STATIC = "T3_STATIC"
    T5_GIGALEAN = "T5_GIGALEAN"
    UNVERIFIED = "UNVERIFIED"
    WITHDRAWN = "WITHDRAWN"


class GigaLeanStats(BaseModel):
    decl_count: int = 0
    repo_count: int = 0
    formal_files: int = 0
    lean4_files: int = 0
    formalized_papers: int = 0
    domain_count: int = 0
    snapshot_id: str | None = None
    checked_at_utc: str | None = None
    trust_level_counts: dict[str, dict[str, int]] = Field(default_factory=dict)
    cached: bool = False
    stale: bool = False


class GigaLeanHit(BaseModel):
    name: str
    kind: str = ""
    repo: str = ""
    path: str = ""
    module: str = ""
    domain: str = ""
    tier: str = ""
    trust_level: str = ""
    type_sig: str = ""
    source_header: str = ""
    conclusion: str = ""
    sorry_free: bool | None = None
    sorry_scan_scope: str = ""
    transitive_status: str = "unknown"
    head_sha: str | None = None
    lean_toolchain: str | None = None
    url: str = ""
    source: str = ""
    decl_id: str | None = None
    line: int | None = None


class GigaLeanPaper(BaseModel):
    title: str
    paper_id: str = ""
    domain: str = ""
    repo: str = ""
    path: str = ""
    url: str = ""
    authors: str = ""


class GigaLeanProfile(BaseModel):
    handle: str
    display_name: str = ""
    affiliation: str = ""
    bio: str = ""
    avatar_url: str = ""
    profile_url: str = ""
    verified_level: str = ""
    claimed: bool = False
    entity_type: str = "researcher"
    repo_count: int = 0
    paper_count: int = 0
    top_repos: list[str] = Field(default_factory=list)


class GigaLeanLoginRequest(BaseModel):
    handle: str = Field(..., min_length=1, max_length=80)
    login_key: str = Field(..., min_length=1, max_length=256)


class GigaLeanAuthResponse(BaseModel):
    ok: bool = True
    authenticated: bool = False
    session_token: str = ""
    profile: GigaLeanProfile | None = None
    has_login_key: bool = False
    can_create_login_key: bool = False
    error: str = ""


class GigaLeanLogoutResponse(BaseModel):
    ok: bool = True
    revoked: bool = False


class GigaLeanSearchResponse(BaseModel):
    query: str
    mode: str
    snapshot_id: str | None = None
    elapsed_ms: float = 0.0
    server_db_ms: float | None = None
    hits: list[GigaLeanHit] = Field(default_factory=list)
    papers: list[GigaLeanPaper] = Field(default_factory=list)
    error: str | None = None


class StaticAuditResult(BaseModel):
    ok: bool = False
    sha256: str = ""
    imports: list[str] = Field(default_factory=list)
    axioms: list[str] = Field(default_factory=list)
    sorry_lines: list[int] = Field(default_factory=list)
    megatheorem_lines: list[int] = Field(default_factory=list)
    axiom_free: bool = False
    sorry_free: bool = False
    declaration_count: int = 0
    sorry_scan_scope: str = "file_syntax"
    transitive_status: str = "unknown"
    elapsed_ms: float = 0.0
    error: str | None = None


class VerifyOutcome(BaseModel):
    ok: bool
    stage: Literal["cache", "syntax", "static_scan", "firewall", "elab", "audit", "emit", "done", "infra"] = "done"
    ident: str = ""
    verdict: dict[str, Any] = Field(default_factory=dict)
    pretty_type: str = ""
    olean_sha256: str = ""
    olean_path: str = ""
    overlay_size: int = 0
    elab_ms: float = 0.0
    kernel_ms: float = 0.0
    emit_ms: float = 0.0
    elapsed_ms: float = 0.0
    error: str | None = None


class ClaimRecord(BaseModel):
    claim_id: str
    title: str
    summary: str = ""
    const_name: str = ""
    block_id: str | None = None
    mod_name: str | None = None
    trust_level: TrustLevel = TrustLevel.UNVERIFIED
    decl_kind: Literal["theorem", "definition"] = "theorem"
    lean_code: str = ""
    pretty_type: str = ""
    olean_sha256: str = ""
    axioms: list[str] = Field(default_factory=list)
    direct_deps: list[str] = Field(default_factory=list)
    direct_dep_ids: list[str] = Field(default_factory=list)
    kernel_ms: float | None = None
    elab_ms: float | None = None
    elapsed_ms: float | None = None
    attempts: int = 0
    cache_source: Literal["none", "session", "global"] = "none"
    proved_by_model: str = ""
    reused_blocks: list[str] = Field(default_factory=list)
    static_audit: StaticAuditResult | None = None
    diagnostic: str | None = None
    expected_reject: bool = False
    gigalean_url: str = ""
    gigalean_repo: str = ""
    gigalean_tier: str = ""


class BlockNode(BaseModel):
    block_id: str
    const_name: str
    mod_name: str
    title: str = ""
    statement: str = ""
    lean_code: str = ""
    pretty_type: str = ""
    status: str = "active"
    decl_kind: Literal["theorem", "definition"] = "theorem"
    olean_sha256: str = ""
    axioms: list[str] = Field(default_factory=list)
    direct_dep_ids: list[str] = Field(default_factory=list)
    direct_dep_names: list[str] = Field(default_factory=list)
    proved_by_model: str = ""
    lean_toolchain: str = "leanprover/lean4:v4.37.1"
    kernel_ms: float | None = None
    slot: int = 0
    created_at_ns: int = 0


class DagEdge(BaseModel):
    source_id: str
    target_id: str
    source_name: str
    target_name: str


class DagSnapshot(BaseModel):
    session_id: str
    scope_sha256: str = ""
    lean_toolchain: str = "leanprover/lean4:v4.37.1"
    active_count: int = 0
    withdrawn_count: int = 0
    cache_hits: int = 0
    receipt_verified_count: int = 0
    nodes: list[BlockNode] = Field(default_factory=list)
    edges: list[DagEdge] = Field(default_factory=list)


class HistoryMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=24_000)


class ChatRequest(BaseModel):
    session_id: str
    message: str = Field(..., min_length=1, max_length=8000)
    model: ModelId = ModelId.NEON
    verify_mode: VerifyMode = VerifyMode.FAST
    verified_only: bool = False
    use_global_cache: bool = True
    model_override: str | None = None
    chat_id: str | None = None
    project_id: str | None = None
    team_id: str | None = None
    instructions: str | None = Field(None, max_length=4000)
    history_left: list[HistoryMessage] = Field(default_factory=list, max_length=24)
    history_right: list[HistoryMessage] = Field(default_factory=list, max_length=24)

    @field_validator("session_id")
    @classmethod
    def _check_session_id(cls, value: str) -> str:
        if not SESSION_ID_RE.fullmatch(value):
            raise ValueError("session_id must be 8-64 chars of [A-Za-z0-9_-]")
        return value

    @field_validator("model_override")
    @classmethod
    def _check_model_override(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        if not MODEL_OVERRIDE_RE.fullmatch(cleaned):
            raise ValueError("invalid model_override identifier")
        return cleaned


class VerifyClaimRequest(BaseModel):
    session_id: str
    claim_id: str = ""
    title: str = "Claim"
    summary: str = ""
    const_name: str = ""
    lean_code: str = Field(..., min_length=1, max_length=16_000)
    model: ModelId = ModelId.NEON
    model_override: str | None = None
    allow_repair: bool = True
    use_global_cache: bool = True

    @field_validator("session_id")
    @classmethod
    def _check_session_id(cls, value: str) -> str:
        if not SESSION_ID_RE.fullmatch(value):
            raise ValueError("session_id must be 8-64 chars of [A-Za-z0-9_-]")
        return value


class VerifyClaimResponse(BaseModel):
    claim: ClaimRecord
    dag: DagSnapshot


class WithdrawRequest(BaseModel):
    const_name: str | None = None
    block_id: str | None = None


class WithdrawResponse(BaseModel):
    root_const_name: str
    retired_block_ids: list[str]
    retired_const_names: list[str]
    surviving_active_count: int
    elapsed_ms: float
    dag: DagSnapshot


class RestoreRequest(BaseModel):
    const_name: str | None = None
    block_id: str | None = None
    block_ids: list[str] = Field(default_factory=list)
    include_dependents: bool = True


class RestoreResponse(BaseModel):
    root_const_name: str
    restored_block_ids: list[str]
    restored_const_names: list[str]
    active_count: int
    elapsed_ms: float
    dag: DagSnapshot


class ModelStatus(BaseModel):
    id: ModelId
    label: str
    model: str
    api_configured: bool
    cli_available: bool
    ready: bool


class HealthResponse(BaseModel):
    ok: bool
    lean_ready: bool
    lean_starting: bool = False
    lean_commit: str
    base_mods: list[str]
    mathlib_loaded: bool
    cslib_loaded: bool = False
    cslib_overlay_ready: bool = False
    base_const_count: int = 0
    daemon_error: str | None = None
    models: dict[str, ModelStatus]
    gigalean_snapshot_id: str | None = None
    gigalean_offline: bool = False
    gigalean_write_key_configured: bool = False
    active_sessions: int = 0
    use_global_cache: bool = True
    vbm_version: str = "0.1.0-dev.10"
    v10_telemetry: dict[str, int] = Field(default_factory=dict)
    turbo_lean_available: bool = False
    turbo_lean_version: str = ""
    turbo_lean_bwrap: bool = False


class SandboxStepPreview(BaseModel):
    step_num: int
    const_name: str
    title: str
    summary: str
    author_model: str
    depends_on: list[str] = Field(default_factory=list)
    lean_code: str
    expect_reject: str | None = None


class SandboxScenario(BaseModel):
    id: str
    figure: str
    category: str = "paper"
    title: str
    subtitle: str
    description: str
    needs_mathlib: bool = False
    default_withdraw_const: str = ""
    race_prompt: str = ""
    steps: list[SandboxStepPreview] = Field(default_factory=list)


class SandboxRunRequest(BaseModel):
    session_id: str
    scenario_id: str = Field(..., min_length=1, max_length=64)
    recipient_model: ModelId = ModelId.NEON
    use_global_cache: bool = False
    race_llm: bool = False
    skip_left: bool = False
    skip_right_prose: bool = False
    model_override: str | None = None
    chat_id: str | None = None
    project_id: str | None = None
    team_id: str | None = None

    @field_validator("session_id")
    @classmethod
    def _check_session_id(cls, value: str) -> str:
        if not SESSION_ID_RE.fullmatch(value):
            raise ValueError("session_id must be 8-64 chars of [A-Za-z0-9_-]")
        return value


class WhatIfRequest(BaseModel):
    session_id: str
    const_name: str = Field(..., min_length=1, max_length=160)
    new_lean_code: str = Field(..., min_length=1, max_length=16_000)

    @field_validator("session_id")
    @classmethod
    def _check_session_id(cls, value: str) -> str:
        if not SESSION_ID_RE.fullmatch(value):
            raise ValueError("session_id must be 8-64 chars of [A-Za-z0-9_-]")
        return value

    @field_validator("const_name")
    @classmethod
    def _check_const_name(cls, value: str) -> str:
        if not STORED_IDENT_RE.fullmatch(value):
            raise ValueError("const_name must be a valid Stored.* identifier")
        return value


class WhatIfDependentResult(BaseModel):
    old_const_name: str
    new_const_name: str
    status: Literal["reverified", "broken", "skipped"]
    stage: str = ""
    diagnostic: str | None = None
    kernel_ms: float | None = None


class WhatIfResponse(BaseModel):
    root_const_name: str
    new_root_const_name: str
    root_ok: bool
    root_stage: str
    root_diagnostic: str | None = None
    retired_count: int
    surviving_unchanged_count: int
    results: list[WhatIfDependentResult] = Field(default_factory=list)
    elapsed_ms: float
    dag: DagSnapshot


class ProbeRetiredRequest(BaseModel):
    session_id: str
    const_name: str

    @field_validator("session_id")
    @classmethod
    def _check_session_id(cls, value: str) -> str:
        if not SESSION_ID_RE.fullmatch(value):
            raise ValueError("session_id must be 8-64 chars of [A-Za-z0-9_-]")
        return value

    @field_validator("const_name")
    @classmethod
    def _check_const_name(cls, value: str) -> str:
        if not STORED_IDENT_RE.fullmatch(value):
            raise ValueError("const_name must be a valid Stored.* identifier")
        return value


class ProbeRetiredResponse(BaseModel):
    const_name: str
    blocked: bool
    stage: str
    diagnostic: str
    elapsed_ms: float


class StarterPrompt(BaseModel):
    id: str
    category: str
    title: str
    prompt: str
    follow_up: str = ""
    recommended_mode: VerifyMode = VerifyMode.VERIFY
    needs_mathlib: bool = False


class AutopilotStatus(StrEnum):
    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    SOLVED = "solved"
    BUDGET_EXHAUSTED = "budget_exhausted"
    STOPPED = "stopped"
    ERROR = "error"


class AutopilotMode(StrEnum):
    LIVE = "live"
    KERNEL_DEMO = "kernel_demo"


class AutopilotVerifyMode(StrEnum):
    FAST = "fast"
    VERIFY = "verify"


class StallFloor(StrEnum):
    NONE = "none"
    SESSION = "session"
    IDEA = "idea"
    EXECUTION = "execution"


class LeverAction(StrEnum):
    DECOMPOSE = "decompose"
    ATTEMPT = "attempt"
    VERIFIED = "verified"
    REJECTED = "rejected"
    REFRESH = "refresh"
    OUTSIDE_REVIEW = "outside_review"
    ESCALATE = "escalate"
    WITHDRAW = "withdraw"
    RELAY = "relay"
    STEER = "steer"
    SYNTHESIZE = "synthesize"
    T4_PASSED = "t4_passed"
    T4_FALSIFIED = "t4_falsified"
    PROMOTE = "promote"
    SOLVED = "solved"


class SubgoalStatus(StrEnum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    VERIFIED = "verified"
    WITHDRAWN = "withdrawn"
    FAILED = "failed"


class AutopilotSubgoal(BaseModel):
    id: str
    title: str
    statement: str
    target_ident: str = ""
    status: SubgoalStatus = SubgoalStatus.OPEN
    depends_on: list[str] = Field(default_factory=list)
    verified_const_name: str = ""
    proved_by_model: str = ""
    metric_value: float | None = None
    attempts: int = 0
    last_error: str = ""


class AutopilotChallenge(BaseModel):
    id: str
    category: str
    title: str
    subtitle: str
    problem: str
    goal_kind: Literal["bound_tighten", "proof_dag"]
    metric_label: str
    metric_direction: Literal["lower", "higher"] = "lower"
    initial_metric: float | None = None
    target_metric: float | None = None
    needs_mathlib: bool = False
    recommended_teams: int = 2
    recommended_rounds: int = 6
    seed_subgoals: list[AutopilotSubgoal] = Field(default_factory=list)


class AutopilotStartRequest(BaseModel):
    challenge_id: str = Field("henon-radius", min_length=1, max_length=64)
    custom_problem: str = Field("", max_length=4000)
    mode: AutopilotMode = AutopilotMode.LIVE
    verification_mode: AutopilotVerifyMode = AutopilotVerifyMode.VERIFY
    team_count: int = Field(2, ge=1, le=10)
    max_rounds: int = Field(6, ge=1, le=50)
    max_work_tokens: int = Field(32000, ge=1000, le=500000)
    models: list[ModelId] = Field(
        default_factory=lambda: [ModelId.FABLE, ModelId.NEON, ModelId.ASTRA]
    )
    reviewer_model: ModelId = ModelId.FABLE
    enable_refresh: bool = True
    enable_outside_review: bool = True
    enable_escalation: bool = True
    include_solo_baseline: bool = True
    verified_only: bool = False
    model_overrides: dict[str, str] = Field(default_factory=dict)

    @field_validator("models")
    @classmethod
    def _check_models(cls, value: list[ModelId]) -> list[ModelId]:
        deduped = list(dict.fromkeys(value))
        if not deduped:
            raise ValueError("models must contain at least one model")
        return deduped

    @field_validator("model_overrides")
    @classmethod
    def _check_model_overrides(cls, value: dict[str, str]) -> dict[str, str]:
        allowed = {"neon", "fable", "astra"}
        cleaned: dict[str, str] = {}
        for k, v in value.items():
            if k not in allowed:
                raise ValueError(f"invalid model_overrides key: {k}")
            s = str(v or "").strip()
            if not s:
                continue
            if not MODEL_OVERRIDE_RE.fullmatch(s):
                raise ValueError(f"invalid model_override identifier for {k}")
            cleaned[k] = s
        return cleaned


class AutopilotWorkPoint(BaseModel):
    team_id: str
    round: int
    effective_work_w: int
    input_tokens: int = 0
    verified_count: int
    total_subgoals: int
    best_metric: float | None = None
    event_kind: LeverAction
    elapsed_ms: float = 0.0


class AutopilotTeamSummary(BaseModel):
    team_id: str
    label: str
    session_id: str
    is_solo: bool = False
    strategy_basin: str = ""
    models: list[str] = Field(default_factory=list)
    status: AutopilotStatus = AutopilotStatus.RUNNING
    effective_work_w: int = 0
    input_tokens: int = 0
    rounds: int = 0
    verified_count: int = 0
    fast_checked_count: int = 0
    cache_hits: int = 0
    verification_mode: AutopilotVerifyMode = AutopilotVerifyMode.VERIFY
    withdrawn_count: int = 0
    cross_model_relays: int = 0
    best_metric: float | None = None
    solved: bool = False
    refreshes: int = 0
    outside_reviews: int = 0
    escalations: int = 0
    withdrawals: int = 0
    last_stall_floor: StallFloor = StallFloor.NONE
    frontier: list[AutopilotSubgoal] = Field(default_factory=list)
    dead_ends: list[str] = Field(default_factory=list)


class AutopilotEventLog(BaseModel):
    seq: int
    team_id: str
    team_label: str
    round: int
    action: LeverAction
    stall_floor: StallFloor = StallFloor.NONE
    model: str = ""
    title: str
    detail: str = ""
    const_name: str = ""
    lean_code: str = ""
    trust_level: str = ""
    metric_value: float | None = None
    effective_work_w: int = 0
    kernel_ms: float | None = None
    elapsed_ms: float = 0.0


class AutopilotContinueRequest(BaseModel):
    run_id: str = Field(..., min_length=4, max_length=32)
    extra_rounds: int = Field(4, ge=1, le=30)
    extra_work_tokens: int = Field(24000, ge=1000, le=300000)
    steering_note: str = Field("", max_length=2000)
    force_refresh: bool = False
    force_outside_review: bool = False
    add_subgoal_title: str = Field("", max_length=160)
    add_subgoal_statement: str = Field("", max_length=600)
    models: list[ModelId] | None = None
    reviewer_model: ModelId | None = None
    target_team_ids: list[str] | None = None
    verification_mode: AutopilotVerifyMode | None = None
    model_overrides: dict[str, str] = Field(default_factory=dict)

    @field_validator("models")
    @classmethod
    def _check_opt_models(cls, value: list[ModelId] | None) -> list[ModelId] | None:
        if value is None:
            return None
        deduped = list(dict.fromkeys(value))
        return deduped or None

    @field_validator("model_overrides")
    @classmethod
    def _check_continue_overrides(cls, value: dict[str, str]) -> dict[str, str]:
        allowed = {"neon", "fable", "astra"}
        cleaned: dict[str, str] = {}
        for k, v in value.items():
            if k not in allowed:
                raise ValueError(f"invalid model_overrides key: {k}")
            s = str(v or "").strip()
            if not s:
                continue
            if not MODEL_OVERRIDE_RE.fullmatch(s):
                raise ValueError(f"invalid model_override identifier for {k}")
            cleaned[k] = s
        return cleaned


class AutopilotExplainRequest(BaseModel):
    run_id: str = Field("", max_length=32)
    session_id: str
    team_id: str = Field("", max_length=32)
    model: ModelId = ModelId.FABLE
    model_override: str | None = None

    @field_validator("session_id")
    @classmethod
    def _check_explain_session(cls, value: str) -> str:
        if not SESSION_ID_RE.fullmatch(value):
            raise ValueError("session_id must be 8-64 chars of [A-Za-z0-9_-]")
        return value

    @field_validator("model_override")
    @classmethod
    def _check_explain_override(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        if not MODEL_OVERRIDE_RE.fullmatch(cleaned):
            raise ValueError("invalid model_override identifier")
        return cleaned


class GigaLeanPublishRequest(BaseModel):
    session_id: str
    title: str = Field(..., min_length=3, max_length=200)
    author: str = Field(..., min_length=1, max_length=120)
    affiliation: str = Field("", max_length=160)
    domain: str = Field("formalized-papers-general", max_length=80)
    notes: str = Field("", max_length=2000)
    license: str = Field("MIT", max_length=40)
    register_vbm_block: bool = False

    @field_validator("session_id")
    @classmethod
    def _check_publish_session(cls, value: str) -> str:
        if not SESSION_ID_RE.fullmatch(value):
            raise ValueError("session_id must be 8-64 chars of [A-Za-z0-9_-]")
        return value


class GigaLeanPublishResponse(BaseModel):
    ok: bool
    published_blocks: int
    scope_sha256: str
    submission_id: str = ""
    submission_status: str = ""
    formalization_yaml: str = ""
    vbm_block_id: str = ""
    vbm_receipt: dict[str, Any] | None = None
    warnings: list[str] = Field(default_factory=list)
    lean_bundle: str = ""


class ShareCreateRequest(BaseModel):
    title: str = Field("", max_length=240)
    sandbox_id: str = Field("", max_length=64)
    turns: list[dict[str, Any]] = Field(..., min_length=1, max_length=20)
    dag: dict[str, Any] | None = None
    totals: dict[str, Any] | None = None


class ShareCreateResponse(BaseModel):
    share_id: str
    created_at_utc: str


class ShareSnapshotResponse(BaseModel):
    share_id: str
    created_at_utc: str
    title: str = ""
    sandbox_id: str = ""
    turns: list[dict[str, Any]] = Field(default_factory=list)
    dag: dict[str, Any] | None = None
    totals: dict[str, Any] | None = None


# ------------------------------------------------------------------ Phase 1-3: Durable Jobs, T4 Screening, Promotions
class T4VariableDomain(BaseModel):
    name: str = Field(..., min_length=1, max_length=32)
    low: float = -10.0
    high: float = 10.0
    integer: bool = False


class T4ScreenRequest(BaseModel):
    title: str = Field("Candidate conjecture", max_length=160)
    variables: list[T4VariableDomain] = Field(..., min_length=1, max_length=8)
    precondition_expr: str = Field("True", max_length=500)
    candidate_expr: str = Field("", max_length=500)
    property_expr: str = Field(..., min_length=1, max_length=600)
    num_samples: int = Field(4000, ge=50, le=20000)
    seed: int = 42


class T4ScreenResult(BaseModel):
    passed: bool
    trust_level: Literal["T4_NUMERIC", "T4_FALSIFIED", "UNVERIFIED"] = "UNVERIFIED"
    samples_tested: int = 0
    precondition_hits: int = 0
    elapsed_ms: float = 0.0
    counterexample: dict[str, Any] | None = None
    min_margin: float | None = None
    summary: str = ""
    error: str | None = None


class AutopilotJobCreateRequest(BaseModel):
    challenge_id: str = Field("henon-radius", min_length=1, max_length=64)
    custom_problem: str = Field("", max_length=4000)
    mode: AutopilotMode = AutopilotMode.LIVE
    verification_mode: AutopilotVerifyMode = AutopilotVerifyMode.VERIFY
    team_count: int = Field(2, ge=1, le=10)
    max_rounds: int = Field(24, ge=1, le=10_000)
    max_work_tokens: int = Field(250_000, ge=1000, le=50_000_000)
    max_hours: float = Field(24.0, ge=0.01, le=720.0)
    models: list[ModelId] = Field(
        default_factory=lambda: [ModelId.FABLE, ModelId.NEON, ModelId.ASTRA]
    )
    reviewer_model: ModelId = ModelId.FABLE
    enable_refresh: bool = True
    enable_outside_review: bool = True
    enable_escalation: bool = True
    enable_t4_synthesis: bool = True
    auto_publish_gigalean: bool = False
    include_solo_baseline: bool = True
    verified_only: bool = False
    model_overrides: dict[str, str] = Field(default_factory=dict)

    @field_validator("models")
    @classmethod
    def _check_job_models(cls, value: list[ModelId]) -> list[ModelId]:
        deduped = list(dict.fromkeys(value))
        if not deduped:
            raise ValueError("models must contain at least one model")
        return deduped

    @field_validator("model_overrides")
    @classmethod
    def _check_job_overrides(cls, value: dict[str, str]) -> dict[str, str]:
        allowed = {"neon", "fable", "astra"}
        cleaned: dict[str, str] = {}
        for k, v in value.items():
            if k not in allowed:
                raise ValueError(f"invalid model_overrides key: {k}")
            s = str(v or "").strip()
            if not s:
                continue
            if not MODEL_OVERRIDE_RE.fullmatch(s):
                raise ValueError(f"invalid model_override identifier for {k}")
            cleaned[k] = s
        return cleaned


class AutopilotJobResumeRequest(BaseModel):
    extra_rounds: int = Field(24, ge=1, le=5000)
    extra_work_tokens: int = Field(250_000, ge=1000, le=50_000_000)
    extra_hours: float = Field(24.0, ge=0.01, le=720.0)
    steering_note: str = Field("", max_length=2000)
    force_refresh: bool = False
    force_outside_review: bool = False
    add_subgoal_title: str = Field("", max_length=160)
    add_subgoal_statement: str = Field("", max_length=600)
    verification_mode: AutopilotVerifyMode | None = None
    auto_publish_gigalean: bool | None = None
    models: list[ModelId] | None = None
    reviewer_model: ModelId | None = None
    model_overrides: dict[str, str] = Field(default_factory=dict)


class AutopilotJobSteerRequest(BaseModel):
    steering_note: str = Field("", max_length=2000)
    add_subgoal_title: str = Field("", max_length=160)
    add_subgoal_statement: str = Field("", max_length=600)
    force_refresh: bool = False
    force_outside_review: bool = False


class PromotionRecord(BaseModel):
    id: int = 0
    run_id: str
    const_name: str
    statement_sha256: str = ""
    status: str
    submission_id: str = ""
    vbm_block_id: str = ""
    reason: str = ""
    created_at: float = 0.0


class AutopilotJobSummary(BaseModel):
    run_id: str
    challenge_id: str
    title: str
    problem: str = ""
    mode: AutopilotMode
    verification_mode: AutopilotVerifyMode = AutopilotVerifyMode.VERIFY
    status: AutopilotStatus
    created_at: float
    updated_at: float
    elapsed_ms: float = 0.0
    max_hours: float = 24.0
    max_rounds: int = 24
    max_work_tokens: int = 250_000
    enable_t4_synthesis: bool = True
    auto_publish_gigalean: bool = False
    owner_handle: str = ""
    owner_display_name: str = ""
    total_effective_work_w: int = 0
    total_verified_blocks: int = 0
    t4_passed_count: int = 0
    t4_falsified_count: int = 0
    promoted_count: int = 0
    best_metric: float | None = None
    winner_label: str | None = None
    last_seq: int = 0
    teams: list[AutopilotTeamSummary] = Field(default_factory=list)


class AutopilotJobDetail(AutopilotJobSummary):
    events: list[AutopilotEventLog] = Field(default_factory=list)
    work_points: list[AutopilotWorkPoint] = Field(default_factory=list)
    promotions: list[PromotionRecord] = Field(default_factory=list)


# ------------------------------------------------------------------ Projects & Chat History
class ProjectCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field("", max_length=1000)
    shared_vbm: bool = True
    default_model: ModelId = ModelId.NEON
    default_verify_mode: VerifyMode = VerifyMode.FAST
    instructions: str = Field("", max_length=4000)


class ProjectUpdateRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=120)
    description: str | None = Field(None, max_length=1000)
    default_model: ModelId | None = None
    default_verify_mode: VerifyMode | None = None
    instructions: str | None = Field(None, max_length=4000)


class ProjectSummary(BaseModel):
    project_id: str
    name: str
    description: str = ""
    owner_handle: str = ""
    shared_vbm: bool = True
    vbm_session_id: str
    default_model: ModelId = ModelId.NEON
    default_verify_mode: VerifyMode = VerifyMode.FAST
    instructions: str = ""
    instructions_rev: int = 0
    chat_count: int = 0
    active_blocks: int = 0
    created_at: float
    updated_at: float


class ChatUpsertRequest(BaseModel):
    session_id: str
    project_id: str | None = None
    title: str = Field("Untitled Chat", max_length=200)
    model: str = "neon"
    verify_mode: str = "fast"
    turns: list[dict[str, Any]] = Field(default_factory=list)
    totals: dict[str, Any] = Field(default_factory=dict)
    verified_count: int = 0
    preview: str = Field("", max_length=300)

    @field_validator("session_id")
    @classmethod
    def _check_session_id(cls, value: str) -> str:
        if not SESSION_ID_RE.fullmatch(value):
            raise ValueError("session_id must be 8-64 chars of [A-Za-z0-9_-]")
        return value

    @field_validator("turns")
    @classmethod
    def _check_turns(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if len(value) > 100:
            raise ValueError("turns exceeds maximum of 100")
        return value


class ChatUpdateRequest(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=200)
    project_id: str | None = None
    clear_project: bool = False
    pinned: bool | None = None


class ChatSummary(BaseModel):
    chat_id: str
    project_id: str | None = None
    session_id: str
    owner_handle: str = ""
    title: str
    pinned: bool = False
    model: str = "neon"
    verify_mode: str = "fast"
    turn_count: int = 0
    verified_count: int = 0
    preview: str = ""
    version: int = 0
    created_at: float
    updated_at: float


class ChatDetail(ChatSummary):
    turns: list[dict[str, Any]] = Field(default_factory=list)
    totals: dict[str, Any] = Field(default_factory=dict)
    dag: DagSnapshot | None = None


class WorkspaceClaimResponse(BaseModel):
    ok: bool = True
    projects_moved: int = 0
    chats_moved: int = 0


# ------------------------------------------------------------------ Teams & Live Collaboration
class TeamRole(StrEnum):
    OWNER = "owner"
    MEMBER = "member"
    VIEWER = "viewer"


class TeamCreateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: str = Field("", max_length=600)


class TeamUpdateRequest(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=100)
    description: str | None = Field(None, max_length=600)


class TeamMemberInfo(BaseModel):
    handle: str
    display_name: str = ""
    avatar_url: str = ""
    affiliation: str = ""
    role: TeamRole = TeamRole.MEMBER
    joined_at: float = 0.0


class TeamMemberAddRequest(BaseModel):
    handle: str = Field(..., min_length=1, max_length=80)
    role: TeamRole = TeamRole.MEMBER


class TeamMemberRoleRequest(BaseModel):
    role: TeamRole


class TeamInviteCreateRequest(BaseModel):
    role: Literal["member", "viewer"] = "member"
    target_handle: str = Field("", max_length=80)
    max_uses: int = Field(0, ge=0, le=500)
    expires_in_hours: float | None = Field(168.0, ge=1.0, le=720.0)


class TeamInviteInfo(BaseModel):
    token: str
    team_id: str
    created_by: str
    role: str = "member"
    target_handle: str = ""
    max_uses: int = 0
    uses: int = 0
    expires_at: float | None = None
    revoked: bool = False
    created_at: float = 0.0


class TeamInvitePreview(BaseModel):
    valid: bool = True
    reason: str = ""
    team_id: str = ""
    team_name: str = ""
    team_description: str = ""
    member_count: int = 0
    role: str = "member"
    created_by: str = ""
    target_handle: str = ""
    expires_at: float | None = None


class TeamSummary(BaseModel):
    team_id: str
    name: str
    slug: str = ""
    description: str = ""
    created_by: str = ""
    my_role: TeamRole = TeamRole.MEMBER
    member_count: int = 1
    project_count: int = 0
    chat_count: int = 0
    created_at: float
    updated_at: float


class TeamDetail(TeamSummary):
    members: list[TeamMemberInfo] = Field(default_factory=list)
    invites: list[TeamInviteInfo] = Field(default_factory=list)


class TurboLeanAuditRequest(BaseModel):
    lean_code: str = Field(..., min_length=1, max_length=65536)
    informal_statement: str | None = Field(default=None, max_length=4000)
    include_spec_card: bool = True
    run_falsify: bool = False
    run_quarantine: bool = False
    falsify_budget_ms: int = Field(default=3000, ge=250, le=10000)


class TurboLeanAuditResponse(BaseModel):
    available: bool
    ok: bool
    toolchain: str = "leanprover/lean4:v4.37.1"
    turbo_lean_version: str = ""
    bwrap: bool = False
    audit_spec: dict[str, Any] | None = None
    spec_card: dict[str, Any] | None = None
    statement_alignment: dict[str, Any] | None = None
    falsify: dict[str, Any] | None = None
    quarantine: dict[str, Any] | None = None
    error: str | None = None


class SessionExportBundleResponse(BaseModel):
    ok: bool = True
    session_id: str
    scope_sha256: str = ""
    lean_toolchain: str = "leanprover/lean4:v4.37.1"
    active_count: int = 0
    bundle_sha256: str = ""
    authority_policy: dict[str, Any] = Field(default_factory=dict)
    files: dict[str, str] = Field(default_factory=dict)
    file_sha256s: dict[str, str] = Field(default_factory=dict)
    manifest: dict[str, Any] = Field(default_factory=dict)


# ------------------------------------------------------------------ Headless v1 API & MCP
class HeadlessHealthResponse(BaseModel):
    ok: bool = True
    api_version: str = "1.2.0"
    vbm_version: str = "0.1.0-dev.10"
    mcp_endpoint: str = "/mcp/v1"
    well_known_mcp_url: str = "/.well-known/mcp.json"
    openapi_url: str = "/openapi.json"
    lean_ready: bool = False
    lean_starting: bool = False
    lean_commit: str = ""
    lean_toolchain: str = "leanprover/lean4:v4.37.1"
    base_mods: list[str] = Field(default_factory=list)
    mathlib_loaded: bool = False
    cslib_loaded: bool = False
    cslib_overlay_ready: bool = False
    base_const_count: int = 0
    daemon_error: str | None = None
    turbo_lean_available: bool = False
    turbo_lean_version: str = ""
    turbo_lean_bwrap: bool = False
    active_sessions: int = 0
    gigalean_snapshot_id: str | None = None
    gigalean_offline: bool = False


class HeadlessVerifyRequest(BaseModel):
    lean_code: str = Field(..., min_length=1, max_length=16_000)
    ident: str = Field("", max_length=160)
    title: str = Field("", max_length=200)
    summary: str = Field("", max_length=2000)
    session_id: str | None = None
    admit: bool = False
    use_global_cache: bool = True
    run_spec_audit: bool = True
    max_heartbeats: int | None = Field(default=None, ge=100_000, le=24_000_000)
    source: str = Field("headless", max_length=64)

    @field_validator("session_id")
    @classmethod
    def _check_optional_session_id(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        cleaned = value.strip()
        if not SESSION_ID_RE.fullmatch(cleaned):
            raise ValueError("session_id must be 8-64 chars of [A-Za-z0-9_-]")
        return cleaned


class HeadlessVerifyResponse(BaseModel):
    ok: bool
    admitted: bool = False
    trust_level: TrustLevel = TrustLevel.UNVERIFIED
    stage: str = "done"
    ident: str = ""
    block_id: str | None = None
    mod_name: str | None = None
    pretty_type: str = ""
    olean_sha256: str = ""
    axioms: list[str] = Field(default_factory=list)
    direct_deps: list[str] = Field(default_factory=list)
    verdict: dict[str, Any] = Field(default_factory=dict)
    statement_alignment: dict[str, Any] | None = None
    cache_source: Literal["none", "session", "global"] = "none"
    lean_toolchain: str = "leanprover/lean4:v4.37.1"
    elab_ms: float = 0.0
    kernel_ms: float = 0.0
    elapsed_ms: float = 0.0
    error: str | None = None
    dag: DagSnapshot | None = None


class HeadlessProbeRetiredRequest(BaseModel):
    const_name: str

    @field_validator("const_name")
    @classmethod
    def _check_const_name(cls, value: str) -> str:
        if not STORED_IDENT_RE.fullmatch(value):
            raise ValueError("const_name must be a valid Stored.* identifier")
        return value

