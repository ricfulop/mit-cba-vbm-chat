"""Durable long-horizon job runner for VBM Self-Driving Autoresearch.

Decouples multi-hour / multi-week VBM proof runs from HTTP connections:
- Persists every job state checkpoint, event (with monotonic ``seq``), work point, and
  GigaLean promotion record in SQLite (``JobStore``).
- Never writes BYOK API keys or GigaLean write tokens to disk.
- Fans out live SSE events to any number of reconnecting subscribers via ``after_seq``.
- Supports cooperative ``pause``, ``steer``, ``resume``, and ``stop`` across restarts.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence
from contextlib import suppress
from dataclasses import dataclass, field
import time
from typing import Any
import uuid

from .autoresearch import (
    AUTOPILOT_CHALLENGES,
    AutopilotEngine,
    _RunState,
    _TeamState,
    _build_kernel_demo_plan,
    _team_summary,
)
from .job_store import JobStore
from .llm import ApiKeys
from .models import (
    AutopilotChallenge,
    AutopilotEventLog,
    AutopilotJobCreateRequest,
    AutopilotJobDetail,
    AutopilotJobResumeRequest,
    AutopilotJobSteerRequest,
    AutopilotJobSummary,
    AutopilotMode,
    AutopilotStartRequest,
    AutopilotStatus,
    AutopilotSubgoal,
    AutopilotVerifyMode,
    AutopilotWorkPoint,
    GigaLeanHit,
    GigaLeanProfile,
    LeverAction,
    ModelId,
    PromotionRecord,
    StallFloor,
    SubgoalStatus,
)
from .orchestrator import _clip, keyword_query

_MODEL_DISPLAY = {
    ModelId.NEON: "Gemini 4 Neon",
    ModelId.FABLE: "Claude Fable 5.2",
    ModelId.ASTRA: "GPT-6.3-Astra",
}

_WAVE_ROUNDS = 12
_SUBSCRIBER_SENTINEL = object()


@dataclass
class _ActiveJobHandle:
    run_id: str
    task: asyncio.Task[None] | None = None
    pause_requested: bool = False
    stop_requested: bool = False
    subscribers: set[asyncio.Queue[Any]] = field(default_factory=set)
    t4_passed_count: int = 0
    t4_falsified_count: int = 0
    promoted_count: int = 0
    deadline_ts: float = 0.0
    max_hours: float = 24.0
    max_rounds: int = 24
    max_work_tokens: int = 250_000
    enable_t4_synthesis: bool = True
    auto_publish_gigalean: bool = False
    owner_handle: str = ""
    owner_display_name: str = ""
    owner_affiliation: str = ""
    status: AutopilotStatus = AutopilotStatus.RUNNING
    created_at: float = field(default_factory=time.time)
    winner_label: str | None = None
    run_state: _RunState | None = None


def _serialize_team(ts: _TeamState) -> dict[str, Any]:
    return {
        "team_id": ts.team_id,
        "label": ts.label,
        "session_id": ts.session_id,
        "is_solo": ts.is_solo,
        "strategy_basin": ts.strategy_basin,
        "model_ids": [m.value for m in ts.model_ids],
        "frontier": [sg.model_dump(mode="json") for sg in ts.frontier],
        "best_metric": ts.best_metric,
        "status": ts.status.value,
        "effective_work_w": ts.effective_work_w,
        "input_tokens": ts.input_tokens,
        "rounds": ts.rounds,
        "withdrawn_count": ts.withdrawn_count,
        "cross_model_relays": ts.cross_model_relays,
        "solved": ts.solved,
        "refreshes": ts.refreshes,
        "outside_reviews": ts.outside_reviews,
        "escalations": ts.escalations,
        "withdrawals": ts.withdrawals,
        "last_stall_floor": ts.last_stall_floor.value,
        "dead_ends": list(ts.dead_ends[-40:]),
        "scratchpad": list(ts.scratchpad[-8:]),
        "steering_notes": list(ts.steering_notes[-16:]),
        "model_by_const": dict(ts.model_by_const),
        "verified_count": ts.verified_count,
        "fast_checked_count": ts.fast_checked_count,
        "cache_hits": ts.cache_hits,
        "verification_mode": ts.verification_mode.value,
    }


def _deserialize_team(raw: dict[str, Any]) -> _TeamState:
    return _TeamState(
        team_id=str(raw["team_id"]),
        label=str(raw["label"]),
        session_id=str(raw["session_id"]),
        is_solo=bool(raw.get("is_solo", False)),
        strategy_basin=str(raw.get("strategy_basin", "")),
        model_ids=[ModelId(m) for m in raw.get("model_ids", ["neon"])],
        frontier=[AutopilotSubgoal.model_validate(s) for s in raw.get("frontier", [])],
        best_metric=raw.get("best_metric"),
        status=AutopilotStatus(raw.get("status", "paused")),
        effective_work_w=int(raw.get("effective_work_w", 0)),
        input_tokens=int(raw.get("input_tokens", 0)),
        rounds=int(raw.get("rounds", 0)),
        withdrawn_count=int(raw.get("withdrawn_count", 0)),
        cross_model_relays=int(raw.get("cross_model_relays", 0)),
        solved=bool(raw.get("solved", False)),
        refreshes=int(raw.get("refreshes", 0)),
        outside_reviews=int(raw.get("outside_reviews", 0)),
        escalations=int(raw.get("escalations", 0)),
        withdrawals=int(raw.get("withdrawals", 0)),
        last_stall_floor=StallFloor(raw.get("last_stall_floor", "none")),
        dead_ends=list(raw.get("dead_ends", [])),
        scratchpad=list(raw.get("scratchpad", [])),
        steering_notes=list(raw.get("steering_notes", [])),
        model_by_const={str(k): str(v) for k, v in (raw.get("model_by_const") or {}).items()},
        verified_count=int(raw.get("verified_count", 0)),
        fast_checked_count=int(raw.get("fast_checked_count", 0)),
        cache_hits=int(raw.get("cache_hits", 0)),
        verification_mode=AutopilotVerifyMode(raw.get("verification_mode", "verify")),
    )


def _serialize_run_state(
    run: _RunState,
    *,
    t4_passed_count: int = 0,
    t4_falsified_count: int = 0,
    promoted_count: int = 0,
    winner_label: str | None = None,
    owner_handle: str = "",
    owner_display_name: str = "",
    owner_affiliation: str = "",
) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "challenge": run.challenge.model_dump(mode="json"),
        "mode": run.mode.value,
        "verification_mode": run.verification_mode.value,
        "last_req": run.last_req.model_dump(mode="json"),
        "mathlib": run.mathlib,
        "base_import": run.base_import,
        "gl_hits": [h.model_dump(mode="json") for h in run.gl_hits[:16]],
        "teams": [_serialize_team(t) for t in run.teams],
        "seq_counter": run.seq_counter,
        "elapsed_offset_ms": run.elapsed_offset_ms,
        "t4_passed_count": t4_passed_count,
        "t4_falsified_count": t4_falsified_count,
        "promoted_count": promoted_count,
        "winner_label": winner_label,
        "owner_handle": owner_handle,
        "owner_display_name": owner_display_name,
        "owner_affiliation": owner_affiliation,
    }


def _deserialize_run_state(state: dict[str, Any]) -> _RunState:
    raw_req = dict(state.get("last_req") or {})
    # Clamp persisted AutopilotStartRequest validation bounds safely for long-horizon jobs.
    clamped_req = dict(raw_req)
    clamped_req["max_rounds"] = min(50, max(1, int(clamped_req.get("max_rounds", 6))))
    clamped_req["max_work_tokens"] = min(500_000, max(1000, int(clamped_req.get("max_work_tokens", 32_000))))
    last_req = AutopilotStartRequest.model_validate(clamped_req)
    return _RunState(
        run_id=str(state["run_id"]),
        challenge=AutopilotChallenge.model_validate(state["challenge"]),
        mode=AutopilotMode(state["mode"]),
        last_req=last_req,
        mathlib=bool(state.get("mathlib", False)),
        base_import=str(state.get("base_import", "Init")),
        gl_hits=[GigaLeanHit.model_validate(h) for h in state.get("gl_hits", [])],
        teams=[_deserialize_team(t) for t in state.get("teams", [])],
        verification_mode=AutopilotVerifyMode(state.get("verification_mode", "verify")),
        seq_counter=int(state.get("seq_counter", 0)),
        elapsed_offset_ms=float(state.get("elapsed_offset_ms", 0.0)),
    )


class JobRunner:
    """Manages detached durable Autoresearch jobs backed by ``JobStore``."""

    def __init__(self, engine: AutopilotEngine, job_store: JobStore) -> None:
        self.engine = engine
        self.job_store = job_store
        self._handles: dict[str, _ActiveJobHandle] = {}
        self._lock = asyncio.Lock()

    def _summary_from_row(self, row: dict[str, Any]) -> AutopilotJobSummary:
        state = row["state"]
        teams_raw = state.get("teams", [])
        teams = [_team_summary(_deserialize_team(t)) for t in teams_raw]
        challenge = state.get("challenge") or {}
        best_metric: float | None = None
        if challenge.get("goal_kind") == "bound_tighten":
            vals = [t.best_metric for t in teams if not t.is_solo and t.best_metric is not None]
            if not vals:
                vals = [t.best_metric for t in teams if t.best_metric is not None]
            if vals:
                best_metric = min(vals) if challenge.get("metric_direction") == "lower" else max(vals)
        elif teams:
            best_metric = float(max(sum(1 for s in t.frontier if s.status == SubgoalStatus.VERIFIED) for t in teams))
        return AutopilotJobSummary(
            run_id=row["run_id"],
            challenge_id=row["challenge_id"],
            title=row["title"],
            problem=row["problem"],
            mode=AutopilotMode(row["mode"]),
            verification_mode=AutopilotVerifyMode(row["verification_mode"]),
            status=AutopilotStatus(row["status"]),
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            elapsed_ms=float(state.get("elapsed_offset_ms", 0.0)),
            max_hours=row["max_hours"],
            max_rounds=row["max_rounds"],
            max_work_tokens=row["max_work_tokens"],
            enable_t4_synthesis=row["enable_t4_synthesis"],
            auto_publish_gigalean=row["auto_publish_gigalean"],
            owner_handle=str(row.get("owner_handle") or state.get("owner_handle") or ""),
            owner_display_name=str(state.get("owner_display_name") or ""),
            total_effective_work_w=sum(t.effective_work_w for t in teams),
            total_verified_blocks=sum(t.verified_count for t in teams),
            t4_passed_count=int(state.get("t4_passed_count", 0)),
            t4_falsified_count=int(state.get("t4_falsified_count", 0)),
            promoted_count=int(state.get("promoted_count", 0)),
            best_metric=best_metric,
            winner_label=state.get("winner_label"),
            last_seq=self.job_store.get_last_seq(row["run_id"]),
            teams=teams,
        )

    def _persist_handle(self, handle: _ActiveJobHandle) -> None:
        assert handle.run_state is not None
        run = handle.run_state
        state = _serialize_run_state(
            run,
            t4_passed_count=handle.t4_passed_count,
            t4_falsified_count=handle.t4_falsified_count,
            promoted_count=handle.promoted_count,
            winner_label=handle.winner_label,
            owner_handle=handle.owner_handle,
            owner_display_name=handle.owner_display_name,
            owner_affiliation=handle.owner_affiliation,
        )
        self.job_store.upsert_job(
            run_id=handle.run_id,
            challenge_id=run.challenge.id,
            title=run.challenge.title,
            problem=run.challenge.problem,
            mode=run.mode.value,
            verification_mode=run.verification_mode.value,
            status=handle.status.value,
            max_hours=handle.max_hours,
            max_rounds=handle.max_rounds,
            max_work_tokens=handle.max_work_tokens,
            enable_t4_synthesis=handle.enable_t4_synthesis,
            auto_publish_gigalean=handle.auto_publish_gigalean,
            owner_handle=handle.owner_handle,
            state=state,
            created_at=handle.created_at,
        )

    def _broadcast(self, handle: _ActiveJobHandle, event_name: str, payload: dict[str, Any]) -> None:
        dead: list[asyncio.Queue[Any]] = []
        for q in list(handle.subscribers):
            try:
                q.put_nowait((event_name, payload))
            except asyncio.QueueFull:
                dead.append(q)
        for q in dead:
            handle.subscribers.discard(q)

    def _close_subscribers(self, handle: _ActiveJobHandle) -> None:
        for q in list(handle.subscribers):
            with suppress(asyncio.QueueFull):
                q.put_nowait(_SUBSCRIBER_SENTINEL)
        handle.subscribers.clear()

    @staticmethod
    def _check_owner(row: dict[str, Any], caller_handle: str | None) -> None:
        owner = str(row.get("owner_handle") or "").strip().lstrip("@").lower()
        if not owner:
            return
        caller = (caller_handle or "").strip().lstrip("@").lower()
        if caller != owner:
            raise PermissionError(
                f"This job belongs to @{owner}; sign in as @{owner} to modify it."
            )

    async def list_jobs(
        self, limit: int = 50, owner_handle: str | None = None
    ) -> list[AutopilotJobSummary]:
        rows = await asyncio.to_thread(self.job_store.list_jobs, limit, owner_handle)
        return [self._summary_from_row(r) for r in rows]

    async def get_job(self, run_id: str) -> AutopilotJobDetail | None:
        row = await asyncio.to_thread(self.job_store.get_job, run_id)
        if row is None:
            return None
        summary = self._summary_from_row(row)
        raw_events = await asyncio.to_thread(self.job_store.get_events_after, run_id, 0, 500)
        events = [
            AutopilotEventLog.model_validate(payload)
            for _seq, name, payload in raw_events
            if name == "autopilot.event"
        ]
        raw_wps = await asyncio.to_thread(self.job_store.get_work_points, run_id, 1000)
        wps = [AutopilotWorkPoint.model_validate(wp) for wp in raw_wps]
        proms = [PromotionRecord.model_validate(p) for p in await asyncio.to_thread(self.job_store.list_promotions, run_id)]
        return AutopilotJobDetail(**summary.model_dump(), events=events, work_points=wps, promotions=proms)

    async def start_job(
        self,
        req: AutopilotJobCreateRequest,
        api_keys: ApiKeys,
        *,
        gigalean_key: str | None = None,
        owner: GigaLeanProfile | None = None,
        gigalean_token: str | None = None,
    ) -> AutopilotJobSummary:
        challenge_base = AUTOPILOT_CHALLENGES.get(req.challenge_id)
        if challenge_base is None:
            raise ValueError(f"Unknown challenge_id: {req.challenge_id}")
        if challenge_base.id == "custom" and req.mode == AutopilotMode.KERNEL_DEMO:
            raise ValueError("Custom problem requires Live LLM Agents mode.")
        if challenge_base.id == "custom" and not req.custom_problem.strip():
            raise ValueError("Enter a math or physics problem for Custom mode.")

        v_mode = req.verification_mode
        if v_mode == AutopilotVerifyMode.VERIFY:
            v_err = self.engine._verifier_problem()
            if v_err:
                raise RuntimeError(v_err)
            mathlib, base_import = await self.engine._lean_env()
        else:
            try:
                mathlib, base_import = await self.engine._lean_env()
            except Exception:
                mathlib, base_import = False, "Init"

        active_models = list(req.models)
        reviewer_model = req.reviewer_model
        if req.mode == AutopilotMode.LIVE:
            ready = self.engine._ready_models(req.models, api_keys)
            if not ready:
                raise RuntimeError(
                    "No selected LLM is configured. Connect Local Bridge (paired relay), "
                    "login on local CLI, add an API key in Settings, or use Zero-Key Kernel Demo."
                )
            active_models = ready
            if reviewer_model not in ready:
                reviewer_model = ready[0]

        problem = req.custom_problem.strip() or challenge_base.problem
        challenge = challenge_base.model_copy(update={"problem": problem})
        gl_hits = await self.engine._search_gigalean(
            keyword_query(problem), mode="hybrid", verified_only=req.verified_only
        )

        run_id = uuid.uuid4().hex[:8]
        basins = [
            "Decomposition Basin A",
            "Alternative Bridge Basin B",
            "Direct Proof Basin C",
            "Minimal Lemma Basin D",
            "Structural Rewrite Basin E",
            "Bound-Tightening Basin F",
            "Dual Estimate Basin G",
            "Minimal-Axiom Basin H",
            "Inductive Core Basin I",
            "Invariant Sweep Basin J",
        ]
        seed_subgoals = [sg.model_copy(deep=True) for sg in challenge.seed_subgoals]
        if not seed_subgoals:
            seed_subgoals = [
                AutopilotSubgoal(id="s1", title="Base lemma", statement=f"Helper lemma for: {problem}"),
                AutopilotSubgoal(id="s2", title="Target theorem", statement=problem, depends_on=["s1"]),
            ]

        teams: list[_TeamState] = []
        for idx in range(req.team_count):
            rotated = active_models[idx % len(active_models):] + active_models[: idx % len(active_models)]
            basin = (
                _build_kernel_demo_plan(challenge.id, idx, False)[0]
                if req.mode == AutopilotMode.KERNEL_DEMO
                else basins[idx % len(basins)]
            )
            teams.append(
                _TeamState(
                    team_id=f"t{idx + 1}",
                    label=f"Team {idx + 1}",
                    session_id=f"ar_{run_id}_t{idx + 1}",
                    is_solo=False,
                    strategy_basin=basin,
                    model_ids=rotated,
                    frontier=[sg.model_copy(deep=True) for sg in seed_subgoals],
                    best_metric=None,
                    verification_mode=v_mode,
                )
            )
        if req.include_solo_baseline:
            solo_model = active_models[0]
            solo_basin = (
                _build_kernel_demo_plan(challenge.id, 0, True)[0]
                if req.mode == AutopilotMode.KERNEL_DEMO
                else "Single-session baseline (no refresh, no review, no relay)"
            )
            teams.append(
                _TeamState(
                    team_id="solo",
                    label="Solo Baseline",
                    session_id=f"ar_{run_id}_solo",
                    is_solo=True,
                    strategy_basin=solo_basin,
                    model_ids=[solo_model],
                    frontier=[sg.model_copy(deep=True) for sg in seed_subgoals],
                    best_metric=None,
                    verification_mode=v_mode,
                )
            )

        base_start_req = AutopilotStartRequest(
            challenge_id=req.challenge_id,
            custom_problem=req.custom_problem,
            mode=req.mode,
            verification_mode=v_mode,
            team_count=req.team_count,
            max_rounds=min(50, req.max_rounds),
            max_work_tokens=min(500_000, req.max_work_tokens),
            models=active_models,
            reviewer_model=reviewer_model,
            enable_refresh=req.enable_refresh,
            enable_outside_review=req.enable_outside_review,
            enable_escalation=req.enable_escalation,
            include_solo_baseline=req.include_solo_baseline,
            verified_only=req.verified_only,
            model_overrides=req.model_overrides,
        )
        run_state = _RunState(
            run_id=run_id,
            challenge=challenge,
            mode=req.mode,
            last_req=base_start_req,
            mathlib=mathlib,
            base_import=base_import,
            gl_hits=list(gl_hits),
            teams=teams,
            verification_mode=v_mode,
        )
        self.engine._store_run(run_state)

        now = time.time()
        handle = _ActiveJobHandle(
            run_id=run_id,
            deadline_ts=now + req.max_hours * 3600.0,
            max_hours=req.max_hours,
            max_rounds=req.max_rounds,
            max_work_tokens=req.max_work_tokens,
            enable_t4_synthesis=req.enable_t4_synthesis,
            auto_publish_gigalean=req.auto_publish_gigalean,
            owner_handle=(owner.handle.strip().lstrip("@").lower() if owner else ""),
            owner_display_name=(owner.display_name if owner else ""),
            owner_affiliation=(owner.affiliation if owner else ""),
            status=AutopilotStatus.RUNNING,
            created_at=now,
            run_state=run_state,
        )
        async with self._lock:
            self._handles[run_id] = handle
        await asyncio.to_thread(self._persist_handle, handle)

        handle.task = asyncio.create_task(
            self._run_job_loop(
                handle,
                api_keys=api_keys,
                gigalean_key=gigalean_key,
                gigalean_token=gigalean_token,
                initial_review=False,
            )
        )
        row = await asyncio.to_thread(self.job_store.get_job, run_id)
        assert row is not None
        return self._summary_from_row(row)

    async def resume_job(
        self,
        run_id: str,
        req: AutopilotJobResumeRequest,
        api_keys: ApiKeys,
        *,
        gigalean_key: str | None = None,
        caller_handle: str | None = None,
        gigalean_token: str | None = None,
    ) -> AutopilotJobSummary:
        existing_handle = self._handles.get(run_id)
        if existing_handle is not None and existing_handle.task is not None and not existing_handle.task.done():
            raise RuntimeError("Job is already running.")

        row = await asyncio.to_thread(self.job_store.get_job, run_id)
        if row is None:
            raise KeyError(f"Unknown job: {run_id}")
        self._check_owner(row, caller_handle)
        run_state = _deserialize_run_state(row["state"])
        v_mode = req.verification_mode or run_state.verification_mode
        if v_mode == AutopilotVerifyMode.VERIFY:
            v_err = self.engine._verifier_problem()
            if v_err:
                raise RuntimeError(v_err)

        candidate_models = list(req.models or run_state.last_req.models)
        if run_state.mode == AutopilotMode.LIVE:
            ready = self.engine._ready_models(candidate_models, api_keys)
            if not ready:
                raise RuntimeError("Resuming a live job requires a configured LLM (CLI or API key).")
            reviewer_model = req.reviewer_model or run_state.last_req.reviewer_model
            if reviewer_model not in ready:
                reviewer_model = ready[0]
            merged_overrides = {**run_state.last_req.model_overrides, **req.model_overrides}
            run_state.last_req = run_state.last_req.model_copy(
                update={"models": ready, "reviewer_model": reviewer_model, "model_overrides": merged_overrides, "verification_mode": v_mode}
            )
            for idx, ts in enumerate(run_state.teams):
                if not ts.is_solo:
                    ts.model_ids = ready[idx % len(ready):] + ready[: idx % len(ready)]
                else:
                    ts.model_ids = [ready[0]]

        run_state.verification_mode = v_mode
        note = req.steering_note.strip()
        sg_title = req.add_subgoal_title.strip()
        sg_stmt = req.add_subgoal_statement.strip()
        all_solved = all(t.solved for t in run_state.teams)
        for ts in run_state.teams:
            ts.verification_mode = v_mode
            if note or sg_title or sg_stmt or (all_solved and not ts.is_solo):
                ts.solved = False
            if note:
                ts.steering_notes.append(note)
                ts.steering_notes = ts.steering_notes[-16:]
            if sg_title or sg_stmt:
                uid = f"u{sum(1 for s in ts.frontier if s.id.startswith('u')) + 1}"
                ts.frontier.append(
                    AutopilotSubgoal(
                        id=uid,
                        title=_clip(sg_title or "User-directed bridge lemma", 120),
                        statement=_clip(sg_stmt or sg_title, 500),
                    )
                )
            elif not ts.solved and run_state.challenge.goal_kind == "proof_dag" and self.engine._next_subgoal(ts) is None:
                uid = f"u{sum(1 for s in ts.frontier if s.id.startswith('u')) + 1}"
                ts.frontier.append(
                    AutopilotSubgoal(
                        id=uid,
                        title=_clip(note if note else "Follow-up extension / stronger corollary", 120),
                        statement=_clip(
                            note
                            if note
                            else f"Prove a new non-trivial extension, sharper corollary, or helper lemma building on the verified Stored.* blocks for: {run_state.challenge.problem}",
                            500,
                        ),
                    )
                )
            if req.force_refresh and not ts.is_solo:
                ts.scratchpad.clear()
                ts.refreshes += 1
                ts.last_stall_floor = StallFloor.SESSION
            if not ts.solved:
                ts.status = AutopilotStatus.RUNNING

        self.engine._store_run(run_state)
        state = row["state"]
        new_max_rounds = max(t.rounds for t in run_state.teams) + req.extra_rounds
        new_max_w = sum(t.effective_work_w for t in run_state.teams) + req.extra_work_tokens
        auto_pub = row["auto_publish_gigalean"] if req.auto_publish_gigalean is None else req.auto_publish_gigalean
        handle = _ActiveJobHandle(
            run_id=run_id,
            deadline_ts=time.time() + req.extra_hours * 3600.0,
            max_hours=req.extra_hours,
            max_rounds=new_max_rounds,
            max_work_tokens=new_max_w,
            enable_t4_synthesis=row["enable_t4_synthesis"],
            auto_publish_gigalean=auto_pub,
            owner_handle=str(row.get("owner_handle") or state.get("owner_handle") or ""),
            owner_display_name=str(state.get("owner_display_name") or ""),
            owner_affiliation=str(state.get("owner_affiliation") or ""),
            status=AutopilotStatus.RUNNING,
            created_at=row["created_at"],
            t4_passed_count=int(state.get("t4_passed_count", 0)),
            t4_falsified_count=int(state.get("t4_falsified_count", 0)),
            promoted_count=int(state.get("promoted_count", 0)),
            winner_label=state.get("winner_label"),
            run_state=run_state,
        )
        async with self._lock:
            self._handles[run_id] = handle
        await asyncio.to_thread(self._persist_handle, handle)

        handle.task = asyncio.create_task(
            self._run_job_loop(
                handle,
                api_keys=api_keys,
                gigalean_key=gigalean_key,
                gigalean_token=gigalean_token,
                initial_review=req.force_outside_review,
            )
        )
        refreshed = await asyncio.to_thread(self.job_store.get_job, run_id)
        assert refreshed is not None
        return self._summary_from_row(refreshed)

    async def steer_job(
        self, run_id: str, req: AutopilotJobSteerRequest, *, caller_handle: str | None = None
    ) -> AutopilotJobSummary:
        handle = self._handles.get(run_id)
        row = await asyncio.to_thread(self.job_store.get_job, run_id)
        if row is None:
            raise KeyError(f"Unknown job: {run_id}")
        self._check_owner(row, caller_handle)
        run_state = handle.run_state if handle and handle.run_state else _deserialize_run_state(row["state"])
        note = req.steering_note.strip()
        sg_title = req.add_subgoal_title.strip()
        sg_stmt = req.add_subgoal_statement.strip()
        for ts in run_state.teams:
            if note:
                ts.steering_notes.append(note)
                ts.steering_notes = ts.steering_notes[-16:]
            if sg_title or sg_stmt:
                uid = f"u{sum(1 for s in ts.frontier if s.id.startswith('u')) + 1}"
                ts.frontier.append(
                    AutopilotSubgoal(
                        id=uid,
                        title=_clip(sg_title or "User-directed bridge lemma", 120),
                        statement=_clip(sg_stmt or sg_title, 500),
                    )
                )
            if req.force_refresh and not ts.is_solo:
                ts.scratchpad.clear()
                ts.refreshes += 1
                ts.last_stall_floor = StallFloor.SESSION
        if handle and handle.run_state:
            run_state.seq_counter += 1
            ev = AutopilotEventLog(
                seq=run_state.seq_counter,
                team_id="system",
                team_label="User",
                round=max((t.rounds for t in run_state.teams), default=0),
                action=LeverAction.STEER,
                model="User",
                title="Live steering updated",
                detail=" · ".join(p for p in (note, sg_title or sg_stmt) if p) or "Forced refresh",
                elapsed_ms=run_state.elapsed_offset_ms,
            ).model_dump(mode="json")
            await asyncio.to_thread(self.job_store.append_event, run_id, run_state.seq_counter, "autopilot.event", ev)
            await asyncio.to_thread(self._persist_handle, handle)
            self._broadcast(handle, "autopilot.event", ev)
        else:
            state = _serialize_run_state(
                run_state,
                t4_passed_count=int(row["state"].get("t4_passed_count", 0)),
                t4_falsified_count=int(row["state"].get("t4_falsified_count", 0)),
                promoted_count=int(row["state"].get("promoted_count", 0)),
                winner_label=row["state"].get("winner_label"),
                owner_handle=str(row.get("owner_handle") or row["state"].get("owner_handle") or ""),
                owner_display_name=str(row["state"].get("owner_display_name") or ""),
                owner_affiliation=str(row["state"].get("owner_affiliation") or ""),
            )
            await asyncio.to_thread(
                self.job_store.upsert_job,
                run_id=run_id,
                challenge_id=row["challenge_id"],
                title=row["title"],
                problem=row["problem"],
                mode=row["mode"],
                verification_mode=row["verification_mode"],
                status=row["status"],
                max_hours=row["max_hours"],
                max_rounds=row["max_rounds"],
                max_work_tokens=row["max_work_tokens"],
                enable_t4_synthesis=row["enable_t4_synthesis"],
                auto_publish_gigalean=row["auto_publish_gigalean"],
                owner_handle=str(row.get("owner_handle") or ""),
                state=state,
                created_at=row["created_at"],
            )
        refreshed = await asyncio.to_thread(self.job_store.get_job, run_id)
        assert refreshed is not None
        return self._summary_from_row(refreshed)

    async def pause_job(
        self, run_id: str, *, caller_handle: str | None = None
    ) -> AutopilotJobSummary:
        row = await asyncio.to_thread(self.job_store.get_job, run_id)
        if row is None:
            raise KeyError(f"Unknown job: {run_id}")
        self._check_owner(row, caller_handle)
        handle = self._handles.get(run_id)
        if handle is not None and handle.task is not None and not handle.task.done():
            handle.pause_requested = True
            handle.status = AutopilotStatus.PAUSED
            await asyncio.to_thread(self._persist_handle, handle)
        elif row["status"] == "running":
            await asyncio.to_thread(
                self.job_store.upsert_job,
                run_id=run_id,
                challenge_id=row["challenge_id"],
                title=row["title"],
                problem=row["problem"],
                mode=row["mode"],
                verification_mode=row["verification_mode"],
                status="paused",
                max_hours=row["max_hours"],
                max_rounds=row["max_rounds"],
                max_work_tokens=row["max_work_tokens"],
                enable_t4_synthesis=row["enable_t4_synthesis"],
                auto_publish_gigalean=row["auto_publish_gigalean"],
                owner_handle=str(row.get("owner_handle") or ""),
                state=row["state"],
                created_at=row["created_at"],
            )
        refreshed = await asyncio.to_thread(self.job_store.get_job, run_id)
        if refreshed is None:
            raise KeyError(f"Unknown job: {run_id}")
        return self._summary_from_row(refreshed)

    async def stop_job(
        self, run_id: str, *, caller_handle: str | None = None
    ) -> AutopilotJobSummary:
        row = await asyncio.to_thread(self.job_store.get_job, run_id)
        if row is None:
            raise KeyError(f"Unknown job: {run_id}")
        self._check_owner(row, caller_handle)
        handle = self._handles.get(run_id)
        if handle is not None and handle.task is not None and not handle.task.done():
            handle.stop_requested = True
            handle.task.cancel()
            with suppress(BaseException):
                await handle.task
        else:
            await asyncio.to_thread(
                self.job_store.upsert_job,
                run_id=run_id,
                challenge_id=row["challenge_id"],
                title=row["title"],
                problem=row["problem"],
                mode=row["mode"],
                verification_mode=row["verification_mode"],
                status="stopped",
                max_hours=row["max_hours"],
                max_rounds=row["max_rounds"],
                max_work_tokens=row["max_work_tokens"],
                enable_t4_synthesis=row["enable_t4_synthesis"],
                auto_publish_gigalean=row["auto_publish_gigalean"],
                owner_handle=str(row.get("owner_handle") or ""),
                state=row["state"],
                created_at=row["created_at"],
            )
        refreshed = await asyncio.to_thread(self.job_store.get_job, run_id)
        if refreshed is None:
            raise KeyError(f"Unknown job: {run_id}")
        return self._summary_from_row(refreshed)

    async def list_promotions(self, run_id: str) -> list[PromotionRecord]:
        row = await asyncio.to_thread(self.job_store.get_job, run_id)
        if row is None:
            raise KeyError(f"Unknown job: {run_id}")
        recs = await asyncio.to_thread(self.job_store.list_promotions, run_id)
        return [PromotionRecord.model_validate(r) for r in recs]

    async def promote_job(
        self,
        run_id: str,
        *,
        gigalean_key: str | None = None,
        caller_handle: str | None = None,
        gigalean_token: str | None = None,
    ) -> list[PromotionRecord]:
        from .promotion import is_promoted_status

        row = await asyncio.to_thread(self.job_store.get_job, run_id)
        if row is None:
            raise KeyError(f"Unknown job: {run_id}")
        self._check_owner(row, caller_handle)
        handle = self._handles.get(run_id)
        if handle is not None and handle.run_state is not None:
            run = handle.run_state
            o_handle = handle.owner_handle
            o_name = handle.owner_display_name
            o_affil = handle.owner_affiliation
        else:
            run = _deserialize_run_state(row["state"])
            o_handle = str(row.get("owner_handle") or row["state"].get("owner_handle") or "")
            o_name = str(row["state"].get("owner_display_name") or "")
            o_affil = str(row["state"].get("owner_affiliation") or "")
        records = await self.engine._auto_promote_run(
            run,
            self.job_store,
            gigalean_key=gigalean_key,
            owner_handle=o_handle,
            owner_display_name=o_name,
            owner_affiliation=o_affil,
            auth_token=gigalean_token,
        )
        all_recs = await asyncio.to_thread(self.job_store.list_promotions, run_id)
        promoted_total = sum(1 for r in all_recs if is_promoted_status(str(r.get("status", ""))))
        if handle is not None and handle.run_state is not None:
            handle.promoted_count = promoted_total
            await asyncio.to_thread(self._persist_handle, handle)
        else:
            state = dict(row["state"])
            state["promoted_count"] = promoted_total
            await asyncio.to_thread(
                self.job_store.upsert_job,
                run_id=run_id,
                challenge_id=row["challenge_id"],
                title=row["title"],
                problem=row["problem"],
                mode=row["mode"],
                verification_mode=row["verification_mode"],
                status=row["status"],
                max_hours=row["max_hours"],
                max_rounds=row["max_rounds"],
                max_work_tokens=row["max_work_tokens"],
                enable_t4_synthesis=row["enable_t4_synthesis"],
                auto_publish_gigalean=row["auto_publish_gigalean"],
                owner_handle=str(row.get("owner_handle") or ""),
                state=state,
                created_at=row["created_at"],
            )
        return records

    async def shutdown_jobs(self) -> None:
        tasks: list[asyncio.Task[None]] = []
        for handle in list(self._handles.values()):
            if handle.task is not None and not handle.task.done():
                handle.pause_requested = True
                handle.status = AutopilotStatus.PAUSED
                with suppress(Exception):
                    self._persist_handle(handle)
                handle.task.cancel()
                tasks.append(handle.task)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    async def subscribe_job(self, run_id: str, *, after_seq: int = 0) -> AsyncIterator[tuple[str, dict[str, Any]]]:
        row = await asyncio.to_thread(self.job_store.get_job, run_id)
        if row is None:
            yield ("error", {"message": f"Unknown job: {run_id}"})
            return
        summary = self._summary_from_row(row)
        yield (
            "autopilot.start",
            {
                "run_id": summary.run_id,
                "mode": summary.mode.value,
                "verification_mode": summary.verification_mode.value,
                "challenge": row["state"].get("challenge", {}),
                "teams": [t.model_dump(mode="json") for t in summary.teams],
                "job_status": summary.status.value,
            },
        )
        if after_seq == 0:
            for wp in await asyncio.to_thread(self.job_store.get_work_points, run_id, 1000):
                yield ("autopilot.work_point", wp)
        last_seq = int(after_seq)
        for seq, name, payload in await asyncio.to_thread(self.job_store.get_events_after, run_id, last_seq, 500):
            last_seq = max(last_seq, seq)
            yield (name, payload)

        handle = self._handles.get(run_id)
        if handle is None or handle.task is None or handle.task.done():
            fresh = await asyncio.to_thread(self.job_store.get_job, run_id)
            fs = self._summary_from_row(fresh) if fresh else summary
            yield (
                "autopilot.done",
                {
                    "run_id": fs.run_id,
                    "verification_mode": fs.verification_mode.value,
                    "status": fs.status.value,
                    "elapsed_ms": fs.elapsed_ms,
                    "winner_label": fs.winner_label,
                    "total_effective_work_w": fs.total_effective_work_w,
                    "total_verified_blocks": fs.total_verified_blocks,
                    "teams": [t.model_dump(mode="json") for t in fs.teams],
                },
            )
            return

        q: asyncio.Queue[Any] = asyncio.Queue(maxsize=256)
        handle.subscribers.add(q)
        try:
            while True:
                item = await q.get()
                if item is _SUBSCRIBER_SENTINEL:
                    break
                name, payload = item
                if name == "autopilot.event" and int(payload.get("seq", 0)) <= last_seq:
                    continue
                if name == "autopilot.event":
                    last_seq = max(last_seq, int(payload.get("seq", 0)))
                yield (name, payload)
        finally:
            handle.subscribers.discard(q)

    async def _run_job_loop(
        self,
        handle: _ActiveJobHandle,
        *,
        api_keys: ApiKeys,
        gigalean_key: str | None,
        gigalean_token: str | None = None,
        initial_review: bool,
    ) -> None:
        assert handle.run_state is not None
        run = handle.run_state
        t0 = time.perf_counter()
        base_elapsed = run.elapsed_offset_ms
        queue: asyncio.Queue[Any] = asyncio.Queue()

        async def emit_activity(
            ts: _TeamState | None,
            *,
            phase: str,
            model: str = "",
            detail: str = "",
            chars_generated: int = 0,
            elapsed_ms: float = 0.0,
            preview: str = "",
        ) -> None:
            payload = {
                "team_id": ts.team_id if ts else "system",
                "team_label": ts.label if ts else "Orchestrator",
                "round": ts.rounds if ts else 0,
                "phase": phase,
                "model": model,
                "detail": detail,
                "chars_generated": chars_generated,
                "elapsed_ms": round(elapsed_ms, 1),
                "preview": preview[:200],
            }
            self._broadcast(handle, "autopilot.activity", payload)

        async def emit_event(
            ts: _TeamState,
            *,
            action: LeverAction,
            title: str,
            detail: str = "",
            model: str = "",
            stall_floor: StallFloor = StallFloor.NONE,
            const_name: str = "",
            lean_code: str = "",
            trust_level: str = "",
            metric_value: float | None = None,
            kernel_ms: float | None = None,
        ) -> None:
            run.seq_counter += 1
            if action == LeverAction.T4_PASSED:
                handle.t4_passed_count += 1
            elif action == LeverAction.T4_FALSIFIED:
                handle.t4_falsified_count += 1
            elif action == LeverAction.PROMOTE:
                handle.promoted_count += 1
            ev = AutopilotEventLog(
                seq=run.seq_counter,
                team_id=ts.team_id,
                team_label=ts.label,
                round=ts.rounds,
                action=action,
                stall_floor=stall_floor,
                model=model,
                title=title,
                detail=detail,
                const_name=const_name,
                lean_code=lean_code,
                trust_level=trust_level,
                metric_value=metric_value,
                effective_work_w=ts.effective_work_w,
                kernel_ms=kernel_ms,
                elapsed_ms=round(base_elapsed + (time.perf_counter() - t0) * 1000.0, 1),
            )
            payload = ev.model_dump(mode="json")
            run.events.append(ev)
            if len(run.events) > 200:
                run.events = run.events[-200:]
            await asyncio.to_thread(self.job_store.append_event, run.run_id, run.seq_counter, "autopilot.event", payload)
            self._broadcast(handle, "autopilot.event", payload)

        async def emit_work_point(ts: _TeamState, kind: LeverAction) -> None:
            total_sg = max(len(ts.frontier), 1)
            verified_sg = sum(1 for s in ts.frontier if s.status == SubgoalStatus.VERIFIED)
            metric = ts.best_metric if run.challenge.goal_kind == "bound_tighten" else float(verified_sg)
            wp = AutopilotWorkPoint(
                team_id=ts.team_id,
                round=ts.rounds,
                effective_work_w=ts.effective_work_w,
                input_tokens=ts.input_tokens,
                verified_count=verified_sg if run.challenge.goal_kind == "proof_dag" else ts.verified_count,
                total_subgoals=total_sg,
                best_metric=metric,
                event_kind=kind,
                elapsed_ms=round(base_elapsed + (time.perf_counter() - t0) * 1000.0, 1),
            )
            payload = wp.model_dump(mode="json")
            run.work_points.append(wp)
            if len(run.work_points) > 400:
                run.work_points = run.work_points[-400:]
            await asyncio.to_thread(self.job_store.append_work_point, run.run_id, payload)
            self._broadcast(handle, "autopilot.work_point", payload)

        async def emit_team(ts: _TeamState) -> None:
            payload = _team_summary(ts).model_dump(mode="json")
            self._broadcast(handle, "autopilot.team", payload)
            await asyncio.to_thread(self._persist_handle, handle)

        # Optional Phase 2 T4->T0 synthesis hook (wired cleanly once t4_screener exists).
        synth_fn = getattr(self.engine, "_run_t4_synthesis_step", None)
        # Optional Phase 3 promotion hook (wired cleanly once promotion.py exists).
        promote_fn = getattr(self.engine, "_auto_promote_run", None)

        try:
            # Wave loop supports multi-day/week runs with cooperative pause & budget gates.
            first_wave = True
            while not handle.pause_requested and not handle.stop_requested:
                if time.time() >= handle.deadline_ts:
                    break
                total_w = sum(t.effective_work_w for t in run.teams)
                if total_w >= handle.max_work_tokens:
                    break
                remaining_teams = [
                    t for t in run.teams
                    if not t.solved and t.rounds < handle.max_rounds and t.status != AutopilotStatus.ERROR
                ]
                if not remaining_teams:
                    break

                if first_wave and handle.enable_t4_synthesis and callable(synth_fn):
                    for ts in remaining_teams:
                        if not ts.is_solo:
                            await synth_fn(
                                ts, run.challenge, run.last_req, api_keys,
                                run.mathlib, run.base_import, run.gl_hits,
                                emit_event, emit_work_point, emit_team, emit_activity,
                            )

                if run.mode == AutopilotMode.KERNEL_DEMO:
                    for ts in remaining_teams:
                        ts.status = AutopilotStatus.RUNNING
                    await asyncio.gather(
                        *(
                            self.engine._run_kernel_demo_team(
                                ts, run.challenge, run.last_req, run.base_import,
                                emit_event, emit_work_point, emit_team,
                            )
                            for ts in remaining_teams
                        )
                    )
                    first_wave = False
                    break  # deterministic kernel demo completes in 1 wave

                # Live mode: run bounded waves so pause/steer/checkpoint/promotion run smoothly.
                rem_w = max(1000, handle.max_work_tokens - total_w)
                per_team_wave_w = max(1000, rem_w // max(1, len(remaining_teams)))
                cli_sem = asyncio.Semaphore(2) if self.engine._uses_local_cli(run.last_req.models, api_keys) else None
                for ts in remaining_teams:
                    ts.status = AutopilotStatus.RUNNING
                await asyncio.gather(
                    *(
                        self.engine._run_live_team(
                            ts, run.challenge, run.last_req, api_keys,
                            run.mathlib, run.base_import,
                            run.last_req.reviewer_model, run.gl_hits, cli_sem,
                            emit_event, emit_work_point, emit_team, emit_activity,
                            round_limit=min(handle.max_rounds, ts.rounds + _WAVE_ROUNDS),
                            work_limit=ts.effective_work_w + per_team_wave_w,
                            initial_review=bool(first_wave and initial_review and not ts.is_solo),
                        )
                        for ts in remaining_teams
                    )
                )
                first_wave = False
                run.elapsed_offset_ms = round(base_elapsed + (time.perf_counter() - t0) * 1000.0, 1)
                await asyncio.to_thread(self._persist_handle, handle)

                if handle.auto_publish_gigalean and callable(promote_fn):
                    await promote_fn(
                        run,
                        self.job_store,
                        gigalean_key=gigalean_key,
                        owner_handle=handle.owner_handle,
                        owner_display_name=handle.owner_display_name,
                        owner_affiliation=handle.owner_affiliation,
                        auth_token=gigalean_token,
                        emit_event=emit_event,
                    )
                    # Refresh GigaLean search hits so newly published lemmas feed the next wave.
                    fresh_hits = await self.engine._search_gigalean(
                        keyword_query(run.challenge.problem),
                        mode="hybrid",
                        verified_only=run.last_req.verified_only,
                    )
                    if fresh_hits:
                        run.gl_hits = list(fresh_hits)

            # Final promotion pass on completion if enabled.
            if handle.auto_publish_gigalean and callable(promote_fn) and not handle.stop_requested:
                await promote_fn(
                    run,
                    self.job_store,
                    gigalean_key=gigalean_key,
                    owner_handle=handle.owner_handle,
                    owner_display_name=handle.owner_display_name,
                    owner_affiliation=handle.owner_affiliation,
                    auth_token=gigalean_token,
                    emit_event=emit_event,
                )

            run.elapsed_offset_ms = round(base_elapsed + (time.perf_counter() - t0) * 1000.0, 1)
            winner = self.engine._pick_winner(run.challenge, run.teams)
            handle.winner_label = winner.label if winner else None
            if handle.stop_requested:
                handle.status = AutopilotStatus.STOPPED
            elif handle.pause_requested:
                handle.status = AutopilotStatus.PAUSED
            elif any(t.solved for t in run.teams):
                handle.status = AutopilotStatus.SOLVED
            elif any(t.status == AutopilotStatus.ERROR for t in run.teams) and not any(t.verified_count for t in run.teams):
                handle.status = AutopilotStatus.ERROR
            else:
                handle.status = AutopilotStatus.BUDGET_EXHAUSTED
            await asyncio.to_thread(self._persist_handle, handle)
            self._broadcast(
                handle,
                "autopilot.done",
                {
                    "run_id": run.run_id,
                    "verification_mode": run.verification_mode.value,
                    "status": handle.status.value,
                    "elapsed_ms": run.elapsed_offset_ms,
                    "winner_team_id": winner.team_id if winner else None,
                    "winner_label": handle.winner_label,
                    "total_effective_work_w": sum(t.effective_work_w for t in run.teams),
                    "total_input_tokens": sum(t.input_tokens for t in run.teams),
                    "total_verified_blocks": sum(t.verified_count for t in run.teams),
                    "teams": [_team_summary(t).model_dump(mode="json") for t in run.teams],
                },
            )
        except asyncio.CancelledError:
            run.elapsed_offset_ms = round(base_elapsed + (time.perf_counter() - t0) * 1000.0, 1)
            handle.status = AutopilotStatus.PAUSED if handle.pause_requested else AutopilotStatus.STOPPED
            with suppress(Exception):
                self._persist_handle(handle)
            self._broadcast(
                handle,
                "autopilot.done",
                {
                    "run_id": run.run_id,
                    "verification_mode": run.verification_mode.value,
                    "status": handle.status.value,
                    "elapsed_ms": run.elapsed_offset_ms,
                    "teams": [_team_summary(t).model_dump(mode="json") for t in run.teams],
                },
            )
            raise
        except Exception as exc:
            run.elapsed_offset_ms = round(base_elapsed + (time.perf_counter() - t0) * 1000.0, 1)
            handle.status = AutopilotStatus.ERROR
            with suppress(Exception):
                self._persist_handle(handle)
            self._broadcast(handle, "error", {"message": f"{type(exc).__name__}: {exc}"[:300]})
        finally:
            self._close_subscribers(handle)
            _ = queue
