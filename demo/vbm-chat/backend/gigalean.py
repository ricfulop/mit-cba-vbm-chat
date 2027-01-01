"""Async, strictly read-only bridge to api.gigalean.org.

The only network verbs used are ``GET`` on the public ``/api/v1`` read endpoints
plus stateless ``POST /api/v1/typesearch/batch`` and ``POST /api/v1/audit-lean``.
This module never registers VBM blocks and never submits proofs.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Mapping
import hashlib
import re
import time
from typing import Any

import httpx

from vbm_v9.cslib import is_cslib_core_repo, source_hints_cslib
from vbm_v9.v10 import extract_missing_lemma_queries

from .config import Settings
from .models import (
    GigaLeanHit,
    GigaLeanPaper,
    GigaLeanProfile,
    GigaLeanSearchResponse,
    GigaLeanStats,
    StaticAuditResult,
)

USER_AGENT = "vbm-chat-demo/0.1 (read-only)"
MAX_LIMIT = 50
MAX_QUERY_CHARS = 400
MAX_AUDIT_CHARS = 200_000
MAX_SEARCH_CACHE_ENTRIES = 512
SEARCH_MODES = frozenset({"hybrid", "search", "typesearch", "papers"})

_TIER_TO_TRUST: dict[str, str] = {
    "mit-cba": "verified_core",
    "core-foundation": "verified_core",
    "formalized-papers": "curated",
    "conjectures-blueprints": "curated",
    "systems-hardware-physics": "curated",
    "ai-provers": "curated",
    "cross-assistant": "curated",
    "community-discovered": "community",
}
_TRUST_RANK = {"verified_core": 0, "curated": 1, "community": 2}
_DB_DUR_RE = re.compile(r"db;dur=([0-9.]+)")


class GigaLeanBridgeError(RuntimeError):
    """Transport or protocol failure talking to api.gigalean.org."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class GigaLeanOffline(GigaLeanBridgeError):
    """Raised internally when ``VBM_OFFLINE`` forbids network access."""


def trust_for_tier(tier: str, explicit: str = "") -> str:
    """Map an upstream ``tier`` to a ``trust_level`` when upstream omits one."""
    if explicit:
        return explicit
    return _TIER_TO_TRUST.get(tier, "")


def safe_url(value: Any) -> str:
    """Only ``http(s)`` URLs may reach the UI; everything else becomes ``""``."""
    if isinstance(value, str) and (value.startswith("https://") or value.startswith("http://")):
        return value
    return ""


