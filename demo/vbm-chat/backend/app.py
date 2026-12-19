"""FastAPI application: REST + SSE for the VBM / GigaLean split-screen chat."""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
import json
import logging
import os
import re
import secrets
import time
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware
from vbm_v8.protocol import LEAN_COMMIT

from . import DEMO_ROOT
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
    HealthResponse,
    ProbeRetiredRequest,
    ProbeRetiredResponse,
    SHARE_ID_RE,
    SandboxRunRequest,
    SandboxScenario,
    ShareCreateRequest,
    ShareCreateResponse,
    ShareSnapshotResponse,
    StarterPrompt,
    VerifyClaimRequest,
    VerifyClaimResponse,
    WhatIfRequest,
    WhatIfResponse,
    WithdrawRequest,
    WithdrawResponse,
    ChatDetail,
    ChatSummary,
    ChatUpdateRequest,
    ChatUpsertRequest,
    ProjectCreateRequest,
    ProjectSummary,
    ProjectUpdateRequest,
    WorkspaceClaimResponse,
)
from .autoresearch import AutopilotEngine, build_topological_lean_bundle, list_challenges
from .job_runner import JobRunner
from .job_store import JobStore
from .orchestrator import ChatOrchestrator, LeanState, VerifierProtocol
from .workspace_store import WorkspaceStore
from .t4_screener import screen_conjecture_t4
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
    llm = llm or LlmRouter(settings)
    stores = stores or SessionStoreManager(settings)
    job_store = JobStore(settings.data_dir / "autoresearch_jobs.db")
    workspace_store = WorkspaceStore(settings.data_dir / "workspace.db")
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

    app = FastAPI(title="VBM + GigaLean Chat", version="0.1.0", lifespan=lifespan)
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
            "X-Gemini-Api-Key",
            "X-Anthropic-Api-Key",
            "X-OpenAI-Api-Key",
            "X-GigaLean-Key",
            "X-Vbm-Client-Id",
        ],
    )
    app.state.settings = settings
    app.state.orchestrator = orchestrator
    app.state.autopilot = autopilot
    app.state.job_store = job_store
    app.state.job_runner = job_runner
    app.state.workspace_store = workspace_store
    app.state.stores = stores
    app.state.lean_state = lean_state

    def _check_session(session_id: str) -> str:
        try:
            return stores.validate_session_id(session_id)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    def _rate_limit(request: Request) -> None:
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
        base_mods = list(settings.base_mods)
        base_consts = 0
        err = lean_state.error
        if verifier is not None and lean_state.ready:
            try:
                h = await asyncio.wait_for(asyncio.to_thread(verifier.health), timeout=5.0)
                mathlib = bool(h.get("mathlib_loaded", mathlib))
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
            base_const_count=base_consts,
            daemon_error=err,
            models=llm.model_status(),
            gigalean_snapshot_id=gigalean.snapshot_id,
            gigalean_offline=settings.gigalean_offline,
            active_sessions=stores.active_session_count(),
            use_global_cache=settings.use_global_cache,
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
            'exec python3 "${DEST}" --allow-origin "${ORIGIN}" "$@"',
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

    @app.get("/api/sandbox/scenarios", response_model=list[SandboxScenario])
    async def sandbox_scenarios() -> list[SandboxScenario]:
        return list_scenarios()

    @app.post("/api/sandbox/run")
    async def sandbox_run(req: SandboxRunRequest, request: Request) -> StreamingResponse:
        _rate_limit(request)
        _check_session(req.session_id)
        _admit_session(req.session_id)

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
                    yield _sse(name, payload)
                    nxt = asyncio.ensure_future(agen.__anext__())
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
            return await run_what_if_surgery(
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

    # ------------------------------------------------------------------ Projects & Chat History
    client_id_re = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
    chat_id_re = re.compile(r"^[A-Za-z0-9_-]{6,64}$")

    async def _resolve_workspace_scope(request: Request) -> tuple[str, str]:
        _tok, profile = await _resolve_gigalean_user(request)
        if profile is not None:
            return f"gl:{profile.handle}", profile.handle
        cid = (request.headers.get("x-vbm-client-id") or "").strip()
        if cid and client_id_re.fullmatch(cid):
            return f"guest:{cid}", ""
        raise HTTPException(
            status_code=400, detail="Missing X-Vbm-Client-Id header or GigaLean sign-in."
        )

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
        scope_key, _owner = await _resolve_workspace_scope(request)
        rows = await asyncio.to_thread(workspace_store.list_projects, scope_key)
        return [await asyncio.to_thread(_hydrate_project, r) for r in rows]

    @app.post("/api/projects", response_model=ProjectSummary)
    async def create_project(req: ProjectCreateRequest, request: Request) -> ProjectSummary:
        _rate_limit(request)
        scope_key, owner_handle = await _resolve_workspace_scope(request)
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
        return await asyncio.to_thread(_hydrate_project, raw)

    @app.patch("/api/projects/{project_id}", response_model=ProjectSummary)
    async def update_project(
        project_id: str, req: ProjectUpdateRequest, request: Request
    ) -> ProjectSummary:
        scope_key, _owner = await _resolve_workspace_scope(request)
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
        return await asyncio.to_thread(_hydrate_project, raw)

    @app.delete("/api/projects/{project_id}")
    async def delete_project(
        project_id: str,
        request: Request,
        delete_chats: bool = Query(False),
    ) -> dict[str, Any]:
        scope_key, _owner = await _resolve_workspace_scope(request)
        deleted, orphaned = await asyncio.to_thread(
            workspace_store.delete_project, project_id, scope_key, delete_chats=delete_chats
        )
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Unknown project: {project_id}")
        for sid in orphaned:
            with suppress(Exception):
                await asyncio.to_thread(stores.delete_session, sid)
        return {"ok": True, "deleted": True}

    @app.get("/api/chats", response_model=list[ChatSummary])
    async def list_chats(
        request: Request,
        project_id: str | None = Query(None),
        unassigned: bool = Query(False),
        q: str = Query(""),
        limit: int = Query(100, ge=1, le=200),
    ) -> list[ChatSummary]:
        scope_key, _owner = await _resolve_workspace_scope(request)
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
        scope_key, _owner = await _resolve_workspace_scope(request)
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
        scope_key, owner_handle = await _resolve_workspace_scope(request)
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
        return ChatSummary.model_validate(raw)

    @app.patch("/api/chats/{chat_id}", response_model=ChatSummary)
    async def update_chat(
        chat_id: str, req: ChatUpdateRequest, request: Request
    ) -> ChatSummary:
        scope_key, _owner = await _resolve_workspace_scope(request)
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
        return ChatSummary.model_validate(raw)

    @app.delete("/api/chats/{chat_id}")
    async def delete_chat(chat_id: str, request: Request) -> dict[str, Any]:
        scope_key, _owner = await _resolve_workspace_scope(request)
        deleted, orphaned = await asyncio.to_thread(
            workspace_store.delete_chat, chat_id, scope_key
        )
        if not deleted:
            raise HTTPException(status_code=404, detail=f"Unknown chat: {chat_id}")
        if orphaned:
            with suppress(Exception):
                await asyncio.to_thread(stores.delete_session, orphaned)
        return {"ok": True, "deleted": True}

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
        try:
            sub_resp = await gigalean.submit_proof(
                title=body.title,
                author=body.author,
                lean_code=lean_bundle,
                affiliation=body.affiliation,
                domain=body.domain,
                notes=notes,
                license_name=body.license,
                auth_token=gl_token,
                handle=profile.handle if profile else None,
            )
        except GigaLeanOffline as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except GigaLeanBridgeError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc

        sub = sub_resp.get("submission") if isinstance(sub_resp.get("submission"), dict) else {}
        warnings: list[str] = []
        vbm_block_id = ""
        vbm_receipt: dict[str, Any] | None = None
        if body.register_vbm_block:
            gl_key = (request.headers.get("x-gigalean-key") or os.environ.get("GIGALEAN_API_KEY") or "").strip() or None
            top_node = active_nodes[-1]
            try:
                vbm_resp = await gigalean.register_vbm_block(
                    statement_title=body.title,
                    lean_statement=top_node.pretty_type or top_node.statement or top_node.const_name,
                    dependencies=[],
                    block_id=f"vbm-{dag.scope_sha256[:16]}" if dag.scope_sha256 else "",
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

        async def gen() -> AsyncIterator[str]:
            agen = orchestrator.stream_turn(req, keys)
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
        return await orchestrator.verify_single_claim(req, _api_keys(request))

    @app.get("/api/sessions/{session_id}/dag", response_model=DagSnapshot)
    async def session_dag(session_id: str) -> DagSnapshot:
        _check_session(session_id)
        return await asyncio.to_thread(stores.get_dag, session_id)

    @app.post("/api/sessions/{session_id}/withdraw", response_model=WithdrawResponse)
    async def withdraw(session_id: str, body: WithdrawRequest) -> WithdrawResponse:
        _check_session(session_id)
        if not body.const_name and not body.block_id:
            raise HTTPException(status_code=422, detail="const_name or block_id is required")
        try:
            return await asyncio.to_thread(
                stores.withdraw, session_id, const_name=body.const_name, block_id=body.block_id
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="no active block matches") from exc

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

    static_dir = DEMO_ROOT / "static"
    if static_dir.is_dir():
        app.mount("/static", StaticFiles(directory=str(static_dir)), name="static-assets")
        app.mount("/", StaticFiles(directory=str(static_dir), html=True), name="static")
    return app


app = create_app()
