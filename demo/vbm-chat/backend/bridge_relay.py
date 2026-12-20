"""Outbound pairing relay for the VBM v8 x GigaLean Local CLI Bridge.

Allows visitors in any browser (including Safari on HTTPS) to pair their local
`vbm_local_bridge.py` CLI process with a single copy-paste command — with zero
self-signed certificates, zero macOS Keychain prompts, zero open loopback ports,
and zero manual token copying.

Security model:
- Browser requests a short-lived, single-use pair code (`XXXX-XXXX`, 10-min TTL)
  and receives a private 256-bit `browser_token` kept only in `sessionStorage`.
- Local CLI script connects *outbound* over trusted HTTPS to claim the code once
  and receives a separate 256-bit `worker_token`.
- All subsequent browser calls hit the exact same-origin relay endpoints
  (`/api/local-bridge/relay/{pair_id}/{health,v1/complete,v1/stream}`) with
  `X-VBM-Bridge-Token`, so tokens never leave the site origin and no CORS or
  mixed-content rules are triggered.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import hmac
import secrets
import time
from typing import Any

PAIR_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
PAIR_TTL_S = 600.0
WORKER_STALE_S = 45.0
SESSION_IDLE_TTL_S = 6 * 3600.0
MAX_SESSIONS = 500
MAX_PENDING_JOBS = 16
JOB_TIMEOUT_S = 240.0
VALID_MODELS = frozenset({"neon", "fable", "astra"})


def _generate_pair_code() -> str:
    chars = "".join(secrets.choice(PAIR_ALPHABET) for _ in range(8))
    return f"{chars[:4]}-{chars[4:]}"


def normalize_pair_code(raw: str) -> str:
    cleaned = "".join(ch for ch in (raw or "").upper() if ch.isalnum())
    if len(cleaned) == 8:
        return f"{cleaned[:4]}-{cleaned[4:]}"
    return cleaned


class BridgeRelayError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@dataclass
class RelayJob:
    job_id: str
    kind: str  # "complete" | "stream"
    payload: dict[str, Any]
    created_at: float = field(default_factory=time.monotonic)
    events: asyncio.Queue[dict[str, Any]] = field(default_factory=asyncio.Queue)
    done: bool = False
    cancelled: bool = False


@dataclass
class RelaySession:
    pair_id: str
    pair_code: str
    pair_code_expires_at: float
    browser_token: str
    worker_token: str = ""
    claimed: bool = False
    connected: bool = False
    disconnected: bool = False
    version: str = "1"
    models: dict[str, Any] = field(default_factory=dict)
    created_at: float = field(default_factory=time.monotonic)
    last_worker_seen: float = 0.0
    last_browser_seen: float = field(default_factory=time.monotonic)
    poll_waiters: int = 0
    pending_jobs: asyncio.Queue[RelayJob] = field(
        default_factory=lambda: asyncio.Queue(maxsize=MAX_PENDING_JOBS)
    )
    active_jobs: dict[str, RelayJob] = field(default_factory=dict)

    def is_worker_alive(self, now: float | None = None) -> bool:
        if not self.claimed or not self.connected or self.disconnected:
            return False
        if self.poll_waiters > 0:
            return True
        ts = time.monotonic() if now is None else now
        return (ts - self.last_worker_seen) < WORKER_STALE_S


class BridgeRelayHub:
    """In-memory outbound relay hub pairing browser tabs with local CLI bridges."""

    def __init__(self) -> None:
        self._sessions: dict[str, RelaySession] = {}
        self._by_code: dict[str, str] = {}  # normalized pair_code -> pair_id

    def _prune(self) -> None:
        now = time.monotonic()
        stale_ids: list[str] = []
        for pid, sess in self._sessions.items():
            if not sess.claimed and now > sess.pair_code_expires_at + 60.0:
                stale_ids.append(pid)
            elif sess.disconnected and (now - max(sess.last_worker_seen, sess.last_browser_seen)) > 300.0:
                stale_ids.append(pid)
            elif (now - max(sess.last_worker_seen, sess.last_browser_seen)) > SESSION_IDLE_TTL_S:
                stale_ids.append(pid)
        for pid in stale_ids:
            self._remove_session(pid)

        if len(self._sessions) >= MAX_SESSIONS:
            # Evict oldest sessions first
            ordered = sorted(
                self._sessions.values(),
                key=lambda s: max(s.last_worker_seen, s.last_browser_seen, s.created_at),
            )
            for sess in ordered[: max(1, len(self._sessions) - MAX_SESSIONS + 1)]:
                self._remove_session(sess.pair_id)

    def _remove_session(self, pair_id: str) -> None:
        sess = self._sessions.pop(pair_id, None)
        if not sess:
            return
        if sess.pair_code and self._by_code.get(sess.pair_code) == pair_id:
            self._by_code.pop(sess.pair_code, None)
        for job in list(sess.active_jobs.values()):
            job.cancelled = True
            if not job.done:
                job.done = True
                try:
                    job.events.put_nowait({"event": "error", "message": "Bridge session closed"})
                except asyncio.QueueFull:
                    pass
        sess.active_jobs.clear()

    def create_pairing(self) -> dict[str, Any]:
        self._prune()
        now = time.monotonic()
        pair_id = f"br_{secrets.token_hex(12)}"
        pair_code = _generate_pair_code()
        while pair_code in self._by_code:
            pair_code = _generate_pair_code()
        browser_token = f"vbm_br_{secrets.token_urlsafe(24)}"
        sess = RelaySession(
            pair_id=pair_id,
            pair_code=pair_code,
            pair_code_expires_at=now + PAIR_TTL_S,
            browser_token=browser_token,
            created_at=now,
            last_browser_seen=now,
        )
        self._sessions[pair_id] = sess
        self._by_code[pair_code] = pair_id
        return {
            "ok": True,
            "pair_id": pair_id,
            "pair_code": pair_code,
            "browser_token": browser_token,
            "expires_in_s": int(PAIR_TTL_S),
        }

    def claim_pairing(
        self,
        pair_code: str,
        *,
        version: str = "1",
        models: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        self._prune()
        code = normalize_pair_code(pair_code)
        pair_id = self._by_code.get(code)
        if not pair_id:
            raise BridgeRelayError(404, "Pairing code not found or already used. Open Local Bridge in your browser for a fresh code.")
        sess = self._sessions.get(pair_id)
        if not sess:
            self._by_code.pop(code, None)
            raise BridgeRelayError(404, "Pairing session not found")
        now = time.monotonic()
        if sess.claimed:
            self._by_code.pop(code, None)
            raise BridgeRelayError(409, "Pairing code has already been claimed")
        if now > sess.pair_code_expires_at:
            self._remove_session(pair_id)
            raise BridgeRelayError(410, "Pairing code expired. Open Local Bridge in your browser for a fresh code.")

        # Single-use: immediately consume the pair code.
        self._by_code.pop(code, None)
        sess.claimed = True
        sess.connected = True
        sess.disconnected = False
        sess.worker_token = f"vbm_wk_{secrets.token_urlsafe(24)}"
        sess.version = str(version or "1")[:32]
        sess.models = _sanitize_models(models)
        sess.last_worker_seen = now
        return {
            "ok": True,
            "pair_id": sess.pair_id,
            "worker_token": sess.worker_token,
        }

    def _require_browser(self, pair_id: str, browser_token: str) -> RelaySession:
        sess = self._sessions.get(pair_id)
        if not sess:
            raise BridgeRelayError(404, "Bridge pairing session not found or expired")
        supplied = (browser_token or "").strip()
        if not supplied or not hmac.compare_digest(supplied, sess.browser_token):
            raise BridgeRelayError(401, "Invalid or missing X-VBM-Bridge-Token")
        sess.last_browser_seen = time.monotonic()
        return sess

    def _require_worker(self, pair_id: str, worker_token: str) -> RelaySession:
        sess = self._sessions.get(pair_id)
        if not sess or not sess.claimed:
            raise BridgeRelayError(404, "Bridge worker session not found")
        supplied = (worker_token or "").strip()
        if not supplied or not hmac.compare_digest(supplied, sess.worker_token):
            raise BridgeRelayError(401, "Invalid or missing X-VBM-Worker-Token")
        sess.last_worker_seen = time.monotonic()
        return sess

    def get_pair_status(self, pair_id: str, browser_token: str) -> dict[str, Any]:
        sess = self._require_browser(pair_id, browser_token)
        now = time.monotonic()
        alive = sess.is_worker_alive(now)
        remaining = max(0, int(sess.pair_code_expires_at - now)) if not sess.claimed else 0
        return {
            "ok": True,
            "pair_id": sess.pair_id,
            "claimed": sess.claimed,
            "connected": alive,
            "version": sess.version,
            "models": sess.models if alive else {},
            "expires_in_s": remaining,
        }

    def get_health(self, pair_id: str, browser_token: str) -> dict[str, Any]:
        sess = self._require_browser(pair_id, browser_token)
        if not sess.is_worker_alive():
            raise BridgeRelayError(503, "Local CLI bridge is offline. Re-run the Local Bridge command in your terminal.")
        return {
            "ok": True,
            "version": sess.version,
            "mode": "relay",
            "models": sess.models,
        }

    def enqueue_job(
        self,
        pair_id: str,
        browser_token: str,
        *,
        kind: str,
        payload: dict[str, Any],
    ) -> tuple[RelaySession, RelayJob]:
        sess = self._require_browser(pair_id, browser_token)
        if not sess.is_worker_alive():
            raise BridgeRelayError(503, "Local CLI bridge is offline. Re-run the Local Bridge command in your terminal.")
        model = str(payload.get("model") or "").strip().lower()
        if model not in VALID_MODELS:
            raise BridgeRelayError(400, f"Unsupported model {model!r}; expected one of neon, fable, astra")
        messages = payload.get("messages")
        if not isinstance(messages, list) or not messages:
            raise BridgeRelayError(400, "messages must contain at least one message")
        job = RelayJob(
            job_id=f"job_{secrets.token_hex(8)}",
            kind=kind,
            payload={
                "model": model,
                "system_prompt": str(payload.get("system_prompt") or ""),
                "messages": messages,
                "model_override": payload.get("model_override"),
            },
        )
        try:
            sess.pending_jobs.put_nowait(job)
        except asyncio.QueueFull as exc:
            raise BridgeRelayError(429, "Local CLI bridge queue is full; wait for in-flight requests to finish") from exc
        sess.active_jobs[job.job_id] = job
        return sess, job

    def cancel_job(self, sess: RelaySession, job: RelayJob) -> None:
        job.cancelled = True
        job.done = True
        sess.active_jobs.pop(job.job_id, None)

    def finish_job(self, sess: RelaySession, job_id: str) -> None:
        sess.active_jobs.pop(job_id, None)

    async def poll_next_job(
        self,
        pair_id: str,
        worker_token: str,
        *,
        timeout_s: float = 25.0,
    ) -> dict[str, Any] | None:
        sess = self._require_worker(pair_id, worker_token)
        if sess.disconnected:
            raise BridgeRelayError(410, "Bridge session disconnected")
        sess.connected = True
        sess.poll_waiters += 1
        try:
            deadline = time.monotonic() + timeout_s
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return None
                try:
                    job = await asyncio.wait_for(sess.pending_jobs.get(), timeout=remaining)
                except asyncio.TimeoutError:
                    return None
                if job.cancelled or job.done:
                    continue
                return {
                    "ok": True,
                    "job_id": job.job_id,
                    "kind": job.kind,
                    **job.payload,
                }
        finally:
            sess.poll_waiters = max(0, sess.poll_waiters - 1)
            sess.last_worker_seen = time.monotonic()

    def push_job_event(
        self,
        pair_id: str,
        worker_token: str,
        job_id: str,
        event_data: dict[str, Any],
    ) -> bool:
        sess = self._require_worker(pair_id, worker_token)
        job = sess.active_jobs.get(job_id)
        if not job or job.cancelled:
            return False
        ev_type = str(event_data.get("event") or "").strip()
        if ev_type not in {"delta", "done", "error"}:
            raise BridgeRelayError(400, f"Invalid bridge event type {ev_type!r}")
        if ev_type in {"done", "error"}:
            job.done = True
        job.events.put_nowait(event_data)
        return True

    def disconnect_worker(self, pair_id: str, worker_token: str) -> None:
        sess = self._require_worker(pair_id, worker_token)
        sess.connected = False
        sess.disconnected = True
        for job in list(sess.active_jobs.values()):
            if not job.done:
                job.done = True
                try:
                    job.events.put_nowait({"event": "error", "message": "Local CLI bridge disconnected"})
                except asyncio.QueueFull:
                    pass

    def disconnect_browser(self, pair_id: str, browser_token: str) -> None:
        self._require_browser(pair_id, browser_token)
        self._remove_session(pair_id)


def _sanitize_models(raw: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    src = raw if isinstance(raw, dict) else {}
    for mid in ("neon", "fable", "astra"):
        meta = src.get(mid)
        if isinstance(meta, dict):
            out[mid] = {
                "ready": bool(meta.get("ready")),
                "model": str(meta.get("model") or mid)[:120],
                "label": str(meta.get("label") or mid)[:80],
            }
        else:
            out[mid] = {"ready": False, "model": mid, "label": mid}
    return out
