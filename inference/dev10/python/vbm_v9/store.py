"""Incremental SQLite-backed VBM store for per-theorem Stored.B_<id>.olean DAGs.

Implements the VBM v8 storage upgrades:
- Single BEGIN IMMEDIATE ... COMMIT batch admission (admit_batch) + single admit
- HMAC-SHA256 receipts with a >=32-byte key (re-sealed on status transitions)
- Content-addressed Stored.B_<id>.olean paths and SHA-256 integrity checks
- Composite indexes on (status, family_id, slot), (const_name), (statement_sha256)
- Snapshot-versioned incremental reload via PRAGMA data_version (0 scans on hit)
- Snapshot-memoized _authorized() transitive closure verification
- Instant cascading withdraw(const_name) without modifying surviving .olean files
- O(1)-size scope_sha256() canonical commitment (eliminating 2 MiB _MAX_EVENT cliff)
- Minimal topologically sorted authorized_closure_refs(visible_names)
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import sqlite3
import time
from typing import Any

from .protocol import (
    ALLOWED_AXIOMS,
    DEFAULT_LEAN_TOOLCHAIN,
    LEAN_COMMIT,
    StoredRef,
    file_sha256,
    is_block_id,
    is_hex64,
    normalize_lean_toolchain,
)

STORE_POLICY_V8 = "vbm-v8-olean-dag-v1"
ACTIVE_STATUS = "active"
VALID_STATUSES = frozenset({"active", "retracted", "suspect", "deprecated"})


class StoreIntegrityError(ValueError):
    """Base error for VBM store cryptographic or structural integrity failures."""


class TamperedReceiptError(StoreIntegrityError):
    """HMAC-SHA256 receipt mismatch indicating tampered database row or wrong key."""


class OleanIntegrityError(StoreIntegrityError):
    """Missing or SHA-256-mismatched Stored.B_<id>.olean artifact on disk."""


class UnauthorizedBlockError(StoreIntegrityError):
    """Requested block or one of its transitive ancestors is inactive or unauthorized."""


def compute_statement_sha256(statement: str) -> str:
    return hashlib.sha256(statement.encode("utf-8")).hexdigest()


def _compile_lean_name_pattern(name: str) -> re.Pattern[str]:
    bare = (
        name[len("_root_.") :]
        if name.startswith("_root_.") and len(name) > len("_root_.")
        else name
    )
    return re.compile(
        r"(?<![\w.'?])(?<![\w'?]!)(?:_root_\.)?" + re.escape(bare) + r"(?![\w.'?!])"
    )


def compute_content_hash(
    statement: str,
    artifact_text: str,
    direct_dep_ids: Sequence[str],
) -> str:
    """Canonical SHA-256 matching dev.7 schema.compute_content_hash."""
    payload = json.dumps(
        {
            "formal_statement": statement,
            "artifact": artifact_text,
            "depends_on": sorted(direct_dep_ids),
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def make_block_id(content_hash: str) -> str:
    if not is_hex64(content_hash):
        raise ValueError(f"expected 64-hex content_hash, got {content_hash!r}")
    return f"blk_{content_hash[:16]}"


def mod_name_for_block_id(block_id: str) -> str:
    if not is_block_id(block_id):
        raise ValueError(f"invalid block_id: {block_id!r}")
    return f"Stored.B_{block_id[4:]}"


def relative_olean_for_block_id(block_id: str) -> Path:
    if not is_block_id(block_id):
        raise ValueError(f"invalid block_id: {block_id!r}")
    return Path("Stored") / f"B_{block_id[4:]}.olean"


@dataclass(frozen=True)
class BlockAdmission:
    """Validated input for admitting one T0-verified block into IncrementalVbmStore."""

    const_name: str
    family_id: str
    slot: int
    statement: str
    verdict: dict[str, Any]
    recipe: dict[str, Any]
    olean_path: str | Path
    olean_sha256: str
    direct_dep_ids: tuple[str, ...] = ()
    direct_dep_names: tuple[str, ...] = ()
    block_id: str | None = None
    mod_name: str | None = None
    lean_commit: str = LEAN_COMMIT


@dataclass(frozen=True)
class StoredBlock:
    """Immutable view of one block row inside IncrementalVbmStore."""

    block_id: str
    const_name: str
    mod_name: str
    family_id: str
    slot: int
    statement: str
    statement_sha256: str
    olean_path: str
    olean_sha256: str
    verdict: dict[str, Any]
    recipe: dict[str, Any]
    direct_dep_ids: tuple[str, ...]
    axioms: tuple[str, ...]
    lean_commit: str
    status: str
    created_at_ns: int
    mac: bytes
    verdict_json: str
    recipe_json: str
    direct_deps_json: str
    axioms_json: str

    def to_stored_ref(self) -> StoredRef:
        return StoredRef(
            block_id=self.block_id,
            mod_name=self.mod_name,
            const_name=self.const_name,
            olean_path=self.olean_path,
            sha256=self.olean_sha256,
        )


@dataclass(frozen=True)
class ToolchainDriftReport:
    """Result of auditing or cascading retraction when the Lean toolchain changes."""

    target_lean_commit: str
    target_toolchain: str
    matching_active_count: int
    drifted_block_ids: tuple[str, ...]
    drifted_const_names: tuple[str, ...]
    retired_block_ids: tuple[str, ...] = ()
    retired_const_names: tuple[str, ...] = ()
    surviving_active_count: int = 0


@dataclass(frozen=True)
class WithdrawReport:
    """Outcome of cascading withdrawal in SQLite without rebuilding surviving .oleans."""

    root_const_name: str
    retired_block_ids: tuple[str, ...]
    retired_const_names: tuple[str, ...]
    extra_script_retired: tuple[str, ...]
    surviving_active_count: int
    elapsed_ns: int


class IncrementalVbmStore:
    """Persistent incremental SQLite VBM store with HMAC receipts and data_version caching."""

    def __init__(
        self,
        db_path: str | Path = ":memory:",
        stored_dir: str | Path | None = None,
        *,
        lean_commit: str = LEAN_COMMIT,
        policy: str = STORE_POLICY_V8,
        receipt_key: bytes | None = None,
        synchronous: str = "FULL",
    ) -> None:
        self.db_path = str(db_path)
        self.stored_dir = Path(stored_dir).resolve() if stored_dir is not None else None
        if self.stored_dir is not None:
            (self.stored_dir / "Stored").mkdir(parents=True, exist_ok=True)
        self.lean_commit = lean_commit
        self.policy = policy
        self._key = receipt_key if receipt_key is not None else self._load_or_create_key(self.db_path)
        if type(self._key) is not bytes or len(self._key) < 32:
            raise ValueError("receipt_key must be bytes with length >= 32")

        self.conn = sqlite3.connect(self.db_path, isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        if self.db_path != ":memory:":
            self.conn.execute("PRAGMA journal_mode = WAL")
            self.conn.execute(f"PRAGMA synchronous = {synchronous}")
            self.conn.execute("PRAGMA busy_timeout = 15000")

        self._blocks: dict[str, StoredBlock] = {}
        self._active_by_const: dict[tuple[str, str], str] = {}
        self._active_const_index: dict[str, list[str]] = defaultdict(list)
        self._parents: dict[str, tuple[str, ...]] = {}
        self._children: dict[str, set[str]] = defaultdict(set)

        self._data_version: int | None = None
        self._total_changes: int = -1
        self._snapshot_epoch: int = 0
        self._reload_count: int = 0
        self._cache_hit_count: int = 0
        self._hmac_verify_count: int = 0
        self._auth_memo: dict[str, bool] = {}
        self._scope_cache: dict[tuple[str | None, int | None], str] = {}

        self._init_schema()
        self.refresh(force=True)

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> IncrementalVbmStore:
        return self

    def __exit__(self, *exc: Any) -> None:
        self.close()

    @property
    def reload_count(self) -> int:
        return self._reload_count

    @property
    def cache_hit_count(self) -> int:
        return self._cache_hit_count

    @property
    def hmac_verify_count(self) -> int:
        return self._hmac_verify_count

    def olean_path_for(self, block_id: str) -> Path:
        if self.stored_dir is None:
            raise ValueError("stored_dir is not configured on this store")
        return self.stored_dir / relative_olean_for_block_id(block_id)

    @staticmethod
    def _load_or_create_key(db_path: str) -> bytes:
        if db_path == ":memory:":
            return os.urandom(32)
        key_path = Path(db_path + ".receipt-key")
        db_file = Path(db_path)
        if not key_path.exists():
            if db_file.exists() and db_file.stat().st_size > 0:
                raise TamperedReceiptError(
                    "missing receipt key for existing non-empty database"
                )
            key_path.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as fh:
                fh.write(os.urandom(32))
        key = key_path.read_bytes()
        if len(key) < 32:
            raise TamperedReceiptError("receipt key file is shorter than 32 bytes")
        return key

    def _identity_mac(self) -> bytes:
        payload = json.dumps(
            ["vbm_v8_store_identity", self.policy, self.lean_commit],
            separators=(",", ":"),
        ).encode("utf-8")
        return hmac.digest(self._key, payload, "sha256")

    def _compute_row_mac(
        self,
        *,
        block_id: str,
        const_name: str,
        mod_name: str,
        family_id: str,
        slot: int,
        statement: str,
        statement_sha256: str,
        olean_path: str,
        olean_sha256: str,
        verdict_json: str,
        recipe_json: str,
        direct_deps_json: str,
        axioms_json: str,
        lean_commit: str,
        status: str,
    ) -> bytes:
        payload = json.dumps(
            [
                self.policy,
                lean_commit,
                block_id,
                const_name,
                mod_name,
                family_id,
                slot,
                statement,
                statement_sha256,
                olean_path,
                olean_sha256,
                verdict_json,
                recipe_json,
                direct_deps_json,
                axioms_json,
                status,
            ],
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        return hmac.digest(self._key, payload, "sha256")

    def _verify_block_mac(self, blk: StoredBlock) -> None:
        self._hmac_verify_count += 1
        expected = self._compute_row_mac(
            block_id=blk.block_id,
            const_name=blk.const_name,
            mod_name=blk.mod_name,
            family_id=blk.family_id,
            slot=blk.slot,
            statement=blk.statement,
            statement_sha256=blk.statement_sha256,
            olean_path=blk.olean_path,
            olean_sha256=blk.olean_sha256,
            verdict_json=blk.verdict_json,
            recipe_json=blk.recipe_json,
            direct_deps_json=blk.direct_deps_json,
            axioms_json=blk.axioms_json,
            lean_commit=blk.lean_commit,
            status=blk.status,
        )
        if not hmac.compare_digest(blk.mac, expected):
            raise TamperedReceiptError(
                f"HMAC receipt verification failed for block {blk.block_id} ({blk.const_name})"
            )

    def _init_schema(self) -> None:
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS meta (
                    key TEXT PRIMARY KEY,
                    value BLOB NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS blocks (
                    block_id TEXT PRIMARY KEY,
                    const_name TEXT NOT NULL,
                    mod_name TEXT NOT NULL UNIQUE,
                    family_id TEXT NOT NULL,
                    slot INTEGER NOT NULL,
                    statement TEXT NOT NULL,
                    statement_sha256 TEXT NOT NULL,
                    olean_path TEXT NOT NULL,
                    olean_sha256 TEXT NOT NULL,
                    verdict_json TEXT NOT NULL,
                    recipe_json TEXT NOT NULL,
                    direct_deps_json TEXT NOT NULL,
                    axioms_json TEXT NOT NULL,
                    lean_commit TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at_ns INTEGER NOT NULL,
                    mac BLOB NOT NULL
                )
                """
            )
            self.conn.execute(
                """
                CREATE TABLE IF NOT EXISTS edges (
                    parent_id TEXT NOT NULL REFERENCES blocks(block_id),
                    child_id TEXT NOT NULL REFERENCES blocks(block_id),
                    PRIMARY KEY (parent_id, child_id)
                )
                """
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_blocks_status_family_slot "
                "ON blocks(status, family_id, slot)"
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_blocks_const_name ON blocks(const_name)"
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_blocks_statement_sha256 "
                "ON blocks(statement_sha256)"
            )
            self.conn.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS idx_blocks_active_family_const "
                "ON blocks(family_id, const_name) WHERE status = 'active'"
            )
            self.conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_edges_child ON edges(child_id)"
            )
            row = self.conn.execute(
                "SELECT value FROM meta WHERE key = 'identity_mac'"
            ).fetchone()
            expected = self._identity_mac()
            if row is None:
                self.conn.execute(
                    "INSERT INTO meta(key, value) VALUES ('identity_mac', ?)",
                    (expected,),
                )
            elif not hmac.compare_digest(bytes(row["value"]), expected):
                raise TamperedReceiptError(
                    "store identity HMAC mismatch (wrong receipt key, policy, or lean_commit)"
                )
            self.conn.execute("COMMIT")
        except BaseException:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            raise

    def _refresh_in_tx(self, *, force: bool = False) -> bool:
        dv = int(self.conn.execute("PRAGMA data_version").fetchone()[0])
        tc = self.conn.total_changes
        if not force and self._data_version == dv and self._total_changes == tc:
            self._cache_hit_count += 1
            return True
        self._reload_from_db(dv, tc)
        return False

    @contextmanager
    def _read_snapshot(self, *, force: bool = False):
        if self.conn.in_transaction:
            yield self._refresh_in_tx(force=force)
            return
        self.conn.execute("BEGIN")
        try:
            yield self._refresh_in_tx(force=force)
        finally:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")

    def refresh(self, *, force: bool = False) -> bool:
        """Synchronize in-memory snapshot with SQLite via PRAGMA data_version.

        Returns True on cache hit (zero table scans), False when reloaded.
        """
        with self._read_snapshot(force=force) as cache_hit:
            return cache_hit

    def _row_to_block(self, row: sqlite3.Row) -> StoredBlock:
        verdict_json = str(row["verdict_json"])
        recipe_json = str(row["recipe_json"])
        direct_deps_json = str(row["direct_deps_json"])
        axioms_json = str(row["axioms_json"])
        return StoredBlock(
            block_id=str(row["block_id"]),
            const_name=str(row["const_name"]),
            mod_name=str(row["mod_name"]),
            family_id=str(row["family_id"]),
            slot=int(row["slot"]),
            statement=str(row["statement"]),
            statement_sha256=str(row["statement_sha256"]),
            olean_path=str(row["olean_path"]),
            olean_sha256=str(row["olean_sha256"]),
            verdict=json.loads(verdict_json),
            recipe=json.loads(recipe_json),
            direct_dep_ids=tuple(json.loads(direct_deps_json)),
            axioms=tuple(json.loads(axioms_json)),
            lean_commit=str(row["lean_commit"]),
            status=str(row["status"]),
            created_at_ns=int(row["created_at_ns"]),
            mac=bytes(row["mac"]),
            verdict_json=verdict_json,
            recipe_json=recipe_json,
            direct_deps_json=direct_deps_json,
            axioms_json=axioms_json,
        )

    def _reload_from_db(self, data_version: int, total_changes: int) -> None:
        blocks: dict[str, StoredBlock] = {}
        active_by_const: dict[tuple[str, str], str] = {}
        active_const_index: dict[str, list[str]] = defaultdict(list)
        parents: dict[str, tuple[str, ...]] = {}
        children: dict[str, set[str]] = defaultdict(set)

        for row in self.conn.execute("SELECT * FROM blocks"):
            blk = self._row_to_block(row)
            blocks[blk.block_id] = blk
            parents[blk.block_id] = blk.direct_dep_ids
            if blk.status == ACTIVE_STATUS:
                active_by_const[(blk.family_id, blk.const_name)] = blk.block_id
                active_const_index[blk.const_name].append(blk.block_id)

        edge_parents: dict[str, set[str]] = defaultdict(set)
        for row in self.conn.execute("SELECT parent_id, child_id FROM edges"):
            pid = str(row["parent_id"])
            cid = str(row["child_id"])
            if pid not in blocks or cid not in blocks:
                raise StoreIntegrityError(f"dangling edge ({pid} -> {cid})")
            children[pid].add(cid)
            edge_parents[cid].add(pid)

        for bid, blk in blocks.items():
            if edge_parents.get(bid, set()) != set(blk.direct_dep_ids):
                raise StoreIntegrityError(
                    f"edges table mismatch for block {bid}: "
                    f"edges={sorted(edge_parents.get(bid, set()))} vs deps={list(blk.direct_dep_ids)}"
                )

        self._blocks = blocks
        self._active_by_const = active_by_const
        self._active_const_index = active_const_index
        self._parents = parents
        self._children = children
        self._auth_memo.clear()
        self._scope_cache.clear()
        self._snapshot_epoch += 1
        self._data_version = data_version
        self._total_changes = total_changes
        self._reload_count += 1

    def _authorized(
        self,
        block_ids: Sequence[str],
        *,
        verify_olean_on_disk: bool = False,
        _disk_checked: set[str] | None = None,
    ) -> bool:
        """Snapshot-memoized authorization over the full transitive dependency closure.

        Verifies every block's HMAC, status, lean_commit, axiom allowlist, and
        transitive ancestors at most once per snapshot epoch. When
        verify_olean_on_disk is True, checks every block and transitive ancestor
        on disk once per authorization pass even if previously memoized in this
        snapshot. Raises TamperedReceiptError on HMAC tampering and
        OleanIntegrityError if disk checking detects a missing/corrupted .olean file.
        """
        visiting: set[str] = set()
        disk_checked: set[str] | None = None
        stored_root: Path | None = None
        if verify_olean_on_disk:
            disk_checked = _disk_checked if _disk_checked is not None else set()
            stored_root = self._resolve_stored_root()

        stack: list[tuple[str, Iterator[str]]] = []

        def enter(bid: str) -> bool:
            cached = self._auth_memo.get(bid) is True
            if cached and (disk_checked is None or bid in disk_checked):
                return True
            if bid in visiting:
                raise StoreIntegrityError(f"dependency cycle involving {bid}")
            blk = self._blocks.get(bid)
            if blk is None:
                return False
            if not cached:
                self._verify_block_mac(blk)
                if blk.status != ACTIVE_STATUS:
                    return False
                if blk.lean_commit != self.lean_commit:
                    return False
                if blk.verdict.get("ok") is not True:
                    return False
                if "sorryAx" in blk.axioms or not set(blk.axioms).issubset(ALLOWED_AXIOMS):
                    return False
            if disk_checked is not None:
                self._check_olean_file(blk, stored_root=stored_root)
            visiting.add(bid)
            stack.append((bid, iter(blk.direct_dep_ids)))
            return True

        for root_bid in block_ids:
            if not enter(root_bid):
                return False
            while stack:
                bid, parents = stack[-1]
                parent_id = next(parents, None)
                if parent_id is not None:
                    if not enter(parent_id):
                        return False
                else:
                    stack.pop()
                    visiting.remove(bid)
                    self._auth_memo[bid] = True
                    if disk_checked is not None:
                        disk_checked.add(bid)

        return True

    def _resolve_stored_root(self) -> Path | None:
        if self.stored_dir is None:
            return None
        try:
            return self.stored_dir.resolve()
        except (OSError, RuntimeError) as exc:
            raise OleanIntegrityError(
                f"unresolvable stored_dir {self.stored_dir}: {exc}"
            ) from exc

    @staticmethod
    def _check_olean_path_contained(
        olean_path: str | Path,
        *,
        label: str,
        stored_root: Path,
    ) -> Path:
        raw_path = Path(olean_path)
        if not raw_path.is_absolute():
            raise OleanIntegrityError(
                f"non-absolute .olean path for {label}: {str(olean_path)!r}"
            )
        try:
            resolved = raw_path.resolve(strict=False)
        except (OSError, RuntimeError) as exc:
            raise OleanIntegrityError(
                f"unresolvable .olean path for {label}: {raw_path}: {exc}"
            ) from exc
        if resolved == stored_root or not resolved.is_relative_to(stored_root):
            raise OleanIntegrityError(
                f".olean path escapes stored_dir for {label}: {raw_path}"
            )
        return resolved

    def _verify_olean_on_disk(
        self,
        olean_path: str | Path,
        expected_sha256: str,
        *,
        label: str,
        stored_root: Path | None = None,
    ) -> None:
        root = stored_root if stored_root is not None else self._resolve_stored_root()
        raw_path = Path(olean_path)
        if root is not None:
            self._check_olean_path_contained(raw_path, label=label, stored_root=root)
        try:
            disk_path = raw_path.resolve(strict=True)
        except (OSError, RuntimeError) as exc:
            raise OleanIntegrityError(
                f"missing or unreadable .olean file for {label}: {raw_path}: {exc}"
            ) from exc
        if root is not None and (disk_path == root or not disk_path.is_relative_to(root)):
            raise OleanIntegrityError(
                f".olean path escapes stored_dir for {label}: {raw_path}"
            )
        try:
            if not disk_path.is_file():
                raise OleanIntegrityError(
                    f"non-regular .olean path for {label}: {raw_path}"
                )
            actual = file_sha256(disk_path)
        except OleanIntegrityError:
            raise
        except OSError as exc:
            raise OleanIntegrityError(
                f"unreadable .olean file for {label}: {raw_path}: {exc}"
            ) from exc
        if not hmac.compare_digest(actual, expected_sha256):
            raise OleanIntegrityError(
                f".olean SHA-256 mismatch for {label}: "
                f"expected {expected_sha256}, got {actual}"
            )

    def _check_olean_file(
        self, blk: StoredBlock, *, stored_root: Path | None = None
    ) -> None:
        self._verify_olean_on_disk(
            blk.olean_path,
            blk.olean_sha256,
            label=f"{blk.block_id} ({blk.const_name})",
            stored_root=stored_root,
        )

    def admit(
        self,
        admission: BlockAdmission,
        *,
        verify_olean_on_disk: bool = True,
    ) -> StoredBlock:
        """Admit a single T0-verified block atomically."""
        return self.admit_batch([admission], verify_olean_on_disk=verify_olean_on_disk)[0]

    def admit_batch(
        self,
        admissions: Sequence[BlockAdmission],
        *,
        verify_olean_on_disk: bool = True,
    ) -> list[StoredBlock]:
        """Admit a batch of T0-verified blocks inside ONE BEGIN IMMEDIATE ... COMMIT."""
        if not admissions:
            return []

        now_ns = time.monotonic_ns()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.refresh()

            staged_blocks: dict[str, StoredBlock] = {}
            staged_active_const: dict[tuple[str, str], str] = {}
            rows_to_insert: list[tuple[Any, ...]] = []
            edges_to_insert: list[tuple[str, str]] = []
            ordered_out: list[StoredBlock] = []
            disk_checked: set[str] | None = set() if verify_olean_on_disk else None
            stored_root: Path | None = (
                self._resolve_stored_root() if verify_olean_on_disk else None
            )

            for adm in admissions:
                if adm.lean_commit != self.lean_commit:
                    raise StoreIntegrityError(
                        f"lean_commit mismatch: {adm.lean_commit!r} != {self.lean_commit!r}"
                    )
                if not isinstance(adm.verdict, Mapping) or adm.verdict.get("ok") is not True:
                    raise StoreIntegrityError(
                        f"cannot admit unverified block {adm.const_name!r}"
                    )
                axioms_raw = adm.verdict.get("axioms", [])
                if not isinstance(axioms_raw, (list, tuple)) or any(
                    type(a) is not str for a in axioms_raw
                ):
                    raise StoreIntegrityError("verdict['axioms'] must be list of strings")
                axioms = tuple(sorted(set(axioms_raw)))
                if "sorryAx" in axioms or not set(axioms).issubset(ALLOWED_AXIOMS):
                    raise StoreIntegrityError(
                        f"disallowed axioms for {adm.const_name}: {axioms}"
                    )
                if not is_hex64(adm.olean_sha256):
                    raise StoreIntegrityError(
                        f"invalid olean_sha256 for {adm.const_name}: {adm.olean_sha256!r}"
                    )

                # Resolve direct dependencies (IDs and/or active const_names)
                dep_id_set: set[str] = set(adm.direct_dep_ids)
                for dep_name in adm.direct_dep_names:
                    key = (adm.family_id, dep_name)
                    dep_bid = staged_active_const.get(key) or self._active_by_const.get(key)
                    if dep_bid is None:
                        raise UnauthorizedBlockError(
                            f"dependency {dep_name!r} not active in family {adm.family_id!r}"
                        )
                    dep_id_set.add(dep_bid)
                dep_ids = tuple(sorted(dep_id_set))

                for dep_bid in dep_ids:
                    if dep_bid in staged_blocks:
                        continue
                    if not self._authorized(
                        [dep_bid],
                        verify_olean_on_disk=verify_olean_on_disk,
                        _disk_checked=disk_checked,
                    ):
                        raise UnauthorizedBlockError(
                            f"dependency {dep_bid!r} is missing, inactive, or unauthorized"
                        )

                verdict_json = json.dumps(
                    adm.verdict, sort_keys=True, separators=(",", ":"), ensure_ascii=False
                )
                recipe_json = json.dumps(
                    adm.recipe, sort_keys=True, separators=(",", ":"), ensure_ascii=False
                )
                direct_deps_json = json.dumps(list(dep_ids), separators=(",", ":"))
                axioms_json = json.dumps(list(axioms), separators=(",", ":"))

                content_hash = compute_content_hash(
                    adm.statement,
                    json.dumps([adm.recipe, adm.verdict], sort_keys=True, separators=(",", ":")),
                    dep_ids,
                )
                block_id = adm.block_id if adm.block_id is not None else make_block_id(content_hash)
                if not is_block_id(block_id):
                    raise ValueError(f"invalid block_id: {block_id!r}")
                if block_id in self._blocks or block_id in staged_blocks:
                    raise StoreIntegrityError(f"duplicate block_id: {block_id}")

                const_key = (adm.family_id, adm.const_name)
                if const_key in self._active_by_const or const_key in staged_active_const:
                    raise StoreIntegrityError(
                        f"duplicate active const_name {adm.const_name!r} in family {adm.family_id!r}"
                    )

                mod_name = (
                    adm.mod_name if adm.mod_name is not None else mod_name_for_block_id(block_id)
                )
                olean_path_str = str(Path(adm.olean_path))
                if verify_olean_on_disk:
                    self._verify_olean_on_disk(
                        olean_path_str,
                        adm.olean_sha256,
                        label=f"{block_id} ({adm.const_name})",
                        stored_root=stored_root,
                    )

                stmt_sha = compute_statement_sha256(adm.statement)
                mac = self._compute_row_mac(
                    block_id=block_id,
                    const_name=adm.const_name,
                    mod_name=mod_name,
                    family_id=adm.family_id,
                    slot=int(adm.slot),
                    statement=adm.statement,
                    statement_sha256=stmt_sha,
                    olean_path=olean_path_str,
                    olean_sha256=adm.olean_sha256,
                    verdict_json=verdict_json,
                    recipe_json=recipe_json,
                    direct_deps_json=direct_deps_json,
                    axioms_json=axioms_json,
                    lean_commit=adm.lean_commit,
                    status=ACTIVE_STATUS,
                )

                blk = StoredBlock(
                    block_id=block_id,
                    const_name=adm.const_name,
                    mod_name=mod_name,
                    family_id=adm.family_id,
                    slot=int(adm.slot),
                    statement=adm.statement,
                    statement_sha256=stmt_sha,
                    olean_path=olean_path_str,
                    olean_sha256=adm.olean_sha256,
                    verdict=dict(adm.verdict),
                    recipe=dict(adm.recipe),
                    direct_dep_ids=dep_ids,
                    axioms=axioms,
                    lean_commit=adm.lean_commit,
                    status=ACTIVE_STATUS,
                    created_at_ns=now_ns,
                    mac=mac,
                    verdict_json=verdict_json,
                    recipe_json=recipe_json,
                    direct_deps_json=direct_deps_json,
                    axioms_json=axioms_json,
                )
                staged_blocks[block_id] = blk
                staged_active_const[const_key] = block_id
                ordered_out.append(blk)

                rows_to_insert.append(
                    (
                        blk.block_id,
                        blk.const_name,
                        blk.mod_name,
                        blk.family_id,
                        blk.slot,
                        blk.statement,
                        blk.statement_sha256,
                        blk.olean_path,
                        blk.olean_sha256,
                        blk.verdict_json,
                        blk.recipe_json,
                        blk.direct_deps_json,
                        blk.axioms_json,
                        blk.lean_commit,
                        blk.status,
                        blk.created_at_ns,
                        blk.mac,
                    )
                )
                for dep_bid in dep_ids:
                    edges_to_insert.append((dep_bid, block_id))

            self.conn.executemany(
                """
                INSERT INTO blocks (
                    block_id, const_name, mod_name, family_id, slot,
                    statement, statement_sha256, olean_path, olean_sha256,
                    verdict_json, recipe_json, direct_deps_json, axioms_json,
                    lean_commit, status, created_at_ns, mac
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows_to_insert,
            )
            if edges_to_insert:
                self.conn.executemany(
                    "INSERT INTO edges (parent_id, child_id) VALUES (?, ?)",
                    edges_to_insert,
                )
            tx_data_version = int(
                self.conn.execute("PRAGMA data_version").fetchone()[0]
            )
            tx_total_changes = self.conn.total_changes
            self.conn.execute("COMMIT")

            # Incremental in-memory cache update (avoids full-table rescan)
            for blk in ordered_out:
                self._blocks[blk.block_id] = blk
                self._active_by_const[(blk.family_id, blk.const_name)] = blk.block_id
                self._active_const_index[blk.const_name].append(blk.block_id)
                self._parents[blk.block_id] = blk.direct_dep_ids
                for dep_bid in blk.direct_dep_ids:
                    self._children[dep_bid].add(blk.block_id)
                self._auth_memo[blk.block_id] = True
            self._scope_cache.clear()
            self._snapshot_epoch += 1
            self._total_changes = tx_total_changes
            self._data_version = tx_data_version
            return ordered_out
        except BaseException:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            self.refresh(force=True)
            raise

    def withdraw(
        self,
        const_name: str,
        *,
        family_id: str | None = None,
        include_script_mentions: bool = True,
    ) -> WithdrawReport:
        """Instantly cascade retirement to all transitive dependents in SQLite.

        Never modifies, deletes, or recompiles any surviving independent .olean file.
        """
        start_ns = time.monotonic_ns()
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.refresh()
            if family_id is not None:
                root_bid = self._active_by_const.get((family_id, const_name))
                root_ids = [root_bid] if root_bid is not None else []
            else:
                root_ids = list(self._active_const_index.get(const_name, ()))
            if not root_ids:
                raise KeyError(
                    f"no active block found for const_name={const_name!r}, family_id={family_id!r}"
                )

            # Verify receipts of roots before transitioning
            for bid in root_ids:
                self._verify_block_mac(self._blocks[bid])

            kernel_retired: set[str] = set(root_ids)
            queue: deque[str] = deque(root_ids)
            while queue:
                cur = queue.popleft()
                for child_id in self._children.get(cur, ()):
                    child = self._blocks[child_id]
                    if child.status == ACTIVE_STATUS and child_id not in kernel_retired:
                        kernel_retired.add(child_id)
                        queue.append(child_id)

            all_retired = set(kernel_retired)
            extra_script_ids: set[str] = set()
            if include_script_mentions:
                affected_families = {self._blocks[bid].family_id for bid in all_retired}
                while True:
                    retired_names = {self._blocks[bid].const_name for bid in all_retired}
                    patterns = [_compile_lean_name_pattern(nm) for nm in retired_names]
                    newly_found: list[str] = []
                    for (fam, _cname), bid in list(self._active_by_const.items()):
                        if fam not in affected_families or bid in all_retired:
                            continue
                        blk = self._blocks[bid]
                        script = str(blk.recipe.get("script", ""))
                        if script and any(pat.search(script) for pat in patterns):
                            newly_found.append(bid)
                    if not newly_found:
                        break
                    for bid in newly_found:
                        if bid not in all_retired:
                            all_retired.add(bid)
                            extra_script_ids.add(bid)
                            q2: deque[str] = deque([bid])
                            while q2:
                                cur = q2.popleft()
                                for child_id in self._children.get(cur, ()):
                                    child = self._blocks[child_id]
                                    if child.status == ACTIVE_STATUS and child_id not in all_retired:
                                        all_retired.add(child_id)
                                        extra_script_ids.add(child_id)
                                        q2.append(child_id)

            root_set = set(root_ids)
            updates: list[tuple[str, bytes, str]] = []
            updated_blocks: dict[str, StoredBlock] = {}
            for bid in sorted(all_retired):
                blk = self._blocks[bid]
                self._verify_block_mac(blk)
                new_status = "retracted" if bid in root_set else "suspect"
                new_mac = self._compute_row_mac(
                    block_id=blk.block_id,
                    const_name=blk.const_name,
                    mod_name=blk.mod_name,
                    family_id=blk.family_id,
                    slot=blk.slot,
                    statement=blk.statement,
                    statement_sha256=blk.statement_sha256,
                    olean_path=blk.olean_path,
                    olean_sha256=blk.olean_sha256,
                    verdict_json=blk.verdict_json,
                    recipe_json=blk.recipe_json,
                    direct_deps_json=blk.direct_deps_json,
                    axioms_json=blk.axioms_json,
                    lean_commit=blk.lean_commit,
                    status=new_status,
                )
                updates.append((new_status, new_mac, bid))
                updated_blocks[bid] = StoredBlock(
                    block_id=blk.block_id,
                    const_name=blk.const_name,
                    mod_name=blk.mod_name,
                    family_id=blk.family_id,
                    slot=blk.slot,
                    statement=blk.statement,
                    statement_sha256=blk.statement_sha256,
                    olean_path=blk.olean_path,
                    olean_sha256=blk.olean_sha256,
                    verdict=blk.verdict,
                    recipe=blk.recipe,
                    direct_dep_ids=blk.direct_dep_ids,
                    axioms=blk.axioms,
                    lean_commit=blk.lean_commit,
                    status=new_status,
                    created_at_ns=blk.created_at_ns,
                    mac=new_mac,
                    verdict_json=blk.verdict_json,
                    recipe_json=blk.recipe_json,
                    direct_deps_json=blk.direct_deps_json,
                    axioms_json=blk.axioms_json,
                )

            self.conn.executemany(
                "UPDATE blocks SET status = ?, mac = ? WHERE block_id = ?",
                updates,
            )
            tx_data_version = int(
                self.conn.execute("PRAGMA data_version").fetchone()[0]
            )
            tx_total_changes = self.conn.total_changes
            self.conn.execute("COMMIT")

            for bid, new_blk in updated_blocks.items():
                self._blocks[bid] = new_blk
                self._active_by_const.pop((new_blk.family_id, new_blk.const_name), None)
                lst = self._active_const_index.get(new_blk.const_name)
                if lst is not None:
                    self._active_const_index[new_blk.const_name] = [
                        x for x in lst if x != bid
                    ]
                    if not self._active_const_index[new_blk.const_name]:
                        del self._active_const_index[new_blk.const_name]
                self._auth_memo.pop(bid, None)

            self._scope_cache.clear()
            self._snapshot_epoch += 1
            self._total_changes = tx_total_changes
            self._data_version = tx_data_version
            elapsed_ns = time.monotonic_ns() - start_ns
            return WithdrawReport(
                root_const_name=const_name,
                retired_block_ids=tuple(sorted(all_retired)),
                retired_const_names=tuple(
                    sorted(self._blocks[bid].const_name for bid in all_retired)
                ),
                extra_script_retired=tuple(
                    sorted(self._blocks[bid].const_name for bid in extra_script_ids)
                ),
                surviving_active_count=len(self._active_by_const),
                elapsed_ns=elapsed_ns,
            )
        except BaseException:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
            self.refresh(force=True)
            raise

    def get_block(self, block_id: str, *, verify_receipt: bool = True) -> StoredBlock | None:
        with self._read_snapshot():
            blk = self._blocks.get(block_id)
            if blk is None:
                return None
            if verify_receipt:
                self._verify_block_mac(blk)
            return blk

    def get_active_by_name(
        self, const_name: str, *, family_id: str | None = None
    ) -> StoredBlock | None:
        with self._read_snapshot():
            bid = self._resolve_active_id(const_name, family_id=family_id)
            if bid is None:
                return None
            if not self._authorized([bid]):
                return None
            return self._blocks[bid]

    def _resolve_active_id(
        self, const_name: str, *, family_id: str | None = None
    ) -> str | None:
        if family_id is not None:
            return self._active_by_const.get((family_id, const_name))
        matches = self._active_const_index.get(const_name)
        if not matches:
            return None
        if len(matches) > 1:
            raise ValueError(
                f"ambiguous const_name {const_name!r} across multiple families; specify family_id"
            )
        return matches[0]

    def list_active(
        self, *, family_id: str | None = None, max_slot: int | None = None
    ) -> list[StoredBlock]:
        with self._read_snapshot():
            out: list[StoredBlock] = []
            for (fam, _cname), bid in self._active_by_const.items():
                if family_id is not None and fam != family_id:
                    continue
                blk = self._blocks[bid]
                if max_slot is not None and blk.slot >= max_slot:
                    continue
                out.append(blk)
            out.sort(key=lambda b: (b.family_id, b.slot, b.const_name, b.block_id))
            return out

    def retired_const_names(self, *, family_id: str | None = None) -> list[str]:
        with self._read_snapshot():
            active_names = {
                cname
                for fam, cname in self._active_by_const
                if family_id is None or fam == family_id
            }
            retired = {
                blk.const_name
                for blk in self._blocks.values()
                if blk.status != ACTIVE_STATUS
                and (family_id is None or blk.family_id == family_id)
                and blk.const_name not in active_names
            }
            return sorted(retired)

    def is_authorized(
        self,
        block_ids: Sequence[str],
        *,
        verify_olean_on_disk: bool = False,
    ) -> bool:
        with self._read_snapshot():
            return self._authorized(block_ids, verify_olean_on_disk=verify_olean_on_disk)

    def verify_all_receipts(self, *, verify_olean_on_disk: bool = False) -> int:
        """Audit HMAC receipts on every row (active and inactive) in the database."""
        with self._read_snapshot():
            disk_checked: set[str] | None = set() if verify_olean_on_disk else None
            for blk in self._blocks.values():
                self._verify_block_mac(blk)
                if blk.status == ACTIVE_STATUS:
                    if not self._authorized(
                        [blk.block_id],
                        verify_olean_on_disk=verify_olean_on_disk,
                        _disk_checked=disk_checked,
                    ):
                        raise UnauthorizedBlockError(
                            f"active block {blk.block_id} failed transitive authorization"
                        )
            return len(self._blocks)

    def scope_sha256(
        self,
        *,
        family_id: str | None = None,
        max_slot: int | None = None,
    ) -> str:
        """Canonical SHA-256 digest of active eligible (const_name, block_id, olean_sha256).

        Replaces dev.7's inline events[0]['prior'] dump so event size is O(1) at N=10^6.
        """
        with self._read_snapshot():
            cache_key = (family_id, max_slot)
            cached = self._scope_cache.get(cache_key)
            if cached is not None:
                return cached
            tuples: list[tuple[str, str, str]] = []
            for (fam, _cname), bid in self._active_by_const.items():
                if family_id is not None and fam != family_id:
                    continue
                blk = self._blocks[bid]
                if max_slot is not None and blk.slot >= max_slot:
                    continue
                tuples.append((blk.const_name, blk.block_id, blk.olean_sha256))
            tuples.sort()
            h = hashlib.sha256()
            for cname, bid, osha in tuples:
                h.update(cname.encode("utf-8"))
                h.update(b"\x00")
                h.update(bid.encode("utf-8"))
                h.update(b"\x00")
                h.update(osha.encode("utf-8"))
                h.update(b"\n")
            digest = h.hexdigest()
            self._scope_cache[cache_key] = digest
            return digest

    def compact_scope_event(
        self,
        visible_names: Sequence[str],
        *,
        family_id: str | None = None,
        max_slot: int | None = None,
    ) -> dict[str, Any]:
        """Return compact O(1)-size scope commitment payload for start events."""
        with self._read_snapshot():
            scope = self.scope_sha256(family_id=family_id, max_slot=max_slot)
            eligible_count = sum(
                1
                for (fam, _cname), bid in self._active_by_const.items()
                if (family_id is None or fam == family_id)
                and (max_slot is None or self._blocks[bid].slot < max_slot)
            )
            return {
                "scope_sha256": scope,
                "eligible": eligible_count,
                "visible": list(visible_names),
            }

    def authorized_closure_refs(
        self,
        visible_names: Sequence[str],
        *,
        family_id: str | None = None,
        max_slot: int | None = None,
        held: Sequence[str] = (),
        verify_olean_on_disk: bool = False,
    ) -> list[StoredRef]:
        """Return minimal topologically sorted StoredRef list for visible blocks + active ancestors.

        Fails closed with TamperedReceiptError, UnauthorizedBlockError, or
        OleanIntegrityError if any visible block or transitive ancestor is
        tampered, missing, inactive, outside family/slot/held scope, escaped
        from configured stored_dir, unreadable, or SHA-256 mismatched.
        """
        if max_slot is not None and (type(max_slot) is not int or max_slot < 0):
            raise UnauthorizedBlockError(
                f"max_slot must be a non-negative int, got {max_slot!r}"
            )
        held_set = set(held)
        with self._read_snapshot():
            root_ids: list[str] = []
            for cname in visible_names:
                bid = self._resolve_active_id(cname, family_id=family_id)
                if bid is None:
                    raise UnauthorizedBlockError(
                        f"requested visible block {cname!r} is missing or inactive"
                    )
                root_ids.append(bid)

            # Key safety first: verify receipts, active status, commit, axioms, and cycles
            # before trusting scope fields or reading disk artifacts.
            if not self._authorized(root_ids, verify_olean_on_disk=False):
                raise UnauthorizedBlockError(
                    f"one or more visible blocks failed authorization: {list(visible_names)}"
                )

            # Collect minimal transitive ancestor closure
            closure_ids: set[str] = set()
            stack = list(root_ids)
            while stack:
                bid = stack.pop()
                if bid in closure_ids:
                    continue
                closure_ids.add(bid)
                for pid in self._parents.get(bid, ()):
                    if pid not in closure_ids:
                        stack.append(pid)

            # Deterministic topological sort (Kahn's algorithm, ancestors before children)
            in_degree: dict[str, int] = {}
            sub_children: dict[str, list[str]] = defaultdict(list)
            for bid in closure_ids:
                deps = [p for p in self._parents.get(bid, ()) if p in closure_ids]
                in_degree[bid] = len(deps)
                for p in deps:
                    sub_children[p].append(bid)

            def sort_key(bid: str) -> tuple[int, str, str]:
                b = self._blocks[bid]
                return (b.slot, b.const_name, b.block_id)

            ready = sorted([bid for bid, deg in in_degree.items() if deg == 0], key=sort_key)
            ordered_blocks: list[StoredBlock] = []
            while ready:
                bid = ready.pop(0)
                ordered_blocks.append(self._blocks[bid])
                added = False
                for cid in sub_children.get(bid, ()):
                    in_degree[cid] -= 1
                    if in_degree[cid] == 0:
                        ready.append(cid)
                        added = True
                if added:
                    ready.sort(key=sort_key)

            if len(ordered_blocks) != len(closure_ids):
                raise StoreIntegrityError("cycle detected in authorized_closure_refs")

            stored_root = self._resolve_stored_root()

            for blk in ordered_blocks:
                if family_id is not None and blk.family_id != family_id:
                    raise UnauthorizedBlockError(
                        f"block {blk.block_id} ({blk.const_name}) belongs to family "
                        f"{blk.family_id!r}, expected {family_id!r}"
                    )
                if max_slot is not None and (blk.slot < 0 or blk.slot >= max_slot):
                    raise UnauthorizedBlockError(
                        f"block {blk.block_id} ({blk.const_name}) slot {blk.slot} "
                        f"outside [0, {max_slot})"
                    )
                if held_set and blk.const_name in held_set:
                    raise UnauthorizedBlockError(
                        f"block {blk.block_id} ({blk.const_name}) is held"
                    )
                if stored_root is not None:
                    self._check_olean_path_contained(
                        blk.olean_path,
                        label=f"{blk.block_id} ({blk.const_name})",
                        stored_root=stored_root,
                    )

            if verify_olean_on_disk:
                for blk in ordered_blocks:
                    self._check_olean_file(blk, stored_root=stored_root)

            return [blk.to_stored_ref() for blk in ordered_blocks]

    def audit_toolchain_drift(
        self,
        *,
        target_lean_commit: str | None = None,
        target_toolchain: str | None = None,
        family_id: str | None = None,
    ) -> ToolchainDriftReport:
        """Identify active blocks whose pinned Lean commit or toolchain differs from target.

        Treats a Lean toolchain upgrade (e.g., v4.36.0 -> v4.37.1) as an upstream change.
        """
        eff_commit = (target_lean_commit or self.lean_commit).strip()
        eff_tc = normalize_lean_toolchain(target_toolchain or DEFAULT_LEAN_TOOLCHAIN)
        with self._read_snapshot():
            active = self.list_active(family_id=family_id)
            drifted_ids: list[str] = []
            drifted_names: list[str] = []
            matching = 0
            for blk in active:
                blk_tc_raw = blk.recipe.get("lean_toolchain")
                tc_mismatch = bool(
                    target_toolchain
                    and blk_tc_raw
                    and normalize_lean_toolchain(str(blk_tc_raw)).lower() != eff_tc.lower()
                )
                commit_mismatch = bool(eff_commit and blk.lean_commit != eff_commit)
                if commit_mismatch or tc_mismatch:
                    drifted_ids.append(blk.block_id)
                    drifted_names.append(blk.const_name)
                else:
                    matching += 1
            return ToolchainDriftReport(
                target_lean_commit=eff_commit,
                target_toolchain=eff_tc,
                matching_active_count=matching,
                drifted_block_ids=tuple(sorted(drifted_ids)),
                drifted_const_names=tuple(sorted(drifted_names)),
                surviving_active_count=matching,
            )

    def retract_on_toolchain_change(
        self,
        *,
        target_lean_commit: str | None = None,
        target_toolchain: str | None = None,
        family_id: str | None = None,
    ) -> ToolchainDriftReport:
        """Retract all active blocks pinned to a stale Lean toolchain/commit and cascade to dependents."""
        drift = self.audit_toolchain_drift(
            target_lean_commit=target_lean_commit,
            target_toolchain=target_toolchain,
            family_id=family_id,
        )
        if not drift.drifted_block_ids:
            return drift

        retired_ids: set[str] = set()
        retired_names: set[str] = set()
        for cname in drift.drifted_const_names:
            # Skip if already transitively retired by an earlier root in this cascade
            with self._read_snapshot():
                still_active = (
                    (family_id, cname) in self._active_by_const
                    if family_id is not None
                    else bool(self._active_const_index.get(cname))
                )
            if not still_active:
                continue
            rep = self.withdraw(cname, family_id=family_id, include_script_mentions=True)
            retired_ids.update(rep.retired_block_ids)
            retired_names.update(rep.retired_const_names)

        with self._read_snapshot():
            surviving = len(self.list_active(family_id=family_id))
        return ToolchainDriftReport(
            target_lean_commit=drift.target_lean_commit,
            target_toolchain=drift.target_toolchain,
            matching_active_count=drift.matching_active_count,
            drifted_block_ids=drift.drifted_block_ids,
            drifted_const_names=drift.drifted_const_names,
            retired_block_ids=tuple(sorted(retired_ids)),
            retired_const_names=tuple(sorted(retired_names)),
            surviving_active_count=surviving,
        )
