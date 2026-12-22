"""Read-only store snapshot views for VBM v9 (compatible with v8 SQLite stores).

Supports two read-only access modes against IncrementalVbmStore databases:
1. LiveStoreView: wraps an existing IncrementalVbmStore in a read-only
   BEGIN/ROLLBACK snapshot, calling public store methods and asserting zero
   SQLite write changes (total_changes delta == 0).
2. ReadOnlySqliteView: opens a file-backed SQLite WAL database with URI
   mode=ro and PRAGMA query_only=ON, verifies identity_mac and per-row
   HMAC-SHA256 receipts, and reloads automatically when PRAGMA data_version
   advances from commits in other processes.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
import hashlib
import hmac
import json
from pathlib import Path
import sqlite3
from typing import Protocol
from urllib.parse import quote

from vbm_v9.protocol import LEAN_COMMIT
from vbm_v9.store import (
    ACTIVE_STATUS,
    STORE_POLICY_V8,
    IncrementalVbmStore,
    StoreIntegrityError,
    StoredBlock,
    TamperedReceiptError,
)

from .models import RejectionCode


@dataclass(frozen=True)
class StoreSnapshot:
    """Consistent read-only snapshot of store state for one authorization check."""

    scope_sha256: str
    data_version: int
    sql_changes_delta: int
    stored_dir: Path | None
    store_lean_commit: str
    blocks_by_id: dict[str, StoredBlock]
    active_by_family_const: dict[tuple[str, str], str]
    candidate_rows: tuple[StoredBlock, ...]
    integrity_error: tuple[RejectionCode, str] | None = None


class VbmStoreView(Protocol):
    """Read-only interface consumed by ReadOnlyPreviewAdapter."""

    def read_snapshot(
        self,
        *,
        authorized_families: frozenset[str],
        primary_family_id: str,
        max_slot: int,
        candidate_const_name: str | None = None,
        block_ids: Sequence[str] = (),
    ) -> StoreSnapshot: ...


def _compute_multi_family_scope_sha256(
    active_blocks: Sequence[StoredBlock],
    *,
    authorized_families: frozenset[str],
    primary_family_id: str,
    max_slot: int,
) -> str:
    """Exact match to IncrementalVbmStore.scope_sha256 for single-family scopes.

    When extra_allowed_dep_families is present, hashes each authorized family's
    canonical tuples with family disambiguation so cross-family withdrawals
    always change the scope digest.
    """
    if authorized_families == frozenset({primary_family_id}):
        tuples = sorted(
            (b.const_name, b.block_id, b.olean_sha256)
            for b in active_blocks
            if b.family_id == primary_family_id and b.slot < max_slot
        )
        h = hashlib.sha256()
        for cname, bid, osha in tuples:
            h.update(cname.encode("utf-8"))
            h.update(b"\x00")
            h.update(bid.encode("utf-8"))
            h.update(b"\x00")
            h.update(osha.encode("utf-8"))
            h.update(b"\n")
        return h.hexdigest()

    tuples_multi = sorted(
        (b.family_id, b.const_name, b.block_id, b.olean_sha256)
        for b in active_blocks
        if b.family_id in authorized_families and b.slot < max_slot
    )
    h = hashlib.sha256()
    for fam, cname, bid, osha in tuples_multi:
        h.update(fam.encode("utf-8"))
        h.update(b"\x00")
        h.update(cname.encode("utf-8"))
        h.update(b"\x00")
        h.update(bid.encode("utf-8"))
        h.update(b"\x00")
        h.update(osha.encode("utf-8"))
        h.update(b"\n")
    return h.hexdigest()


class LiveStoreView:
    """Read-only view over an existing vbm_v9.store.IncrementalVbmStore."""

    def __init__(self, store: IncrementalVbmStore) -> None:
        if not isinstance(store, IncrementalVbmStore):
            raise TypeError(f"expected IncrementalVbmStore, got {type(store).__name__}")
        self.store = store

    def read_snapshot(
        self,
        *,
        authorized_families: frozenset[str],
        primary_family_id: str,
        max_slot: int,
        candidate_const_name: str | None = None,
        block_ids: Sequence[str] = (),
    ) -> StoreSnapshot:
        conn = self.store.conn
        tc_before = conn.total_changes
        started_tx = False
        if not conn.in_transaction:
            conn.execute("BEGIN")
            started_tx = True
        try:
            dv = int(conn.execute("PRAGMA data_version").fetchone()[0])
            try:
                self.store.refresh()
            except TamperedReceiptError as exc:
                return self._error_snapshot(
                    dv, tc_before, RejectionCode.RECEIPT_TAMPERED, str(exc)
                )
            except (StoreIntegrityError, sqlite3.Error, ValueError) as exc:
                return self._error_snapshot(
                    dv, tc_before, RejectionCode.STORE_INTEGRITY_ERROR, str(exc)
                )

            if authorized_families == frozenset({primary_family_id}):
                scope = self.store.scope_sha256(
                    family_id=primary_family_id, max_slot=max_slot
                )
            else:
                scope = _compute_multi_family_scope_sha256(
                    self.store.list_active(max_slot=max_slot),
                    authorized_families=authorized_families,
                    primary_family_id=primary_family_id,
                    max_slot=max_slot,
                )

            active_by_family_const: dict[tuple[str, str], str] = {}
            for blk in self.store.list_active():
                active_by_family_const[(blk.family_id, blk.const_name)] = blk.block_id

            needed_ids: list[str] = list(block_ids)
            candidate_row_ids: list[str] = []
            if candidate_const_name is not None:
                rows = conn.execute(
                    "SELECT block_id FROM blocks WHERE const_name = ? ORDER BY family_id, slot, block_id",
                    (candidate_const_name,),
                ).fetchall()
                candidate_row_ids = [str(r["block_id"]) for r in rows]
                needed_ids.extend(candidate_row_ids)

            blocks_by_id: dict[str, StoredBlock] = {}
            stack = list(dict.fromkeys(needed_ids))
            while stack:
                bid = stack.pop()
                if bid in blocks_by_id:
                    continue
                try:
                    blk = self.store.get_block(bid, verify_receipt=True)
                except TamperedReceiptError as exc:
                    return self._error_snapshot(
                        dv, tc_before, RejectionCode.RECEIPT_TAMPERED, str(exc), scope=scope
                    )
                except (StoreIntegrityError, sqlite3.Error, ValueError) as exc:
                    return self._error_snapshot(
                        dv, tc_before, RejectionCode.STORE_INTEGRITY_ERROR, str(exc), scope=scope
                    )
                if blk is None:
                    continue
                blocks_by_id[bid] = blk
                for parent_id in blk.direct_dep_ids:
                    if parent_id not in blocks_by_id:
                        stack.append(parent_id)

            candidate_rows = tuple(
                blocks_by_id[bid] for bid in candidate_row_ids if bid in blocks_by_id
            )
            delta = conn.total_changes - tc_before
            err = (
                (RejectionCode.STORE_MUTATED, f"read-only snapshot recorded {delta} SQL changes")
                if delta != 0
                else None
            )
            return StoreSnapshot(
                scope_sha256=scope,
                data_version=dv,
                sql_changes_delta=delta,
                stored_dir=self.store.stored_dir,
                store_lean_commit=self.store.lean_commit,
                blocks_by_id=blocks_by_id,
                active_by_family_const=active_by_family_const,
                candidate_rows=candidate_rows,
                integrity_error=err,
            )
        finally:
            if started_tx and conn.in_transaction:
                conn.execute("ROLLBACK")

    def _error_snapshot(
        self,
        dv: int,
        tc_before: int,
        code: RejectionCode,
        detail: str,
        *,
        scope: str = "",
    ) -> StoreSnapshot:
        return StoreSnapshot(
            scope_sha256=scope,
            data_version=dv,
            sql_changes_delta=self.store.conn.total_changes - tc_before,
            stored_dir=self.store.stored_dir,
            store_lean_commit=self.store.lean_commit,
            blocks_by_id={},
            active_by_family_const={},
            candidate_rows=(),
            integrity_error=(code, detail),
        )


class ReadOnlySqliteView:
    """True OS/SQLite read-only reader (mode=ro + PRAGMA query_only=ON) for VBM WAL DBs.

    Intended for sibling worker processes sharing a file-backed IncrementalVbmStore
    without acquiring write locks. Keeps the v8 store identity tag and policy
    verbatim for direct compatibility with existing v8 and v9 SQLite stores.
    Detects cross-process withdrawals on the next read via PRAGMA data_version.
    """

    def __init__(
        self,
        db_path: str | Path,
        *,
        stored_dir: str | Path | None = None,
        receipt_key: bytes | None = None,
        lean_commit: str = LEAN_COMMIT,
        policy: str = STORE_POLICY_V8,
    ) -> None:
        self.db_path = Path(db_path).resolve()
        if not self.db_path.is_file():
            raise FileNotFoundError(f"VBM store database does not exist: {self.db_path}")
        self.stored_dir = Path(stored_dir).resolve() if stored_dir is not None else None
        self.lean_commit = lean_commit
        self.policy = policy
        self._key = (
            receipt_key if receipt_key is not None else self._load_receipt_key(self.db_path)
        )
        if type(self._key) is not bytes or len(self._key) < 32:
            raise ValueError("receipt_key must be bytes with length >= 32")

        uri = f"file:{quote(str(self.db_path))}?mode=ro"
        self.conn = sqlite3.connect(uri, uri=True, isolation_level=None)
        try:
            self.conn.row_factory = sqlite3.Row
            self.conn.execute("PRAGMA query_only = ON")
            self.conn.execute("PRAGMA busy_timeout = 15000")

            self._blocks: dict[str, StoredBlock] = {}
            self._active_by_family_const: dict[tuple[str, str], str] = {}
            self._by_const_name: dict[str, list[str]] = defaultdict(list)
            self._data_version: int | None = None
            self._reload_count: int = 0
            self._cache_hit_count: int = 0

            self.conn.execute("BEGIN")
            try:
                self._reload_inside_tx(force=True)
            finally:
                if self.conn.in_transaction:
                    self.conn.execute("ROLLBACK")
        except BaseException:
            self.conn.close()
            raise

    @staticmethod
    def _load_receipt_key(db_path: Path) -> bytes:
        key_path = Path(str(db_path) + ".receipt-key")
        if not key_path.is_file():
            raise TamperedReceiptError(f"missing receipt key file: {key_path}")
        key = key_path.read_bytes()
        if len(key) < 32:
            raise TamperedReceiptError("receipt key file is shorter than 32 bytes")
        return key

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> ReadOnlySqliteView:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @property
    def reload_count(self) -> int:
        return self._reload_count

    @property
    def cache_hit_count(self) -> int:
        return self._cache_hit_count

    def _identity_mac(self) -> bytes:
        payload = json.dumps(
            ["vbm_v8_store_identity", self.policy, self.lean_commit],
            separators=(",", ":"),
        ).encode("utf-8")
        return hmac.digest(self._key, payload, "sha256")

    def _compute_row_mac(self, blk: StoredBlock) -> bytes:
        payload = json.dumps(
            [
                self.policy,
                blk.lean_commit,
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
                blk.status,
            ],
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        return hmac.digest(self._key, payload, "sha256")

    def _verify_block_mac(self, blk: StoredBlock) -> None:
        expected = self._compute_row_mac(blk)
        if not hmac.compare_digest(blk.mac, expected):
            raise TamperedReceiptError(
                f"HMAC receipt verification failed for block {blk.block_id} ({blk.const_name})"
            )

    @staticmethod
    def _row_to_block(row: sqlite3.Row) -> StoredBlock:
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

    def _reload_inside_tx(self, *, force: bool = False) -> int:
        dv = int(self.conn.execute("PRAGMA data_version").fetchone()[0])
        if not force and self._data_version == dv:
            self._cache_hit_count += 1
            return dv

        row = self.conn.execute(
            "SELECT value FROM meta WHERE key = 'identity_mac'"
        ).fetchone()
        if row is None or not hmac.compare_digest(bytes(row["value"]), self._identity_mac()):
            raise TamperedReceiptError(
                "store identity HMAC mismatch (wrong receipt key, policy, or lean_commit)"
            )

        blocks: dict[str, StoredBlock] = {}
        active_by_fc: dict[tuple[str, str], str] = {}
        by_const: dict[str, list[str]] = defaultdict(list)

        for db_row in self.conn.execute(
            "SELECT * FROM blocks ORDER BY family_id, slot, block_id"
        ):
            blk = self._row_to_block(db_row)
            blocks[blk.block_id] = blk
            by_const[blk.const_name].append(blk.block_id)
            if blk.status == ACTIVE_STATUS:
                key = (blk.family_id, blk.const_name)
                if key in active_by_fc:
                    raise StoreIntegrityError(
                        f"duplicate active const_name {blk.const_name!r} in family {blk.family_id!r}"
                    )
                active_by_fc[key] = blk.block_id

        edge_parents: dict[str, set[str]] = defaultdict(set)
        for edge_row in self.conn.execute("SELECT parent_id, child_id FROM edges"):
            pid = str(edge_row["parent_id"])
            cid = str(edge_row["child_id"])
            if pid not in blocks or cid not in blocks:
                raise StoreIntegrityError(f"dangling edge ({pid} -> {cid})")
            edge_parents[cid].add(pid)

        for bid, blk in blocks.items():
            if edge_parents.get(bid, set()) != set(blk.direct_dep_ids):
                raise StoreIntegrityError(f"edges table mismatch for block {bid}")

        self._blocks = blocks
        self._active_by_family_const = active_by_fc
        self._by_const_name = by_const
        self._data_version = dv
        self._reload_count += 1
        return dv

    def read_snapshot(
        self,
        *,
        authorized_families: frozenset[str],
        primary_family_id: str,
        max_slot: int,
        candidate_const_name: str | None = None,
        block_ids: Sequence[str] = (),
    ) -> StoreSnapshot:
        tc_before = self.conn.total_changes
        self.conn.execute("BEGIN")
        try:
            try:
                dv = self._reload_inside_tx(force=False)
            except TamperedReceiptError as exc:
                return StoreSnapshot(
                    scope_sha256="",
                    data_version=self._data_version or 0,
                    sql_changes_delta=self.conn.total_changes - tc_before,
                    stored_dir=self.stored_dir,
                    store_lean_commit=self.lean_commit,
                    blocks_by_id={},
                    active_by_family_const={},
                    candidate_rows=(),
                    integrity_error=(RejectionCode.RECEIPT_TAMPERED, str(exc)),
                )
            except (StoreIntegrityError, sqlite3.Error, ValueError) as exc:
                return StoreSnapshot(
                    scope_sha256="",
                    data_version=self._data_version or 0,
                    sql_changes_delta=self.conn.total_changes - tc_before,
                    stored_dir=self.stored_dir,
                    store_lean_commit=self.lean_commit,
                    blocks_by_id={},
                    active_by_family_const={},
                    candidate_rows=(),
                    integrity_error=(RejectionCode.STORE_INTEGRITY_ERROR, str(exc)),
                )

            active_blocks = [self._blocks[bid] for bid in self._active_by_family_const.values()]
            scope = _compute_multi_family_scope_sha256(
                active_blocks,
                authorized_families=authorized_families,
                primary_family_id=primary_family_id,
                max_slot=max_slot,
            )

            needed_ids: list[str] = list(block_ids)
            candidate_row_ids: list[str] = []
            if candidate_const_name is not None:
                candidate_row_ids = list(self._by_const_name.get(candidate_const_name, ()))
                needed_ids.extend(candidate_row_ids)

            blocks_by_id: dict[str, StoredBlock] = {}
            stack = list(dict.fromkeys(needed_ids))
            while stack:
                bid = stack.pop()
                if bid in blocks_by_id:
                    continue
                blk = self._blocks.get(bid)
                if blk is None:
                    continue
                try:
                    self._verify_block_mac(blk)
                except TamperedReceiptError as exc:
                    return StoreSnapshot(
                        scope_sha256=scope,
                        data_version=dv,
                        sql_changes_delta=self.conn.total_changes - tc_before,
                        stored_dir=self.stored_dir,
                        store_lean_commit=self.lean_commit,
                        blocks_by_id={},
                        active_by_family_const=dict(self._active_by_family_const),
                        candidate_rows=(),
                        integrity_error=(RejectionCode.RECEIPT_TAMPERED, str(exc)),
                    )
                blocks_by_id[bid] = blk
                for parent_id in blk.direct_dep_ids:
                    if parent_id not in blocks_by_id:
                        stack.append(parent_id)

            candidate_rows = tuple(
                blocks_by_id[bid] for bid in candidate_row_ids if bid in blocks_by_id
            )
            delta = self.conn.total_changes - tc_before
            err = (
                (RejectionCode.STORE_MUTATED, f"read-only SQLite connection recorded {delta} changes")
                if delta != 0
                else None
            )
            return StoreSnapshot(
                scope_sha256=scope,
                data_version=dv,
                sql_changes_delta=delta,
                stored_dir=self.stored_dir,
                store_lean_commit=self.lean_commit,
                blocks_by_id=blocks_by_id,
                active_by_family_const=dict(self._active_by_family_const),
                candidate_rows=candidate_rows,
                integrity_error=err,
            )
        finally:
            if self.conn.in_transaction:
                self.conn.execute("ROLLBACK")