def _opt_bool(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _str(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _int_or_none(value: Any) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) else 0


def parse_db_ms(server_timing: str | None) -> float | None:
    if not server_timing:
        return None
    m = _DB_DUR_RE.search(server_timing)
    return float(m.group(1)) if m else None


def hit_from_decl(raw: Mapping[str, Any], *, source: str) -> GigaLeanHit | None:
    """Declaration-level hit (``/typesearch``)."""
    name = _str(raw.get("name"))
    if not name or raw.get("is_private") is True:
        return None
    tier = _str(raw.get("tier"))
    return GigaLeanHit(
        name=name,
        kind=_str(raw.get("kind")),
        repo=_str(raw.get("repo")),
        path=_str(raw.get("path")),
        module=_str(raw.get("module")),
        domain=_str(raw.get("domain")),
        tier=tier,
        trust_level=trust_for_tier(tier, _str(raw.get("trust_level"))),
        type_sig=_str(raw.get("type_sig")),
        source_header=_str(raw.get("source_header")),
        conclusion=_str(raw.get("conclusion")),
        sorry_free=_opt_bool(raw.get("sorry_free")),
        sorry_scan_scope=_str(raw.get("sorry_scan_scope")),
        transitive_status=_str(raw.get("transitive_status")) or "unknown",
        head_sha=raw.get("head_sha") if isinstance(raw.get("head_sha"), str) else None,
        lean_toolchain=raw.get("lean_toolchain") if isinstance(raw.get("lean_toolchain"), str) else None,
        url=safe_url(raw.get("url")),
        source=source,
        decl_id=raw.get("decl_id") if isinstance(raw.get("decl_id"), str) else None,
        line=_int_or_none(raw.get("line")),
    )


def hit_from_module(raw: Mapping[str, Any], *, source: str) -> GigaLeanHit | None:
    """Module/file-level hit (``/search``): there is no declaration name."""
    module = _str(raw.get("module"))
    path = _str(raw.get("path"))
    name = module or path
    if not name:
        return None
    tier = _str(raw.get("tier"))
    return GigaLeanHit(
        name=name,
        kind="module",
        repo=_str(raw.get("repo")),
        path=path,
        module=module,
        domain=_str(raw.get("domain")),
        tier=tier,
        trust_level=trust_for_tier(tier, _str(raw.get("trust_level"))),
        sorry_free=_opt_bool(raw.get("sorry_free")),
        sorry_scan_scope=_str(raw.get("sorry_scan_scope")),
        transitive_status=_str(raw.get("transitive_status")) or "unknown",
        head_sha=raw.get("head_sha") if isinstance(raw.get("head_sha"), str) else None,
        lean_toolchain=raw.get("lean_toolchain") if isinstance(raw.get("lean_toolchain"), str) else None,
        url=safe_url(raw.get("blob_url")) or safe_url(raw.get("url")),
        source=source,
    )


def profile_from_raw(raw: Mapping[str, Any]) -> GigaLeanProfile | None:
    handle = _str(raw.get("handle")).strip().lstrip("@").lower()
    if not handle:
        return None
    repos = raw.get("repositories") if isinstance(raw.get("repositories"), list) else []
    papers = raw.get("papers") if isinstance(raw.get("papers"), list) else []
    stats = raw.get("stats") if isinstance(raw.get("stats"), Mapping) else {}
    top_raw = raw.get("top_repos") if isinstance(raw.get("top_repos"), list) else []
    top_repos: list[str] = []
    for item in top_raw:
        if isinstance(item, str) and item.strip():
            top_repos.append(item.strip())
        elif isinstance(item, Mapping):
            nm = _str(item.get("repo")) or _str(item.get("name"))
            if nm.strip():
                top_repos.append(nm.strip())
        if len(top_repos) >= 6:
            break
    if not top_repos:
        for item in repos[:6]:
            if isinstance(item, Mapping):
                nm = _str(item.get("repo")) or _str(item.get("name"))
                if nm.strip():
                    top_repos.append(nm.strip())
    repo_count = _int(stats.get("repo_count")) or _int(stats.get("repos")) or len(repos)
    paper_count = _int(stats.get("paper_count")) or _int(stats.get("papers")) or len(papers)
    return GigaLeanProfile(
        handle=handle,
        display_name=_str(raw.get("display_name")),
        affiliation=_str(raw.get("affiliation")),
        bio=_str(raw.get("bio")),
        avatar_url=safe_url(raw.get("avatar_url")),
        profile_url=safe_url(raw.get("profile_url")) or f"https://gigalean.org/@{handle}",
        verified_level=_str(raw.get("verified_level")),
        claimed=raw.get("claimed") is True,
        entity_type=_str(raw.get("entity_type")) or "researcher",
        repo_count=repo_count,
        paper_count=paper_count,
        top_repos=top_repos,
    )


def paper_from_raw(raw: Mapping[str, Any]) -> GigaLeanPaper | None:
    paper_id = _str(raw.get("paper_id"))
    title = _str(raw.get("title")) or _str(raw.get("subarea")) or paper_id
    if not title:
        return None
    authors = raw.get("authors")
    if isinstance(authors, list):
        authors = ", ".join(str(a) for a in authors[:6])
    return GigaLeanPaper(
        title=title,
        paper_id=paper_id,
        domain=_str(raw.get("primary_domain")) or _str(raw.get("domain")),
        repo=_str(raw.get("repo")),
        path=_str(raw.get("path")),
        url=safe_url(raw.get("url")),
        authors=authors if isinstance(authors, str) else "",
    )


def is_mathlib_hit(hit: GigaLeanHit) -> bool:
    """True when a GigaLean hit originates from Mathlib 4 / Lean core (directly callable when Mathlib is loaded)."""
    repo = (hit.repo or "").strip().lower()
    if repo in (
        "leanprover-community/mathlib4",
        "mathlib4",
        "leanprover/lean4",
        "leanprover-community/batteries",
        "leanprover-community/aesop",
        "leanprover-community/quote4",
        "leanprover-community/importgraph",
        "leanprover-community/proofwidgets4",
    ):
        return True
    if repo.endswith(("/mathlib4", "/lean4", "/batteries", "/aesop", "/qq", "/importgraph", "/proofwidgets4")):
        return True
    return False


def is_cslib_hit(hit: GigaLeanHit) -> bool:
    """True when a GigaLean hit originates from ``leanprover/cslib``."""
    return is_cslib_core_repo(hit.repo)


def partition_hits(hits: Sequence[GigaLeanHit]) -> tuple[list[GigaLeanHit], list[GigaLeanHit]]:
    """Split declaration hits into (directly_usable_mathlib_hits, external_reference_hits)."""
    mathlib_hits: list[GigaLeanHit] = []
    external_hits: list[GigaLeanHit] = []
    for h in hits:
        if h.kind == "module":
            continue
        if is_mathlib_hit(h):
            mathlib_hits.append(h)
        else:
            external_hits.append(h)
    return mathlib_hits, external_hits


def _hit_sort_key(
    item: tuple[int, GigaLeanHit],
    *,
    prefer_mathlib: bool = False,
    prefer_cslib: bool | None = None,
) -> tuple[int, int, int, int, int]:
    idx, hit = item
    cslib_rank = 0 if (prefer_cslib is True and is_cslib_hit(hit)) else 1
    mathlib_rank = 0 if (prefer_mathlib and is_mathlib_hit(hit)) else 1
    strong_trust = 0 if hit.trust_level in ("verified_core", "curated") else 1
    sorry_free = 0 if hit.sorry_free is True else 1
    return (cslib_rank, mathlib_rank, strong_trust, sorry_free, idx)


def merge_hits(
    groups: list[list[GigaLeanHit]],
    limit: int,
    *,
    prefer_mathlib: bool = False,
    prefer_cslib: bool | None = None,
) -> list[GigaLeanHit]:
    """Deduplicate by ``(repo, path, name)`` and prioritize CSLib / Mathlib / trusted / sorry-free hits."""
    seen: set[tuple[str, str, str]] = set()
    flat: list[GigaLeanHit] = []
    for group in groups:
        for hit in group:
            key = (hit.repo, hit.path, hit.name)
            if key in seen:
                continue
            seen.add(key)
            flat.append(hit)
    ranked = sorted(
        enumerate(flat),
        key=lambda it: _hit_sort_key(it, prefer_mathlib=prefer_mathlib, prefer_cslib=prefer_cslib),
    )
    return [h for _, h in ranked[:limit]]


class GigaLeanBridge:
    """Read-only GigaLean client (shared ``httpx.AsyncClient`` with keep-alive)."""

    def __init__(self, settings: Settings, *, client: httpx.AsyncClient | None = None) -> None:
        self.settings = settings
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=f"https://{settings.gigalean_host}",
            timeout=httpx.Timeout(settings.gigalean_timeout_s, connect=min(10.0, settings.gigalean_timeout_s)),
            limits=httpx.Limits(max_connections=100, max_keepalive_connections=40, keepalive_expiry=30.0),
            headers={"User-Agent": USER_AGENT, "Accept": "application/json"},
            follow_redirects=False,
        )
        self._stats: GigaLeanStats | None = None
        self._stats_at: float = 0.0
        self._stats_lock = asyncio.Lock()
        self._search_cache: OrderedDict[tuple[str, str, str, bool, bool, bool | None, int], tuple[float, GigaLeanSearchResponse]] = OrderedDict()
        self._search_inflight: dict[tuple[str, str, str, bool, bool, bool | None, int], asyncio.Future[GigaLeanSearchResponse]] = {}
        self._auth_cache: OrderedDict[str, tuple[float, tuple[GigaLeanProfile, bool, bool]]] = OrderedDict()
        self._last_snapshot: str | None = None
        self._consecutive_failures: int = 0
        self._circuit_open_until: float = 0.0
        self._circuit_threshold: int = 3
        self._circuit_cooldown_s: float = 20.0

    # ------------------------------------------------------------------ basics
    @property
    def circuit_open(self) -> bool:
        return (
            self._consecutive_failures >= self._circuit_threshold
            and time.monotonic() < self._circuit_open_until
        )

    def _record_success(self) -> None:
        self._consecutive_failures = 0
        self._circuit_open_until = 0.0

    def _record_failure(self) -> None:
        self._consecutive_failures += 1
        if self._consecutive_failures >= self._circuit_threshold:
            self._circuit_open_until = time.monotonic() + self._circuit_cooldown_s
    @property
    def offline(self) -> bool:
        return self.settings.gigalean_offline

    @property
    def snapshot_id(self) -> str | None:
        """Last snapshot id seen on any response (no network call)."""
        return self._last_snapshot

    @property
    def corpus_decl_label(self) -> str:
        """Dynamic declaration-count label from the latest fetched stats."""
        s = self._stats
        if s is not None and s.decl_count >= 1_000_000:
            return f"{s.decl_count / 1e6:.1f}M declarations"
        if s is not None and s.decl_count > 0:
            return f"{s.decl_count:,} declarations"
        return "live corpus"

    async def close(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    def _url(self, path: str) -> str:
        return f"https://{self.settings.gigalean_host}{path}"

    async def _get(self, path: str, params: Mapping[str, Any]) -> tuple[Any, httpx.Headers]:
        if self.offline:
            raise GigaLeanOffline("GigaLean access is disabled (VBM_OFFLINE=1)")
        clean = {k: (str(v).lower() if isinstance(v, bool) else v) for k, v in params.items() if v is not None}
        try:
            resp = await self._client.get(self._url(path), params=clean)
        except httpx.HTTPError as exc:
            raise GigaLeanBridgeError(f"GigaLean request failed: {type(exc).__name__}") from exc
        if resp.status_code != 200:
            raise GigaLeanBridgeError(f"GigaLean HTTP {resp.status_code} for {path}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise GigaLeanBridgeError(f"GigaLean returned non-JSON for {path}") from exc
        snap = resp.headers.get("x-snapshot-id")
        if snap:
            self._last_snapshot = snap
        return data, resp.headers

    # ------------------------------------------------------------------- stats
    async def get_stats(self, force: bool = False) -> GigaLeanStats:
        if self.offline:
            raise GigaLeanOffline("GigaLean access is disabled (VBM_OFFLINE=1)")
        async with self._stats_lock:
            now = time.monotonic()
            cached = self._stats
            if (
                not force
                and cached is not None
                and (now - self._stats_at) < self.settings.stats_ttl_s
            ):
                return cached.model_copy(update={"cached": True, "stale": False})
            try:
                (main, _), (ts, _) = await asyncio.gather(
                    self._get("/api/v1/stats", {}),
                    self._get("/api/v1/typesearch/stats", {}),
                )
            except GigaLeanBridgeError:
                if cached is not None:
                    return cached.model_copy(update={"cached": True, "stale": True})
                raise
            fresh = self._merge_stats(main, ts)
            self._stats = fresh
            self._stats_at = now
            return fresh.model_copy()

    @staticmethod
    def _merge_stats(main: Any, ts: Any) -> GigaLeanStats:
        main = main if isinstance(main, Mapping) else {}
        ts = ts if isinstance(ts, Mapping) else {}
        trust_counts: dict[str, dict[str, int]] = {}
        raw_trust = main.get("trust_level_counts")
        if isinstance(raw_trust, Mapping):
            for level, vals in raw_trust.items():
                if isinstance(vals, Mapping):
                    trust_counts[str(level)] = {str(k): _int(v) for k, v in vals.items()}
        snapshot = ts.get("snapshot_id") or main.get("snapshot_id")
        return GigaLeanStats(
            decl_count=_int(ts.get("decl_count")),
            repo_count=_int(ts.get("repo_count")) or _int(main.get("lean4_repositories")),
            formal_files=_int(main.get("grand_total_formal_files")),
            lean4_files=_int(main.get("lean4_total_files")),
            formalized_papers=_int(main.get("total_formalized_papers")),
            domain_count=_int(main.get("domain_count")),
            snapshot_id=snapshot if isinstance(snapshot, str) else None,
            checked_at_utc=main.get("checked_at_utc") if isinstance(main.get("checked_at_utc"), str) else None,
            trust_level_counts=trust_counts,
            cached=False,
            stale=False,
        )

    # ------------------------------------------------------------------ search
    async def search(
        self,
        query: str,
        *,
        mode: str = "hybrid",
        domain: str | None = None,
        verified_only: bool = False,
        prefer_mathlib: bool = True,
        prefer_cslib: bool | None = None,
        limit: int = 10,
    ) -> GigaLeanSearchResponse:
        mode = mode if mode in SEARCH_MODES else "hybrid"
        q = " ".join((query or "").split())[:MAX_QUERY_CHARS]
        limit = max(1, min(MAX_LIMIT, int(limit)))
        t0 = time.perf_counter()
        resp = GigaLeanSearchResponse(query=q, mode=mode)
        if not q:
            return resp
        if self.offline:
            resp.error = "GigaLean offline (VBM_OFFLINE=1)"
            return resp
        if self.circuit_open:
            resp.error = "GigaLean circuit breaker open (transient upstream error)"
            return resp
        dom = domain.strip() if domain and domain.strip() else None
        cache_ttl = self.settings.search_cache_ttl_s
        cache_key = (q, mode, dom or "", bool(verified_only), bool(prefer_mathlib), prefer_cslib, limit)
        inflight_fut: asyncio.Future[GigaLeanSearchResponse] | None = None

        if cache_ttl > 0:
            cached_entry = self._search_cache.get(cache_key)
            if cached_entry is not None:
                cached_at, cached_resp = cached_entry
                if (time.monotonic() - cached_at) < cache_ttl:
                    self._search_cache.move_to_end(cache_key)
                    return cached_resp.model_copy(update={"elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2)})
                self._search_cache.pop(cache_key, None)

            existing = self._search_inflight.get(cache_key)
            if existing is not None:
                shared = await asyncio.shield(existing)
                return shared.model_copy(update={"elapsed_ms": round((time.perf_counter() - t0) * 1000.0, 2)})

            inflight_fut = asyncio.get_running_loop().create_future()
            inflight_fut.add_done_callback(lambda f: f.exception() if not f.cancelled() else None)
            self._search_inflight[cache_key] = inflight_fut

        try:
            # Fast path for hybrid mode: single-RTT POST /api/v1/search/hybrid
            if mode == "hybrid":
                try:
                    h_payload: dict[str, Any] = {
                        "query": q,
                        "domain": dom,
                        "verified_only": bool(verified_only),
                        "prefer_mathlib": bool(prefer_mathlib),
                        "exclude_private": True,
                        "include_upstream": True,
                        "limit": limit,
                        "paper_limit": min(limit, 10),
                    }
                    if prefer_cslib is not None:
                        h_payload["prefer_cslib"] = bool(prefer_cslib)
                    h_resp = await self._client.post(
                        self._url("/api/v1/search/hybrid"),
                        json=h_payload,
                    )
                    if h_resp.status_code == 200:
                        h_data = h_resp.json()
                        if (
                            isinstance(h_data, Mapping)
                            and h_data.get("ok") is True
                            and isinstance(h_data.get("declarations"), list)
                        ):
                            snap = h_resp.headers.get("x-snapshot-id") or h_data.get("snapshot_id")
                            if isinstance(snap, str) and snap:
                                resp.snapshot_id = snap
                                self._last_snapshot = snap
                            db = parse_db_ms(h_resp.headers.get("server-timing"))
                            if db is None and isinstance(h_data.get("db_ms"), (int, float)):
                                db = float(h_data["db_ms"])
                            resp.server_db_ms = db
                            decl_hits = [
                                h
                                for h in (
                                    hit_from_decl(x, source="typesearch")
                                    for x in (h_data.get("declarations") or [])
                                    if isinstance(x, Mapping)
                                )
                                if h
                            ]
                            mod_hits = [
                                h
                                for h in (
                                    hit_from_module(x, source="search")
                                    for x in (h_data.get("modules") or [])
                                    if isinstance(x, Mapping)
                                )
                                if h
                            ]
                            h_groups = [decl_hits, mod_hits]
                            if verified_only:
                                for g in h_groups:
                                    g[:] = [h for h in g if h.trust_level == "verified_core" or h.sorry_free is True]
                            eff_prefer_cslib = (
                                prefer_cslib
                                if prefer_cslib is not None
                                else (h_data.get("prefer_cslib") if isinstance(h_data.get("prefer_cslib"), bool) else None)
                            )
                            resp.hits = merge_hits(
                                h_groups, limit, prefer_mathlib=prefer_mathlib, prefer_cslib=eff_prefer_cslib
                            )
                            resp.papers = [
                                p
                                for p in (
                                    paper_from_raw(x)
                                    for x in (h_data.get("papers") or [])
                                    if isinstance(x, Mapping)
                                )
                                if p
                            ][: min(limit, 10)]
                            self._record_success()
                            resp.elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                            if cache_ttl > 0:
                                self._search_cache[cache_key] = (time.monotonic(), resp.model_copy())
                                self._search_cache.move_to_end(cache_key)
                                while len(self._search_cache) > MAX_SEARCH_CACHE_ENTRIES:
                                    self._search_cache.popitem(last=False)
                            if inflight_fut is not None and not inflight_fut.done():
                                inflight_fut.set_result(resp)
                            return resp
                except Exception:
                    pass

            jobs: dict[str, Any] = {}
            if mode in ("hybrid", "typesearch"):
                jobs["typesearch"] = self._get(
                    "/api/v1/typesearch",
                    {
                        "q": q,
                        "limit": limit,
                        "exclude_private": True,
                        "prefer_mathlib": True if prefer_mathlib else None,
                        "prefer_cslib": prefer_cslib,
                        "include_upstream": True,
                        "domain": dom,
                    },
                )
            if mode in ("hybrid", "search"):
                jobs["search"] = self._get(
                    "/api/v1/search",
                    {
                        "q": q,
                        "limit": limit,
                        "exclude_flagged": True,
                        "verified_only": True if verified_only else None,
                        "domain": dom,
                    },
                )
            if mode in ("hybrid", "papers"):
                jobs["papers"] = self._get(
                    "/api/v1/papers", {"q": q, "limit": min(limit, 10), "domain": dom}
                )

            names = list(jobs)
            results = await asyncio.gather(*jobs.values(), return_exceptions=True)
            groups: list[list[GigaLeanHit]] = []
            papers: list[GigaLeanPaper] = []
            errors: list[str] = []
            db_ms: list[float] = []
            server_prefer_cslib: bool | None = None
            for name, res in zip(names, results, strict=True):
                if isinstance(res, BaseException):
                    errors.append(f"{name}: {res}")
                    continue
                data, headers = res
                snap = headers.get("x-snapshot-id")
                if snap and not resp.snapshot_id:
                    resp.snapshot_id = snap
                db = parse_db_ms(headers.get("server-timing"))
                if db is not None:
                    db_ms.append(db)
                if not isinstance(data, Mapping):
                    continue
                if name == "typesearch":
                    if isinstance(data.get("prefer_cslib"), bool):
                        server_prefer_cslib = data["prefer_cslib"]
                    groups.append(
                        [h for h in (hit_from_decl(x, source="typesearch") for x in data.get("hits", []) or []
                                     if isinstance(x, Mapping)) if h]
                    )
                elif name == "search":
                    groups.append(
                        [h for h in (hit_from_module(x, source="search") for x in data.get("results", []) or []
                                     if isinstance(x, Mapping)) if h]
                    )
                elif name == "papers":
                    papers = [p for p in (paper_from_raw(x) for x in data.get("papers", []) or []
                                          if isinstance(x, Mapping)) if p]
                if not resp.snapshot_id and isinstance(data.get("snapshot_id"), str):
                    resp.snapshot_id = data["snapshot_id"]

            if verified_only:
                for g in groups:
                    g[:] = [h for h in g if h.trust_level == "verified_core" or h.sorry_free is True]
            eff_prefer_cslib = prefer_cslib if prefer_cslib is not None else server_prefer_cslib
            resp.hits = merge_hits(groups, limit, prefer_mathlib=prefer_mathlib, prefer_cslib=eff_prefer_cslib)
            resp.papers = papers[: min(limit, 10)]
            resp.server_db_ms = max(db_ms) if db_ms else None
            if errors and not resp.hits and not resp.papers:
                resp.error = "; ".join(errors)[:400]
                self._record_failure()
            else:
                self._record_success()
            resp.elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

            if cache_ttl > 0 and resp.error is None:
                self._search_cache[cache_key] = (time.monotonic(), resp.model_copy())
                self._search_cache.move_to_end(cache_key)
                while len(self._search_cache) > MAX_SEARCH_CACHE_ENTRIES:
                    self._search_cache.popitem(last=False)

            if inflight_fut is not None and not inflight_fut.done():
                inflight_fut.set_result(resp)
            return resp
        except BaseException as exc:
            if inflight_fut is not None and not inflight_fut.done():
                if isinstance(exc, asyncio.CancelledError):
                    inflight_fut.cancel()
                else:
                    inflight_fut.set_exception(exc)
            raise
        finally:
            if inflight_fut is not None:
                self._search_inflight.pop(cache_key, None)

    async def search_types_batch(
        self,
        queries: Sequence[str],
        *,
        domain: str | None = None,
        prefer_mathlib: bool = True,
        prefer_cslib: bool | None = None,
        limit_per_query: int = 6,
        merged_limit: int = 12,
    ) -> GigaLeanSearchResponse:
        """Single-RTT batched Type Search for planner-directed queries with GET fallback."""
        clean = [" ".join((q or "").split())[:MAX_QUERY_CHARS] for q in queries]
        clean = [q for q in clean if q][:16]
        t0 = time.perf_counter()
        resp = GigaLeanSearchResponse(query=" | ".join(clean), mode="typesearch")
        if not clean:
            return resp
        if self.offline:
            resp.error = "GigaLean offline (VBM_OFFLINE=1)"
            return resp
        if self.circuit_open:
            resp.error = "GigaLean circuit breaker open (transient upstream error)"
            return resp
        dom = domain.strip() if domain and domain.strip() else None
        try:
            b_payload: dict[str, Any] = {
                "queries": clean,
                "domain": dom,
                "prefer_mathlib": bool(prefer_mathlib),
                "exclude_private": True,
                "include_upstream": False,
                "limit_per_query": max(1, min(25, int(limit_per_query))),
                "merged_limit": max(1, min(MAX_LIMIT, int(merged_limit))),
            }
            if prefer_cslib is not None:
                b_payload["prefer_cslib"] = bool(prefer_cslib)
            r = await self._client.post(
                self._url("/api/v1/typesearch/batch"),
                json=b_payload,
            )
            if r.status_code == 200:
                data = r.json()
                if isinstance(data, Mapping) and isinstance(data.get("merged_hits"), list):
                    snap = r.headers.get("x-snapshot-id") or data.get("snapshot_id")
                    if isinstance(snap, str) and snap:
                        resp.snapshot_id = snap
                        self._last_snapshot = snap
                    db = parse_db_ms(r.headers.get("server-timing"))
                    if db is None and isinstance(data.get("db_ms"), (int, float)):
                        db = float(data["db_ms"])
                    resp.server_db_ms = db
                    parsed = [
                        h
                        for h in (
                            hit_from_decl(x, source="typesearch")
                            for x in data["merged_hits"]
                            if isinstance(x, Mapping)
                        )
                        if h
                    ]
                    eff_prefer_cslib = (
                        prefer_cslib
                        if prefer_cslib is not None
                        else (data.get("prefer_cslib") if isinstance(data.get("prefer_cslib"), bool) else None)
                    )
                    resp.hits = merge_hits(
                        [parsed], merged_limit, prefer_mathlib=prefer_mathlib, prefer_cslib=eff_prefer_cslib
                    )
                    self._record_success()
                    resp.elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
                    return resp
        except Exception:
            pass

        results = await asyncio.gather(
            *(
                self.search(
                    q,
                    mode="typesearch",
                    domain=dom,
                    prefer_mathlib=prefer_mathlib,
                    prefer_cslib=prefer_cslib,
                    limit=limit_per_query,
                )
                for q in clean
            ),
            return_exceptions=True,
        )
        groups: list[list[GigaLeanHit]] = []
        for item in results:
            if isinstance(item, GigaLeanSearchResponse):
                if item.hits:
                    groups.append(item.hits)
                if item.snapshot_id and not resp.snapshot_id:
                    resp.snapshot_id = item.snapshot_id
                if item.server_db_ms is not None:
                    resp.server_db_ms = max(resp.server_db_ms or 0.0, item.server_db_ms)
                if item.error and not resp.error:
                    resp.error = item.error
        eff_fallback_cslib = (
            prefer_cslib
            if prefer_cslib is not None
            else (True if any(g and is_cslib_hit(g[0]) for g in groups) else None)
        )
        resp.hits = merge_hits(groups, merged_limit, prefer_mathlib=prefer_mathlib, prefer_cslib=eff_fallback_cslib)
        if resp.hits:
            resp.error = None
        resp.elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return resp

    async def retrieve_subgoal_lemmas(
        self,
        goal_statement: str,
        diagnostic: str,
        *,
        failed_code: str = "",
        max_queries: int = 4,
        limit: int = 6,
        prefer_mathlib: bool = True,
        prefer_cslib: bool | None = None,
    ) -> list[GigaLeanHit]:
        """P1: Mid-proof subgoal-triggered GigaLean retrieval for missing public lemmas.

        Uses single-RTT ``POST /api/v1/subgoal-retrieve`` (falling back to
        ``POST /api/v1/typesearch/batch`` and parallel ``GET /api/v1/typesearch``).
        """
        if self.offline or self.circuit_open:
            return []
        eff_cslib = prefer_cslib
        if eff_cslib is None and source_hints_cslib(goal_statement, diagnostic, failed_code):
            eff_cslib = True
        queries = extract_missing_lemma_queries(
            goal_statement=goal_statement,
            stuck_subgoal=diagnostic,
            failed_scripts=[failed_code] if failed_code else (),
            max_queries=max_queries,
            prefer_cslib=eff_cslib,
        )

        # Fast path 1: server-side Stage 3 P1 endpoint (combines server + client query extractors)
        try:
            s_payload: dict[str, Any] = {
                "goal_statement": goal_statement,
                "diagnostic": diagnostic,
                "failed_code": failed_code,
                "queries": queries[:16] if queries else None,
                "max_queries": max(1, min(16, int(max_queries))),
                "prefer_mathlib": bool(prefer_mathlib),
                "exclude_private": True,
                "sorry_free": True,
                "include_upstream": False,
                "limit_per_query": 4,
                "merged_limit": max(1, min(MAX_LIMIT, int(limit))),
            }
            if eff_cslib is not None:
                s_payload["prefer_cslib"] = bool(eff_cslib)
            s_resp = await self._client.post(
                self._url("/api/v1/subgoal-retrieve"),
                json=s_payload,
            )
            if s_resp.status_code == 200:
                s_data = s_resp.json()
                if isinstance(s_data, Mapping) and isinstance(s_data.get("merged_hits"), list):
                    snap = s_resp.headers.get("x-snapshot-id") or s_data.get("snapshot_id")
                    if isinstance(snap, str) and snap:
                        self._last_snapshot = snap
                    self._record_success()
                    parsed = [
                        h
                        for h in (
                            hit_from_decl(x, source="typesearch")
                            for x in s_data["merged_hits"]
                            if isinstance(x, Mapping)
                        )
                        if h
                    ]
                    return merge_hits([parsed], limit, prefer_mathlib=prefer_mathlib, prefer_cslib=eff_cslib)
        except Exception:
            pass

        if not queries:
            return []

        # Fast path 2: single-RTT server-side batch endpoint
        try:
            b2_payload: dict[str, Any] = {
                "queries": queries[:16],
                "prefer_mathlib": bool(prefer_mathlib),
                "exclude_private": True,
                "sorry_free": True,
                "include_upstream": False,
                "limit_per_query": 4,
                "merged_limit": max(1, min(MAX_LIMIT, int(limit))),
            }
            if eff_cslib is not None:
                b2_payload["prefer_cslib"] = bool(eff_cslib)
            resp = await self._client.post(
                self._url("/api/v1/typesearch/batch"),
                json=b2_payload,
            )
            if resp.status_code == 200:
                data = resp.json()
                if isinstance(data, Mapping) and isinstance(data.get("merged_hits"), list):
                    snap = resp.headers.get("x-snapshot-id") or data.get("snapshot_id")
                    if isinstance(snap, str) and snap:
                        self._last_snapshot = snap
                    self._record_success()
                    parsed = [
                        h
                        for h in (
                            hit_from_decl(x, source="typesearch")
                            for x in data["merged_hits"]
                            if isinstance(x, Mapping)
                        )
                        if h
                    ]
                    return merge_hits([parsed], limit, prefer_mathlib=prefer_mathlib, prefer_cslib=eff_cslib)
        except Exception:
            pass

        # Graceful fallback: parallel GET /api/v1/typesearch
        try:
            results = await asyncio.gather(
                *(
                    self.search(
                        q,
                        mode="typesearch",
                        limit=4,
                        prefer_mathlib=prefer_mathlib,
                        prefer_cslib=eff_cslib,
                    )
                    for q in queries
                ),
                return_exceptions=True,
            )
        except Exception:
            return []
        groups: list[list[GigaLeanHit]] = []
        for res in results:
            if isinstance(res, GigaLeanSearchResponse) and res.hits:
                groups.append(res.hits)
        return merge_hits(groups, limit, prefer_mathlib=prefer_mathlib, prefer_cslib=eff_cslib)

    # -------------------------------------------------------------- static scan
    async def audit_lean(self, lean_code: str) -> StaticAuditResult:
        """Stateless static scan (``T3``): sorry/axiom/import/SHA-256. Never T0."""
        t0 = time.perf_counter()
        if self.offline:
            return StaticAuditResult(ok=False, error="GigaLean offline (VBM_OFFLINE=1)")
        if not lean_code.strip():
            return StaticAuditResult(ok=False, error="empty Lean source")
        if len(lean_code) > MAX_AUDIT_CHARS:
            return StaticAuditResult(ok=False, error="Lean source too large to scan")
        try:
            resp = await self._client.post(self._url("/api/v1/audit-lean"), json={"lean_code": lean_code})
        except httpx.HTTPError as exc:
            return StaticAuditResult(ok=False, error=f"audit request failed: {type(exc).__name__}")
        elapsed = round((time.perf_counter() - t0) * 1000.0, 2)
        if resp.status_code != 200:
            return StaticAuditResult(ok=False, error=f"audit HTTP {resp.status_code}", elapsed_ms=elapsed)
        try:
            body = resp.json()
        except ValueError:
            return StaticAuditResult(ok=False, error="audit returned non-JSON", elapsed_ms=elapsed)
        audit = body.get("audit") if isinstance(body, Mapping) else None
        if not isinstance(audit, Mapping) or body.get("ok") is not True:
            return StaticAuditResult(ok=False, error="audit rejected the source", elapsed_ms=elapsed)
        snap = resp.headers.get("x-snapshot-id")
        if snap:
            self._last_snapshot = snap

        def str_list(key: str) -> list[str]:
            v = audit.get(key)
            return [str(x) for x in v] if isinstance(v, list) else []

        def int_list(key: str) -> list[int]:
            v = audit.get(key)
            return [x for x in v if isinstance(x, int) and not isinstance(x, bool)] if isinstance(v, list) else []

        return StaticAuditResult(
            ok=True,
            sha256=_str(audit.get("sha256")),
            imports=str_list("imports"),
            axioms=str_list("axioms"),
            sorry_lines=int_list("sorry_lines"),
            megatheorem_lines=int_list("megatheorem_lines"),
            axiom_free=audit.get("axiom_free") is True,
            sorry_free=audit.get("sorry_free") is True,
            declaration_count=_int(audit.get("declaration_count")),
            sorry_scan_scope=_str(audit.get("sorry_scan_scope")) or "file_syntax",
            transitive_status=_str(audit.get("transitive_status")) or "unknown",
            elapsed_ms=elapsed,
        )

    # ------------------------------------------------- researcher profiles & auth
    async def auth_login(
        self, *, handle: str, login_key: str
    ) -> tuple[str, GigaLeanProfile | None, bool, bool]:
        if self.offline:
            raise GigaLeanOffline("GigaLean auth is disabled (VBM_OFFLINE=1)")
        clean_handle = handle.strip().lstrip("@").lower()
        try:
            resp = await self._client.post(
                self._url("/api/v1/auth/login"),
                json={"handle": clean_handle, "login_key": login_key.strip()},
            )
        except httpx.HTTPError as exc:
            raise GigaLeanBridgeError(f"GigaLean login failed: {type(exc).__name__}") from exc
        if resp.status_code in (401, 403):
            raise PermissionError("Invalid GigaLean @handle or sign-in key.")
        if resp.status_code != 200:
            raise GigaLeanBridgeError(f"GigaLean login HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise GigaLeanBridgeError("GigaLean login returned non-JSON") from exc
        if not isinstance(data, Mapping) or not data.get("ok") or not _str(data.get("session_token")):
            raise PermissionError("Invalid GigaLean @handle or sign-in key.")
        token = _str(data.get("session_token"))
        ok, profile, has_key, can_create = await self.auth_me(token, force=True)
        if not ok:
            raise GigaLeanBridgeError("Could not load GigaLean profile after login.")
        return token, profile, has_key, can_create

    async def auth_me(
        self, session_token: str, *, force: bool = False
    ) -> tuple[bool, GigaLeanProfile | None, bool, bool]:
        token = session_token.strip()
        if not token:
            return False, None, False, False
        if self.offline:
            raise GigaLeanOffline("GigaLean auth is disabled (VBM_OFFLINE=1)")
        cache_key = hashlib.sha256(token.encode("utf-8")).hexdigest()
        now = time.monotonic()
        if not force and cache_key in self._auth_cache:
            expires_at, entry = self._auth_cache[cache_key]
            if now < expires_at:
                self._auth_cache.move_to_end(cache_key)
                profile, has_key, can_create = entry
                return True, profile, has_key, can_create
            self._auth_cache.pop(cache_key, None)
        try:
            resp = await self._client.get(
                self._url("/api/v1/auth/me"),
                headers={"Authorization": f"Bearer {token}"},
            )
        except httpx.HTTPError as exc:
            raise GigaLeanBridgeError(f"GigaLean auth check failed: {type(exc).__name__}") from exc
        if resp.status_code in (401, 403):
            self._auth_cache.pop(cache_key, None)
            return False, None, False, False
        if resp.status_code != 200:
            raise GigaLeanBridgeError(f"GigaLean auth/me HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise GigaLeanBridgeError("GigaLean auth/me returned non-JSON") from exc
        if not isinstance(data, Mapping) or data.get("authenticated") is not True:
            self._auth_cache.pop(cache_key, None)
            return False, None, False, False
        raw_profile = data.get("profile")
        profile = profile_from_raw(raw_profile) if isinstance(raw_profile, Mapping) else None
        if profile is None:
            self._auth_cache.pop(cache_key, None)
            return False, None, False, False
        has_key = data.get("has_login_key") is True
        can_create = data.get("can_create_login_key") is True
        self._auth_cache[cache_key] = (now + 60.0, (profile, has_key, can_create))
        self._auth_cache.move_to_end(cache_key)
        while len(self._auth_cache) > 256:
            self._auth_cache.popitem(last=False)
        return True, profile, has_key, can_create

    async def auth_logout(self, session_token: str) -> bool:
        token = session_token.strip()
        if not token:
            return False
        cache_key = hashlib.sha256(token.encode("utf-8")).hexdigest()
        self._auth_cache.pop(cache_key, None)
        if self.offline:
            return False
        try:
            resp = await self._client.post(
                self._url("/api/v1/auth/logout"),
                headers={"Authorization": f"Bearer {token}"},
            )
            if resp.status_code != 200:
                return False
            data = resp.json()
            return isinstance(data, Mapping) and data.get("ok") is True
        except (httpx.HTTPError, ValueError):
            return False

    async def get_profile(self, handle: str) -> GigaLeanProfile | None:
        if self.offline:
            raise GigaLeanOffline("GigaLean profiles are disabled (VBM_OFFLINE=1)")
        clean_handle = handle.strip().lstrip("@").lower()
        if not clean_handle:
            return None
        try:
            resp = await self._client.get(self._url(f"/api/v1/profiles/{clean_handle}"))
        except httpx.HTTPError as exc:
            raise GigaLeanBridgeError(f"GigaLean profile request failed: {type(exc).__name__}") from exc
        if resp.status_code == 404:
            return None
        if resp.status_code != 200:
            raise GigaLeanBridgeError(f"GigaLean profile HTTP {resp.status_code}")
        try:
            data = resp.json()
        except ValueError as exc:
            raise GigaLeanBridgeError("GigaLean profile returned non-JSON") from exc
        if not isinstance(data, Mapping):
            return None
        raw = data.get("profile") if isinstance(data.get("profile"), Mapping) else data
        return profile_from_raw(raw)

    # ------------------------------------------------- explicit opt-in publishing
    async def submit_proof(
        self,
        *,
        title: str,
        author: str,
        lean_code: str,
        affiliation: str = "",
        domain: str = "formalized-papers-general",
        notes: str = "",
        license_name: str = "MIT",
        lean_toolchain: str = "leanprover/lean4:v4.37.1",
        gigalean_key: str | None = None,
        auth_token: str | None = None,
        handle: str | None = None,
    ) -> dict[str, Any]:
        """Explicitly submit a verified Lean 4 bundle to GigaLean's intake queue."""
        if self.offline:
            raise GigaLeanOffline("GigaLean publishing is disabled (VBM_OFFLINE=1)")
        payload = {
            "kind": "proof_snippet",
            "title": title,
            "author": author,
            "affiliation": affiliation,
            "domain": domain,
            "proof_assistant": "lean4",
            "lean_toolchain": lean_toolchain,
            "lean_code": lean_code,
            "license": license_name,
            "notes": notes,
        }
        headers: dict[str, str] = {}
        if gigalean_key and gigalean_key.strip():
            headers["X-GigaLean-Key"] = gigalean_key.strip()
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        if handle:
            headers["X-GigaLean-Handle"] = handle
        try:
            resp = await self._client.post(
                self._url("/api/v1/submissions"), json=payload, headers=headers or None
            )
        except httpx.HTTPError as exc:
            raise GigaLeanBridgeError(f"GigaLean submission failed: {type(exc).__name__}") from exc
        if resp.status_code not in (200, 201):
            detail = ""
            try:
                body = resp.json()
                errs = body.get("errors") or body.get("error") or ""
                detail = "; ".join(str(x) for x in errs) if isinstance(errs, list) else str(errs)
            except ValueError:
                detail = resp.text[:200]
            raise GigaLeanBridgeError(
                f"GigaLean HTTP {resp.status_code}: {detail[:240]}",
                status_code=resp.status_code,
            )
        data = resp.json()
        if not isinstance(data, Mapping):
            raise GigaLeanBridgeError("GigaLean submission returned unexpected payload")
        return dict(data)

    async def register_vbm_block(
        self,
        *,
        statement_title: str,
        lean_statement: str,
        dependencies: list[dict[str, Any]],
        block_id: str = "",
        lean_toolchain: str = "leanprover/lean4:v4.37.1",
        gigalean_key: str | None = None,
        auth_token: str | None = None,
        handle: str | None = None,
    ) -> dict[str, Any]:
        """Explicitly register a Layer 3 VBM block (requires X-GigaLean-Key when write auth is enabled)."""
        if self.offline:
            raise GigaLeanOffline("GigaLean publishing is disabled (VBM_OFFLINE=1)")
        payload: dict[str, Any] = {
            "statement_title": statement_title,
            "lean_statement": lean_statement,
            "verification_tier": "T0",
            "lean_toolchain": lean_toolchain,
            "dependencies": dependencies,
        }
        if block_id:
            payload["block_id"] = block_id
        headers: dict[str, str] = {}
        if gigalean_key:
            headers["X-GigaLean-Key"] = gigalean_key
        if auth_token:
            headers["Authorization"] = f"Bearer {auth_token}"
        if handle:
            headers["X-GigaLean-Handle"] = handle
        try:
            resp = await self._client.post(
                self._url("/api/v1/vbm/blocks"), json=payload, headers=headers
            )
        except httpx.HTTPError as exc:
            raise GigaLeanBridgeError(f"GigaLean VBM register failed: {type(exc).__name__}") from exc
        if resp.status_code not in (200, 201):
            raise GigaLeanBridgeError(
                f"GigaLean VBM register HTTP {resp.status_code}",
                status_code=resp.status_code,
            )
        data = resp.json()
        if not isinstance(data, Mapping):
            raise GigaLeanBridgeError("GigaLean VBM register returned unexpected payload")
        return dict(data)
