"""Tiered L0 local + L1 live GigaLean public premise catalog for VBM v8.

Design principles:
  - L0 hot path (0.002–0.3 ms, zero network): 100% coverage over the pinned local
    Lean/Mathlib catalog, exact O(1) resolution, multi-name resolution in one shot,
    and zero-novelty page skip (never wastes a model SEARCH turn on duplicate pages).
  - L1 live GigaLean discovery (api.gigalean.org v1.2.0): snapshot-pinned search and
    batched lookup across 118.1M declarations with exclude_private=True and strict
    held/blocklist filtering. Remote hits enter strictly at T5_GIGALEAN_HINT until
    verified locally by Lean -t0 (T0_LEAN_KERNEL).
  - Sealed mode (`mode="sealed_offline"`): guarantees strictly zero remote calls.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import re
import time
from typing import Any, Literal

from .cslib import (
    CSLIB_REPO,
    is_cslib_core_repo,
    module_hints_cslib,
    resolve_prefer_cslib,
    serialize_lake_manifest,
)
from .gigalean_client import GigaLeanClient, GigaLeanHit, StaleSnapshotError
from .v10 import extract_missing_lemma_queries

CatalogMode = Literal["hybrid_live", "sealed_offline"]

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_']*|[^\s\w]")


def _tokenize(text: str) -> list[str]:
    return [tok.lower() for tok in _TOKEN_RE.findall(text)]


@dataclass(frozen=True)
class PublicEntry:
    """One public declaration candidate exposed to the VBM controller."""

    name: str
    statement: str
    module: str = ""
    repo: str = "leanprover/lean4"
    source: Literal["local_l0", "gigalean_l1"] = "local_l0"
    trust_tier: Literal["T0_LOCAL_CATALOG", "T5_GIGALEAN_HINT"] = "T0_LOCAL_CATALOG"
    snapshot_id: str | None = None
    head_sha: str | None = None
    is_mathlib_core: bool = False
    is_cslib_core: bool = False
    is_foundation_core: bool = False


@dataclass(frozen=True)
class SearchPageResult:
    """Result of one paginated public search with zero-novelty page skipping."""

    query: str
    page: int
    entries: tuple[PublicEntry, ...]
    skipped_empty_pages: int
    exhausted: bool
    source: Literal["local_l0", "gigalean_l1", "mixed"]


class TieredPublicCatalog:
    """Full-coverage L0 local public index paired with optional L1 live GigaLean."""

    def __init__(
        self,
        local_entries: Sequence[PublicEntry] = (),
        *,
        mode: CatalogMode = "hybrid_live",
        gigalean: GigaLeanClient | None = None,
        default_repo: str = "leanprover/lean4",
        default_domain: str | None = None,
        prefer_cslib: bool | None = None,
        lake_manifest: str | Path | Mapping[str, Any] | None = None,
        remote_failure_threshold: int = 2,
        remote_cooldown_sec: float = 30.0,
    ) -> None:
        if mode not in ("hybrid_live", "sealed_offline"):
            raise ValueError(f"unsupported catalog mode: {mode!r}")
        self.mode: CatalogMode = mode
        self.default_repo = default_repo
        self.default_domain: str | None = (
            default_domain
            if default_domain is not None
            else (getattr(gigalean, "domain", None) if gigalean is not None else None)
        )
        self.prefer_cslib: bool | None = (
            prefer_cslib
            if prefer_cslib is not None
            else (getattr(gigalean, "prefer_cslib", None) if gigalean is not None else None)
        )
        self.lake_manifest_json: str | None = (
            serialize_lake_manifest(lake_manifest)
            if lake_manifest is not None
            else (getattr(gigalean, "lake_manifest_json", None) if gigalean is not None else None)
        )
        self.gigalean = (
            None
            if mode == "sealed_offline"
            else (
                gigalean
                if gigalean is not None
                else GigaLeanClient(
                    offline=False,
                    prefer_cslib=self.prefer_cslib,
                    lake_manifest=self.lake_manifest_json,
                    domain=self.default_domain,
                )
            )
        )
        self._owns_client = gigalean is None and self.gigalean is not None
        self._remote_failure_threshold = max(1, int(remote_failure_threshold))
        self._remote_cooldown_sec = max(0.0, float(remote_cooldown_sec))
        self._consecutive_remote_failures = 0
        self._remote_circuit_open_until = 0.0
        self._remote_fallback_count = 0

        self._by_name: dict[str, PublicEntry] = {}
        self._doc_tokens: dict[str, set[str]] = {}
        self._df: dict[str, int] = {}
        self._remote_cache: dict[tuple[Any, ...], tuple[PublicEntry, ...]] = {}
        self._page_cursors: dict[str, int] = {}
        self._exhausted: set[str] = set()

        for entry in local_entries:
            self.add_local(entry)

    def __enter__(self) -> TieredPublicCatalog:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    def close(self) -> None:
        if self._owns_client and self.gigalean is not None:
            self.gigalean.close()

    def add_local(self, entry: PublicEntry) -> None:
        if entry.name in self._by_name:
            return
        self._by_name[entry.name] = entry
        toks = set(_tokenize(entry.name + " " + entry.statement + " " + entry.module))
        self._doc_tokens[entry.name] = toks
        for t in toks:
            self._df[t] = self._df.get(t, 0) + 1

    @classmethod
    def from_public_json(
        cls,
        rows: Sequence[Mapping[str, Any]],
        *,
        mode: CatalogMode = "hybrid_live",
        gigalean: GigaLeanClient | None = None,
        default_domain: str | None = None,
        prefer_cslib: bool | None = None,
        lake_manifest: str | Path | Mapping[str, Any] | None = None,
    ) -> TieredPublicCatalog:
        entries = [
            PublicEntry(
                name=str(r["name"]),
                statement=str(r.get("statement") or r.get("type") or ""),
                module=str(r.get("module") or r.get("path") or ""),
                repo=str(r.get("repo") or "leanprover/lean4"),
                source="local_l0",
                trust_tier="T0_LOCAL_CATALOG",
                is_mathlib_core=bool(r.get("is_mathlib_core", False)),
                is_cslib_core=bool(r.get("is_cslib_core", False)),
                is_foundation_core=bool(r.get("is_foundation_core", False)),
            )
            for r in rows
            if r.get("name")
        ]
        return cls(
            entries,
            mode=mode,
            gigalean=gigalean,
            default_domain=default_domain,
            prefer_cslib=prefer_cslib,
            lake_manifest=lake_manifest,
        )

    @property
    def local_count(self) -> int:
        return len(self._by_name)

    def catalog_sha256(self) -> str:
        payload = json.dumps(
            sorted((e.name, e.statement) for e in self._by_name.values()),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        return hashlib.sha256(payload).hexdigest()

    def reset_session_cursors(self) -> None:
        self._page_cursors.clear()
        self._exhausted.clear()

    def _score_local(self, query: str, held: set[str]) -> list[PublicEntry]:
        q_norm = query.strip()
        q_low = q_norm.lower()
        q_toks = set(_tokenize(q_norm))
        n_docs = max(1, len(self._by_name))
        scored: list[tuple[float, str, PublicEntry]] = []

        # Exact match gets top priority
        exact = self._by_name.get(q_norm)
        if exact is not None and exact.name not in held:
            scored.append((1e6, exact.name, exact))

        for name, entry in self._by_name.items():
            if name in held or (exact is not None and name == exact.name):
                continue
            score = 0.0
            n_low = name.lower()
            if q_low and q_low in n_low:
                score += 50.0 + (10.0 / max(1, len(name)))
            dtoks = self._doc_tokens[name]
            overlap = q_toks.intersection(dtoks)
            if overlap:
                for tok in overlap:
                    idf = math.log((n_docs + 1.0) / (self._df.get(tok, 1) + 0.5)) + 1.0
                    score += idf
            if score > 0.0:
                scored.append((score, name, entry))

        scored.sort(key=lambda x: (-x[0], len(x[1]), x[1]))
        return [entry for _, _, entry in scored]

    def search_local_page(
        self,
        query: str,
        *,
        exposed: Iterable[str] = (),
        held: Iterable[str] = (),
        page_size: int = 6,
    ) -> SearchPageResult:
        """L0 local search with zero-novelty page skip (eliminates wasted SEARCH turns)."""
        q_key = query.strip()
        held_set = set(held)
        exposed_set = set(exposed)
        if q_key in self._exhausted:
            return SearchPageResult(
                query=q_key,
                page=self._page_cursors.get(q_key, 0),
                entries=(),
                skipped_empty_pages=0,
                exhausted=True,
                source="local_l0",
            )

        ranked = self._score_local(q_key, held_set)
        cursor = self._page_cursors.get(q_key, 0)
        skipped = 0
        while True:
            start = cursor * page_size
            if start >= len(ranked):
                self._exhausted.add(q_key)
                self._page_cursors[q_key] = cursor
                return SearchPageResult(
                    query=q_key,
                    page=cursor,
                    entries=(),
                    skipped_empty_pages=skipped,
                    exhausted=True,
                    source="local_l0",
                )
            raw_slice = ranked[start : start + page_size]
            novel = [e for e in raw_slice if e.name not in exposed_set]
            cursor += 1
            if novel:
                self._page_cursors[q_key] = cursor
                exhausted = (cursor * page_size) >= len(ranked)
                if exhausted:
                    self._exhausted.add(q_key)
                return SearchPageResult(
                    query=q_key,
                    page=cursor - 1,
                    entries=tuple(novel),
                    skipped_empty_pages=skipped,
                    exhausted=exhausted,
                    source="local_l0",
                )
            skipped += 1

    @property
    def remote_circuit_open(self) -> bool:
        return (
            self._consecutive_remote_failures >= self._remote_failure_threshold
            and time.monotonic() < self._remote_circuit_open_until
        )

    @property
    def remote_fallback_count(self) -> int:
        return self._remote_fallback_count

    def _record_remote_success(self) -> None:
        self._consecutive_remote_failures = 0
        self._remote_circuit_open_until = 0.0

    def _record_remote_failure(self) -> None:
        self._consecutive_remote_failures += 1
        self._remote_fallback_count += 1
        if self._consecutive_remote_failures >= self._remote_failure_threshold:
            self._remote_circuit_open_until = time.monotonic() + self._remote_cooldown_sec

    def _resolve_cslib_ctx(
        self,
        *,
        domain: str | None = None,
        prefer_cslib: bool | None = None,
        lake_manifest: str | Path | Mapping[str, Any] | None = None,
    ) -> tuple[str | None, bool | None, str | None]:
        eff_domain = domain if domain is not None else self.default_domain
        eff_prefer = prefer_cslib if prefer_cslib is not None else self.prefer_cslib
        eff_manifest = (
            serialize_lake_manifest(lake_manifest)
            if lake_manifest is not None
            else self.lake_manifest_json
        )
        return eff_domain, eff_prefer, eff_manifest

    def resolve_missing(
        self,
        missing_names: Sequence[str],
        *,
        held: Iterable[str] = (),
        allow_remote: bool = True,
        repo: str | None = None,
        domain: str | None = None,
        prefer_cslib: bool | None = None,
        lake_manifest: str | Path | Mapping[str, Any] | None = None,
    ) -> list[PublicEntry]:
        """Resolve multiple missing qualified names in one shot (L0 first, then batched L1)."""
        held_set = set(held)
        resolved: list[PublicEntry] = []
        unresolved: list[str] = []
        seen: set[str] = set()

        for name in missing_names:
            if not name or name in seen or name in held_set:
                continue
            seen.add(name)
            local = self._by_name.get(name)
            if local is not None:
                resolved.append(local)
            else:
                unresolved.append(name)

        if (
            unresolved
            and allow_remote
            and self.mode == "hybrid_live"
            and self.gigalean is not None
        ):
            if self.remote_circuit_open:
                self._remote_fallback_count += 1
                return resolved
            eff_domain, eff_prefer, eff_manifest = self._resolve_cslib_ctx(
                domain=domain,
                prefer_cslib=prefer_cslib,
                lake_manifest=lake_manifest,
            )
            cslib_active = resolve_prefer_cslib(
                eff_prefer,
                domain=eff_domain,
                lake_manifest=eff_manifest,
                failed_code="\n".join(unresolved),
            )
            eff_repo = repo or self.default_repo
            batch_pairs = [
                (
                    CSLIB_REPO
                    if (repo is None and cslib_active and module_hints_cslib(qn))
                    else eff_repo,
                    qn,
                )
                for qn in unresolved
            ]
            try:
                batch_res = self.gigalean.get_decls_batch(
                    batch_pairs,
                    exclude_private=True,
                )
                self._record_remote_success()
            except StaleSnapshotError:
                raise
            except Exception:
                self._record_remote_failure()
                return resolved
            for item in batch_res.items:
                if (
                    item.found
                    and not item.is_private
                    and item.qualified_name not in held_set
                ):
                    item_repo = item.repo or eff_repo
                    repo_low = item_repo.strip().lower()
                    is_mathlib = repo_low in (
                        "leanprover/lean4",
                        "leanprover-community/mathlib4",
                        "leanprover-community/batteries",
                    )
                    is_cslib = is_cslib_core_repo(item_repo)
                    resolved.append(
                        PublicEntry(
                            name=item.qualified_name,
                            statement=item.source_header,
                            module=item.path,
                            repo=item_repo,
                            source="gigalean_l1",
                            trust_tier="T5_GIGALEAN_HINT",
                            snapshot_id=batch_res.snapshot_id,
                            head_sha=item.head_sha,
                            is_mathlib_core=is_mathlib,
                            is_cslib_core=is_cslib,
                            is_foundation_core=is_mathlib or (is_cslib and cslib_active),
                        )
                    )
        return resolved

    def subgoal_retrieve(
        self,
        goal_statement: str,
        *,
        stuck_subgoal: str = "",
        failed_scripts: Sequence[str] = (),
        current_allowed: Iterable[str] = (),
        held: Iterable[str] = (),
        repo: str | None = None,
        domain: str | None = None,
        prefer_cslib: bool | None = None,
        lake_manifest: str | Path | Mapping[str, Any] | None = None,
        max_queries: int = 10,
        allow_remote: bool = True,
        use_gigalean_subgoal_rpc: bool | None = None,
    ) -> tuple[list[PublicEntry], int]:
        """P1: Mid-proof subgoal-triggered public lemma retrieval (L0 + L1 with circuit-breaker failover).

        Strictly excludes `held` names and already-allowed names. Passes `prefer_cslib`,
        `domain`, and inline `lake_manifest` through both local query extraction and remote
        single-RTT `gigalean_subgoal_retrieve` calls. Returns `(entries, query_count)`.
        """
        if int(max_queries) <= 0:
            return [], 0
        eff_domain, eff_prefer, eff_manifest = self._resolve_cslib_ctx(
            domain=domain,
            prefer_cslib=prefer_cslib,
            lake_manifest=lake_manifest,
        )
        failed_blob = "\n".join(sc for sc in failed_scripts if sc)
        cslib_active = resolve_prefer_cslib(
            eff_prefer,
            domain=eff_domain,
            lake_manifest=eff_manifest,
            goal_statement=goal_statement,
            diagnostic=stuck_subgoal,
            failed_code=failed_blob,
        )
        queries = extract_missing_lemma_queries(
            goal_statement=goal_statement,
            stuck_subgoal=stuck_subgoal,
            failed_scripts=failed_scripts,
            current_allowed=current_allowed,
            held=held,
            max_queries=max_queries,
            prefer_cslib=eff_prefer,
            domain=eff_domain,
            lake_manifest=eff_manifest,
        )
        subgoal_rpc = (
            getattr(self.gigalean, "subgoal_retrieve", None)
            if self.gigalean is not None
            else None
        )
        can_use_subgoal_rpc = (
            allow_remote
            and self.mode == "hybrid_live"
            and callable(subgoal_rpc)
            and use_gigalean_subgoal_rpc is not False
        )
        entries: list[PublicEntry] = []
        if queries:
            # When single-RTT gigalean.subgoal_retrieve is available, resolve L0 locally first
            # and let one subgoal_retrieve RPC handle remote lookup (avoids double RTT / double
            # circuit-breaker failure increments). Otherwise fall back to batched get_decls_batch.
            entries = self.resolve_missing(
                queries,
                held=held,
                allow_remote=(allow_remote and not can_use_subgoal_rpc),
                repo=repo,
                domain=eff_domain,
                prefer_cslib=eff_prefer,
                lake_manifest=eff_manifest,
            )

        held_set = set(held)
        allowed_set = set(current_allowed)
        resolved_names = {e.name for e in entries}
        unresolved = [q for q in queries if q not in resolved_names]

        has_context_text = bool(
            (goal_statement or "").strip()
            or (stuck_subgoal or "").strip()
            or failed_blob.strip()
        )
        wants_subgoal_rpc = can_use_subgoal_rpc and (
            use_gigalean_subgoal_rpc is True
            or (
                use_gigalean_subgoal_rpc is None
                and (
                    cslib_active
                    or bool(unresolved)
                    or (not queries and has_context_text)
                )
            )
        )
        query_count = len(queries)
        if wants_subgoal_rpc and self.remote_circuit_open:
            self._remote_fallback_count += 1
            return entries, query_count
        if wants_subgoal_rpc:
            if repo is not None:
                eff_repo: str | None = repo
            elif self.default_repo != "leanprover/lean4":
                eff_repo = self.default_repo
            else:
                eff_repo = None
            try:
                rpc_res = subgoal_rpc(
                    goal_statement=goal_statement,
                    diagnostic=stuck_subgoal,
                    failed_code=failed_blob,
                    queries=unresolved or None,
                    max_queries=max(1, min(16, int(max_queries))),
                    repo=eff_repo,
                    domain=eff_domain,
                    prefer_cslib=eff_prefer,
                    lake_manifest=eff_manifest,
                    exclude_private=True,
                )
                self._record_remote_success()
            except StaleSnapshotError:
                raise
            except Exception:
                self._record_remote_failure()
                return entries, query_count
            if query_count == 0:
                query_count = len(getattr(rpc_res, "generated_queries", ()) or ())
            ordered_hits = (
                *getattr(rpc_res, "directly_callable", ()),
                *getattr(rpc_res, "external_reference", ()),
                *getattr(rpc_res, "merged_hits", ()),
            )
            snap = getattr(rpc_res, "snapshot_id", None)
            for hit in ordered_hits:
                if (
                    not hit.name
                    or getattr(hit, "is_private", False)
                    or hit.name in held_set
                    or hit.name in allowed_set
                    or hit.name in resolved_names
                ):
                    continue
                resolved_names.add(hit.name)
                entries.append(self._hit_to_entry(hit, snap))

        return entries, query_count

    def discover_gigalean(
        self,
        query: str,
        *,
        held: Iterable[str] = (),
        repo: str | None = None,
        domain: str | None = None,
        prefer_mathlib: bool | None = None,
        prefer_cslib: bool | None = None,
        lake_manifest: str | Path | Mapping[str, Any] | None = None,
        use_hybrid: bool = False,
        limit: int = 6,
        require_local_match: bool = False,
    ) -> tuple[PublicEntry, ...]:
        """L1 live GigaLean discovery (returns T5 hints strictly filtered against held/private)."""
        if self.mode == "sealed_offline" or self.gigalean is None:
            return ()
        held_set = set(held)
        eff_domain, eff_prefer, eff_manifest = self._resolve_cslib_ctx(
            domain=domain,
            prefer_cslib=prefer_cslib,
            lake_manifest=lake_manifest,
        )
        cslib_active = resolve_prefer_cslib(
            eff_prefer,
            domain=eff_domain,
            lake_manifest=eff_manifest,
            goal_statement=query,
        )
        if repo is not None:
            eff_repo: str | None = repo
        elif cslib_active and self.default_repo == "leanprover/lean4":
            # Avoid constraining foundation search to leanprover/lean4 when CSLib is active.
            eff_repo = None
        else:
            eff_repo = self.default_repo

        manifest_sig = (
            hashlib.sha256(eff_manifest.encode("utf-8")).hexdigest()
            if eff_manifest
            else ""
        )
        eff_domain_norm = (eff_domain or "").strip().lower()
        eff_prefer_mathlib: bool | None = (
            (True if prefer_mathlib is None else bool(prefer_mathlib))
            if use_hybrid
            else (bool(prefer_mathlib) if prefer_mathlib is not None else None)
        )
        eff_limit = max(1, int(limit))
        prev_pin = self.gigalean.pinned_snapshot_id
        cache_key = (
            prev_pin,
            eff_repo or "",
            eff_domain_norm,
            eff_prefer_mathlib,
            eff_prefer,
            manifest_sig,
            bool(use_hybrid),
            eff_limit,
            query.strip(),
        )
        cached = self._remote_cache.get(cache_key)
        if cached is not None:
            self.gigalean.stats.record_cache_hit()
            entries = cached
        elif self.remote_circuit_open:
            self._remote_fallback_count += 1
            return tuple(self._score_local(query, held_set)[:eff_limit])
        else:
            try:
                if use_hybrid and callable(getattr(self.gigalean, "hybrid_search", None)):
                    hres = self.gigalean.hybrid_search(
                        query,
                        domain=eff_domain,
                        repo=eff_repo,
                        prefer_mathlib=bool(eff_prefer_mathlib),
                        prefer_cslib=eff_prefer,
                        lake_manifest=eff_manifest,
                        exclude_private=True,
                        include_upstream=False,
                        limit=eff_limit,
                    )
                    self._record_remote_success()
                    seen_names: set[str] = set()
                    raw_hits: list[GigaLeanHit] = []
                    for h in (*hres.directly_callable, *hres.external_reference, *hres.declarations):
                        if h.name and h.name not in seen_names:
                            seen_names.add(h.name)
                            raw_hits.append(h)
                    snap_id = hres.snapshot_id
                else:
                    search_kwargs: dict[str, Any] = {
                        "repo": eff_repo,
                        "exclude_private": True,
                        "include_upstream": False,
                        "limit": eff_limit,
                    }
                    if eff_domain is not None:
                        search_kwargs["domain"] = eff_domain
                    if eff_prefer_mathlib is not None:
                        search_kwargs["prefer_mathlib"] = eff_prefer_mathlib
                    if eff_prefer is not None:
                        search_kwargs["prefer_cslib"] = bool(eff_prefer)
                    if eff_manifest is not None:
                        search_kwargs["lake_manifest"] = eff_manifest
                    res = self.gigalean.type_search(query, **search_kwargs)
                    self._record_remote_success()
                    raw_hits = list(res.hits)
                    snap_id = res.snapshot_id
            except StaleSnapshotError:
                raise
            except Exception:
                self._record_remote_failure()
                return tuple(self._score_local(query, held_set)[:eff_limit])
            if prev_pin is not None and snap_id is not None and snap_id != prev_pin:
                raise StaleSnapshotError(
                    f"GigaLean snapshot drifted during discover_gigalean: "
                    f"pinned={prev_pin!r}, live={snap_id!r}"
                )
            built = [
                self._hit_to_entry(h, snap_id)
                for h in raw_hits
                if h.name and not getattr(h, "is_private", False)
            ]
            entries = tuple(built)
            write_snap = self.gigalean.pinned_snapshot_id
            self._remote_cache[
                (
                    write_snap,
                    eff_repo or "",
                    eff_domain_norm,
                    eff_prefer_mathlib,
                    eff_prefer,
                    manifest_sig,
                    bool(use_hybrid),
                    eff_limit,
                    query.strip(),
                )
            ] = entries

        out: list[PublicEntry] = []
        for entry in entries:
            if entry.name in held_set:
                continue
            if require_local_match:
                local = self._by_name.get(entry.name)
                if local is None:
                    continue
                out.append(local)
            else:
                out.append(entry)
        return tuple(out[:eff_limit])

    @staticmethod
    def _hit_to_entry(hit: GigaLeanHit, snapshot_id: str | None) -> PublicEntry:
        return PublicEntry(
            name=hit.name,
            statement=hit.source_header or hit.type_sig,
            module=hit.path,
            repo=hit.repo,
            source="gigalean_l1",
            trust_tier="T5_GIGALEAN_HINT",
            snapshot_id=snapshot_id,
            head_sha=hit.head_sha,
            is_mathlib_core=hit.is_mathlib_core,
            is_cslib_core=hit.is_cslib_core,
            is_foundation_core=hit.is_foundation_core,
        )
