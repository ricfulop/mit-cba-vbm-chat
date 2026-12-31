"""Per-session VBM v8 stores (real ``IncrementalVbmStore``) plus a global T0 cache.

Thread-safety contract
----------------------
``IncrementalVbmStore`` owns a ``sqlite3.Connection`` with default thread
affinity. Every public method here opens the store, uses it and closes it inside
one synchronous call guarded by a per-session ``threading.RLock``; callers run
those calls through ``asyncio.to_thread``. A store handle therefore never
crosses a thread boundary and never survives an ``await``.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
import hashlib
import re
import shutil
import threading
import time
from pathlib import Path
from typing import Any, Literal

from vbm_v9.protocol import (
    DEFAULT_LEAN_TOOLCHAIN,
    LEAN_COMMIT,
    StoredRef,
    file_sha256,
    normalize_lean_toolchain,
)
from vbm_v9.store import (
    BlockAdmission,
    IncrementalVbmStore,
    StoredBlock,
    StoreIntegrityError,
    compute_content_hash,
    compute_statement_sha256,
    make_block_id,
    mod_name_for_block_id,
)

from .config import Settings
from .models import (
    SESSION_ID_RE,
    BlockNode,
    DagEdge,
    DagSnapshot,
    RestoreResponse,
    WithdrawResponse,
)

FAMILY_ID = "chat"
GLOBAL_KEY = "__global__"  # cannot collide with a validated session id
MAX_IDENT_CHARS = 48
_MOD_NAME_RE = re.compile(r"^Stored\.B_[0-9a-f]{16}$")
_THEOREM_DECL_RE = re.compile(
    r"\b((?:noncomputable\s+)?(?:theorem|lemma|def|abbrev))\s+(Stored(?:\.[A-Za-z_][\w']*)+|[A-Za-z_][\w'.]*)"
)
_STORED_NAME_RE = re.compile(r"Stored(?:\.[A-Za-z_][A-Za-z0-9_]*)+")


# --------------------------------------------------------------------------- text
def strip_comments(text: str) -> str:
    out: list[str] = []
    i, n, depth = 0, len(text), 0
    while i < n:
        two = text[i : i + 2]
        if two == "/-":
            depth += 1
            i += 2
        elif two == "-/" and depth:
            depth -= 1
            i += 2
        elif depth:
            i += 1
        elif two == "--":
            while i < n and text[i] != "\n":
                i += 1
        else:
            out.append(text[i])
            i += 1
    return "".join(out)


def normalize_statement(text: str) -> str:
    """Deterministic form of a Lean statement/type for ``compute_statement_sha256`` lookups.

    Removes comments, collapses whitespace, and replaces the declared theorem name
    with ``Stored._`` so two claims with the same statement but different idents
    hash identically.
    """
    s = " ".join(strip_comments(text).split())
    return _THEOREM_DECL_RE.sub(lambda m: f"{m.group(1)} Stored._", s, count=1)


def extract_statement(code: str) -> str:
    """Preamble (`open`/`universe`/`variable`) + theorem signature, without the proof.

    The signature ends at the first top-level ``:=`` after the theorem keyword.
    """
    clean = strip_comments(code)
    m = _THEOREM_DECL_RE.search(clean)
    if not m:
        return clean.strip()
    depth = 0
    i = m.end()
    while i < len(clean):
        ch = clean[i]
        if ch in "([{⟨":
            depth += 1
        elif ch in ")]}⟩":
            depth = max(0, depth - 1)
        elif depth == 0 and clean.startswith(":=", i):
            return clean[:i].strip()
        i += 1
    return clean.strip()


def declared_ident(code: str) -> str | None:
    m = _THEOREM_DECL_RE.search(strip_comments(code))
    return m.group(2) if m else None


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def code_fingerprints(code: str, pretty_type: str = "") -> tuple[str, str, str]:
    """(norm_code_sha256, statement_sha256, norm_type_sha256-or-'')."""
    norm_code = _sha(normalize_statement(code))
    stmt = compute_statement_sha256(normalize_statement(extract_statement(code)))
    typ = _sha(normalize_statement(pretty_type)) if pretty_type.strip() else ""
    return norm_code, stmt, typ


def slugify_ident(desired: str) -> str:
    base = desired.strip()
    if base.startswith("Stored."):
        base = base[len("Stored.") :]
    segs = [re.sub(r"[^A-Za-z0-9_]", "_", s) for s in base.split(".") if s]
    slug = "_".join(segs) if segs else "Claim"
    slug = slug.strip("_") or "Claim"
    if not slug[0].isalpha():
        slug = "T_" + slug
    return slug[:MAX_IDENT_CHARS]


# ------------------------------------------------------------------------- manager
class GlobalCacheConflict(RuntimeError):
    """A global block cannot be materialized into this session without renaming its constant."""


class SessionStoreManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._guard = threading.Lock()
        self._locks: dict[str, threading.RLock] = {}
        self._cache_hits: dict[str, int] = {}

    # ---- paths & locking -------------------------------------------------------
    @staticmethod
    def validate_session_id(session_id: str) -> str:
        if not isinstance(session_id, str) or not SESSION_ID_RE.fullmatch(session_id):
            raise ValueError("session_id must be 8-64 chars of [A-Za-z0-9_-]")
        return session_id

    def session_dir(self, session_id: str) -> Path:
        self.validate_session_id(session_id)
        return self.settings.sessions_dir / session_id

    def _dir_for(self, key: str) -> Path:
        return self.settings.global_store_dir if key == GLOBAL_KEY else self.session_dir(key)

    def _lock_for(self, key: str) -> threading.RLock:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = self._locks[key] = threading.RLock()
            return lock

    @contextmanager
    def _open(self, key: str) -> Iterator[IncrementalVbmStore]:
        directory = self._dir_for(key)
        with self._lock_for(key):
            directory.mkdir(parents=True, exist_ok=True)
            store = IncrementalVbmStore(directory / "store.db", directory)
            try:
                yield store
            finally:
                store.close()

    def exists(self, session_id: str) -> bool:
        """True when the session already has a store (read paths never create one)."""
        return (self.session_dir(session_id) / "store.db").is_file()

    @staticmethod
    def _all_blocks(store: IncrementalVbmStore) -> dict[str, StoredBlock]:
        store.refresh()
        return dict(store._blocks)  # vendored v8 store; no public "list all statuses" API

    @staticmethod
    def _to_node(blk: StoredBlock, blocks: dict[str, StoredBlock]) -> BlockNode:
        r = blk.recipe
        dep_names = [blocks[d].const_name for d in blk.direct_dep_ids if d in blocks]
        kernel = r.get("kernel_ms")
        return BlockNode(
            block_id=blk.block_id,
            const_name=blk.const_name,
            mod_name=blk.mod_name,
            title=str(r.get("title", "")),
            statement=blk.statement,
            lean_code=str(r.get("lean_code", "")),
            pretty_type=str(r.get("pretty_type", "")),
            status=blk.status,
            decl_kind="definition" if str(r.get("decl_kind", "theorem")) == "definition" else "theorem",
            olean_sha256=blk.olean_sha256,
            axioms=list(blk.axioms),
            direct_dep_ids=list(blk.direct_dep_ids),
            direct_dep_names=dep_names,
            proved_by_model=str(r.get("proved_by_model", "")),
            lean_toolchain=normalize_lean_toolchain(
                str(r.get("lean_toolchain") or DEFAULT_LEAN_TOOLCHAIN)
            ),
            kernel_ms=float(kernel) if isinstance(kernel, (int, float)) else None,
            slot=blk.slot,
            created_at_ns=blk.created_at_ns,
        )

    # ---- queries ---------------------------------------------------------------
    def list_active_blocks(self, session_id: str) -> list[BlockNode]:
        if not self.exists(session_id):
            return []
        with self._open(session_id) as store:
            blocks = self._all_blocks(store)
            return [self._to_node(b, blocks) for b in store.list_active(family_id=FAMILY_ID)]

    def authorized_refs(self, session_id: str, names: Sequence[str] | None = None) -> list[StoredRef]:
        """Topologically sorted refs for all active blocks (or the closure of ``names``)."""
        if not self.exists(session_id):
            return []
        with self._open(session_id) as store:
            visible = list(names) if names is not None else [
                b.const_name for b in store.list_active(family_id=FAMILY_ID)
            ]
            if not visible:
                return []
            return store.authorized_closure_refs(
                visible,
                family_id=FAMILY_ID,
                verify_olean_on_disk=True,
            )

    def retired_names(self, session_id: str) -> list[str]:
        if not self.exists(session_id):
            return []
        with self._open(session_id) as store:
            return store.retired_const_names(family_id=FAMILY_ID)

    def next_unique_ident(self, session_id: str, desired: str) -> str:
        taken: set[str] = set()
        if self.exists(session_id):
            with self._open(session_id) as store:
                taken = {b.const_name for b in store.list_active(family_id=FAMILY_ID)}
                taken.update(store.retired_const_names(family_id=FAMILY_ID))
        slug = slugify_ident(desired)
        cand, n = f"Stored.{slug}", 1
        while cand in taken:
            n += 1
            suffix = f"_{n}"
            cand = f"Stored.{slug[: MAX_IDENT_CHARS - len(suffix)]}{suffix}"
        return cand

    def record_cache_hit(self, session_id: str) -> None:
        with self._guard:
            self._cache_hits[session_id] = self._cache_hits.get(session_id, 0) + 1

    # ---- cache -----------------------------------------------------------------
    def lookup_cached(
        self,
        session_id: str,
        *,
        code: str = "",
        pretty_type: str = "",
        use_global: bool = True,
    ) -> tuple[BlockNode, Literal["session", "global"]] | None:
        if not code.strip() and not pretty_type.strip():
            return None
        norm_code, stmt_sha, type_sha = code_fingerprints(code, pretty_type) if code.strip() else (
            "", "", _sha(normalize_statement(pretty_type)))

        def matches(blk: StoredBlock) -> bool:
            r = blk.recipe
            return bool(
                (norm_code and r.get("norm_code_sha256") == norm_code)
                or (code.strip() and stmt_sha and blk.statement_sha256 == stmt_sha)
                or (type_sha and r.get("norm_type_sha256") == type_sha)
            )

        taken: set[str] = set()
        if self.exists(session_id):
            with self._open(session_id) as store:
                blocks = self._all_blocks(store)
                for blk in store.list_active(family_id=FAMILY_ID):
                    if matches(blk):
                        self.record_cache_hit(session_id)
                        return self._to_node(blk, blocks), "session"
                taken = {b.const_name for b in blocks.values()}

        if not (use_global and self.settings.use_global_cache):
            return None
        with self._open(GLOBAL_KEY) as gstore:
            gblocks = self._all_blocks(gstore)
            for blk in gstore.list_active(family_id=FAMILY_ID):
                if blk.direct_dep_ids or not matches(blk):
                    continue
                path = Path(blk.olean_path)
                if not path.is_file() or file_sha256(path) != blk.olean_sha256:
                    continue
                if blk.const_name in taken:
                    continue  # constant name already used (possibly retired) in this session
                self.record_cache_hit(session_id)
                return self._to_node(blk, gblocks), "global"
        return None

    def materialize_global_block(self, session_id: str, global_block: BlockNode) -> BlockNode:
        """Copy a verified global block (olean + receipt-bearing row) into the session's own store.

        The Lean constant is baked into the ``.olean``, so ``const_name`` cannot be renamed;
        a name clash raises ``GlobalCacheConflict`` and the caller verifies afresh instead.
        """
        with self._open(GLOBAL_KEY) as gstore:
            gblk = gstore.get_block(global_block.block_id)
            if gblk is None or gblk.status != "active" or gblk.direct_dep_ids:
                raise GlobalCacheConflict("global block is not an active self-contained block")
            src = Path(gblk.olean_path)
            if not src.is_file() or file_sha256(src) != gblk.olean_sha256:
                raise GlobalCacheConflict("global .olean failed SHA-256 verification")

        with self._open(session_id) as store:
            blocks = self._all_blocks(store)
            for blk in store.list_active(family_id=FAMILY_ID):
                if blk.recipe.get("norm_code_sha256") == gblk.recipe.get("norm_code_sha256"):
                    return self._to_node(blk, blocks)
            if gblk.block_id in blocks:
                raise GlobalCacheConflict("block id already present (retired) in this session")
            if any(b.const_name == gblk.const_name for b in blocks.values()):
                raise GlobalCacheConflict("constant name already used in this session")
            dest = store.olean_path_for(gblk.block_id)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
            if file_sha256(dest) != gblk.olean_sha256:
                dest.unlink(missing_ok=True)
                raise GlobalCacheConflict("copied .olean failed SHA-256 verification")
            recipe = dict(gblk.recipe)
            recipe["materialized_from"] = "global"
            try:
                new = store.admit(
                    BlockAdmission(
                        const_name=gblk.const_name,
                        family_id=FAMILY_ID,
                        slot=len(blocks),
                        statement=gblk.statement,
                        verdict=dict(gblk.verdict),
                        recipe=recipe,
                        olean_path=dest,
                        olean_sha256=gblk.olean_sha256,
                        block_id=gblk.block_id,
                        mod_name=gblk.mod_name,
                    ),
                    verify_olean_on_disk=True,
                )
            except StoreIntegrityError as exc:
                dest.unlink(missing_ok=True)
                raise GlobalCacheConflict(str(exc)) from exc
            return self._to_node(new, self._all_blocks(store))

    # ---- emission & admission --------------------------------------------------
    def prepare_emission_target(self, session_id: str, ident: str, statement: str, code: str) -> tuple[str, str, Path]:
        """Fresh (block_id, mod_name, out_olean) inside the session's ``Stored/`` directory."""
        with self._open(session_id) as store:
            blocks = self._all_blocks(store)
            salt = 0
            while True:
                material = code if salt == 0 else f"{code}\n--salt:{salt}:{time.monotonic_ns()}"
                block_id = make_block_id(compute_content_hash(normalize_statement(statement) or ident, material, ()))
                out = store.olean_path_for(block_id)
                if block_id not in blocks and not out.exists():
                    out.parent.mkdir(parents=True, exist_ok=True)
                    return block_id, mod_name_for_block_id(block_id), out
                salt += 1

    def _resolve_dep_names(self, deps: Sequence[Any], blocks: dict[str, StoredBlock]) -> list[str]:
        active = {b.const_name for b in blocks.values() if b.status == "active"}
        by_mod = {b.mod_name: b.const_name for b in blocks.values() if b.status == "active"}
        out: list[str] = []
        for d in deps:
            if not isinstance(d, str):
                continue
            name = by_mod.get(d, d) if _MOD_NAME_RE.fullmatch(d) else d
            if name in active or name.startswith("Stored."):
                if name not in out:
                    out.append(name)  # unknown Stored.* names fail closed inside store.admit
        return out

    def admit_verified(
        self,
        session_id: str,
        *,
        block_id: str,
        mod_name: str,
        const_name: str,
        statement: str,
        lean_code: str,
        pretty_type: str,
        title: str,
        summary: str,
        verdict: dict[str, Any],
        olean_path: Path,
        olean_sha256: str,
        proved_by_model: str,
        kernel_ms: float,
        elab_ms: float,
        base_import: str,
        lean_toolchain: str = DEFAULT_LEAN_TOOLCHAIN,
        promote_global: bool = True,
    ) -> BlockNode:
        norm_stmt = normalize_statement(statement) or normalize_statement(extract_statement(lean_code))
        norm_code, _stmt_sha, type_sha = code_fingerprints(lean_code, pretty_type)
        recipe: dict[str, Any] = {
            "title": title,
            "summary": summary,
            "lean_code": lean_code,
            "pretty_type": pretty_type,
            "decl_kind": "definition" if str(verdict.get("decl_kind", "theorem")) == "definition" else "theorem",
            "proved_by_model": proved_by_model,
            "lean_toolchain": normalize_lean_toolchain(lean_toolchain),
            "kernel_ms": kernel_ms,
            "elab_ms": elab_ms,
            "norm_code_sha256": norm_code,
            "norm_type_sha256": type_sha,
            "base_import": base_import,
        }
        with self._open(session_id) as store:
            blocks = self._all_blocks(store)
            stored_dir = store.stored_dir
            assert stored_dir is not None
            resolved = Path(olean_path).resolve()
            if not resolved.is_relative_to((stored_dir / "Stored").resolve()):
                raise ValueError("olean_path must live inside the session's Stored/ directory")
            dep_names = self._resolve_dep_names(verdict.get("deps", []) or [], blocks)
            try:
                blk = store.admit(
                    BlockAdmission(
                        const_name=const_name,
                        family_id=FAMILY_ID,
                        slot=len(blocks),
                        statement=norm_stmt,
                        verdict=dict(verdict),
                        recipe=recipe,
                        olean_path=resolved,
                        olean_sha256=olean_sha256,
                        direct_dep_names=tuple(dep_names),
                        block_id=block_id,
                        mod_name=mod_name,
                        lean_commit=LEAN_COMMIT,
                    ),
                    verify_olean_on_disk=True,
                )
            except BaseException:
                resolved.unlink(missing_ok=True)  # never leave an unadmitted artifact behind
                raise
            node = self._to_node(blk, self._all_blocks(store))

        if promote_global and self.settings.use_global_cache and not dep_names:
            self._promote_global(blk, recipe)
        return node

    def promote_block_to_global(self, session_id: str, block_id: str) -> bool:
        """Public wrapper: promote a zero-dep active T0 block into the shared global cache."""
        if not self.settings.use_global_cache or not self.exists(session_id):
            return False
        with self._open(session_id) as store:
            blk = store.get_block(block_id)
            if blk is None or blk.status != "active" or blk.direct_dep_ids:
                return False
            recipe = dict(blk.recipe)
        self._promote_global(blk, recipe)
        return True

    def _promote_global(self, blk: StoredBlock, recipe: dict[str, Any]) -> None:
        """Best-effort: duplicates (statement/const/block) are silently ignored."""
        try:
            with self._open(GLOBAL_KEY) as gstore:
                existing = self._all_blocks(gstore)
                if blk.block_id in existing:
                    return
                for g in existing.values():
                    if g.status == "active" and (
                        g.const_name == blk.const_name or g.statement_sha256 == blk.statement_sha256
                    ):
                        return
                dest = gstore.olean_path_for(blk.block_id)
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(blk.olean_path, dest)
                try:
                    gstore.admit(
                        BlockAdmission(
                            const_name=blk.const_name,
                            family_id=FAMILY_ID,
                            slot=len(existing),
                            statement=blk.statement,
                            verdict=dict(blk.verdict),
                            recipe=dict(recipe),
                            olean_path=dest,
                            olean_sha256=blk.olean_sha256,
                            block_id=blk.block_id,
                            mod_name=blk.mod_name,
                        ),
                        verify_olean_on_disk=True,
                    )
                except StoreIntegrityError:
                    dest.unlink(missing_ok=True)
        except OSError:
            return

    # ---- withdraw / dag --------------------------------------------------------
    def withdraw(
        self, session_id: str, *, const_name: str | None = None, block_id: str | None = None
    ) -> WithdrawResponse:
        if not const_name and not block_id:
            raise ValueError("const_name or block_id is required")
        if not self.exists(session_id):
            raise KeyError(f"unknown session {session_id!r}")
        with self._open(session_id) as store:
            name = const_name
            if not name:
                blk = store.get_block(str(block_id))
                if blk is None:
                    raise KeyError(f"unknown block_id {block_id!r}")
                name = blk.const_name
            report = store.withdraw(name, family_id=FAMILY_ID)
            dag = self._dag(session_id, store)
            return WithdrawResponse(
                root_const_name=report.root_const_name,
                retired_block_ids=list(report.retired_block_ids),
                retired_const_names=list(report.retired_const_names),
                surviving_active_count=report.surviving_active_count,
                elapsed_ms=round(report.elapsed_ns / 1e6, 3),
                dag=dag,
            )

    def restore(
        self,
        session_id: str,
        *,
        const_name: str | None = None,
        block_id: str | None = None,
        block_ids: Sequence[str] | None = None,
        include_dependents: bool = True,
    ) -> RestoreResponse:
        """Restore withdrawn block(s) after re-verifying HMAC receipts and .olean SHA-256 hashes.

        Maintains the VBM DAG closure invariant: every withdrawn ancestor of a restored block is
        restored with it, and when ``include_dependents`` is True any cascaded ``suspect``
        descendants whose dependencies are all active/restored are also restored atomically.
        """
        explicit_ids = [bid.strip() for bid in (block_ids or ()) if bid and bid.strip()]
        if not const_name and not block_id and not explicit_ids:
            raise ValueError("const_name, block_id, or block_ids is required")
        if not self.exists(session_id):
            raise KeyError(f"unknown session {session_id!r}")

        start_ns = time.monotonic_ns()
        with self._open(session_id) as store:
            store.conn.execute("BEGIN IMMEDIATE")
            try:
                store.refresh()
                blocks = dict(store._blocks)
                seeds: list[StoredBlock] = []
                if explicit_ids:
                    for bid in explicit_ids:
                        blk = blocks.get(bid)
                        if blk is not None and blk.family_id == FAMILY_ID and blk.status != "active":
                            seeds.append(blk)
                elif block_id:
                    blk = blocks.get(str(block_id))
                    if blk is not None and blk.family_id == FAMILY_ID and blk.status != "active":
                        seeds.append(blk)
                elif const_name:
                    matches = [
                        b
                        for b in blocks.values()
                        if b.family_id == FAMILY_ID and b.const_name == const_name and b.status != "active"
                    ]
                    if matches:
                        matches.sort(key=lambda b: (b.slot, b.created_at_ns), reverse=True)
                        seeds.append(matches[0])

                if not seeds:
                    raise KeyError("no withdrawn block matches")

                root_const = const_name or seeds[0].const_name

                # 1) Include all withdrawn transitive ancestors so no active block depends on a withdrawn one.
                to_restore: set[str] = {b.block_id for b in seeds}
                stack = list(to_restore)
                while stack:
                    cur_id = stack.pop()
                    cur_blk = blocks[cur_id]
                    for dep_id in cur_blk.direct_dep_ids:
                        dep = blocks.get(dep_id)
                        if dep is not None and dep.status != "active" and dep_id not in to_restore:
                            to_restore.add(dep_id)
                            stack.append(dep_id)

                # 2) Optionally restore cascaded "suspect" descendants whose parents are all active/restoring.
                if include_dependents:
                    changed = True
                    while changed:
                        changed = False
                        for bid in list(to_restore):
                            for child_id in store._children.get(bid, ()):
                                if child_id in to_restore:
                                    continue
                                child = blocks.get(child_id)
                                if child is None or child.status != "suspect":
                                    continue
                                if all(
                                    (blocks[p].status == "active" or p in to_restore)
                                    for p in child.direct_dep_ids
                                    if p in blocks
                                ):
                                    to_restore.add(child_id)
                                    changed = True

                # 3) Verify receipts, on-disk .olean integrity, and active-name uniqueness.
                seen_names: set[tuple[str, str]] = set()
                updates: list[tuple[str, bytes, str]] = []
                for bid in sorted(to_restore):
                    blk = blocks[bid]
                    store._verify_block_mac(blk)
                    olean_path = Path(blk.olean_path)
                    if not olean_path.is_file():
                        raise ValueError(f"Cannot restore {blk.const_name}: .olean file is missing on disk")
                    if file_sha256(olean_path) != blk.olean_sha256:
                        raise ValueError(f"Cannot restore {blk.const_name}: .olean SHA-256 verification failed")
                    key = (blk.family_id, blk.const_name)
                    existing_active = store._active_by_const.get(key)
                    if existing_active is not None and existing_active != bid:
                        raise ValueError(
                            f"Cannot restore {blk.const_name}: another active block already uses that name"
                        )
                    if key in seen_names:
                        raise ValueError(f"Cannot restore multiple versions of {blk.const_name} simultaneously")
                    seen_names.add(key)

                    new_mac = store._compute_row_mac(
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
                        status="active",
                    )
                    updates.append(("active", new_mac, bid))

                store.conn.executemany(
                    "UPDATE blocks SET status = ?, mac = ? WHERE block_id = ?",
                    updates,
                )
                store.conn.execute("COMMIT")
                store.refresh(force=True)
            except BaseException:
                if store.conn.in_transaction:
                    store.conn.execute("ROLLBACK")
                store.refresh(force=True)
                raise

            dag = self._dag(session_id, store)
            restored_ids = sorted(to_restore)
            restored_names = sorted(blocks[bid].const_name for bid in restored_ids)
            return RestoreResponse(
                root_const_name=root_const,
                restored_block_ids=restored_ids,
                restored_const_names=restored_names,
                active_count=dag.active_count,
                elapsed_ms=round((time.monotonic_ns() - start_ns) / 1e6, 3),
                dag=dag,
            )

    def _dag(self, session_id: str, store: IncrementalVbmStore) -> DagSnapshot:
        blocks = self._all_blocks(store)
        verified = store.verify_all_receipts(verify_olean_on_disk=False) if blocks else 0
        ordered = sorted(blocks.values(), key=lambda b: (b.slot, b.const_name, b.block_id))
        nodes = [self._to_node(b, blocks) for b in ordered]
        edges = [
            DagEdge(
                source_id=dep,
                target_id=b.block_id,
                source_name=blocks[dep].const_name,
                target_name=b.const_name,
            )
            for b in ordered
            for dep in b.direct_dep_ids
            if dep in blocks
        ]
        active = sum(1 for b in ordered if b.status == "active")
        with self._guard:
            hits = self._cache_hits.get(session_id, 0)
        return DagSnapshot(
            session_id=session_id,
            scope_sha256=store.scope_sha256(family_id=FAMILY_ID),
            lean_toolchain=DEFAULT_LEAN_TOOLCHAIN,
            active_count=active,
            withdrawn_count=len(ordered) - active,
            cache_hits=hits,
            receipt_verified_count=verified,
            nodes=nodes,
            edges=edges,
        )

    def get_dag(self, session_id: str) -> DagSnapshot:
        if not self.exists(session_id):
            return DagSnapshot(session_id=session_id)
        with self._open(session_id) as store:
            return self._dag(session_id, store)

    # ---- lifecycle -------------------------------------------------------------
    def delete_session(self, session_id: str) -> None:
        directory = self.session_dir(session_id)
        with self._lock_for(session_id):
            shutil.rmtree(directory, ignore_errors=True)
        with self._guard:
            self._cache_hits.pop(session_id, None)
            self._locks.pop(session_id, None)

    def active_session_count(self) -> int:
        root = self.settings.sessions_dir
        if not root.is_dir():
            return 0
        return sum(1 for p in root.iterdir() if p.is_dir() and (p / "store.db").is_file())

    def purge_expired(self, protected: set[str] | None = None) -> int:
        """Delete sessions untouched for ``session_ttl_hours``; skip ``protected`` sessions."""
        root = self.settings.sessions_dir
        if not root.is_dir() or self.settings.session_ttl_hours <= 0:
            return 0
        keep = protected or set()
        cutoff = time.time() - self.settings.session_ttl_hours * 3600.0
        removed = 0
        for p in list(root.iterdir()):
            if not (p.is_dir() and SESSION_ID_RE.fullmatch(p.name)):
                continue
            if p.name in keep:
                continue
            db = p / "store.db"
            try:
                last = max(db.stat().st_mtime, (p / "store.db-wal").stat().st_mtime if (p / "store.db-wal").exists() else 0)
            except OSError:
                last = p.stat().st_mtime
            if last < cutoff:
                self.delete_session(p.name)
                removed += 1
        return removed
