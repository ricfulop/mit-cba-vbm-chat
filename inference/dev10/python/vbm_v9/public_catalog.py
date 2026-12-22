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
import re
import time
from typing import Any, Literal

from .gigalean_client import GigaLeanClient, GigaLeanHit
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
        remote_failure_threshold: int = 2,
        remote_cooldown_sec: float = 30.0,
    ) -> None:
        if mode not in ("hybrid_live", "sealed_offline"):
            raise ValueError(f"unsupported catalog mode: {mode!r}")
        self.mode: CatalogMode = mode
        self.default_repo = default_repo
        self.gigalean = (
            None
            if mode == "sealed_offline"
            else (gigalean if gigalean is not None else GigaLeanClient(offline=False))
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
        self._remote_cache: dict[tuple[str | None, str, str], tuple[PublicEntry, ...]] = {}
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
    ) -> TieredPublicCatalog:
        entries = [
            PublicEntry(
                name=str(r["name"]),
                statement=str(r.get("statement") or r.get("type") or ""),
                module=str(r.get("module") or r.get("path") or ""),
                repo=str(r.get("repo") or "leanprover/lean4"),
                source="local_l0",
                trust_tier="T0_LOCAL_CATALOG",
            )
            for r in rows
            if r.get("name")
        ]
        return cls(entries, mode=mode, gigalean=gigalean)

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

    def resolve_missing(
        self,
        missing_names: Sequence[str],
        *,
        held: Iterable[str] = (),
        allow_remote: bool = True,
        repo: str | None = None,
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
            and not self.remote_circuit_open
        ):
            eff_repo = repo or self.default_repo
            try:
                batch_res = self.gigalean.get_decls_batch(
                    [(eff_repo, qn) for qn in unresolved],
                    exclude_private=True,
                )
                self._record_remote_success()
            except Exception:
                self._record_remote_failure()
                return resolved
            for item in batch_res.items:
                if (
                    item.found
                    and not item.is_private
                    and item.qualified_name not in held_set
                ):
                    resolved.append(
                        PublicEntry(
                            name=item.qualified_name,
                            statement=item.source_header,
                            module=item.path,
                            repo=item.repo or eff_repo,
                            source="gigalean_l1",
                            trust_tier="T5_GIGALEAN_HINT",
                            snapshot_id=batch_res.snapshot_id,
                            head_sha=item.head_sha,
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
        max_queries: int = 10,
        allow_remote: bool = True,
    ) -> tuple[list[PublicEntry], int]:
        """P1: Mid-proof subgoal-triggered public lemma retrieval (L0 + L1 with circuit-breaker failover).

        Strictly excludes `held` names and already-allowed names. Returns `(entries, query_count)`.
        """
        queries = extract_missing_lemma_queries(
            goal_statement=goal_statement,
            stuck_subgoal=stuck_subgoal,
            failed_scripts=failed_scripts,
            current_allowed=current_allowed,
            held=held,
            max_queries=max_queries,
        )
        if not queries:
            return [], 0
        entries = self.resolve_missing(
            queries, held=held, allow_remote=allow_remote, repo=repo
        )
        return entries, len(queries)

    def discover_gigalean(
        self,
        query: str,
        *,
        held: Iterable[str] = (),
        repo: str | None = None,
        limit: int = 6,
        require_local_match: bool = False,
    ) -> tuple[PublicEntry, ...]:
        """L1 live GigaLean discovery (returns T5 hints strictly filtered against held/private)."""
        if self.mode == "sealed_offline" or self.gigalean is None:
            return ()
        held_set = set(held)
        eff_repo = repo if repo is not None else self.default_repo
        cache_key = (self.gigalean.pinned_snapshot_id, eff_repo or "", query.strip())
        cached = self._remote_cache.get(cache_key)
        if cached is not None:
            self.gigalean.stats.record_cache_hit()
            entries = cached
        elif self.remote_circuit_open:
            self._remote_fallback_count += 1
            return tuple(self._score_local(query, held_set)[:limit])
        else:
            try:
                res = self.gigalean.type_search(
                    query,
                    repo=eff_repo,
                    exclude_private=True,
                    include_upstream=False,
                    limit=limit,
                )
                self._record_remote_success()
            except Exception:
                self._record_remote_failure()
                return tuple(self._score_local(query, held_set)[:limit])
            built: list[PublicEntry] = []
            for h in res.hits:
                built.append(self._hit_to_entry(h, res.snapshot_id))
            entries = tuple(built)
            self._remote_cache[(res.snapshot_id, eff_repo or "", query.strip())] = entries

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
        return tuple(out[:limit])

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
        )
