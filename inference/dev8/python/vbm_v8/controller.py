"""Unified VBM v8 Controller integrating Track A, Track B (GigaLean), and Track C (Spark serving).

Trust-lattice invariant:
  - Remote api.gigalean.org hits enter strictly as T5_GIGALEAN_HINT discovery candidates.
  - Only proofs independently kernel-checked at trust level 0 by vbm-audit-daemon and
    emitted as content-addressed Stored.B_<id>.olean modules enter IncrementalVbmStore
    as T0_LEAN_KERNEL verified blocks.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .lean_pool import TrialOutcome, VbmLeanVerifierPool, execute_trial_local_path
from .public_catalog import PublicEntry, SearchPageResult, TieredPublicCatalog
from .serving import DEFAULT_SPARK_PROFILE, ServingProfile, get_serving_profile
from .store import IncrementalVbmStore, WithdrawReport
from .telemetry import TelemetryWriter


@dataclass(frozen=True)
class VbmV8Status:
    """Live snapshot of all three VBM v8 subsystems."""

    serving_profile: str
    serving_profile_sha256: str
    catalog_mode: str
    local_public_count: int
    gigalean_stats: dict[str, Any]
    probe_daemon_running: bool
    audit_daemon_running: bool
    active_private_blocks: int


class VbmV8Controller:
    """Standard VBM v8 runtime facade combining Tracks A, B, and C."""

    def __init__(
        self,
        *,
        pool: VbmLeanVerifierPool,
        store: IncrementalVbmStore,
        catalog: TieredPublicCatalog,
        serving_profile: str | ServingProfile = DEFAULT_SPARK_PROFILE,
        telemetry_writer: TelemetryWriter | None = None,
    ) -> None:
        self.pool = pool
        self.store = store
        self.catalog = catalog
        self.serving_profile = (
            serving_profile
            if isinstance(serving_profile, ServingProfile)
            else get_serving_profile(serving_profile)
        )
        self.telemetry_writer = telemetry_writer

    def discover_public(
        self,
        query: str,
        *,
        exposed: Sequence[str] = (),
        held: Sequence[str] = (),
        use_gigalean: bool = True,
        repo: str | None = None,
        limit: int = 6,
    ) -> tuple[SearchPageResult, tuple[PublicEntry, ...]]:
        """Run L0 local page search + optional L1 live GigaLean discovery (strictly held-filtered)."""
        l0_page = self.catalog.search_local_page(
            query, exposed=exposed, held=held, page_size=limit
        )
        l1_hits: tuple[PublicEntry, ...] = ()
        if use_gigalean and self.catalog.mode == "hybrid_live":
            l1_hits = self.catalog.discover_gigalean(
                query, held=held, repo=repo, limit=limit
            )
        return l0_page, l1_hits

    def resolve_missing_public(
        self,
        missing_names: Sequence[str],
        *,
        held: Sequence[str] = (),
        allow_remote: bool = True,
        repo: str | None = None,
    ) -> list[PublicEntry]:
        """Resolve one or more missing public names via L0 O(1) lookup + batched L1 GigaLean."""
        return self.catalog.resolve_missing(
            missing_names, held=held, allow_remote=allow_remote, repo=repo
        )

    def prove_and_admit(
        self,
        *,
        raw: str,
        ident: str,
        family_id: str,
        slot: int,
        statement: str,
        base_import: str,
        visible_names: Sequence[str],
        held: Sequence[str],
        allowed_public: Sequence[str] = (),
        candidate_scripts: Sequence[str] = (),
        include_quick_tactics: bool = True,
        permitted_prefix: Sequence[str] = (),
        permitted_prefix_prefixes: Sequence[str] | None = None,
        enable_case_support: bool = False,
        enable_omega: bool = False,
        verify_disk_readback: bool = True,
        telemetry_meta: Mapping[str, Any] | None = None,
        deadline: float | None = None,
    ) -> TrialOutcome:
        """Run the Track A 0-cold-start T0 probe -> audit -> .olean emit -> SQLite admit path."""
        meta = dict(telemetry_meta) if telemetry_meta else {}
        meta.setdefault("serving_profile_sha256", self.serving_profile.profile_sha256())
        meta.setdefault("public_catalog_sha256", self.catalog.catalog_sha256())
        if self.catalog.gigalean is not None and self.catalog.gigalean.pinned_snapshot_id:
            meta.setdefault(
                "public_directory_sha256",
                self.catalog.gigalean.pinned_snapshot_id,
            )

        outcome = execute_trial_local_path(
            self.pool,
            self.store,
            raw=raw,
            ident=ident,
            family_id=family_id,
            slot=slot,
            statement=statement,
            base_import=base_import,
            visible_names=visible_names,
            held=held,
            allowed_public=allowed_public,
            candidate_scripts=candidate_scripts,
            include_quick_tactics=include_quick_tactics,
            permitted_prefix=permitted_prefix,
            permitted_prefix_prefixes=permitted_prefix_prefixes,
            enable_case_support=enable_case_support,
            enable_omega=enable_omega,
            verify_disk_readback=verify_disk_readback,
            telemetry_meta=meta,
            deadline=deadline,
        )
        if self.telemetry_writer is not None:
            self.telemetry_writer.append(outcome.telemetry)
        return outcome

    def withdraw(
        self, const_name: str, *, family_id: str | None = None
    ) -> WithdrawReport:
        """Instant SQLite cascading withdrawal with zero surviving .olean rebuilds."""
        return self.store.withdraw(const_name, family_id=family_id)

    def offline_recheck(
        self,
        *,
        family_id: str,
        held: Sequence[str] = (),
        permitted_prefix: Sequence[str] = (),
        permitted_prefix_prefixes: Sequence[str] | None = None,
        deadline: float | None = None,
    ) -> dict[str, Any]:
        """Run fresh one-shot -t0 vbm-recheck over all active blocks with expected receipts."""
        active = self.store.list_active(family_id=family_id)
        keys = [b.const_name for b in active]
        refs = self.store.authorized_closure_refs(
            keys, family_id=family_id, verify_olean_on_disk=True
        )
        spec: dict[str, Any] = {
            "authorized_stored": [r.to_wire() for r in refs],
            "keys": keys,
            "held": list(held),
            "retired": self.store.retired_const_names(family_id=family_id),
            "permitted_prefix": list(permitted_prefix),
            "expected_receipts": {b.const_name: b.verdict for b in active},
        }
        if permitted_prefix_prefixes is not None:
            spec["permitted_prefix_prefixes"] = list(permitted_prefix_prefixes)
        return self.pool.run_offline_recheck(spec, deadline=deadline)

    def status(self, *, family_id: str | None = None) -> VbmV8Status:
        gl_stats = (
            self.catalog.gigalean.stats.snapshot()
            if self.catalog.gigalean is not None
            else {"rpc_count": 0, "mode": "sealed_offline"}
        )
        return VbmV8Status(
            serving_profile=self.serving_profile.name,
            serving_profile_sha256=self.serving_profile.profile_sha256(),
            catalog_mode=self.catalog.mode,
            local_public_count=self.catalog.local_count,
            gigalean_stats=gl_stats,
            probe_daemon_running=self.pool.probe_daemon.is_running,
            audit_daemon_running=self.pool.audit_daemon.is_running,
            active_private_blocks=len(self.store.list_active(family_id=family_id)),
        )
