"""FastAPI application: REST + SSE for the VBM / GigaLean split-screen chat."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
import re
import secrets
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from vbm_v9.local_authority import HOSTED_REGISTRY_POLICY
from vbm_v9.protocol import DEFAULT_LEAN_TOOLCHAIN, LEAN_COMMIT, RELEASE_VERSION

from . import DEMO_ROOT
from .bridge_relay import BridgeRelayError, BridgeRelayHub, JOB_TIMEOUT_S
from .collab import CollabHub, PeerConnection, color_for_handle
from .config import Settings
from .gigalean import GigaLeanBridge, GigaLeanBridgeError, GigaLeanOffline
from .llm import ApiKeys, LlmRouter
from .models import (
    AutopilotChallenge,
    AutopilotContinueRequest,
    AutopilotExplainRequest,
    AutopilotJobCreateRequest,
    AutopilotJobDetail,
    AutopilotJobResumeRequest,
    AutopilotJobSteerRequest,
    AutopilotJobSummary,
    AutopilotStartRequest,
    PromotionRecord,
    T4ScreenRequest,
    T4ScreenResult,
    ChatRequest,
    DagSnapshot,
    GigaLeanAuthResponse,
    GigaLeanLoginRequest,
    GigaLeanLogoutResponse,
    GigaLeanProfile,
    GigaLeanPublishRequest,
    GigaLeanPublishResponse,
    GigaLeanSearchResponse,
    GigaLeanStats,
    HeadlessHealthResponse,
    HeadlessProbeRetiredRequest,
    HeadlessVerifyRequest,
    HeadlessVerifyResponse,
    HealthResponse,
    ProbeRetiredRequest,
    ProbeRetiredResponse,
    SHARE_ID_RE,
    SandboxRunRequest,
    SandboxScenario,
    SessionExportBundleResponse,
    ShareCreateRequest,
    ShareCreateResponse,
    ShareSnapshotResponse,
    StarterPrompt,
    TurboLeanAuditRequest,
    TurboLeanAuditResponse,
    VerifyClaimRequest,
    VerifyClaimResponse,
    WhatIfRequest,
    WhatIfResponse,
    RestoreRequest,
    RestoreResponse,
    WithdrawRequest,
    WithdrawResponse,
    ChatDetail,
    ChatSummary,
    ChatUpdateRequest,
    ChatUpsertRequest,
    ProjectCreateRequest,
    ProjectSummary,
    ProjectUpdateRequest,
    TeamCreateRequest,
    TeamDetail,
    TeamInviteCreateRequest,
    TeamInviteInfo,
    TeamInvitePreview,
    TeamMemberAddRequest,
    TeamMemberInfo,
    TeamMemberRoleRequest,
    TeamSummary,
    TeamUpdateRequest,
    WorkspaceClaimResponse,
)
from .autoresearch import AutopilotEngine, build_topological_lean_bundle, list_challenges
from .job_runner import JobRunner
from .job_store import JobStore
from .mcp_server import (
    MAX_MCP_BATCH_SIZE,
    MCP_PROTOCOL_VERSION,
    VBM_API_VERSION,
    WOLFRAM_QUICKSTART_WL,
    build_mcp_server_info,
    build_well_known_mcp,
    handle_mcp_request,
    negotiate_mcp_protocol_version,
)
from .orchestrator import ChatOrchestrator, LeanState, VerifierProtocol, v10_telemetry
from .workspace_store import WorkspaceStore
from .t4_screener import screen_conjecture_t4
from .turbo_lean import run_turbo_lean_audit, turbo_lean_health_fields
from .paper_sandbox import list_scenarios, probe_retired_block, run_what_if_surgery, stream_sandbox_turn
from .prompts import STARTER_PROMPTS
from .store_manager import SessionStoreManager

log = logging.getLogger("vbm_chat")
MAX_SESSIONS = 5000
MAX_SHARE_BYTES = 512 * 1024
MAX_SHARES = 2000
HEARTBEAT_S = 15.0
_SSE_PATHS = frozenset({
    "/api/chat/stream",
    "/api/sandbox/run",
    "/api/autopilot/stream",
    "/api/autopilot/continue",
    "/api/autopilot/explain",
})
_CACHEABLE_API_PATHS = frozenset({
    "/api/paper-results",
    "/api/sandbox/scenarios",
    "/api/starters",
    "/api/autopilot/challenges",
})


class _SelectiveGZipMiddleware:
    """Compress JSON/static responses without buffering Server-Sent Events."""

    def __init__(self, app: Any, minimum_size: int = 512) -> None:
        self.app = app
        self._gzip = GZipMiddleware(app, minimum_size=minimum_size)

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        path = scope.get("path", "")
        if scope.get("type") == "http" and path not in _SSE_PATHS and not path.endswith("/events"):
            await self._gzip(scope, receive, send)
            return
        await self.app(scope, receive, send)


class _CacheHeadersMiddleware:
    """Add browser/CDN Cache-Control headers on static assets and catalog endpoints."""

    def __init__(self, app: Any) -> None:
        self.app = app

    @staticmethod
    def _policy_for(path: str) -> str | None:
        if path.startswith("/static/vendor/") or path.startswith("/static/logos/"):
            return "public, max-age=31536000, immutable"
        if path in ("/", "/index.html") or path.startswith("/static/"):
            return "no-cache"
        if path in _CACHEABLE_API_PATHS:
            return "public, max-age=60"
        if path.startswith("/api/shares/"):
            return "public, max-age=3600"
        return None

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope.get("type") != "http" or scope.get("method") != "GET":
            await self.app(scope, receive, send)
            return
        policy = self._policy_for(scope.get("path", ""))
        if policy is None:
            await self.app(scope, receive, send)
            return

        async def _send(message: Any) -> None:
            if message.get("type") == "http.response.start" and message.get("status") == 200:
                headers = list(message.get("headers") or [])
                if not any(k.lower() == b"cache-control" for k, _ in headers):
                    headers.append((b"cache-control", policy.encode("latin-1")))
                    message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, _send)


def _client_ip(request: Request, trust_proxy: bool) -> str:
    if trust_proxy:
        fly_ip = (request.headers.get("fly-client-ip") or "").strip()
        if fly_ip:
            return fly_ip
        xff = (request.headers.get("x-forwarded-for") or "").strip()
        if xff:
            first = xff.split(",")[0].strip()
            if first:
                return first
    return request.client.host if request.client else "unknown"


class SlidingWindowLimiter:
    """Per-key sliding-window request limiter (in-memory, single process)."""

    def __init__(self, limit_per_minute: int, window_s: float = 60.0) -> None:
        self.limit = limit_per_minute
        self.window = window_s
        self._hits: dict[str, deque[float]] = {}
        self._calls = 0

    def check(self, key: str) -> float:
        """Return 0 when allowed, else the seconds until the next slot frees."""
        if self.limit <= 0:
            return 0.0
        now = time.monotonic()
        q = self._hits.setdefault(key, deque())
        while q and now - q[0] >= self.window:
            q.popleft()
        self._calls += 1
        if self._calls % 512 == 0:
            for k in [k for k, v in self._hits.items() if not v or now - v[-1] >= self.window]:
                self._hits.pop(k, None)
            q = self._hits.setdefault(key, deque())
        if len(q) >= self.limit:
            return max(0.1, self.window - (now - q[0]))
        q.append(now)
        return 0.0


def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, separators=(',', ':'))}\n\n"


def _api_keys(request: Request) -> ApiKeys:
    return ApiKeys(
        gemini=request.headers.get("x-gemini-api-key") or None,
        anthropic=request.headers.get("x-anthropic-api-key") or None,
        openai=request.headers.get("x-openai-api-key") or None,
        bridge_pair_id=(request.headers.get("x-vbm-bridge-pair-id") or "").strip() or None,
        bridge_token=(request.headers.get("x-vbm-bridge-token") or "").strip() or None,
    )


def create_app(
    settings: Settings | None = None,
    verifier: VerifierProtocol | None = None,
    gigalean: GigaLeanBridge | None = None,
    llm: LlmRouter | None = None,
    stores: SessionStoreManager | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    lean_state = LeanState(ready=False)
    lean_error: str | None = None
    if verifier is None and settings.lean_enabled:
        try:
            from .lean_daemon import ChatVerifierPool  # sibling module; absent in unit tests

            verifier = ChatVerifierPool(settings)
        except Exception as exc:  # import or construction failure must not stop GigaLean-only use
            lean_error = f"Lean verifier unavailable: {type(exc).__name__}: {exc}"[:300]
            verifier = None
    elif verifier is None:
        lean_error = "Lean verifier disabled (VBM_CHAT_LEAN_ENABLED=0)."
    lean_state.error = lean_error

    gigalean = gigalean or GigaLeanBridge(settings)
    bridge_relay = BridgeRelayHub()
    if llm is None:
        llm = LlmRouter(settings, bridge_relay=bridge_relay)
    elif getattr(llm, "bridge_relay", None) is None and hasattr(llm, "bridge_relay"):
        llm.bridge_relay = bridge_relay
    stores = stores or SessionStoreManager(settings)
    job_store = JobStore(settings.data_dir / "autoresearch_jobs.db")
    workspace_store = WorkspaceStore(settings.data_dir / "workspace.db")
    collab_hub = CollabHub()
    orchestrator = ChatOrchestrator(settings, verifier, gigalean, llm, stores, lean_state=lean_state)
    autopilot = AutopilotEngine(settings, verifier, gigalean, llm, stores, lean_state=lean_state)
    job_runner = JobRunner(autopilot, job_store)
    limiter = SlidingWindowLimiter(settings.rate_limit_rpm)

    async def _start_verifier() -> None:
        if verifier is None:
            return
        lean_state.starting = True
        try:
            await asyncio.to_thread(verifier.start)
            status = await asyncio.to_thread(verifier.health)
            if isinstance(status, dict) and status.get("ready", status.get("ok")) is False:
                lean_state.ready = False
                lean_state.error = str(status.get("error") or getattr(verifier, "daemon_error", "") or "Lean verifier not ready")[:300]
            else:
                lean_state.ready = True
                lean_state.error = None
        except Exception as exc:
            lean_state.ready = False
            lean_state.error = f"Lean daemon failed to start: {type(exc).__name__}: {exc}"[:300]
            log.error("lean daemon start failed: %s", type(exc).__name__)
        finally:
            lean_state.starting = False

    async def _purge_loop() -> None:
        while True:
            await asyncio.sleep(600)
            with suppress(Exception):
                protected = await asyncio.to_thread(workspace_store.active_session_ids)
                await asyncio.to_thread(stores.purge_expired, protected)

    async def _warm_stats() -> None:
        if settings.gigalean_offline:
            return
        with suppress(Exception):
            await gigalean.get_stats()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await asyncio.to_thread(job_store.mark_interrupted_jobs_paused)
        starter = asyncio.create_task(_start_verifier())
        purger = asyncio.create_task(_purge_loop())
        stats_warmer = asyncio.create_task(_warm_stats())
        with suppress(TimeoutError):  # fast daemons are ready before the first request; slow ones warm up
            await asyncio.wait_for(asyncio.shield(starter), timeout=2.0)
        try:
            yield
        finally:
            await job_runner.shutdown_jobs()
            stats_warmer.cancel()
            purger.cancel()
            starter.cancel()
            await asyncio.gather(starter, purger, stats_warmer, return_exceptions=True)
            if verifier is not None:
                with suppress(Exception):
                    await asyncio.to_thread(verifier.close)
            with suppress(Exception):
                await gigalean.close()
            with suppress(Exception):
                await llm.close()
            with suppress(Exception):
                job_store.close()
            with suppress(Exception):
                workspace_store.close()

    app = FastAPI(title="VBM + GigaLean Chat", version=VBM_API_VERSION, lifespan=lifespan)
    app.add_middleware(_CacheHeadersMiddleware)
    app.add_middleware(_SelectiveGZipMiddleware, minimum_size=512)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "Authorization",
            "Accept",
            "MCP-Protocol-Version",
            "X-Gemini-Api-Key",
            "X-Anthropic-Api-Key",
            "X-OpenAI-Api-Key",
            "X-GigaLean-Key",
            "X-VBM-Api-Key",
            "X-Vbm-Client-Id",
            "X-Vbm-Team-Id",
            "X-Vbm-Peer-Id",
        ],
        expose_headers=["MCP-Protocol-Version"],
    )
    app.state.settings = settings
    app.state.orchestrator = orchestrator
    app.state.autopilot = autopilot
    app.state.job_store = job_store
    app.state.job_runner = job_runner
    app.state.workspace_store = workspace_store
    app.state.collab_hub = collab_hub
    app.state.stores = stores
    app.state.lean_state = lean_state

    keyed_limiter = SlidingWindowLimiter(settings.rate_limit_rpm * 5 if settings.rate_limit_rpm > 0 else 0)

    def _configured_vbm_keys() -> set[str]:
        raw = (os.environ.get("VBM_API_KEYS") or "").strip()
        return {k.strip() for k in raw.split(",") if k.strip()}

    def _check_session(session_id: str) -> str:
        try:
            return stores.validate_session_id(session_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def _rate_limit(request: Request) -> None:
        api_key = (request.headers.get("x-vbm-api-key") or "").strip()
        if api_key and api_key in _configured_vbm_keys():
            wait = keyed_limiter.check(f"key:{hashlib.sha256(api_key.encode('utf-8')).hexdigest()[:16]}")
        else:
            ip = _client_ip(request, settings.trust_proxy_headers)
            wait = limiter.check(ip)
        if wait > 0:
            raise HTTPException(status_code=429, detail="rate limit exceeded",
                                headers={"Retry-After": str(int(wait) + 1)})

    def _admit_session(session_id: str) -> None:
        if not stores.exists(session_id) and stores.active_session_count() >= MAX_SESSIONS:
            raise HTTPException(status_code=503, detail="too many active sessions")

    # ------------------------------------------------------------------ routes
    @app.get("/api/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        mathlib = "Mathlib" in settings.base_mods
        cslib_loaded = any(m == "Cslib" or m.startswith("Cslib.") for m in settings.base_mods)
        cslib_overlay_ready = False
        base_mods = list(settings.base_mods)
        base_consts = 0
        err = lean_state.error
        if verifier is not None and lean_state.ready:
            try:
                h = await asyncio.wait_for(asyncio.to_thread(verifier.health), timeout=5.0)
                mathlib = bool(h.get("mathlib_loaded", mathlib))
                cslib_loaded = bool(h.get("cslib_loaded", cslib_loaded))
                cslib_overlay_ready = bool(h.get("cslib_overlay_ready", cslib_overlay_ready))
                if isinstance(h.get("base_mods"), list):
                    base_mods = [str(m) for m in h["base_mods"]]
                base_consts = int(h.get("base_const_count", 0) or 0)
            except Exception:
                pass
        elif verifier is not None and not err:
            err = "Lean verifier is warming up"
        return HealthResponse(
            ok=True,
            lean_ready=bool(verifier is not None and lean_state.ready),
            lean_starting=bool(verifier is not None and lean_state.starting),
            lean_commit=LEAN_COMMIT,
            base_mods=base_mods,
            mathlib_loaded=mathlib,
            cslib_loaded=cslib_loaded,
            cslib_overlay_ready=cslib_overlay_ready,
            base_const_count=base_consts,
            daemon_error=err,
            models=llm.model_status(),
            gigalean_snapshot_id=gigalean.snapshot_id,
            gigalean_offline=settings.gigalean_offline,
            gigalean_write_key_configured=bool((os.environ.get("GIGALEAN_API_KEY") or "").strip()),
            active_sessions=stores.active_session_count(),
            use_global_cache=settings.use_global_cache,
            vbm_version=RELEASE_VERSION,
            v10_telemetry=v10_telemetry.snapshot(),
            **turbo_lean_health_fields(),
        )

    @app.get("/api/stats", response_model=GigaLeanStats)
    async def stats() -> GigaLeanStats:
        try:
            return await gigalean.get_stats()
        except GigaLeanOffline as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except GigaLeanBridgeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

    paper_data_path = DEMO_ROOT / "backend" / "paper_data.json"
    paper_data_cache: dict[str, Any] | None = None

    def _load_paper_data() -> dict[str, Any]:
        nonlocal paper_data_cache
        if paper_data_cache is None:
            if not paper_data_path.is_file():
                raise HTTPException(status_code=503, detail="paper_data.json not found")
            paper_data_cache = json.loads(paper_data_path.read_text(encoding="utf-8"))
        return paper_data_cache

    @app.get("/api/paper-results")
    async def paper_results() -> dict[str, Any]:
        return _load_paper_data()

    @app.get("/api/local-bridge/script")
    async def local_bridge_script() -> PlainTextResponse:
        script_path = DEMO_ROOT / "scripts" / "vbm_local_bridge.py"
        if not script_path.is_file():
            raise HTTPException(status_code=404, detail="vbm_local_bridge.py not found")
        return PlainTextResponse(
            content=script_path.read_text(encoding="utf-8"),
            media_type="text/x-python; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="vbm_local_bridge.py"',
                "Cache-Control": "public, max-age=300",
            },
        )

    _SAFE_HOST_RE = re.compile(r"^[A-Za-z0-9.-]+(?::[0-9]{1,5})?$")

    @app.get("/api/local-bridge/install.sh")
    async def local_bridge_install_sh(request: Request) -> PlainTextResponse:
        raw_proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip().lower()
        proto = raw_proto if raw_proto in {"http", "https"} else "https"
        raw_host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
        if raw_host and _SAFE_HOST_RE.fullmatch(raw_host):
            origin = f"{proto}://{raw_host}"
        else:
            origin = "https://vbm.gigalean.org"
        script = "\n".join([
            "#!/usr/bin/env bash",
            "set -euo pipefail",
            "",
            f'ORIGIN="{origin}"',
            'DEST="${HOME}/.local/bin/vbm_local_bridge.py"',
            'mkdir -p "${HOME}/.local/bin"',
            "",
            'if ! command -v python3 >/dev/null 2>&1; then',
            '  echo "error: python3 is required to run VBM Local CLI Bridge" >&2',
            '  exit 1',
            'fi',
            "",
            'echo "Installing VBM Local CLI Bridge from ${ORIGIN} ..."',
            'curl -fsSL "${ORIGIN}/api/local-bridge/script" -o "${DEST}"',
            'chmod +x "${DEST}"',
            "",
            'DETECTED=()',
            'for cli in agy claude codex; do',
            '  if command -v "${cli}" >/dev/null 2>&1; then',
            '    DETECTED+=("${cli}")',
            '  fi',
            'done',
            'if [ "${#DETECTED[@]}" -gt 0 ]; then',
            '  echo "Detected CLI subscriptions: ${DETECTED[*]}"',
            'else',
            '  echo "No CLI tools (agy, claude, codex) found in PATH yet — install & log in to use subscription models."',
            'fi',
            "",
            'exec python3 "${DEST}" --server "${ORIGIN}" --allow-origin "${ORIGIN}" "$@"',
            "",
        ])
        return PlainTextResponse(
            content=script,
            media_type="text/x-shellscript; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="install-vbm-bridge.sh"',
                "Cache-Control": "public, max-age=300",
            },
        )

    def _raise_relay(exc: BridgeRelayError) -> None:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)

    @app.post("/api/local-bridge/pair")
    async def local_bridge_pair_create(request: Request) -> dict[str, Any]:
        _rate_limit(request)
        return bridge_relay.create_pairing()

    @app.get("/api/local-bridge/pair/{pair_id}/status")
    async def local_bridge_pair_status(pair_id: str, request: Request) -> dict[str, Any]:
        token = request.headers.get("x-vbm-bridge-token") or ""
        try:
            return bridge_relay.get_pair_status(pair_id, token)
        except BridgeRelayError as exc:
            _raise_relay(exc)

    @app.post("/api/local-bridge/pair/{pair_id}/disconnect")
    async def local_bridge_pair_disconnect(pair_id: str, request: Request) -> dict[str, Any]:
        token = request.headers.get("x-vbm-bridge-token") or ""
        try:
            bridge_relay.disconnect_browser(pair_id, token)
        except BridgeRelayError as exc:
            _raise_relay(exc)
        return {"ok": True}

    @app.post("/api/local-bridge/relay/claim")
    async def local_bridge_relay_claim(request: Request) -> dict[str, Any]:
        _rate_limit(request)
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object")
        try:
            return bridge_relay.claim_pairing(
                str(body.get("pair_code") or ""),
                version=str(body.get("version") or "1"),
                models=body.get("models") if isinstance(body.get("models"), dict) else None,
            )
        except BridgeRelayError as exc:
            _raise_relay(exc)

    @app.get("/api/local-bridge/relay/{pair_id}/next")
    async def local_bridge_relay_next(
        pair_id: str,
        request: Request,
        timeout: float = Query(default=25.0, ge=1.0, le=30.0),
    ) -> Any:
        worker_token = request.headers.get("x-vbm-worker-token") or ""
        try:
            job = await bridge_relay.poll_next_job(pair_id, worker_token, timeout_s=timeout)
        except BridgeRelayError as exc:
            _raise_relay(exc)
        if job is None:
            return Response(status_code=204)
        return job

    @app.post("/api/local-bridge/relay/{pair_id}/jobs/{job_id}/event")
    async def local_bridge_relay_job_event(pair_id: str, job_id: str, request: Request) -> dict[str, Any]:
        worker_token = request.headers.get("x-vbm-worker-token") or ""
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object")
        try:
            active = bridge_relay.push_job_event(pair_id, worker_token, job_id, body)
        except BridgeRelayError as exc:
            _raise_relay(exc)
        return {"ok": True, "active": active}

    @app.post("/api/local-bridge/relay/{pair_id}/disconnect")
    async def local_bridge_relay_disconnect(pair_id: str, request: Request) -> dict[str, Any]:
        worker_token = request.headers.get("x-vbm-worker-token") or ""
        try:
            bridge_relay.disconnect_worker(pair_id, worker_token)
        except BridgeRelayError as exc:
            _raise_relay(exc)
        return {"ok": True}

    @app.get("/api/local-bridge/relay/{pair_id}/health")
    async def local_bridge_relay_health(pair_id: str, request: Request) -> dict[str, Any]:
        token = request.headers.get("x-vbm-bridge-token") or ""
        try:
            return bridge_relay.get_health(pair_id, token)
        except BridgeRelayError as exc:
            _raise_relay(exc)

    @app.post("/api/local-bridge/relay/{pair_id}/v1/complete")
    async def local_bridge_relay_complete(pair_id: str, request: Request) -> dict[str, Any]:
        token = request.headers.get("x-vbm-bridge-token") or ""
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object")
        try:
            sess, job = bridge_relay.enqueue_job(pair_id, token, kind="complete", payload=body)
        except BridgeRelayError as exc:
            _raise_relay(exc)

        deadline = time.monotonic() + JOB_TIMEOUT_S
        chunks: list[str] = []
        try:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    bridge_relay.cancel_job(sess, job)
                    raise HTTPException(status_code=504, detail="Local CLI bridge timed out")
                try:
                    ev = await asyncio.wait_for(job.events.get(), timeout=min(remaining, 5.0))
                except asyncio.TimeoutError:
                    if not sess.is_worker_alive():
                        bridge_relay.cancel_job(sess, job)
                        raise HTTPException(status_code=503, detail="Local CLI bridge disconnected")
                    continue
                ev_type = ev.get("event")
                if ev_type == "delta" and ev.get("delta"):
                    chunks.append(str(ev["delta"]))
                elif ev_type == "done":
                    return {
                        "ok": True,
                        "text": str(ev.get("text") if ev.get("text") is not None else "".join(chunks)),
                        "input_tokens": int(ev.get("input_tokens") or 0),
                        "output_tokens": int(ev.get("output_tokens") or 0),
                        "model_name": str(ev.get("model_name") or body.get("model") or ""),
                        "elapsed_ms": int(ev.get("elapsed_ms") or 0),
                    }
                elif ev_type == "error":
                    raise HTTPException(status_code=502, detail=str(ev.get("message") or "Local CLI error"))
        finally:
            bridge_relay.finish_job(sess, job.job_id)

    @app.post("/api/local-bridge/relay/{pair_id}/v1/stream")
    async def local_bridge_relay_stream(pair_id: str, request: Request) -> StreamingResponse:
        token = request.headers.get("x-vbm-bridge-token") or ""
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid JSON body") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="JSON body must be an object")
        try:
            sess, job = bridge_relay.enqueue_job(pair_id, token, kind="stream", payload=body)
        except BridgeRelayError as exc:
            _raise_relay(exc)

        async def _gen() -> AsyncIterator[str]:
            deadline = time.monotonic() + JOB_TIMEOUT_S
            try:
                while True:
                    if await request.is_disconnected():
                        bridge_relay.cancel_job(sess, job)
                        return
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        bridge_relay.cancel_job(sess, job)
                        yield _sse("error", {"message": "Local CLI bridge timed out"})
                        return
                    try:
                        ev = await asyncio.wait_for(job.events.get(), timeout=min(remaining, 15.0))
                    except asyncio.TimeoutError:
                        if not sess.is_worker_alive():
                            bridge_relay.cancel_job(sess, job)
                            yield _sse("error", {"message": "Local CLI bridge disconnected"})
                            return
                        yield ": keepalive\n\n"
                        continue
                    ev_type = str(ev.get("event") or "")
                    if ev_type == "delta":
                        delta = str(ev.get("delta") or "")
                        if delta:
                            yield _sse("delta", {"delta": delta})
                    elif ev_type == "done":
                        yield _sse(
                            "done",
                            {
                                "text": str(ev.get("text") or ""),
                                "input_tokens": int(ev.get("input_tokens") or 0),
                                "output_tokens": int(ev.get("output_tokens") or 0),
                                "model_name": str(ev.get("model_name") or body.get("model") or ""),
                                "elapsed_ms": int(ev.get("elapsed_ms") or 0),
                            },
                        )
                        return
                    elif ev_type == "error":
                        yield _sse("error", {"message": str(ev.get("message") or "Local CLI error")})
                        return
            finally:
                bridge_relay.finish_job(sess, job.job_id)

        return StreamingResponse(
            _gen(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/api/sandbox/scenarios", response_model=list[SandboxScenario])
    async def sandbox_scenarios() -> list[SandboxScenario]:
        return list_scenarios()

    def _author_from_profile(profile: GigaLeanProfile | None, client_id: str = "") -> dict[str, Any]:
        if profile is not None:
            return {
                "handle": profile.handle,
                "display_name": profile.display_name or profile.handle,
                "avatar_url": profile.avatar_url or "",
                "color": color_for_handle(profile.handle),
                "authenticated": True,
            }
        short = (client_id or "guest")[-6:]
        guest_handle = f"guest_{short}"
        return {
            "handle": guest_handle,
            "display_name": "Guest",
            "avatar_url": "",
            "color": color_for_handle(guest_handle),
            "authenticated": False,
        }

    def _new_turn_accumulator(
        *,
        question: str,
        model: str,
        verify_mode: str,
        author: dict[str, Any],
        sandbox_id: str = "",
    ) -> dict[str, Any]:
        return {
            "turnId": "",
            "question": question,
            "model": model,
            "verifyMode": verify_mode,
            "sandboxId": sandbox_id or None,
            "defaultWithdrawConst": "",
            "author": author,
            "left": {
                "text": "",
                "done": False,
                "elapsedMs": None,
                "inputTokens": 0,
                "outputTokens": 0,
                "modelName": model,
                "error": None,
            },
            "right": {
                "text": "",
                "done": False,
                "elapsedMs": None,
                "inputTokens": 0,
                "outputTokens": 0,
                "modelName": model,
                "steps": [],
                "gigalean": None,
                "claims": [],
                "cacheHits": 0,
                "verifiedCount": 0,
                "reusedCount": 0,
                "error": None,
            },
        }

    def _apply_event_to_turn_acc(acc: dict[str, Any], name: str, payload: Any) -> None:
        if not isinstance(payload, dict):
            return
        tid = payload.get("turn_id")
        if tid and not acc["turnId"]:
            acc["turnId"] = str(tid)
        if name == "turn.start":
            if payload.get("model_name"):
                acc["left"]["modelName"] = str(payload["model_name"])
                acc["right"]["modelName"] = str(payload["model_name"])
            if payload.get("sandbox_id"):
                acc["sandboxId"] = str(payload["sandbox_id"])
            if payload.get("default_withdraw_const"):
                acc["defaultWithdrawConst"] = str(payload["default_withdraw_const"])
        elif name == "left.delta":
            acc["left"]["text"] += str(payload.get("text") or "")
        elif name == "left.done":
            acc["left"]["done"] = True
            if isinstance(payload.get("text"), str) and len(payload["text"]) >= len(acc["left"]["text"]):
                acc["left"]["text"] = payload["text"]
            acc["left"]["elapsedMs"] = payload.get("elapsed_ms")
            acc["left"]["inputTokens"] = int(payload.get("input_tokens") or 0)
            acc["left"]["outputTokens"] = int(payload.get("output_tokens") or 0)
            acc["left"]["error"] = payload.get("error")
        elif name == "right.step":
            steps = acc["right"]["steps"]
            sid = payload.get("step_id")
            idx = next((i for i, s in enumerate(steps) if s.get("step_id") == sid), -1)
            if idx >= 0:
                steps[idx] = {**steps[idx], **payload}
            else:
                steps.append(dict(payload))
        elif name == "right.gigalean":
            acc["right"]["gigalean"] = dict(payload)
        elif name == "right.delta":
            acc["right"]["text"] += str(payload.get("text") or "")
        elif name == "right.claim" and isinstance(payload.get("claim"), dict):
            claims = acc["right"]["claims"]
            cid = payload["claim"].get("claim_id")
            idx = next((i for i, c in enumerate(claims) if c.get("claim_id") == cid), -1)
            if idx >= 0:
                claims[idx] = {**claims[idx], **payload["claim"]}
            else:
                claims.append(dict(payload["claim"]))
        elif name == "right.done":
            acc["right"]["done"] = True
            if isinstance(payload.get("text"), str) and len(payload["text"]) >= len(acc["right"]["text"]):
                acc["right"]["text"] = payload["text"]
            acc["right"]["elapsedMs"] = payload.get("elapsed_ms")
            acc["right"]["inputTokens"] = int(payload.get("input_tokens") or 0)
            acc["right"]["outputTokens"] = int(payload.get("output_tokens") or 0)
            if isinstance(payload.get("claims"), list):
                acc["right"]["claims"] = list(payload["claims"])
            acc["right"]["cacheHits"] = int(payload.get("cache_hits") or 0)
            acc["right"]["verifiedCount"] = int(payload.get("verified_count") or 0)
            acc["right"]["reusedCount"] = int(payload.get("reused_count") or 0)
            acc["right"]["error"] = payload.get("error")

    @app.post("/api/sandbox/run")
    async def sandbox_run(req: SandboxRunRequest, request: Request) -> StreamingResponse:
        _rate_limit(request)
        _check_session(req.session_id)
        _admit_session(req.session_id)
        _tok, profile = await _resolve_gigalean_user(request)
        sender_peer_id = (request.headers.get("x-vbm-peer-id") or "").strip()
        cid_hdr = (request.headers.get("x-vbm-client-id") or "").strip()
        author = _author_from_profile(profile, cid_hdr)
        chat_id = (req.chat_id or "").strip() if req.chat_id else ""
        scope_key = ""
        owner_handle = profile.handle if profile else ""
        if req.team_id or request.headers.get("x-vbm-team-id"):
            scope_key, owner_handle, _role = await _resolve_workspace_scope(
                request, require_write=True, team_id_override=req.team_id
            )
        elif chat_id:
            with suppress(HTTPException):
                scope_key, owner_handle, _role = await _resolve_workspace_scope(request, require_write=True)
        sc_match = next((s for s in list_scenarios() if s.id == req.scenario_id), None)
        question_label = f"[{sc_match.figure}] {sc_match.title}" if sc_match else f"Sandbox {req.scenario_id}"
        acc = _new_turn_accumulator(
            question=question_label,
            model=req.recipient_model.value,
            verify_mode="verify",
            author=author,
            sandbox_id=req.scenario_id,
        )

        async def gen() -> AsyncIterator[str]:
            agen = stream_sandbox_turn(
                req,
                verifier=verifier,
                lean_state=lean_state,
                gigalean=gigalean,
                stores=stores,
                session_lock=orchestrator._session_locks[req.session_id],
                llm=llm,
                api_keys=_api_keys(request),
                max_timeout_s=settings.lean_rpc_timeout_s,
            )
            nxt: asyncio.Future[Any] | None = None
            try:
                nxt = asyncio.ensure_future(agen.__anext__())
                while True:
                    done, _ = await asyncio.wait({nxt}, timeout=HEARTBEAT_S)
                    if not done:
                        yield ": keepalive\n\n"
                        continue
                    try:
                        name, payload = nxt.result()
                    except StopAsyncIteration:
                        nxt = None
                        break
                    if name == "turn.start" and isinstance(payload, dict):
                        payload = {**payload, "author": author, "question": question_label}
                    _apply_event_to_turn_acc(acc, name, payload)
                    if chat_id:
                        await collab_hub.broadcast_chat(
                            chat_id,
                            {
                                "type": "turn.stream",
                                "chat_id": chat_id,
                                "session_id": req.session_id,
                                "event": name,
                                "data": payload,
                                "author": author,
                                "question": question_label,
                            },
                            exclude_peer_id=sender_peer_id,
                        )
                    if name == "dag.update" and isinstance(payload, dict):
                        await collab_hub.broadcast_session(
                            req.session_id,
                            {"type": "dag.sync", "session_id": req.session_id, "dag": payload, "action": "sandbox", "actor": author},
                            exclude_peer_id=sender_peer_id,
                        )
                    yield _sse(name, payload)
                    nxt = asyncio.ensure_future(agen.__anext__())
                if chat_id and scope_key and acc["turnId"] and chat_id_re.fullmatch(chat_id):
                    with suppress(Exception):
                        await asyncio.to_thread(
                            workspace_store.append_or_update_turn,
                            chat_id,
                            scope_key,
                            owner_handle,
                            acc,
                            session_id=req.session_id,
                            project_id=req.project_id,
                            model=req.recipient_model.value,
                            verify_mode="verify",
                        )
                        await collab_hub.broadcast_scope(
                            scope_key, {"type": "workspace.sync", "reason": "turn_saved", "chat_id": chat_id}
                        )
            except Exception as exc:
                nxt = None
                log.error("sandbox stream failed: %s", type(exc).__name__)
                yield _sse("error", {"turn_id": "", "message": f"{type(exc).__name__}: {exc}"[:300]})
            finally:
                if nxt is not None and not nxt.done():
                    nxt.cancel()
                    with suppress(BaseException):
                        await nxt
                with suppress(BaseException):
                    await agen.aclose()

        return StreamingResponse(
            gen(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
        )

    @app.post("/api/sessions/{session_id}/probe-retired", response_model=ProbeRetiredResponse)
    async def probe_retired(session_id: str, body: ProbeRetiredRequest, request: Request) -> ProbeRetiredResponse:
        _rate_limit(request)
        _check_session(session_id)
        if body.session_id != session_id:
            raise HTTPException(status_code=422, detail="session_id mismatch")
        return await probe_retired_block(
            session_id,
            body.const_name,
            verifier=verifier,
            lean_state=lean_state,
            stores=stores,
            max_timeout_s=min(15.0, settings.lean_rpc_timeout_s),
        )

    @app.post("/api/sessions/{session_id}/what-if", response_model=WhatIfResponse)
    async def what_if(session_id: str, body: WhatIfRequest, request: Request) -> WhatIfResponse:
        _rate_limit(request)
        _check_session(session_id)
        if body.session_id != session_id:
            raise HTTPException(status_code=422, detail="session_id mismatch")
        try:
            res = await run_what_if_surgery(
                session_id,
                body.const_name,
                body.new_lean_code,
                verifier=verifier,
                lean_state=lean_state,
                stores=stores,
                session_lock=orchestrator._session_locks[session_id],
                max_timeout_s=settings.lean_rpc_timeout_s,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        _tok, profile = await _resolve_gigalean_user(request)
        sender_peer_id = (request.headers.get("x-vbm-peer-id") or "").strip()
        await collab_hub.broadcast_session(
            session_id,
            {
                "type": "dag.sync",
                "session_id": session_id,
                "dag": res.dag.model_dump(mode="json"),
                "action": "what_if",
                "const_name": body.const_name,
                "actor": _author_from_profile(profile, request.headers.get("x-vbm-client-id") or ""),
            },
            exclude_peer_id=sender_peer_id,
        )
        return res

    @app.get("/api/autopilot/challenges", response_model=list[AutopilotChallenge])
    async def autopilot_challenges() -> list[AutopilotChallenge]:
        return list_challenges()

    def _sse_response(agen_factory: Any, err_label: str) -> StreamingResponse:
        async def gen() -> AsyncIterator[str]:
            agen = agen_factory()
            nxt: asyncio.Future[Any] | None = None
            try:
                nxt = asyncio.ensure_future(agen.__anext__())
                while True:
                    done, _ = await asyncio.wait({nxt}, timeout=HEARTBEAT_S)
                    if not done:
                        yield ": keepalive\n\n"
                        continue
                    try:
                        name, payload = nxt.result()
                    except StopAsyncIteration:
                        nxt = None
                        break
                    yield _sse(name, payload)
                    nxt = asyncio.ensure_future(agen.__anext__())
            except Exception as exc:
                nxt = None
                log.error("%s failed: %s", err_label, type(exc).__name__)
                yield _sse("error", {"message": f"{type(exc).__name__}: {exc}"[:300]})
            finally:
                if nxt is not None and not nxt.done():
                    nxt.cancel()
                    with suppress(BaseException):
                        await nxt
                with suppress(BaseException):
                    await agen.aclose()

        return StreamingResponse(
            gen(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
        )

    @app.post("/api/autopilot/stream")
    async def autopilot_stream(req: AutopilotStartRequest, request: Request) -> StreamingResponse:
        _rate_limit(request)
        keys = _api_keys(request)
        return _sse_response(lambda: autopilot.stream_run(req, keys), "autopilot stream")

    @app.post("/api/autopilot/continue")
    async def autopilot_continue(req: AutopilotContinueRequest, request: Request) -> StreamingResponse:
        _rate_limit(request)
        keys = _api_keys(request)
        return _sse_response(lambda: autopilot.stream_continue(req, keys), "autopilot continue")

    @app.post("/api/autopilot/explain")
    async def autopilot_explain(req: AutopilotExplainRequest, request: Request) -> StreamingResponse:
        _rate_limit(request)
        _check_session(req.session_id)
        keys = _api_keys(request)
        return _sse_response(lambda: autopilot.stream_explain(req, keys), "autopilot explain")

    # ------------------------------------------------------------------ GigaLean Researcher Auth & Profiles
    def _bearer_token(request: Request) -> str | None:
        auth = (request.headers.get("authorization") or "").strip()
        if auth.lower().startswith("bearer "):
            tok = auth[7:].strip()
            if tok:
                return tok
        alt = (request.headers.get("x-gigalean-session") or "").strip()
        return alt or None

    async def _resolve_gigalean_user(request: Request) -> tuple[str | None, GigaLeanProfile | None]:
        token = _bearer_token(request)
        if not token:
            return None, None
        try:
            ok, profile, _has_key, _can_create = await gigalean.auth_me(token)
        except (GigaLeanOffline, GigaLeanBridgeError):
            return None, None
        if not ok or profile is None:
            return None, None
        return token, profile

    @app.post("/api/gigalean/auth/login", response_model=GigaLeanAuthResponse)
    async def gigalean_auth_login(req: GigaLeanLoginRequest, request: Request) -> GigaLeanAuthResponse:
        _rate_limit(request)
        try:
            token, profile, has_key, can_create = await gigalean.auth_login(
                handle=req.handle, login_key=req.login_key
            )
        except PermissionError as exc:
            raise HTTPException(status_code=401, detail=str(exc)) from exc
        except GigaLeanOffline as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except GigaLeanBridgeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        return GigaLeanAuthResponse(
            ok=True,
            authenticated=True,
            session_token=token,
            profile=profile,
            has_login_key=has_key,
            can_create_login_key=can_create,
        )

    @app.get("/api/gigalean/auth/me", response_model=GigaLeanAuthResponse)
    async def gigalean_auth_me(request: Request) -> GigaLeanAuthResponse:
        token = _bearer_token(request)
        if not token:
            return GigaLeanAuthResponse(ok=True, authenticated=False)
        try:
            ok, profile, has_key, can_create = await gigalean.auth_me(token)
        except (GigaLeanOffline, GigaLeanBridgeError):
            return GigaLeanAuthResponse(ok=True, authenticated=False)
        if not ok or profile is None:
            return GigaLeanAuthResponse(ok=True, authenticated=False)
        return GigaLeanAuthResponse(
            ok=True,
            authenticated=True,
            profile=profile,
            has_login_key=has_key,
            can_create_login_key=can_create,
        )

    @app.post("/api/gigalean/auth/logout", response_model=GigaLeanLogoutResponse)
    async def gigalean_auth_logout(request: Request) -> GigaLeanLogoutResponse:
        token = _bearer_token(request)
        if not token:
            return GigaLeanLogoutResponse(ok=True, revoked=False)
        revoked = await gigalean.auth_logout(token)
        return GigaLeanLogoutResponse(ok=True, revoked=revoked)

    @app.get("/api/gigalean/profiles/{handle}", response_model=GigaLeanProfile)
    async def gigalean_get_profile(handle: str) -> GigaLeanProfile:
        try:
            profile = await gigalean.get_profile(handle)
        except GigaLeanOffline as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except GigaLeanBridgeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        if profile is None:
            raise HTTPException(status_code=404, detail=f"Unknown GigaLean researcher: {handle}")
        return profile

    # ------------------------------------------------------------------ Projects, Chat History & Teams
    client_id_re = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
    chat_id_re = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
    team_id_re = re.compile(r"^team_[a-f0-9]{8,24}$")

    async def _require_gigalean_user(request: Request) -> GigaLeanProfile:
        _tok, profile = await _resolve_gigalean_user(request)
        if profile is None:
            raise HTTPException(status_code=401, detail="Sign in with GigaLean first.")
        await asyncio.to_thread(
            workspace_store.sync_member_profile,
            profile.handle,
            display_name=profile.display_name,
            avatar_url=profile.avatar_url,
            affiliation=profile.affiliation,
        )
        return profile

    async def _resolve_workspace_scope(
        request: Request,
        *,
        require_write: bool = False,
        team_id_override: str | None = None,
    ) -> tuple[str, str, str]:
        """Return ``(scope_key, owner_handle, role)`` honoring optional ``X-Vbm-Team-Id``."""
        team_id = (
            team_id_override
            or request.headers.get("x-vbm-team-id")
            or request.query_params.get("team_id")
            or ""
        ).strip()
        _tok, profile = await _resolve_gigalean_user(request)
        if team_id:
            if not team_id_re.fullmatch(team_id):
                raise HTTPException(status_code=422, detail="Invalid team_id format.")
            if profile is None:
                raise HTTPException(status_code=401, detail="Sign in with GigaLean to access team workspaces.")
            role = await asyncio.to_thread(workspace_store.get_member_role, team_id, profile.handle)
            if role is None:
                raise HTTPException(status_code=403, detail="You are not a member of this team.")
            if require_write and role == "viewer":
                raise HTTPException(status_code=403, detail="Viewers have read-only access in this team.")
            return f"team:{team_id}", profile.handle, role
        if profile is not None:
            return f"gl:{profile.handle}", profile.handle, "owner"
        cid = (request.headers.get("x-vbm-client-id") or "").strip()
        if cid and client_id_re.fullmatch(cid):
            return f"guest:{cid}", "", "owner"
        raise HTTPException(
            status_code=400, detail="Missing X-Vbm-Client-Id header or GigaLean sign-in."
        )

    # ------------------------------------------------------------------ Teams CRUD, Members & Invites
    @app.get("/api/teams", response_model=list[TeamSummary])
    async def list_teams(request: Request) -> list[TeamSummary]:
        profile = await _require_gigalean_user(request)
        rows = await asyncio.to_thread(workspace_store.list_teams_for_handle, profile.handle)
        return [TeamSummary.model_validate(r) for r in rows]

    @app.post("/api/teams", response_model=TeamSummary)
    async def create_team(req: TeamCreateRequest, request: Request) -> TeamSummary:
        _rate_limit(request)
        profile = await _require_gigalean_user(request)
        try:
            raw = await asyncio.to_thread(
                workspace_store.create_team,
                name=req.name,
                description=req.description,
                creator_handle=profile.handle,
                creator_display_name=profile.display_name or profile.handle,
                creator_avatar_url=profile.avatar_url or "",
                creator_affiliation=profile.affiliation or "",
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return TeamSummary.model_validate(raw)

    @app.get("/api/teams/invites/{token}", response_model=TeamInvitePreview)
    async def preview_team_invite(token: str) -> TeamInvitePreview:
        raw = await asyncio.to_thread(workspace_store.get_invite_preview, token)
        return TeamInvitePreview.model_validate(raw)

    @app.post("/api/teams/invites/{token}/accept", response_model=TeamSummary)
    async def accept_team_invite(token: str, request: Request) -> TeamSummary:
        _rate_limit(request)
        profile = await _require_gigalean_user(request)
        try:
            raw = await asyncio.to_thread(
                workspace_store.accept_invite,
                token,
                handle=profile.handle,
                display_name=profile.display_name or profile.handle,
                avatar_url=profile.avatar_url or "",
                affiliation=profile.affiliation or "",
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await collab_hub.broadcast_scope(
            f"team:{raw['team_id']}",
            {"type": "team.sync", "team_id": raw["team_id"], "reason": "member_joined", "handle": profile.handle},
        )
        return TeamSummary.model_validate(raw)

    @app.get("/api/teams/{team_id}", response_model=TeamDetail)
    async def get_team_detail(team_id: str, request: Request) -> TeamDetail:
        profile = await _require_gigalean_user(request)
        raw = await asyncio.to_thread(workspace_store.get_team_detail, team_id, profile.handle)
        if raw is None:
            raise HTTPException(status_code=404, detail=f"Team not found or access denied: {team_id}")
        return TeamDetail.model_validate(raw)

    @app.patch("/api/teams/{team_id}", response_model=TeamSummary)
    async def update_team(team_id: str, req: TeamUpdateRequest, request: Request) -> TeamSummary:
        profile = await _require_gigalean_user(request)
        role = await asyncio.to_thread(workspace_store.get_member_role, team_id, profile.handle)
        if role != "owner":
            raise HTTPException(status_code=403, detail="Only team owners can update team settings.")
        raw = await asyncio.to_thread(
            workspace_store.update_team, team_id, name=req.name, description=req.description
        )
        if raw is None:
            raise HTTPException(status_code=404, detail=f"Unknown team: {team_id}")
        await collab_hub.broadcast_scope(
            f"team:{team_id}", {"type": "team.sync", "team_id": team_id, "reason": "updated"}
        )
        return TeamSummary.model_validate(raw)

    @app.delete("/api/teams/{team_id}")
    async def delete_team(team_id: str, request: Request) -> dict[str, Any]:
        profile = await _require_gigalean_user(request)
        role = await asyncio.to_thread(workspace_store.get_member_role, team_id, profile.handle)
        if role != "owner":
            raise HTTPException(status_code=403, detail="Only team owners can delete a team.")
        deleted, orphaned = await asyncio.to_thread(workspace_store.delete_team, team_id)
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Unknown team: {team_id}")
        for sid in orphaned:
            with suppress(Exception):
                await asyncio.to_thread(stores.delete_session, sid)
        await collab_hub.broadcast_scope(
            f"team:{team_id}", {"type": "team.sync", "team_id": team_id, "reason": "deleted"}
        )
        return {"ok": True, "deleted": True}

    @app.post("/api/teams/{team_id}/members", response_model=TeamMemberInfo)
    async def add_team_member(
        team_id: str, req: TeamMemberAddRequest, request: Request
    ) -> TeamMemberInfo:
        _rate_limit(request)
        profile = await _require_gigalean_user(request)
        role = await asyncio.to_thread(workspace_store.get_member_role, team_id, profile.handle)
        if role != "owner":
            raise HTTPException(status_code=403, detail="Only team owners can add members.")
        target = req.handle.strip().lstrip("@").lower()
        display_name, avatar_url, affiliation = "", "", ""
        with suppress(Exception):
            gl_prof = await gigalean.get_profile(target)
            if gl_prof is not None:
                display_name = gl_prof.display_name or ""
                avatar_url = gl_prof.avatar_url or ""
                affiliation = gl_prof.affiliation or ""
        try:
            raw = await asyncio.to_thread(
                workspace_store.add_or_update_member,
                team_id,
                handle=target,
                role=req.role.value,
                display_name=display_name,
                avatar_url=avatar_url,
                affiliation=affiliation,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        await collab_hub.broadcast_scope(
            f"team:{team_id}", {"type": "team.sync", "team_id": team_id, "reason": "member_added", "handle": target}
        )
        return TeamMemberInfo.model_validate(raw)

    @app.patch("/api/teams/{team_id}/members/{handle}", response_model=TeamMemberInfo)
    async def change_team_member_role(
        team_id: str, handle: str, req: TeamMemberRoleRequest, request: Request
    ) -> TeamMemberInfo:
        profile = await _require_gigalean_user(request)
        role = await asyncio.to_thread(workspace_store.get_member_role, team_id, profile.handle)
        if role != "owner":
            raise HTTPException(status_code=403, detail="Only team owners can change member roles.")
        try:
            raw = await asyncio.to_thread(
                workspace_store.update_member_role, team_id, handle, req.role.value
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        await collab_hub.broadcast_scope(
            f"team:{team_id}", {"type": "team.sync", "team_id": team_id, "reason": "member_updated"}
        )
        return TeamMemberInfo.model_validate(raw)

    @app.delete("/api/teams/{team_id}/members/{handle}")
    async def remove_team_member(team_id: str, handle: str, request: Request) -> dict[str, Any]:
        profile = await _require_gigalean_user(request)
        norm_target = handle.strip().lstrip("@").lower()
        role = await asyncio.to_thread(workspace_store.get_member_role, team_id, profile.handle)
        if role is None:
            raise HTTPException(status_code=403, detail="Not a member of this team.")
        if role != "owner" and norm_target != profile.handle:
            raise HTTPException(status_code=403, detail="Only owners can remove other members.")
        try:
            removed = await asyncio.to_thread(workspace_store.remove_member, team_id, norm_target)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if not removed:
            raise HTTPException(status_code=404, detail=f"Member @{norm_target} not found.")
        await collab_hub.broadcast_scope(
            f"team:{team_id}", {"type": "team.sync", "team_id": team_id, "reason": "member_removed"}
        )
        return {"ok": True, "removed": True}

    @app.post("/api/teams/{team_id}/invites", response_model=TeamInviteInfo)
    async def create_team_invite(
        team_id: str, req: TeamInviteCreateRequest, request: Request
    ) -> TeamInviteInfo:
        _rate_limit(request)
        profile = await _require_gigalean_user(request)
        role = await asyncio.to_thread(workspace_store.get_member_role, team_id, profile.handle)
        if role != "owner":
            raise HTTPException(status_code=403, detail="Only team owners can create invite links.")
        try:
            raw = await asyncio.to_thread(
                workspace_store.create_invite,
                team_id,
                created_by=profile.handle,
                role=req.role,
                target_handle=req.target_handle,
                max_uses=req.max_uses,
                expires_in_hours=req.expires_in_hours,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return TeamInviteInfo.model_validate(raw)

    @app.delete("/api/teams/{team_id}/invites/{token}")
    async def revoke_team_invite(team_id: str, token: str, request: Request) -> dict[str, Any]:
        profile = await _require_gigalean_user(request)
        role = await asyncio.to_thread(workspace_store.get_member_role, team_id, profile.handle)
        if role != "owner":
            raise HTTPException(status_code=403, detail="Only team owners can revoke invites.")
        revoked = await asyncio.to_thread(workspace_store.revoke_invite, team_id, token)
        if not revoked:
            raise HTTPException(status_code=404, detail="Invite not found.")
        return {"ok": True, "revoked": True}

    def _hydrate_project(raw: dict[str, Any]) -> ProjectSummary:
        if raw.get("shared_vbm") and raw.get("vbm_session_id"):
            try:
                dag = stores.get_dag(str(raw["vbm_session_id"]))
                raw = {**raw, "active_blocks": dag.active_count}
            except Exception:
                pass
        return ProjectSummary.model_validate(raw)

    @app.get("/api/projects", response_model=list[ProjectSummary])
    async def list_projects(request: Request) -> list[ProjectSummary]:
        scope_key, _owner, _role = await _resolve_workspace_scope(request)
        rows = await asyncio.to_thread(workspace_store.list_projects, scope_key)
        return [await asyncio.to_thread(_hydrate_project, r) for r in rows]

    @app.post("/api/projects", response_model=ProjectSummary)
    async def create_project(req: ProjectCreateRequest, request: Request) -> ProjectSummary:
        _rate_limit(request)
        scope_key, owner_handle, _role = await _resolve_workspace_scope(request, require_write=True)
        raw = await asyncio.to_thread(
            workspace_store.create_project,
            scope_key,
            owner_handle,
            name=req.name,
            description=req.description,
            shared_vbm=req.shared_vbm,
            default_model=req.default_model.value,
            default_verify_mode=req.default_verify_mode.value,
            instructions=req.instructions,
        )
        await collab_hub.broadcast_scope(
            scope_key, {"type": "workspace.sync", "reason": "project_created", "project_id": raw["project_id"]}
        )
        return await asyncio.to_thread(_hydrate_project, raw)

    @app.patch("/api/projects/{project_id}", response_model=ProjectSummary)
    async def update_project(
        project_id: str, req: ProjectUpdateRequest, request: Request
    ) -> ProjectSummary:
        scope_key, _owner, _role = await _resolve_workspace_scope(request, require_write=True)
        raw = await asyncio.to_thread(
            workspace_store.update_project,
            project_id,
            scope_key,
            name=req.name,
            description=req.description,
            default_model=req.default_model.value if req.default_model is not None else None,
            default_verify_mode=(
                req.default_verify_mode.value if req.default_verify_mode is not None else None
            ),
            instructions=req.instructions,
        )
        if raw is None:
            raise HTTPException(status_code=404, detail=f"Unknown project: {project_id}")
        if req.instructions is not None:
            await collab_hub.sync_external_instructions(
                project_id, scope_key, str(raw["instructions"]), int(raw.get("instructions_rev") or 0)
            )
        await collab_hub.broadcast_scope(
            scope_key, {"type": "workspace.sync", "reason": "project_updated", "project_id": project_id}
        )
        return await asyncio.to_thread(_hydrate_project, raw)

    @app.delete("/api/projects/{project_id}")
    async def delete_project(
        project_id: str,
        request: Request,
        delete_chats: bool = Query(False),
    ) -> dict[str, Any]:
        scope_key, _owner, _role = await _resolve_workspace_scope(request, require_write=True)
        deleted, orphaned = await asyncio.to_thread(
            workspace_store.delete_project, project_id, scope_key, delete_chats=delete_chats
        )
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Unknown project: {project_id}")
        for sid in orphaned:
            with suppress(Exception):
                await asyncio.to_thread(stores.delete_session, sid)
        await collab_hub.broadcast_scope(
            scope_key, {"type": "workspace.sync", "reason": "project_deleted", "project_id": project_id}
        )
        return {"ok": True, "deleted": True}

    @app.get("/api/chats", response_model=list[ChatSummary])
    async def list_chats(
        request: Request,
        project_id: str | None = Query(None),
        unassigned: bool = Query(False),
        q: str = Query(""),
        limit: int = Query(100, ge=1, le=200),
    ) -> list[ChatSummary]:
        scope_key, _owner, _role = await _resolve_workspace_scope(request)
        rows = await asyncio.to_thread(
            workspace_store.list_chats,
            scope_key,
            project_id=project_id,
            unassigned_only=unassigned,
            q=q,
            limit=limit,
        )
        return [ChatSummary.model_validate(r) for r in rows]

    @app.get("/api/chats/{chat_id}", response_model=ChatDetail)
    async def get_chat(chat_id: str, request: Request) -> ChatDetail:
        scope_key, _owner, _role = await _resolve_workspace_scope(request)
        raw = await asyncio.to_thread(workspace_store.get_chat, chat_id, scope_key)
        if raw is None:
            raise HTTPException(status_code=404, detail=f"Unknown chat: {chat_id}")
        dag = None
        try:
            dag = await asyncio.to_thread(stores.get_dag, str(raw["session_id"]))
        except Exception:
            dag = None
        return ChatDetail(**raw, dag=dag)

    @app.put("/api/chats/{chat_id}", response_model=ChatSummary)
    async def upsert_chat(
        chat_id: str, req: ChatUpsertRequest, request: Request
    ) -> ChatSummary:
        if not chat_id_re.fullmatch(chat_id):
            raise HTTPException(status_code=422, detail="Invalid chat_id format.")
        scope_key, owner_handle, _role = await _resolve_workspace_scope(request, require_write=True)
        try:
            raw = await asyncio.to_thread(
                workspace_store.upsert_chat,
                chat_id,
                scope_key,
                owner_handle,
                session_id=req.session_id,
                project_id=req.project_id,
                title=req.title,
                model=req.model,
                verify_mode=req.verify_mode,
                turns=req.turns,
                totals=req.totals,
                verified_count=req.verified_count,
                preview=req.preview,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        sender_peer_id = (request.headers.get("x-vbm-peer-id") or "").strip()
        await collab_hub.broadcast_scope(
            scope_key,
            {"type": "workspace.sync", "reason": "chat_updated", "chat_id": chat_id},
            exclude_peer_id=sender_peer_id,
        )
        return ChatSummary.model_validate(raw)

    @app.patch("/api/chats/{chat_id}", response_model=ChatSummary)
    async def update_chat(
        chat_id: str, req: ChatUpdateRequest, request: Request
    ) -> ChatSummary:
        scope_key, _owner, _role = await _resolve_workspace_scope(request, require_write=True)
        try:
            raw = await asyncio.to_thread(
                workspace_store.update_chat_meta,
                chat_id,
                scope_key,
                title=req.title,
                project_id=req.project_id,
                clear_project=req.clear_project,
                pinned=req.pinned,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        if raw is None:
            raise HTTPException(status_code=404, detail=f"Unknown chat: {chat_id}")
        await collab_hub.broadcast_scope(
            scope_key, {"type": "workspace.sync", "reason": "chat_meta", "chat_id": chat_id}
        )
        return ChatSummary.model_validate(raw)

    @app.delete("/api/chats/{chat_id}")
    async def delete_chat(chat_id: str, request: Request) -> dict[str, Any]:
        scope_key, _owner, _role = await _resolve_workspace_scope(request, require_write=True)
        deleted, orphaned = await asyncio.to_thread(
            workspace_store.delete_chat, chat_id, scope_key
        )
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Unknown chat: {chat_id}")
        if orphaned:
            with suppress(Exception):
                await asyncio.to_thread(stores.delete_session, orphaned)
        await collab_hub.broadcast_scope(
            scope_key, {"type": "workspace.sync", "reason": "chat_deleted", "chat_id": chat_id}
        )
        return {"ok": True, "deleted": True}

    # ------------------------------------------------------------------ Real-Time Collaboration WebSocket (Phases 2 & 3)
    async def _resolve_ws_room(
        *,
        profile: GigaLeanProfile | None,
        client_id: str,
        team_id: str,
        chat_id: str,
        session_id: str,
        project_id: str,
    ) -> tuple[str, str, str, str, str, str]:
        """Validate access and return ``(scope_key, role, team_id, chat_id, session_id, project_id)``."""
        team_id = (team_id or "").strip()
        chat_id = (chat_id or "").strip()
        session_id = (session_id or "").strip()
        project_id = (project_id or "").strip()

        if team_id:
            if not team_id_re.fullmatch(team_id) or profile is None:
                raise PermissionError("Sign in with GigaLean to join a team room.")
            role = await asyncio.to_thread(workspace_store.get_member_role, team_id, profile.handle)
            if role is None:
                raise PermissionError("Not a member of this team.")
            scope_key = f"team:{team_id}"
        elif profile is not None:
            scope_key, role = f"gl:{profile.handle}", "owner"
        elif client_id and client_id_re.fullmatch(client_id):
            scope_key, role = f"guest:{client_id}", "owner"
        else:
            raise PermissionError("Missing client identity.")

        if chat_id:
            c_info = await asyncio.to_thread(workspace_store.get_chat_scope, chat_id)
            if c_info is not None:
                c_scope, c_proj, c_sess = c_info
                if c_scope != scope_key:
                    raise PermissionError("Chat belongs to another workspace.")
                if c_proj and not project_id:
                    project_id = c_proj
                if c_sess and not session_id:
                    session_id = c_sess
        if project_id:
            p_info = await asyncio.to_thread(workspace_store.get_project_by_id, project_id)
            if p_info is not None and str(p_info["scope_key"]) != scope_key:
                raise PermissionError("Project belongs to another workspace.")
        return scope_key, role, team_id, chat_id, session_id, project_id

    @app.websocket("/api/ws/collab")
    async def ws_collab(websocket: WebSocket) -> None:
        await websocket.accept()
        peer: PeerConnection | None = None
        try:
            hello = await asyncio.wait_for(websocket.receive_json(), timeout=10.0)
            if not isinstance(hello, dict) or hello.get("type") != "hello":
                await websocket.close(code=4400, reason="Expected hello frame")
                return
            token = str(hello.get("token") or "").strip()
            client_id = str(hello.get("client_id") or "").strip()
            profile: GigaLeanProfile | None = None
            if token:
                with suppress(GigaLeanOffline, GigaLeanBridgeError):
                    ok, prof, _hk, _cc = await gigalean.auth_me(token)
                    if ok and prof is not None:
                        profile = prof
                        await asyncio.to_thread(
                            workspace_store.sync_member_profile,
                            prof.handle,
                            display_name=prof.display_name,
                            avatar_url=prof.avatar_url,
                            affiliation=prof.affiliation,
                        )
            try:
                scope_key, role, team_id, chat_id, session_id, project_id = await _resolve_ws_room(
                    profile=profile,
                    client_id=client_id,
                    team_id=str(hello.get("team_id") or ""),
                    chat_id=str(hello.get("chat_id") or ""),
                    session_id=str(hello.get("session_id") or ""),
                    project_id=str(hello.get("project_id") or ""),
                )
            except PermissionError as exc:
                await websocket.send_json({"type": "error", "message": str(exc)})
                await websocket.close(code=4403, reason=str(exc)[:100])
                return

            author = _author_from_profile(profile, client_id)
            peer = PeerConnection(
                peer_id=collab_hub.new_peer_id(),
                ws=websocket,
                handle=author["handle"],
                display_name=author["display_name"],
                avatar_url=author["avatar_url"],
                color=author["color"],
                role=role,
                authenticated=author["authenticated"],
                scope_key=scope_key,
                team_id=team_id,
                chat_id=chat_id,
                session_id=session_id,
                project_id=project_id,
            )
            peers = await collab_hub.register(peer)
            doc_snap = (
                await collab_hub.get_doc_snapshot(project_id, workspace_store)
                if project_id
                else None
            )
            await collab_hub.send_to_peer(
                peer,
                {
                    "type": "welcome",
                    "peer": peer.public_dict(),
                    "peers": peers,
                    "instructions": doc_snap,
                },
            )

            while True:
                msg = await websocket.receive_json()
                if not isinstance(msg, dict):
                    continue
                mtype = str(msg.get("type") or "")
                if mtype == "ping":
                    await collab_hub.send_to_peer(peer, {"type": "pong", "ts": time.time()})
                elif mtype == "room.switch":
                    try:
                        n_scope, n_role, n_team, n_chat, n_sess, n_proj = await _resolve_ws_room(
                            profile=profile,
                            client_id=client_id,
                            team_id=str(msg.get("team_id") or ""),
                            chat_id=str(msg.get("chat_id") or ""),
                            session_id=str(msg.get("session_id") or ""),
                            project_id=str(msg.get("project_id") or ""),
                        )
                    except PermissionError as exc:
                        await collab_hub.send_to_peer(peer, {"type": "error", "message": str(exc)})
                        continue
                    peers = await collab_hub.switch_room(
                        peer,
                        scope_key=n_scope,
                        team_id=n_team,
                        role=n_role,
                        chat_id=n_chat,
                        session_id=n_sess,
                        project_id=n_proj,
                    )
                    doc_snap = (
                        await collab_hub.get_doc_snapshot(n_proj, workspace_store)
                        if n_proj
                        else None
                    )
                    await collab_hub.send_to_peer(
                        peer,
                        {
                            "type": "room.ready",
                            "peer": peer.public_dict(),
                            "peers": peers,
                            "instructions": doc_snap,
                        },
                    )
                elif mtype == "typing.update":
                    await collab_hub.handle_typing(peer, msg)
                elif mtype == "cursor.move":
                    await collab_hub.handle_cursor_move(peer, msg)
                elif mtype == "cursor.leave":
                    await collab_hub.handle_cursor_leave(peer)
                elif mtype == "view.state":
                    await collab_hub.handle_view_state(peer, msg)
                elif mtype == "follow.set":
                    await collab_hub.handle_follow(peer, msg)
                elif mtype == "instructions.patch":
                    await collab_hub.handle_instructions_patch(peer, msg, workspace_store)
        except (WebSocketDisconnect, asyncio.TimeoutError):
            pass
        except Exception as exc:
            log.debug("ws_collab closed: %s", type(exc).__name__)
        finally:
            if peer is not None:
                await collab_hub.unregister(peer.peer_id)

    @app.get("/api/workspace/guest-summary")
    async def guest_workspace_summary(request: Request) -> dict[str, int]:
        cid = (request.headers.get("x-vbm-client-id") or "").strip()
        if not cid or not client_id_re.fullmatch(cid):
            return {"projects": 0, "chats": 0}
        projects_n, chats_n = await asyncio.to_thread(
            workspace_store.guest_counts, f"guest:{cid}"
        )
        return {"projects": projects_n, "chats": chats_n}

    @app.post("/api/workspace/claim-guest", response_model=WorkspaceClaimResponse)
    async def claim_guest_workspace(request: Request) -> WorkspaceClaimResponse:
        _tok, profile = await _resolve_gigalean_user(request)
        if profile is None:
            raise HTTPException(status_code=401, detail="Sign in with GigaLean first.")
        cid = (request.headers.get("x-vbm-client-id") or "").strip()
        if not cid or not client_id_re.fullmatch(cid):
            raise HTTPException(status_code=400, detail="Missing valid X-Vbm-Client-Id header.")
        projects_moved, chats_moved = await asyncio.to_thread(
            workspace_store.claim_guest_workspace,
            f"guest:{cid}",
            f"gl:{profile.handle}",
            profile.handle,
        )
        return WorkspaceClaimResponse(
            ok=True, projects_moved=projects_moved, chats_moved=chats_moved
        )

    # ------------------------------------------------------------------ Durable Background Jobs (Phase 1)
    @app.get("/api/autopilot/jobs", response_model=list[AutopilotJobSummary])
    async def list_autopilot_jobs(
        request: Request,
        limit: int = Query(50, ge=1, le=200),
        owner: str | None = Query(None),
    ) -> list[AutopilotJobSummary]:
        owner_filter: str | None = None
        if owner:
            norm = owner.strip().lstrip("@").lower()
            if norm == "me":
                _tok, profile = await _resolve_gigalean_user(request)
                if profile is None:
                    return []
                owner_filter = profile.handle
            else:
                owner_filter = norm
        return await job_runner.list_jobs(limit=limit, owner_handle=owner_filter)

    @app.post("/api/autopilot/jobs", response_model=AutopilotJobSummary)
    async def create_autopilot_job(req: AutopilotJobCreateRequest, request: Request) -> AutopilotJobSummary:
        _rate_limit(request)
        keys = _api_keys(request)
        gl_key = request.headers.get("x-gigalean-key") or settings.gigalean_key
        gl_token, profile = await _resolve_gigalean_user(request)
        try:
            return await job_runner.start_job(
                req, keys, gigalean_key=gl_key, owner=profile, gigalean_token=gl_token
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

    @app.get("/api/autopilot/jobs/{run_id}", response_model=AutopilotJobDetail)
    async def get_autopilot_job(run_id: str) -> AutopilotJobDetail:
        detail = await job_runner.get_job(run_id)
        if detail is None:
            raise HTTPException(status_code=404, detail=f"Unknown job: {run_id}")
        return detail

    @app.get("/api/autopilot/jobs/{run_id}/events")
    async def stream_autopilot_job_events(
        run_id: str,
        after_seq: int = Query(0, ge=0),
    ) -> StreamingResponse:
        return _sse_response(
            lambda: job_runner.subscribe_job(run_id, after_seq=after_seq),
            "autopilot job events",
        )

    @app.post("/api/autopilot/jobs/{run_id}/pause", response_model=AutopilotJobSummary)
    async def pause_autopilot_job(run_id: str, request: Request) -> AutopilotJobSummary:
        _tok, profile = await _resolve_gigalean_user(request)
        try:
            return await job_runner.pause_job(
                run_id, caller_handle=profile.handle if profile else None
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/autopilot/jobs/{run_id}/resume", response_model=AutopilotJobSummary)
    async def resume_autopilot_job(
        run_id: str, req: AutopilotJobResumeRequest, request: Request
    ) -> AutopilotJobSummary:
        _rate_limit(request)
        keys = _api_keys(request)
        gl_key = request.headers.get("x-gigalean-key") or settings.gigalean_key
        gl_token, profile = await _resolve_gigalean_user(request)
        try:
            return await job_runner.resume_job(
                run_id,
                req,
                keys,
                gigalean_key=gl_key,
                caller_handle=profile.handle if profile else None,
                gigalean_token=gl_token,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/autopilot/jobs/{run_id}/steer", response_model=AutopilotJobSummary)
    async def steer_autopilot_job(
        run_id: str, req: AutopilotJobSteerRequest, request: Request
    ) -> AutopilotJobSummary:
        _tok, profile = await _resolve_gigalean_user(request)
        try:
            return await job_runner.steer_job(
                run_id, req, caller_handle=profile.handle if profile else None
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/autopilot/jobs/{run_id}/stop", response_model=AutopilotJobSummary)
    async def stop_autopilot_job(run_id: str, request: Request) -> AutopilotJobSummary:
        _tok, profile = await _resolve_gigalean_user(request)
        try:
            return await job_runner.stop_job(
                run_id, caller_handle=profile.handle if profile else None
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.get("/api/autopilot/jobs/{run_id}/promotions", response_model=list[PromotionRecord])
    async def list_autopilot_job_promotions(run_id: str) -> list[PromotionRecord]:
        try:
            return await job_runner.list_promotions(run_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @app.post("/api/autopilot/jobs/{run_id}/promote", response_model=list[PromotionRecord])
    async def promote_autopilot_job(run_id: str, request: Request) -> list[PromotionRecord]:
        _rate_limit(request)
        gl_key = request.headers.get("x-gigalean-key") or settings.gigalean_key
        gl_token, profile = await _resolve_gigalean_user(request)
        try:
            return await job_runner.promote_job(
                run_id,
                gigalean_key=gl_key,
                caller_handle=profile.handle if profile else None,
                gigalean_token=gl_token,
            )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    # ------------------------------------------------------------------ T4 Numerical Screener (Phase 2)
    @app.post("/api/t4/screen", response_model=T4ScreenResult)
    async def t4_screen(req: T4ScreenRequest, request: Request) -> T4ScreenResult:
        _rate_limit(request)
        return await asyncio.to_thread(screen_conjecture_t4, req)

    @app.post("/api/turbo-lean/audit", response_model=TurboLeanAuditResponse)
    async def turbo_lean_audit(req: TurboLeanAuditRequest, request: Request) -> TurboLeanAuditResponse:
        _rate_limit(request)
        result = await run_turbo_lean_audit(
            req.lean_code,
            informal_statement=req.informal_statement,
            include_spec_card=req.include_spec_card,
            run_falsify=req.run_falsify,
            run_quarantine=req.run_quarantine,
            falsify_budget_ms=req.falsify_budget_ms,
        )
        return TurboLeanAuditResponse(**result)

    @app.post("/api/sessions/{session_id}/publish-gigalean", response_model=GigaLeanPublishResponse)
    async def publish_gigalean(
        session_id: str, body: GigaLeanPublishRequest, request: Request
    ) -> GigaLeanPublishResponse:
        _rate_limit(request)
        _check_session(session_id)
        if body.session_id != session_id:
            raise HTTPException(status_code=422, detail="session_id mismatch")
        dag = await asyncio.to_thread(stores.get_dag, session_id)
        if dag.active_count == 0:
            raise HTTPException(status_code=422, detail="Session has no active T0-verified blocks to publish")
        lean_bundle = build_topological_lean_bundle(dag, title=body.title)
        active_nodes = [n for n in dag.nodes if n.status == "active"]
        receipt_lines = [
            f"- {n.const_name} (olean={n.olean_sha256[:12]}, model={n.proved_by_model or 'kernel'})"
            for n in active_nodes[:20]
        ]
        gl_token, profile = await _resolve_gigalean_user(request)
        researcher_line = (
            f"\nResearcher: @{profile.handle} ({profile.profile_url})"
            if profile is not None
            else ""
        )
        notes = (
            f"{body.notes.strip()}\n\n"
            f"VBM scope_sha256: {dag.scope_sha256}\n"
            f"Active T0 blocks: {dag.active_count}\n"
            + "\n".join(receipt_lines)
            + researcher_line
        ).strip()
        gl_key = (request.headers.get("x-gigalean-key") or os.environ.get("GIGALEAN_API_KEY") or "").strip() or None
        try:
            sub_resp = await gigalean.submit_proof(
                title=body.title,
                author=body.author,
                lean_code=lean_bundle,
                affiliation=body.affiliation,
                domain=body.domain,
                notes=notes,
                license_name=body.license,
                lean_toolchain=dag.lean_toolchain,
                gigalean_key=gl_key,
                auth_token=gl_token,
                handle=profile.handle if profile else None,
            )
        except GigaLeanOffline as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except GigaLeanBridgeError as exc:
            if exc.status_code in (401, 403):
                hint = (
                    "GigaLean rejected the submission (401/403): valid X-GigaLean-Key required. "
                    "Paste your GigaLean write key in the X-GigaLean-Key field below, or set GIGALEAN_API_KEY on the server."
                )
                raise HTTPException(status_code=exc.status_code, detail=f"{hint} ({exc})") from exc
            if exc.status_code in (400, 422, 429):
                raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        sub = sub_resp.get("submission") if isinstance(sub_resp.get("submission"), dict) else {}
        warnings: list[str] = []
        vbm_block_id = ""
        vbm_receipt: dict[str, Any] | None = None
        if body.register_vbm_block:
            top_node = active_nodes[-1]
            try:
                vbm_resp = await gigalean.register_vbm_block(
                    statement_title=body.title,
                    lean_statement=top_node.pretty_type or top_node.statement or top_node.const_name,
                    dependencies=[],
                    block_id=f"vbm-{dag.scope_sha256[:16]}" if dag.scope_sha256 else "",
                    lean_toolchain=top_node.lean_toolchain,
                    gigalean_key=gl_key,
                    auth_token=gl_token,
                    handle=profile.handle if profile else None,
                )
                vbm_block_id = str(vbm_resp.get("block_id") or "")
                raw_rcpt = vbm_resp.get("t0_receipt")
                vbm_receipt = dict(raw_rcpt) if isinstance(raw_rcpt, dict) else None
            except GigaLeanBridgeError as exc:
                warnings.append(
                    f"Proof submission succeeded, but Layer 3 VBM registration failed ({exc}). "
                    "Supply a valid X-GigaLean-Key if write auth is enabled."
                )

        return GigaLeanPublishResponse(
            ok=True,
            published_blocks=dag.active_count,
            scope_sha256=dag.scope_sha256,
            submission_id=str(sub.get("submission_id") or ""),
            submission_status=str(sub.get("status") or ""),
            formalization_yaml=str(sub_resp.get("formalization_yaml") or ""),
            vbm_block_id=vbm_block_id,
            vbm_receipt=vbm_receipt,
            warnings=warnings,
            lean_bundle=lean_bundle,
        )

    @app.get("/api/starters", response_model=list[StarterPrompt])
    async def starters() -> list[StarterPrompt]:
        return STARTER_PROMPTS

    @app.get("/api/gigalean/search", response_model=GigaLeanSearchResponse)
    async def gigalean_search(
        q: str = Query(..., min_length=1, max_length=400),
        mode: str = Query("hybrid", pattern="^(hybrid|search|typesearch|papers)$"),
        domain: str | None = Query(None, max_length=80),
        verified_only: bool = False,
        limit: int = Query(10, ge=1, le=50),
    ) -> GigaLeanSearchResponse:
        return await gigalean.search(q, mode=mode, domain=domain, verified_only=verified_only, limit=limit)

    @app.post("/api/chat/stream")
    async def chat_stream(req: ChatRequest, request: Request) -> StreamingResponse:
        _rate_limit(request)
        _check_session(req.session_id)
        if len(req.message) > settings.max_message_chars:
            raise HTTPException(status_code=413, detail=f"message exceeds {settings.max_message_chars} characters")
        _admit_session(req.session_id)
        keys = _api_keys(request)
        _tok, profile = await _resolve_gigalean_user(request)
        sender_peer_id = (request.headers.get("x-vbm-peer-id") or "").strip()
        cid_hdr = (request.headers.get("x-vbm-client-id") or "").strip()
        author = _author_from_profile(profile, cid_hdr)
        chat_id = (req.chat_id or "").strip() if req.chat_id else ""
        scope_key = ""
        owner_handle = profile.handle if profile else ""
        if req.team_id or request.headers.get("x-vbm-team-id"):
            scope_key, owner_handle, _role = await _resolve_workspace_scope(
                request, require_write=True, team_id_override=req.team_id
            )
        elif chat_id:
            with suppress(HTTPException):
                scope_key, owner_handle, _role = await _resolve_workspace_scope(request, require_write=True)

        # Pull live shared Project Instructions if present
        eff_req = req
        if req.project_id and not (req.instructions and req.instructions.strip()):
            snap = await collab_hub.get_doc_snapshot(req.project_id, workspace_store)
            if snap and snap.get("text"):
                eff_req = req.model_copy(update={"instructions": str(snap["text"])})

        acc = _new_turn_accumulator(
            question=req.message,
            model=req.model.value,
            verify_mode=req.verify_mode.value,
            author=author,
        )

        async def gen() -> AsyncIterator[str]:
            agen = orchestrator.stream_turn(eff_req, keys)
            nxt: asyncio.Future[Any] | None = None
            try:
                nxt = asyncio.ensure_future(agen.__anext__())
                while True:
                    done, _ = await asyncio.wait({nxt}, timeout=HEARTBEAT_S)
                    if not done:
                        yield ": keepalive\n\n"
                        continue
                    try:
                        name, payload = nxt.result()
                    except StopAsyncIteration:
                        nxt = None
                        break
                    if name == "turn.start" and isinstance(payload, dict):
                        payload = {**payload, "author": author, "question": req.message}
                    _apply_event_to_turn_acc(acc, name, payload)
                    if chat_id:
                        await collab_hub.broadcast_chat(
                            chat_id,
                            {
                                "type": "turn.stream",
                                "chat_id": chat_id,
                                "session_id": req.session_id,
                                "event": name,
                                "data": payload,
                                "author": author,
                                "question": req.message,
                            },
                            exclude_peer_id=sender_peer_id,
                        )
                    if name == "dag.update" and isinstance(payload, dict):
                        await collab_hub.broadcast_session(
                            req.session_id,
                            {"type": "dag.sync", "session_id": req.session_id, "dag": payload, "action": "chat", "actor": author},
                            exclude_peer_id=sender_peer_id,
                        )
                    yield _sse(name, payload)
                    nxt = asyncio.ensure_future(agen.__anext__())
                if chat_id and scope_key and acc["turnId"] and chat_id_re.fullmatch(chat_id):
                    with suppress(Exception):
                        await asyncio.to_thread(
                            workspace_store.append_or_update_turn,
                            chat_id,
                            scope_key,
                            owner_handle,
                            acc,
                            session_id=req.session_id,
                            project_id=req.project_id,
                            model=req.model.value,
                            verify_mode=req.verify_mode.value,
                        )
                        await collab_hub.broadcast_scope(
                            scope_key, {"type": "workspace.sync", "reason": "turn_saved", "chat_id": chat_id}
                        )
            except Exception as exc:
                nxt = None
                log.error("chat stream failed: %s", type(exc).__name__)
                yield _sse("error", {"turn_id": "", "message": f"{type(exc).__name__}: {exc}"[:300]})
            finally:
                if nxt is not None and not nxt.done():
                    nxt.cancel()
                    with suppress(BaseException):
                        await nxt
                with suppress(BaseException):
                    await agen.aclose()

        return StreamingResponse(
            gen(), media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no", "Connection": "keep-alive"},
        )

    @app.post("/api/claims/verify", response_model=VerifyClaimResponse)
    async def verify_claim(req: VerifyClaimRequest, request: Request) -> VerifyClaimResponse:
        _rate_limit(request)
        _check_session(req.session_id)
        _admit_session(req.session_id)
        res = await orchestrator.verify_single_claim(req, _api_keys(request))
        _tok, profile = await _resolve_gigalean_user(request)
        sender_peer_id = (request.headers.get("x-vbm-peer-id") or "").strip()
        await collab_hub.broadcast_session(
            req.session_id,
            {
                "type": "dag.sync",
                "session_id": req.session_id,
                "dag": res.dag.model_dump(mode="json"),
                "action": "verify_claim",
                "claim": res.claim.model_dump(mode="json"),
                "actor": _author_from_profile(profile, request.headers.get("x-vbm-client-id") or ""),
            },
            exclude_peer_id=sender_peer_id,
        )
        return res

    @app.get("/api/sessions/{session_id}/dag", response_model=DagSnapshot)
    async def session_dag(session_id: str) -> DagSnapshot:
        _check_session(session_id)
        return await asyncio.to_thread(stores.get_dag, session_id)

    async def _build_export_bundle_for_session(
        session_id: str,
        title: str = "VBM Verified Proof Library",
    ) -> SessionExportBundleResponse:
        _check_session(session_id)
        dag = await asyncio.to_thread(stores.get_dag, session_id)
        tc = dag.lean_toolchain or DEFAULT_LEAN_TOOLCHAIN
        active_nodes = [n for n in dag.nodes if n.status == "active"]
        blocks_lean = build_topological_lean_bundle(dag, title=title)
        lakefile_toml = (
            'name = "VbmSessionProofs"\n'
            'version = "0.1.0"\n'
            'defaultTargets = ["Blocks"]\n\n'
            "[[lean_lib]]\n"
            'name = "Blocks"\n'
        )
        turbo_toml = (
            "[axioms]\n"
            'allow = ["propext", "Classical.choice", "Quot.sound"]\n\n'
            "[unsafe]\n"
            "allow = []\n"
        )
        recheck_sh = (
            "#!/usr/bin/env bash\n"
            "set -euo pipefail\n"
            'echo "[vbm-recheck] Verifying local proof bundle under $(cat lean-toolchain)"\n'
            "if command -v turbo-lean >/dev/null 2>&1; then\n"
            "  turbo-lean ci-verify --mode trusted --policy turbo-lean.toml Blocks.lean\n"
            "else\n"
            "  lake build\n"
            "fi\n"
        )
        files: dict[str, str] = {
            "lean-toolchain": f"{tc}\n",
            "lakefile.toml": lakefile_toml,
            "turbo-lean.toml": turbo_toml,
            "Blocks.lean": blocks_lean,
            "recheck_local.sh": recheck_sh,
        }
        file_sha256s = {
            path: hashlib.sha256(content.encode("utf-8")).hexdigest()
            for path, content in sorted(files.items())
        }
        manifest: dict[str, Any] = {
            "schema": "vbm-local-bundle-v1",
            "exported_at_utc": datetime.now(timezone.utc).isoformat(),
            "session_id": session_id,
            "scope_sha256": dag.scope_sha256,
            "lean_toolchain": tc,
            "lean_commit": LEAN_COMMIT,
            "active_count": len(active_nodes),
            "authority_policy": HOSTED_REGISTRY_POLICY,
            "files": file_sha256s,
            "blocks": [
                {
                    "block_id": n.block_id,
                    "const_name": n.const_name,
                    "mod_name": n.mod_name,
                    "lean_toolchain": n.lean_toolchain,
                    "olean_sha256": n.olean_sha256,
                    "axioms": list(n.axioms),
                    "direct_dep_ids": list(n.direct_dep_ids),
                    "direct_dep_names": list(n.direct_dep_names),
                    "proved_by_model": n.proved_by_model,
                }
                for n in active_nodes
            ],
        }
        manifest_json = json.dumps(manifest, indent=2, sort_keys=True) + "\n"
        files["vbm_manifest.json"] = manifest_json
        file_sha256s["vbm_manifest.json"] = hashlib.sha256(manifest_json.encode("utf-8")).hexdigest()
        bundle_sha256 = hashlib.sha256(
            json.dumps(file_sha256s, sort_keys=True).encode("utf-8")
        ).hexdigest()
        return SessionExportBundleResponse(
            ok=True,
            session_id=session_id,
            scope_sha256=dag.scope_sha256,
            lean_toolchain=tc,
            active_count=len(active_nodes),
            bundle_sha256=bundle_sha256,
            authority_policy=HOSTED_REGISTRY_POLICY,
            files=files,
            file_sha256s=file_sha256s,
            manifest=manifest,
        )

    @app.get("/api/sessions/{session_id}/export-bundle", response_model=SessionExportBundleResponse)
    async def export_session_bundle(
        session_id: str,
        title: str = Query("VBM Verified Proof Library", max_length=200),
    ) -> SessionExportBundleResponse:
        """Export a self-contained, version-controllable local Lean 4 repo bundle.

        Treats hosted registries as a convenience cache and gives the user pinned
        ``lean-toolchain``, ``lakefile.toml``, ``turbo-lean.toml``, topological
        ``Blocks.lean``, SHA-256 ``vbm_manifest.json``, and ``recheck_local.sh`` so
        final proofs can be rechecked locally.
        """
        return await _build_export_bundle_for_session(session_id, title=title)

    @app.post("/api/sessions/{session_id}/withdraw", response_model=WithdrawResponse)
    async def withdraw(session_id: str, body: WithdrawRequest, request: Request) -> WithdrawResponse:
        _check_session(session_id)
        if not body.const_name and not body.block_id:
            raise HTTPException(status_code=422, detail="const_name or block_id is required")
        try:
            async with orchestrator._session_locks[session_id]:
                res = await asyncio.to_thread(
                    stores.withdraw, session_id, const_name=body.const_name, block_id=body.block_id
                )
                discard = getattr(verifier, "discard_stale_workers", None) if verifier is not None else None
                if callable(discard) and res.retired_block_ids:
                    await asyncio.to_thread(discard, retired_block_ids=res.retired_block_ids)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="no active block matches") from exc
        _tok, profile = await _resolve_gigalean_user(request)
        sender_peer_id = (request.headers.get("x-vbm-peer-id") or "").strip()
        await collab_hub.broadcast_session(
            session_id,
            {
                "type": "dag.sync",
                "session_id": session_id,
                "dag": res.dag.model_dump(mode="json"),
                "action": "withdraw",
                "root_const_name": res.root_const_name,
                "retired_block_ids": res.retired_block_ids,
                "retired_const_names": res.retired_const_names,
                "actor": _author_from_profile(profile, request.headers.get("x-vbm-client-id") or ""),
            },
            exclude_peer_id=sender_peer_id,
        )
        return res

    @app.post("/api/sessions/{session_id}/restore", response_model=RestoreResponse)
    async def restore(session_id: str, body: RestoreRequest, request: Request) -> RestoreResponse:
        _check_session(session_id)
        if not body.const_name and not body.block_id and not body.block_ids:
            raise HTTPException(status_code=422, detail="const_name, block_id, or block_ids is required")
        try:
            async with orchestrator._session_locks[session_id]:
                res = await asyncio.to_thread(
                    stores.restore,
                    session_id,
                    const_name=body.const_name,
                    block_id=body.block_id,
                    block_ids=body.block_ids,
                    include_dependents=body.include_dependents,
                )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="no withdrawn block matches") from exc
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        _tok, profile = await _resolve_gigalean_user(request)
        sender_peer_id = (request.headers.get("x-vbm-peer-id") or "").strip()
        await collab_hub.broadcast_session(
            session_id,
            {
                "type": "dag.sync",
                "session_id": session_id,
                "dag": res.dag.model_dump(mode="json"),
                "action": "restore",
                "root_const_name": res.root_const_name,
                "restored_block_ids": res.restored_block_ids,
                "restored_const_names": res.restored_const_names,
                "actor": _author_from_profile(profile, request.headers.get("x-vbm-client-id") or ""),
            },
            exclude_peer_id=sender_peer_id,
        )
        return res

    @app.delete("/api/sessions/{session_id}")
    async def delete_session(session_id: str) -> dict[str, bool]:
        _check_session(session_id)
        await asyncio.to_thread(stores.delete_session, session_id)
        orchestrator.forget_session(session_id)
        return {"ok": True}

    shares_dir = settings.data_dir / "shares"

    def _write_share(share_id: str, raw: bytes) -> None:
        shares_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = shares_dir / f".{share_id}.tmp"
        dest_path = shares_dir / f"{share_id}.json"
        tmp_path.write_bytes(raw)
        tmp_path.replace(dest_path)
        files = sorted(shares_dir.glob("*.json"), key=lambda p: p.stat().st_mtime)
        if len(files) > MAX_SHARES:
            for old_file in files[: len(files) - MAX_SHARES]:
                with suppress(OSError):
                    old_file.unlink()

    def _read_share(share_id: str) -> dict[str, Any] | None:
        dest_path = shares_dir / f"{share_id}.json"
        if not dest_path.is_file():
            return None
        return json.loads(dest_path.read_text(encoding="utf-8"))

    @app.post("/api/shares", response_model=ShareCreateResponse)
    async def create_share(req: ShareCreateRequest, request: Request) -> ShareCreateResponse:
        _rate_limit(request)
        share_id = secrets.token_hex(6)
        created_at_utc = datetime.now(timezone.utc).isoformat()
        snapshot = {
            "share_id": share_id,
            "created_at_utc": created_at_utc,
            "title": req.title,
            "sandbox_id": req.sandbox_id,
            "turns": req.turns,
            "dag": req.dag,
            "totals": req.totals,
        }
        raw = json.dumps(snapshot, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(raw) > MAX_SHARE_BYTES:
            raise HTTPException(status_code=413, detail="share snapshot exceeds 512 KiB limit")
        await asyncio.to_thread(_write_share, share_id, raw)
        return ShareCreateResponse(share_id=share_id, created_at_utc=created_at_utc)

    @app.get("/api/shares/{share_id}", response_model=ShareSnapshotResponse)
    async def get_share(share_id: str) -> ShareSnapshotResponse:
        if not SHARE_ID_RE.fullmatch(share_id):
            raise HTTPException(status_code=422, detail="invalid share_id")
        data = await asyncio.to_thread(_read_share, share_id)
        if data is None:
            raise HTTPException(status_code=404, detail="share snapshot not found")
        return ShareSnapshotResponse(**data)

    # ------------------------------------------------------------------ Headless v1 API & Streamable HTTP MCP
    def _public_base_url(request: Request) -> str:
        explicit = (os.environ.get("VBM_PUBLIC_BASE_URL") or "").strip().rstrip("/")
        if explicit:
            return explicit
        scheme = (request.headers.get("x-forwarded-proto") or request.url.scheme or "https").split(",")[0].strip()
        host = (request.headers.get("x-forwarded-host") or request.headers.get("host") or "").split(",")[0].strip()
        if host and not host.startswith("testserver"):
            return f"{scheme}://{host}"
        return "https://vbm.gigalean.org"

    async def _headless_health() -> HeadlessHealthResponse:
        h = await health()
        return HeadlessHealthResponse(
            ok=h.ok,
            api_version=VBM_API_VERSION,
            vbm_version=h.vbm_version,
            mcp_endpoint="/mcp/v1",
            well_known_mcp_url="/.well-known/mcp.json",
            openapi_url="/openapi.json",
            lean_ready=h.lean_ready,
            lean_starting=h.lean_starting,
            lean_commit=h.lean_commit,
            lean_toolchain=DEFAULT_LEAN_TOOLCHAIN,
            base_mods=h.base_mods,
            mathlib_loaded=h.mathlib_loaded,
            cslib_loaded=h.cslib_loaded,
            cslib_overlay_ready=h.cslib_overlay_ready,
            base_const_count=h.base_const_count,
            daemon_error=h.daemon_error,
            turbo_lean_available=h.turbo_lean_available,
            turbo_lean_version=h.turbo_lean_version,
            turbo_lean_bwrap=h.turbo_lean_bwrap,
            active_sessions=h.active_sessions,
            gigalean_snapshot_id=h.gigalean_snapshot_id,
            gigalean_offline=h.gigalean_offline,
        )

    @app.get("/api/v1/health", response_model=HeadlessHealthResponse, tags=["Headless v1"])
    async def v1_health() -> HeadlessHealthResponse:
        return await _headless_health()

    @app.post("/api/v1/verify", response_model=HeadlessVerifyResponse, tags=["Headless v1"])
    async def v1_verify(req: HeadlessVerifyRequest, request: Request) -> HeadlessVerifyResponse:
        _rate_limit(request)
        if req.admit and req.session_id:
            _admit_session(req.session_id)
        return await orchestrator.verify_headless(req)

    @app.post("/api/v1/audit", response_model=TurboLeanAuditResponse, tags=["Headless v1"])
    async def v1_audit(req: TurboLeanAuditRequest, request: Request) -> TurboLeanAuditResponse:
        _rate_limit(request)
        result = await run_turbo_lean_audit(
            req.lean_code,
            informal_statement=req.informal_statement,
            include_spec_card=req.include_spec_card,
            run_falsify=req.run_falsify,
            run_quarantine=req.run_quarantine,
            falsify_budget_ms=req.falsify_budget_ms,
        )
        return TurboLeanAuditResponse(**result)

    @app.post("/api/v1/t4/screen", response_model=T4ScreenResult, tags=["Headless v1"])
    async def v1_t4_screen(req: T4ScreenRequest, request: Request) -> T4ScreenResult:
        _rate_limit(request)
        return await asyncio.to_thread(screen_conjecture_t4, req)

    @app.get("/api/v1/sessions/{session_id}/dag", response_model=DagSnapshot, tags=["Headless v1"])
    async def v1_session_dag(session_id: str) -> DagSnapshot:
        _check_session(session_id)
        return await asyncio.to_thread(stores.get_dag, session_id)

    @app.post("/api/v1/sessions/{session_id}/withdraw", response_model=WithdrawResponse, tags=["Headless v1"])
    async def v1_session_withdraw(session_id: str, body: WithdrawRequest, request: Request) -> WithdrawResponse:
        _rate_limit(request)
        return await withdraw(session_id, body, request)

    @app.post("/api/v1/sessions/{session_id}/restore", response_model=RestoreResponse, tags=["Headless v1"])
    async def v1_session_restore(session_id: str, body: RestoreRequest, request: Request) -> RestoreResponse:
        _rate_limit(request)
        return await restore(session_id, body, request)

    @app.post(
        "/api/v1/sessions/{session_id}/probe-retired",
        response_model=ProbeRetiredResponse,
        tags=["Headless v1"],
    )
    async def v1_session_probe_retired(
        session_id: str,
        body: HeadlessProbeRetiredRequest,
        request: Request,
    ) -> ProbeRetiredResponse:
        _rate_limit(request)
        _check_session(session_id)
        return await probe_retired_block(
            session_id,
            body.const_name,
            verifier=verifier,
            lean_state=lean_state,
            stores=stores,
            max_timeout_s=min(15.0, settings.lean_rpc_timeout_s),
        )

    @app.get(
        "/api/v1/sessions/{session_id}/export-bundle",
        response_model=SessionExportBundleResponse,
        tags=["Headless v1"],
    )
    async def v1_export_session_bundle(
        session_id: str,
        title: str = Query("VBM Verified Proof Library", max_length=200),
    ) -> SessionExportBundleResponse:
        return await _build_export_bundle_for_session(session_id, title=title)

    @app.get("/.well-known/mcp.json", tags=["MCP"])
    async def well_known_mcp(request: Request) -> dict[str, Any]:
        return build_well_known_mcp(_public_base_url(request))

    async def _dispatch_mcp_tool(name: str, args: dict[str, Any]) -> dict[str, Any]:
        if name == "vbm_health":
            return (await _headless_health()).model_dump(mode="json")
        if name == "vbm_verify_lean":
            req_model = HeadlessVerifyRequest(**args)
            if req_model.admit and req_model.session_id:
                _admit_session(req_model.session_id)
            return (await orchestrator.verify_headless(req_model)).model_dump(mode="json")
        if name == "vbm_turbo_audit":
            req_model = TurboLeanAuditRequest(**args)
            result = await run_turbo_lean_audit(
                req_model.lean_code,
                informal_statement=req_model.informal_statement,
                include_spec_card=req_model.include_spec_card,
                run_falsify=req_model.run_falsify,
                run_quarantine=req_model.run_quarantine,
                falsify_budget_ms=req_model.falsify_budget_ms,
            )
            return TurboLeanAuditResponse(**result).model_dump(mode="json")
        if name == "vbm_t4_screen":
            req_model = T4ScreenRequest(**args)
            return (await asyncio.to_thread(screen_conjecture_t4, req_model)).model_dump(mode="json")
        if name == "vbm_dag_get":
            sid = stores.validate_session_id(str(args.get("session_id") or ""))
            return (await asyncio.to_thread(stores.get_dag, sid)).model_dump(mode="json")
        if name == "vbm_dag_withdraw":
            sid = stores.validate_session_id(str(args.get("session_id") or ""))
            const_name = args.get("const_name")
            block_id = args.get("block_id")
            if not const_name and not block_id:
                raise ValueError("const_name or block_id is required")
            async with orchestrator._session_locks[sid]:
                try:
                    res = await asyncio.to_thread(
                        stores.withdraw, sid, const_name=const_name, block_id=block_id
                    )
                except KeyError as exc:
                    raise ValueError("no active block matches") from exc
                discard = getattr(verifier, "discard_stale_workers", None) if verifier is not None else None
                if callable(discard) and res.retired_block_ids:
                    await asyncio.to_thread(discard, retired_block_ids=res.retired_block_ids)
            return res.model_dump(mode="json")
        if name == "vbm_dag_restore":
            sid = stores.validate_session_id(str(args.get("session_id") or ""))
            const_name = args.get("const_name")
            block_id = args.get("block_id")
            block_ids = list(args.get("block_ids") or [])
            include_dependents = bool(args.get("include_dependents", True))
            if not const_name and not block_id and not block_ids:
                raise ValueError("const_name, block_id, or block_ids is required")
            async with orchestrator._session_locks[sid]:
                try:
                    res = await asyncio.to_thread(
                        stores.restore,
                        sid,
                        const_name=const_name,
                        block_id=block_id,
                        block_ids=block_ids,
                        include_dependents=include_dependents,
                    )
                except KeyError as exc:
                    raise ValueError("no withdrawn block matches") from exc
            return res.model_dump(mode="json")
        if name == "vbm_probe_retired":
            sid = stores.validate_session_id(str(args.get("session_id") or ""))
            probe_req = HeadlessProbeRetiredRequest(const_name=str(args.get("const_name") or ""))
            res = await probe_retired_block(
                sid,
                probe_req.const_name,
                verifier=verifier,
                lean_state=lean_state,
                stores=stores,
                max_timeout_s=min(15.0, settings.lean_rpc_timeout_s),
            )
            return res.model_dump(mode="json")
        if name == "vbm_export_bundle":
            sid = stores.validate_session_id(str(args.get("session_id") or ""))
            title = str(args.get("title") or "VBM Verified Proof Library")[:200]
            return (await _build_export_bundle_for_session(sid, title=title)).model_dump(mode="json")
        if name == "vbm_gigalean_search":
            q = str(args.get("query") or "").strip()
            if not q:
                raise ValueError("query must not be empty")
            mode = str(args.get("mode") or "hybrid")
            if mode not in ("hybrid", "typesearch", "search", "papers"):
                raise ValueError("mode must be one of hybrid, typesearch, search, papers")
            limit = max(1, min(30, int(args.get("limit", 10))))
            domain = (str(args["domain"]).strip() or None) if args.get("domain") else None
            verified_only = bool(args.get("verified_only", False))
            res = await gigalean.search(q, mode=mode, domain=domain, verified_only=verified_only, limit=limit)
            return res.model_dump(mode="json")
        raise ValueError(f"Unknown tool: {name}")

    async def _read_mcp_resource(uri: str, base_url: str) -> tuple[str, str]:
        if uri == "vbm://well-known/mcp.json":
            return "application/json", json.dumps(build_well_known_mcp(base_url), indent=2)
        if uri == "vbm://api/v1/health":
            return "application/json", json.dumps((await _headless_health()).model_dump(mode="json"), indent=2)
        if uri == "vbm://wolfram/quickstart.wl":
            return "text/plain", WOLFRAM_QUICKSTART_WL
        raise KeyError(uri)

    @app.get("/mcp", tags=["MCP"])
    @app.get("/mcp/v1", tags=["MCP"])
    async def mcp_info(request: Request) -> Response:
        accept = (request.headers.get("accept") or "").lower()
        if "text/event-stream" in accept:
            return JSONResponse(
                status_code=405,
                content={"error": "Server-initiated SSE stream on GET /mcp/v1 is not offered; use POST /mcp/v1."},
                headers={"Allow": "GET, POST", "MCP-Protocol-Version": MCP_PROTOCOL_VERSION},
            )
        return JSONResponse(
            content=build_mcp_server_info(_public_base_url(request)),
            headers={"MCP-Protocol-Version": MCP_PROTOCOL_VERSION},
        )

    @app.post("/mcp", tags=["MCP"])
    @app.post("/mcp/v1", tags=["MCP"])
    async def mcp_rpc(request: Request) -> Response:
        _rate_limit(request)
        base_url = _public_base_url(request)
        negotiated = negotiate_mcp_protocol_version(request.headers.get("mcp-protocol-version"))
        try:
            raw_body = await request.body()
            payload = json.loads(raw_body.decode("utf-8"))
        except Exception:
            return JSONResponse(
                status_code=400,
                content={"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "Parse error: invalid JSON"}},
                headers={"MCP-Protocol-Version": negotiated},
            )

        async def _read_res(uri: str) -> tuple[str, str]:
            return await _read_mcp_resource(uri, base_url)

        if isinstance(payload, list):
            if not payload:
                return JSONResponse(
                    status_code=400,
                    content={"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid Request: empty batch"}},
                    headers={"MCP-Protocol-Version": negotiated},
                )
            if len(payload) > MAX_MCP_BATCH_SIZE:
                return JSONResponse(
                    status_code=400,
                    content={
                        "jsonrpc": "2.0",
                        "id": None,
                        "error": {"code": -32600, "message": f"Batch exceeds maximum size of {MAX_MCP_BATCH_SIZE}"},
                    },
                    headers={"MCP-Protocol-Version": negotiated},
                )
            replies: list[dict[str, Any]] = []
            for item in payload:
                rep = await handle_mcp_request(item, dispatch_tool=_dispatch_mcp_tool, read_resource=_read_res)
                if rep is not None:
                    replies.append(rep)
            if not replies:
                return Response(status_code=202, headers={"MCP-Protocol-Version": negotiated})
            return JSONResponse(content=replies, headers={"MCP-Protocol-Version": negotiated})

        reply = await handle_mcp_request(payload, dispatch_tool=_dispatch_mcp_tool, read_resource=_read_res)
        if reply is None:
            return Response(status_code=202, headers={"MCP-Protocol-Version": negotiated})
        if isinstance(reply.get("result"), dict) and isinstance(reply["result"].get("protocolVersion"), str):
            negotiated = reply["result"]["protocolVersion"]
        return JSONResponse(content=reply, headers={"MCP-Protocol-Version": negotiated})

    static_dir = DEMO_ROOT / "static"
    if static_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static-assets")
        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")
    return app


app = create_app()
