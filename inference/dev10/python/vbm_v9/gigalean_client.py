"""Track B standard live client for api.gigalean.org (v1.2.0 ASGI/immutable snapshots).

Provides thread-local HTTPS keep-alive RPCs over /mcp/v1 with:
  - X-Snapshot-Id tracking & fail-closed stale_snapshot handling
  - Server-Timing (db, total) telemetry capture
  - Batched exact resolution (gigalean_get_decls_batch, up to 256/RPC)
  - exclude_private=True filtering to eliminate private-lemma collisions
  - High-speed module pagination (gigalean_read_decls, max_decls=1000)
  - Strict offline/sealed mode (VBM_OFFLINE=1 or offline=True -> zero network)
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
import http.client
import json
import os
from pathlib import Path
import re
import ssl
import threading
import time
from typing import Any

from .cslib import serialize_lake_manifest
from .protocol import RELEASE_VERSION

DEFAULT_GIGALEAN_HOST = "api.gigalean.org"
DEFAULT_GIGALEAN_PORT = 443
DEFAULT_GIGALEAN_UA = f"vbm-v9-standard/{RELEASE_VERSION}"
MAX_BATCH_ITEMS = 256
MAX_TYPE_SEARCH_BATCH_QUERIES = 16


class GigaLeanError(RuntimeError):
    """Base error for GigaLean API transport or protocol failures."""


class GigaLeanOfflineError(GigaLeanError):
    """Raised when a remote GigaLean call is attempted in sealed/offline mode."""


class StaleSnapshotError(GigaLeanError):
    """Raised fail-closed when api.gigalean.org reports stale_snapshot."""


@dataclass(frozen=True)
class GigaLeanTiming:
    """Measured client wall time and server Server-Timing breakdown."""

    wall_ms: float
    server_db_ms: float | None = None
    server_total_ms: float | None = None
    snapshot_id: str | None = None
    ratelimit_remaining: int | None = None


@dataclass(frozen=True)
class GigaLeanHit:
    """One declaration hit returned by GigaLean search/retrieval RPCs."""

    name: str
    kind: str = ""
    repo: str = ""
    path: str = ""
    decl_id: str | None = None
    type_sig: str = ""
    source_header: str = ""
    is_private: bool = False
    head_sha: str | None = None
    is_mathlib_core: bool = False
    is_cslib_core: bool = False
    is_foundation_core: bool = False
    sorry_free: bool | None = None
    trust_level: str = ""


@dataclass(frozen=True)
class GigaLeanSearchResult:
    """Result envelope for gigalean_type_search."""

    query: str
    snapshot_id: str | None
    hits: tuple[GigaLeanHit, ...]
    timing: GigaLeanTiming
    decl_count: int | None = None
    repo_count: int | None = None
    prefer_cslib: bool | None = None


@dataclass(frozen=True)
class GigaLeanTypeSearchBatchResult:
    """Result envelope for gigalean_type_search_batch."""

    queries: tuple[str, ...]
    snapshot_id: str | None
    merged_hits: tuple[GigaLeanHit, ...]
    results: tuple[dict[str, Any], ...]
    timing: GigaLeanTiming
    prefer_cslib: bool | None = None


@dataclass(frozen=True)
class GigaLeanHybridSearchResult:
    """Result envelope for gigalean_hybrid_search."""

    query: str
    snapshot_id: str | None
    declarations: tuple[GigaLeanHit, ...]
    directly_callable: tuple[GigaLeanHit, ...]
    external_reference: tuple[GigaLeanHit, ...]
    modules: tuple[dict[str, Any], ...]
    papers: tuple[dict[str, Any], ...]
    timing: GigaLeanTiming
    prefer_cslib: bool | None = None
    mathlib_core_count: int = 0
    cslib_core_count: int = 0


@dataclass(frozen=True)
class GigaLeanSubgoalRetrieveResult:
    """Result envelope for gigalean_subgoal_retrieve."""

    snapshot_id: str | None
    generated_queries: tuple[str, ...]
    directly_callable: tuple[GigaLeanHit, ...]
    external_reference: tuple[GigaLeanHit, ...]
    merged_hits: tuple[GigaLeanHit, ...]
    timing: GigaLeanTiming
    prefer_cslib: bool | None = None
    mathlib_core_count: int = 0
    cslib_core_count: int = 0


@dataclass(frozen=True)
class GigaLeanBatchItem:
    """One resolved declaration returned by gigalean_get_decls_batch."""

    repo: str
    qualified_name: str
    found: bool
    decl_id: str | None = None
    kind: str = ""
    path: str = ""
    source_header: str = ""
    head_sha: str | None = None
    is_private: bool = False


@dataclass(frozen=True)
class GigaLeanBatchResult:
    """Result envelope for gigalean_get_decls_batch."""

    snapshot_id: str | None
    items: tuple[GigaLeanBatchItem, ...]
    timing: GigaLeanTiming


@dataclass(frozen=True)
class GigaLeanReadDeclsResult:
    """Result envelope for gigalean_read_decls."""

    repo: str
    path: str
    snapshot_id: str | None
    head_sha: str | None
    declarations: tuple[dict[str, Any], ...]
    truncated: bool
    next_cursor: str | None
    timing: GigaLeanTiming


@dataclass(frozen=True)
class GigaLeanHealth:
    """Result of GET /health."""

    ok: bool
    version: str
    engine: str
    snapshot_id: str | None
    timing: GigaLeanTiming


@dataclass
class GigaLeanStats:
    """Cumulative RPC telemetry counters for a client instance."""

    rpc_count: int = 0
    total_wall_ns: int = 0
    total_db_ms: float = 0.0
    last_snapshot_id: str | None = None
    cache_hits: int = 0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, timing: GigaLeanTiming) -> None:
        with self._lock:
            self.rpc_count += 1
            self.total_wall_ns += int(round(timing.wall_ms * 1e6))
            if timing.server_db_ms is not None:
                self.total_db_ms += timing.server_db_ms
            if timing.snapshot_id:
                self.last_snapshot_id = timing.snapshot_id

    def record_cache_hit(self) -> None:
        with self._lock:
            self.cache_hits += 1

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "rpc_count": self.rpc_count,
                "total_wall_ns": self.total_wall_ns,
                "total_db_ms": round(self.total_db_ms, 3),
                "last_snapshot_id": self.last_snapshot_id,
                "cache_hits": self.cache_hits,
            }


def _parse_server_timing(hdr: str | None) -> tuple[float | None, float | None]:
    if not hdr:
        return None, None
    db_ms: float | None = None
    total_ms: float | None = None
    for part in hdr.split(","):
        m = re.search(r"([A-Za-z0-9_-]+)\s*;\s*dur=([0-9.]+)", part)
        if not m:
            continue
        k, v = m.group(1), float(m.group(2))
        if k == "db":
            db_ms = v
        elif k == "total":
            total_ms = v
    return db_ms, total_ms


def _parse_opt_int(val: str | None) -> int | None:
    if not val:
        return None
    try:
        return int(val.strip())
    except ValueError:
        return None


class GigaLeanClient:
    """Persistent keep-alive client for live api.gigalean.org (Track B v1.2.0)."""

    def __init__(
        self,
        *,
        host: str = DEFAULT_GIGALEAN_HOST,
        port: int = DEFAULT_GIGALEAN_PORT,
        timeout_s: float = 30.0,
        user_agent: str = DEFAULT_GIGALEAN_UA,
        offline: bool | None = None,
        pinned_snapshot_id: str | None = None,
        prefer_cslib: bool | None = None,
        lake_manifest: str | Path | Mapping[str, Any] | None = None,
        domain: str | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout_s = timeout_s
        self.user_agent = user_agent
        env_offline = os.environ.get("VBM_OFFLINE", "").strip().lower() in ("1", "true", "yes")
        self.offline = env_offline if offline is None else bool(offline)
        self.pinned_snapshot_id = pinned_snapshot_id
        self.prefer_cslib: bool | None = prefer_cslib
        self.lake_manifest_json: str | None = (
            serialize_lake_manifest(lake_manifest) if lake_manifest is not None else None
        )
        self.domain: str | None = domain
        self.stats = GigaLeanStats()
        self._tls_ctx = ssl.create_default_context()
        self._local = threading.local()
        self._conns: list[http.client.HTTPSConnection] = []
        self._conns_lock = threading.Lock()

    def __enter__(self) -> GigaLeanClient:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        with self._conns_lock:
            for c in self._conns:
                try:
                    c.close()
                except Exception:
                    pass
            self._conns.clear()
        self._local.conn = None

    def _get_conn(self) -> http.client.HTTPSConnection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = http.client.HTTPSConnection(
                self.host, self.port, timeout=self.timeout_s, context=self._tls_ctx
            )
            self._local.conn = conn
            with self._conns_lock:
                self._conns.append(conn)
        return conn

    def _reset_thread_conn(self) -> None:
        conn = getattr(self._local, "conn", None)
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
            self._local.conn = None

    def _require_online(self, op: str) -> None:
        if self.offline:
            raise GigaLeanOfflineError(
                f"remote GigaLean call {op!r} blocked in sealed/offline mode"
            )

    def _http(
        self,
        method: str,
        path: str,
        *,
        body_obj: dict[str, Any] | None = None,
    ) -> tuple[int, dict[str, str], bytes, GigaLeanTiming]:
        self._require_online(f"{method} {path}")
        headers = {
            "User-Agent": self.user_agent,
            "Accept": "application/json, text/event-stream",
            "Connection": "keep-alive",
        }
        payload: bytes | None = None
        if body_obj is not None:
            headers["Content-Type"] = "application/json"
            payload = json.dumps(body_obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

        t0 = time.monotonic()
        for attempt in range(2):
            conn = self._get_conn()
            try:
                conn.request(method, path, body=payload, headers=headers)
                resp = conn.getresponse()
                raw = resp.read()
                status = resp.status
                hdrs = {k.lower(): v for k, v in resp.getheaders()}
                break
            except Exception as exc:
                self._reset_thread_conn()
                if attempt == 1:
                    raise GigaLeanError(f"HTTPS {method} {path} failed: {exc}") from exc
        wall_ms = (time.monotonic() - t0) * 1000.0
        db_ms, total_ms = _parse_server_timing(hdrs.get("server-timing"))
        timing = GigaLeanTiming(
            wall_ms=round(wall_ms, 2),
            server_db_ms=db_ms,
            server_total_ms=total_ms,
            snapshot_id=hdrs.get("x-snapshot-id"),
            ratelimit_remaining=_parse_opt_int(hdrs.get("x-ratelimit-remaining")),
        )
        self.stats.record(timing)
        return status, hdrs, raw, timing

    def _mcp(self, tool_name: str, arguments: dict[str, Any]) -> tuple[dict[str, Any], GigaLeanTiming]:
        rpc = {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        }
        status, _, raw, timing = self._http("POST", "/mcp/v1", body_obj=rpc)
        text = raw.decode("utf-8", errors="replace")
        if status != 200:
            raise GigaLeanError(f"MCP {tool_name} returned HTTP {status}: {text[:300]}")
        if text.lstrip().startswith("event:") and "data:" in text:
            for line in text.splitlines():
                if line.startswith("data:"):
                    text = line[5:].strip()
                    break
        envelope = json.loads(text)
        if "error" in envelope:
            raise GigaLeanError(f"MCP {tool_name} JSON-RPC error: {envelope['error']}")
        result = envelope.get("result", {})
        payload_obj: Any = None
        content = result.get("content", [])
        if content and isinstance(content, list) and isinstance(content[0], dict):
            raw_content = content[0].get("text", "")
            try:
                payload_obj = json.loads(raw_content)
            except json.JSONDecodeError:
                payload_obj = {"raw_text": raw_content}
        elif isinstance(result.get("structuredContent"), dict):
            payload_obj = result["structuredContent"]
        else:
            payload_obj = result

        if not isinstance(payload_obj, dict):
            payload_obj = {"value": payload_obj}

        err_val = payload_obj.get("error")
        if err_val == "stale_snapshot" or (
            isinstance(err_val, str) and "stale_snapshot" in err_val
        ):
            raise StaleSnapshotError(
                f"GigaLean snapshot mismatch (live={timing.snapshot_id}, "
                f"expected={arguments.get('snapshot_id')}): {err_val}"
            )
        if result.get("isError") or err_val:
            raise GigaLeanError(f"MCP {tool_name} tool error: {err_val or payload_obj}")
        return payload_obj, timing

    def health(self) -> GigaLeanHealth:
        status, _, raw, timing = self._http("GET", "/health")
        if status != 200:
            raise GigaLeanError(f"GET /health failed with HTTP {status}")
        body = json.loads(raw.decode("utf-8"))
        srv = body.get("server") or {}
        snap = timing.snapshot_id
        if self.pinned_snapshot_id is None and snap:
            self.pinned_snapshot_id = snap
        return GigaLeanHealth(
            ok=(body.get("status") == "ok"),
            version=str(srv.get("version", "")),
            engine=str(body.get("engine", "")),
            snapshot_id=snap,
            timing=timing,
        )

    @staticmethod
    def _parse_hits(
        raw_hits: Any,
        *,
        default_repo: str = "",
        exclude_private: bool = True,
    ) -> tuple[GigaLeanHit, ...]:
        if not isinstance(raw_hits, list):
            return ()
        hits: list[GigaLeanHit] = []
        for h in raw_hits:
            if not isinstance(h, dict):
                continue
            is_priv = bool(h.get("is_private", False))
            if exclude_private and is_priv:
                continue
            name = str(h.get("name") or h.get("qualified_name") or "")
            if not name:
                continue
            sorry_free_raw = h.get("sorry_free")
            sorry_free = bool(sorry_free_raw) if isinstance(sorry_free_raw, bool) else None
            is_mathlib = bool(h.get("is_mathlib_core", False))
            is_cslib = bool(h.get("is_cslib_core", False))
            is_foundation = bool(h.get("is_foundation_core", is_mathlib))
            hits.append(
                GigaLeanHit(
                    name=name,
                    kind=str(h.get("kind", "")),
                    repo=str(h.get("repo", default_repo)),
                    path=str(h.get("path", "")),
                    decl_id=(str(h["decl_id"]) if h.get("decl_id") else None),
                    type_sig=str(h.get("type_sig", "")),
                    source_header=str(h.get("source_header", "")),
                    is_private=is_priv,
                    head_sha=(str(h["head_sha"]) if h.get("head_sha") else None),
                    is_mathlib_core=is_mathlib,
                    is_cslib_core=is_cslib,
                    is_foundation_core=is_foundation,
                    sorry_free=sorry_free,
                    trust_level=str(h.get("trust_level", "")),
                )
            )
        return tuple(hits)

    def _resolve_cslib_wire_args(
        self,
        *,
        domain: str | None = None,
        prefer_cslib: bool | None = None,
        lake_manifest: str | Path | Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        extra: dict[str, Any] = {}
        eff_domain = domain if domain is not None else self.domain
        if eff_domain:
            extra["domain"] = eff_domain
        eff_prefer_cslib = prefer_cslib if prefer_cslib is not None else self.prefer_cslib
        if eff_prefer_cslib is not None:
            extra["prefer_cslib"] = bool(eff_prefer_cslib)
        eff_manifest = (
            serialize_lake_manifest(lake_manifest)
            if lake_manifest is not None
            else self.lake_manifest_json
        )
        if eff_manifest:
            extra["lake_manifest"] = eff_manifest
        return extra

    def type_search(
        self,
        query: str,
        *,
        repo: str | None = None,
        domain: str | None = None,
        kind: str | None = None,
        exclude_private: bool = True,
        prefer_mathlib: bool | None = None,
        prefer_cslib: bool | None = None,
        lake_manifest: str | Path | Mapping[str, Any] | None = None,
        sorry_free: bool | None = None,
        t0_only: bool | None = None,
        include_upstream: bool = False,
        include_compiled: bool | None = None,
        lean_version: str | None = None,
        commit_sha: str | None = None,
        limit: int = 12,
    ) -> GigaLeanSearchResult:
        args: dict[str, Any] = {
            "query": query,
            "exclude_private": bool(exclude_private),
            "include_upstream": bool(include_upstream),
            "limit": max(1, min(100, int(limit))),
        }
        if repo:
            args["repo"] = repo
        if kind:
            args["kind"] = kind
        if prefer_mathlib is not None:
            args["prefer_mathlib"] = bool(prefer_mathlib)
        if sorry_free is not None:
            args["sorry_free"] = bool(sorry_free)
        if t0_only is not None:
            args["t0_only"] = bool(t0_only)
        if include_compiled is not None:
            args["include_compiled"] = bool(include_compiled)
        if lean_version:
            args["lean_version"] = lean_version
        if commit_sha:
            args["commit_sha"] = commit_sha
        args.update(
            self._resolve_cslib_wire_args(
                domain=domain,
                prefer_cslib=prefer_cslib,
                lake_manifest=lake_manifest,
            )
        )

        data, timing = self._mcp("gigalean_type_search", args)
        snap = data.get("snapshot_id") or timing.snapshot_id
        if self.pinned_snapshot_id is None and snap:
            self.pinned_snapshot_id = snap
        raw_hits = data.get("hits") or data.get("results") or []
        hits = self._parse_hits(
            raw_hits, default_repo=repo or "", exclude_private=exclude_private
        )
        idx_stats = data.get("index_stats") or {}
        resp_prefer_cslib = (
            bool(data["prefer_cslib"]) if isinstance(data.get("prefer_cslib"), bool) else None
        )
        return GigaLeanSearchResult(
            query=query,
            snapshot_id=snap,
            hits=hits,
            timing=timing,
            decl_count=idx_stats.get("decl_count"),
            repo_count=idx_stats.get("repo_count"),
            prefer_cslib=resp_prefer_cslib,
        )

    def type_search_batch(
        self,
        queries: Sequence[str],
        *,
        repo: str | None = None,
        domain: str | None = None,
        kind: str | None = None,
        exclude_private: bool = True,
        prefer_mathlib: bool = True,
        prefer_cslib: bool | None = None,
        lake_manifest: str | Path | Mapping[str, Any] | None = None,
        sorry_free: bool = True,
        t0_only: bool = False,
        lean_version: str | None = None,
        commit_sha: str | None = None,
        snapshot_id: str | None = None,
        include_upstream: bool = False,
        include_compiled: bool = True,
        deduplicate: bool = True,
        limit_per_query: int = 6,
        merged_limit: int = 12,
    ) -> GigaLeanTypeSearchBatchResult:
        """Run batched type/conclusion/name search in a single snapshot-pinned MCP RPC."""
        clean_queries = [str(q).strip() for q in queries if str(q).strip()]
        if not clean_queries:
            return GigaLeanTypeSearchBatchResult(
                queries=(),
                snapshot_id=snapshot_id or self.pinned_snapshot_id,
                merged_hits=(),
                results=(),
                timing=GigaLeanTiming(wall_ms=0.0, server_db_ms=0.0, server_total_ms=0.0),
                prefer_cslib=prefer_cslib if prefer_cslib is not None else self.prefer_cslib,
            )
        if len(clean_queries) > MAX_TYPE_SEARCH_BATCH_QUERIES:
            raise ValueError(
                f"type_search_batch supports at most {MAX_TYPE_SEARCH_BATCH_QUERIES} queries"
            )
        args: dict[str, Any] = {
            "queries": clean_queries,
            "exclude_private": bool(exclude_private),
            "prefer_mathlib": bool(prefer_mathlib),
            "sorry_free": bool(sorry_free),
            "t0_only": bool(t0_only),
            "include_upstream": bool(include_upstream),
            "include_compiled": bool(include_compiled),
            "deduplicate": bool(deduplicate),
            "limit_per_query": max(1, min(50, int(limit_per_query))),
            "merged_limit": max(1, min(100, int(merged_limit))),
        }
        if repo:
            args["repo"] = repo
        if kind:
            args["kind"] = kind
        if lean_version:
            args["lean_version"] = lean_version
        if commit_sha:
            args["commit_sha"] = commit_sha
        eff_snap = snapshot_id if snapshot_id is not None else self.pinned_snapshot_id
        if eff_snap:
            args["snapshot_id"] = eff_snap
        args.update(
            self._resolve_cslib_wire_args(
                domain=domain,
                prefer_cslib=prefer_cslib,
                lake_manifest=lake_manifest,
            )
        )

        data, timing = self._mcp("gigalean_type_search_batch", args)
        snap = data.get("snapshot_id") or timing.snapshot_id
        if self.pinned_snapshot_id is None and snap:
            self.pinned_snapshot_id = snap
        merged = self._parse_hits(
            data.get("merged_hits") or [],
            default_repo=repo or "",
            exclude_private=exclude_private,
        )
        raw_per_q = data.get("results") or []
        per_q_list: list[dict[str, Any]] = []
        for r in raw_per_q:
            if not isinstance(r, dict):
                continue
            if exclude_private and isinstance(r.get("hits"), list):
                filtered_hits = [
                    h
                    for h in r["hits"]
                    if not (isinstance(h, dict) and bool(h.get("is_private", False)))
                ]
                per_q_list.append({**r, "hits": filtered_hits})
            else:
                per_q_list.append(dict(r))
        per_q = tuple(per_q_list)
        resp_prefer_cslib = (
            bool(data["prefer_cslib"]) if isinstance(data.get("prefer_cslib"), bool) else None
        )
        return GigaLeanTypeSearchBatchResult(
            queries=tuple(clean_queries),
            snapshot_id=snap,
            merged_hits=merged,
            results=per_q,
            timing=timing,
            prefer_cslib=resp_prefer_cslib,
        )

    def hybrid_search(
        self,
        query: str,
        *,
        domain: str | None = None,
        repo: str | None = None,
        verified_only: bool = False,
        prefer_mathlib: bool = True,
        prefer_cslib: bool | None = None,
        lake_manifest: str | Path | Mapping[str, Any] | None = None,
        exclude_private: bool = True,
        sorry_free: bool = True,
        t0_only: bool = False,
        lean_version: str | None = None,
        commit_sha: str | None = None,
        snapshot_id: str | None = None,
        include_upstream: bool = False,
        limit: int = 12,
        paper_limit: int = 6,
    ) -> GigaLeanHybridSearchResult:
        """Run Stage-1 hybrid retrieval partitioned into directly_callable vs external_reference."""
        args: dict[str, Any] = {
            "query": query,
            "verified_only": bool(verified_only),
            "prefer_mathlib": bool(prefer_mathlib),
            "exclude_private": bool(exclude_private),
            "sorry_free": bool(sorry_free),
            "t0_only": bool(t0_only),
            "include_upstream": bool(include_upstream),
            "limit": max(1, min(100, int(limit))),
            "paper_limit": max(1, min(50, int(paper_limit))),
        }
        if repo:
            args["repo"] = repo
        if lean_version:
            args["lean_version"] = lean_version
        if commit_sha:
            args["commit_sha"] = commit_sha
        eff_snap = snapshot_id if snapshot_id is not None else self.pinned_snapshot_id
        if eff_snap:
            args["snapshot_id"] = eff_snap
        args.update(
            self._resolve_cslib_wire_args(
                domain=domain,
                prefer_cslib=prefer_cslib,
                lake_manifest=lake_manifest,
            )
        )

        data, timing = self._mcp("gigalean_hybrid_search", args)
        snap = data.get("snapshot_id") or timing.snapshot_id
        if self.pinned_snapshot_id is None and snap:
            self.pinned_snapshot_id = snap
        decls = self._parse_hits(
            data.get("declarations") or [],
            default_repo=repo or "",
            exclude_private=exclude_private,
        )
        direct = self._parse_hits(
            data.get("directly_callable") or [],
            default_repo=repo or "",
            exclude_private=exclude_private,
        )
        external = self._parse_hits(
            data.get("external_reference") or [],
            default_repo=repo or "",
            exclude_private=exclude_private,
        )
        modules = tuple(m for m in (data.get("modules") or []) if isinstance(m, dict))
        papers = tuple(p for p in (data.get("papers") or []) if isinstance(p, dict))
        resp_prefer_cslib = (
            bool(data["prefer_cslib"]) if isinstance(data.get("prefer_cslib"), bool) else None
        )
        return GigaLeanHybridSearchResult(
            query=query,
            snapshot_id=snap,
            declarations=decls,
            directly_callable=direct,
            external_reference=external,
            modules=modules,
            papers=papers,
            timing=timing,
            prefer_cslib=resp_prefer_cslib,
            mathlib_core_count=int(data.get("mathlib_core_count") or 0),
            cslib_core_count=int(data.get("cslib_core_count") or 0),
        )

    def subgoal_retrieve(
        self,
        *,
        goal_statement: str = "",
        diagnostic: str = "",
        failed_code: str = "",
        queries: Sequence[str] | None = None,
        max_queries: int = 4,
        repo: str | None = None,
        domain: str | None = None,
        kind: str | None = None,
        prefer_mathlib: bool = True,
        prefer_cslib: bool | None = None,
        lake_manifest: str | Path | Mapping[str, Any] | None = None,
        exclude_private: bool = True,
        sorry_free: bool = True,
        t0_only: bool = False,
        lean_version: str | None = None,
        commit_sha: str | None = None,
        snapshot_id: str | None = None,
        include_upstream: bool = False,
        limit_per_query: int = 4,
        merged_limit: int = 8,
    ) -> GigaLeanSubgoalRetrieveResult:
        """Run single-RTT v10 P1 mid-proof subgoal retrieval with CSLib & manifest support."""
        args: dict[str, Any] = {
            "goal_statement": goal_statement,
            "diagnostic": diagnostic,
            "failed_code": failed_code,
            "max_queries": max(1, min(MAX_TYPE_SEARCH_BATCH_QUERIES, int(max_queries))),
            "prefer_mathlib": bool(prefer_mathlib),
            "exclude_private": bool(exclude_private),
            "sorry_free": bool(sorry_free),
            "t0_only": bool(t0_only),
            "include_upstream": bool(include_upstream),
            "limit_per_query": max(1, min(50, int(limit_per_query))),
            "merged_limit": max(1, min(100, int(merged_limit))),
        }
        if queries:
            clean_q = [str(q).strip() for q in queries if str(q).strip()]
            if clean_q:
                args["queries"] = clean_q[:MAX_TYPE_SEARCH_BATCH_QUERIES]
        if repo:
            args["repo"] = repo
        if kind:
            args["kind"] = kind
        if lean_version:
            args["lean_version"] = lean_version
        if commit_sha:
            args["commit_sha"] = commit_sha
        eff_snap = snapshot_id if snapshot_id is not None else self.pinned_snapshot_id
        if eff_snap:
            args["snapshot_id"] = eff_snap
        args.update(
            self._resolve_cslib_wire_args(
                domain=domain,
                prefer_cslib=prefer_cslib,
                lake_manifest=lake_manifest,
            )
        )

        data, timing = self._mcp("gigalean_subgoal_retrieve", args)
        snap = data.get("snapshot_id") or timing.snapshot_id
        if self.pinned_snapshot_id is None and snap:
            self.pinned_snapshot_id = snap
        direct = self._parse_hits(
            data.get("directly_callable") or [],
            default_repo=repo or "",
            exclude_private=exclude_private,
        )
        external = self._parse_hits(
            data.get("external_reference") or [],
            default_repo=repo or "",
            exclude_private=exclude_private,
        )
        merged = self._parse_hits(
            data.get("merged_hits") or [],
            default_repo=repo or "",
            exclude_private=exclude_private,
        )
        gen_q = tuple(str(q) for q in (data.get("generated_queries") or []) if q)
        resp_prefer_cslib = (
            bool(data["prefer_cslib"]) if isinstance(data.get("prefer_cslib"), bool) else None
        )
        return GigaLeanSubgoalRetrieveResult(
            snapshot_id=snap,
            generated_queries=gen_q,
            directly_callable=direct,
            external_reference=external,
            merged_hits=merged,
            timing=timing,
            prefer_cslib=resp_prefer_cslib,
            mathlib_core_count=int(data.get("mathlib_core_count") or 0),
            cslib_core_count=int(data.get("cslib_core_count") or 0),
        )

    def get_decl(self, decl_id: str) -> tuple[dict[str, Any], GigaLeanTiming]:
        return self._mcp("gigalean_get_decl", {"decl_id": decl_id})

    def get_decls_batch(
        self,
        items: Sequence[tuple[str, str]],
        *,
        snapshot_id: str | None = None,
        exclude_private: bool = True,
    ) -> GigaLeanBatchResult:
        """Resolve up to 256 (repo, qualified_name) pairs in one snapshot-pinned RPC."""
        if not items:
            return GigaLeanBatchResult(
                snapshot_id=snapshot_id or self.pinned_snapshot_id,
                items=(),
                timing=GigaLeanTiming(wall_ms=0.0, server_db_ms=0.0, server_total_ms=0.0),
            )
        if len(items) > MAX_BATCH_ITEMS:
            raise ValueError(f"get_decls_batch supports at most {MAX_BATCH_ITEMS} items")
        args: dict[str, Any] = {
            "exclude_private": bool(exclude_private),
            "items": [{"repo": r, "qualified_name": qn} for r, qn in items],
        }
        eff_snap = snapshot_id if snapshot_id is not None else self.pinned_snapshot_id
        if eff_snap:
            args["snapshot_id"] = eff_snap

        data, timing = self._mcp("gigalean_get_decls_batch", args)
        snap = data.get("snapshot_id") or timing.snapshot_id
        if self.pinned_snapshot_id is None and snap:
            self.pinned_snapshot_id = snap
        raw_items = data.get("results") or data.get("items") or []
        parsed: list[GigaLeanBatchItem] = []
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            decl = (
                entry.get("declaration")
                if isinstance(entry.get("declaration"), dict)
                else (entry.get("decl") if isinstance(entry.get("decl"), dict) else entry)
            )
            found = bool(
                entry.get("found") is True
                or decl.get("source_header")
                or decl.get("decl_id")
            )
            parsed.append(
                GigaLeanBatchItem(
                    repo=str(entry.get("repo") or decl.get("repo") or ""),
                    qualified_name=str(
                        entry.get("qualified_name") or decl.get("name") or ""
                    ),
                    found=found,
                    decl_id=(str(decl["decl_id"]) if decl.get("decl_id") else None),
                    kind=str(decl.get("kind", "")),
                    path=str(decl.get("path", "")),
                    source_header=str(decl.get("source_header", "")),
                    head_sha=(str(decl["head_sha"]) if decl.get("head_sha") else None),
                    is_private=bool(decl.get("is_private", False)),
                )
            )
        return GigaLeanBatchResult(snapshot_id=snap, items=tuple(parsed), timing=timing)

    def read_decls(
        self,
        repo: str,
        path: str,
        *,
        max_decls: int = 1000,
        cursor: str | None = None,
        after_id: int | None = None,
    ) -> GigaLeanReadDeclsResult:
        args: dict[str, Any] = {
            "repo": repo,
            "path": path,
            "max_decls": max(1, min(1000, int(max_decls))),
        }
        if cursor is not None:
            args["cursor"] = cursor
        if after_id is not None:
            args["after_id"] = int(after_id)
        data, timing = self._mcp("gigalean_read_decls", args)
        snap = data.get("snapshot_id") or timing.snapshot_id
        if self.pinned_snapshot_id is None and snap:
            self.pinned_snapshot_id = snap
        decls = tuple(d for d in (data.get("declarations") or []) if isinstance(d, dict))
        return GigaLeanReadDeclsResult(
            repo=repo,
            path=path,
            snapshot_id=snap,
            head_sha=(str(data["head_sha"]) if data.get("head_sha") else None),
            declarations=decls,
            truncated=bool(data.get("truncated", False)),
            next_cursor=(str(data["next_cursor"]) if data.get("next_cursor") else None),
            timing=timing,
        )

    def search_modules(
        self, query: str, *, repo: str | None = None, limit: int = 10
    ) -> tuple[dict[str, Any], GigaLeanTiming]:
        args: dict[str, Any] = {"query": query, "limit": max(1, min(50, int(limit)))}
        if repo:
            args["repo"] = repo
        return self._mcp("gigalean_search", args)
