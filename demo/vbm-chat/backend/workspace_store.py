"""Durable SQLite store for user Projects and Chat History.

Supports two isolated workspace scopes:
- ``gl:<handle>`` for signed-in GigaLean researchers
- ``guest:<client_id>`` for anonymous browsers (via ``X-Vbm-Client-Id``)

Projects optionally share a single VBM ``.olean`` session store (``vbm_session_id``)
so verified blocks accumulate cumulatively across every chat inside a project.
"""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any
import uuid


class WorkspaceStore:
    def __init__(self, db_path: Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA busy_timeout=5000;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY,
                    scope_key TEXT NOT NULL,
                    owner_handle TEXT NOT NULL DEFAULT '',
                    name TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    shared_vbm INTEGER NOT NULL DEFAULT 1,
                    vbm_session_id TEXT NOT NULL,
                    default_model TEXT NOT NULL DEFAULT 'neon',
                    default_verify_mode TEXT NOT NULL DEFAULT 'fast',
                    instructions TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_proj_scope ON projects(scope_key, updated_at DESC);

                CREATE TABLE IF NOT EXISTS chats (
                    chat_id TEXT PRIMARY KEY,
                    scope_key TEXT NOT NULL,
                    owner_handle TEXT NOT NULL DEFAULT '',
                    project_id TEXT NULL,
                    session_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    pinned INTEGER NOT NULL DEFAULT 0,
                    model TEXT NOT NULL DEFAULT 'neon',
                    verify_mode TEXT NOT NULL DEFAULT 'fast',
                    turns_json TEXT NOT NULL DEFAULT '[]',
                    totals_json TEXT NOT NULL DEFAULT '{}',
                    turn_count INTEGER NOT NULL DEFAULT 0,
                    verified_count INTEGER NOT NULL DEFAULT 0,
                    preview TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chats_scope ON chats(scope_key, pinned DESC, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_chats_project ON chats(project_id, updated_at DESC);
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _row_to_project(row: sqlite3.Row, chat_count: int = 0) -> dict[str, Any]:
        return {
            "project_id": str(row["project_id"]),
            "name": str(row["name"]),
            "description": str(row["description"] or ""),
            "owner_handle": str(row["owner_handle"] or ""),
            "shared_vbm": bool(row["shared_vbm"]),
            "vbm_session_id": str(row["vbm_session_id"]),
            "default_model": str(row["default_model"] or "neon"),
            "default_verify_mode": str(row["default_verify_mode"] or "fast"),
            "instructions": str(row["instructions"] or ""),
            "chat_count": int(chat_count),
            "active_blocks": 0,
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }

    @staticmethod
    def _row_to_chat_summary(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "chat_id": str(row["chat_id"]),
            "project_id": str(row["project_id"]) if row["project_id"] else None,
            "session_id": str(row["session_id"]),
            "owner_handle": str(row["owner_handle"] or ""),
            "title": str(row["title"]),
            "pinned": bool(row["pinned"]),
            "model": str(row["model"] or "neon"),
            "verify_mode": str(row["verify_mode"] or "fast"),
            "turn_count": int(row["turn_count"]),
            "verified_count": int(row["verified_count"]),
            "preview": str(row["preview"] or ""),
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }

    def _is_session_referenced(self, session_id: str) -> bool:
        if not session_id:
            return False
        c_row = self._conn.execute(
            "SELECT 1 FROM chats WHERE session_id = ? LIMIT 1", (session_id,)
        ).fetchone()
        if c_row is not None:
            return True
        p_row = self._conn.execute(
            "SELECT 1 FROM projects WHERE vbm_session_id = ? LIMIT 1", (session_id,)
        ).fetchone()
        return p_row is not None

    # ------------------------------------------------------------------ projects
    def list_projects(self, scope_key: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT p.*, (
                    SELECT COUNT(*) FROM chats c
                    WHERE c.project_id = p.project_id AND c.scope_key = p.scope_key
                ) AS chat_count
                FROM projects p
                WHERE p.scope_key = ?
                ORDER BY p.updated_at DESC
                """,
                (scope_key,),
            ).fetchall()
            return [self._row_to_project(r, int(r["chat_count"])) for r in rows]

    def get_project(self, project_id: str, scope_key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """
                SELECT p.*, (
                    SELECT COUNT(*) FROM chats c
                    WHERE c.project_id = p.project_id AND c.scope_key = p.scope_key
                ) AS chat_count
                FROM projects p
                WHERE p.project_id = ? AND p.scope_key = ?
                """,
                (project_id, scope_key),
            ).fetchone()
            return self._row_to_project(row, int(row["chat_count"])) if row is not None else None

    def create_project(
        self,
        scope_key: str,
        owner_handle: str,
        *,
        name: str,
        description: str = "",
        shared_vbm: bool = True,
        default_model: str = "neon",
        default_verify_mode: str = "fast",
        instructions: str = "",
    ) -> dict[str, Any]:
        now = time.time()
        project_id = f"proj_{uuid.uuid4().hex[:12]}"
        vbm_session_id = f"proj_{uuid.uuid4().hex[:16]}"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO projects (
                    project_id, scope_key, owner_handle, name, description,
                    shared_vbm, vbm_session_id, default_model, default_verify_mode,
                    instructions, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    scope_key,
                    owner_handle,
                    name.strip(),
                    description.strip(),
                    1 if shared_vbm else 0,
                    vbm_session_id,
                    default_model,
                    default_verify_mode,
                    instructions.strip(),
                    now,
                    now,
                ),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM projects WHERE project_id = ?", (project_id,)
            ).fetchone()
            assert row is not None
            return self._row_to_project(row, 0)

    def update_project(
        self,
        project_id: str,
        scope_key: str,
        *,
        name: str | None = None,
        description: str | None = None,
        default_model: str | None = None,
        default_verify_mode: str | None = None,
        instructions: str | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM projects WHERE project_id = ? AND scope_key = ?",
                (project_id, scope_key),
            ).fetchone()
            if existing is None:
                return None
            now = time.time()
            self._conn.execute(
                """
                UPDATE projects SET
                    name = ?,
                    description = ?,
                    default_model = ?,
                    default_verify_mode = ?,
                    instructions = ?,
                    updated_at = ?
                WHERE project_id = ? AND scope_key = ?
                """,
                (
                    name.strip() if name is not None else str(existing["name"]),
                    description.strip() if description is not None else str(existing["description"]),
                    default_model if default_model is not None else str(existing["default_model"]),
                    default_verify_mode if default_verify_mode is not None else str(existing["default_verify_mode"]),
                    instructions.strip() if instructions is not None else str(existing["instructions"]),
                    now,
                    project_id,
                    scope_key,
                ),
            )
            self._conn.commit()
        return self.get_project(project_id, scope_key)

    def delete_project(
        self, project_id: str, scope_key: str, *, delete_chats: bool = False
    ) -> tuple[bool, list[str]]:
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM projects WHERE project_id = ? AND scope_key = ?",
                (project_id, scope_key),
            ).fetchone()
            if existing is None:
                return False, []
            candidates: set[str] = {str(existing["vbm_session_id"])}
            if delete_chats:
                c_rows = self._conn.execute(
                    "SELECT session_id FROM chats WHERE project_id = ? AND scope_key = ?",
                    (project_id, scope_key),
                ).fetchall()
                for r in c_rows:
                    candidates.add(str(r["session_id"]))
                self._conn.execute(
                    "DELETE FROM chats WHERE project_id = ? AND scope_key = ?",
                    (project_id, scope_key),
                )
            else:
                self._conn.execute(
                    "UPDATE chats SET project_id = NULL WHERE project_id = ? AND scope_key = ?",
                    (project_id, scope_key),
                )
            self._conn.execute(
                "DELETE FROM projects WHERE project_id = ? AND scope_key = ?",
                (project_id, scope_key),
            )
            self._conn.commit()
            orphaned = [sid for sid in candidates if sid and not self._is_session_referenced(sid)]
            return True, orphaned

    # ------------------------------------------------------------------ chats
    def list_chats(
        self,
        scope_key: str,
        *,
        project_id: str | None = None,
        unassigned_only: bool = False,
        q: str = "",
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        clauses = ["scope_key = ?"]
        params: list[Any] = [scope_key]
        if unassigned_only:
            clauses.append("project_id IS NULL")
        elif project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        needle = q.strip().lower()
        if needle:
            clauses.append("(LOWER(title) LIKE ? OR LOWER(preview) LIKE ?)")
            like = f"%{needle}%"
            params.extend([like, like])
        where = " AND ".join(clauses)
        params.append(safe_limit)
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT chat_id, project_id, session_id, owner_handle, title, pinned,
                       model, verify_mode, turn_count, verified_count, preview,
                       created_at, updated_at
                FROM chats
                WHERE {where}
                ORDER BY pinned DESC, updated_at DESC
                LIMIT ?
                """,
                params,
            ).fetchall()
            return [self._row_to_chat_summary(r) for r in rows]

    def get_chat(self, chat_id: str, scope_key: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM chats WHERE chat_id = ? AND scope_key = ?",
                (chat_id, scope_key),
            ).fetchone()
            if row is None:
                return None
            out = self._row_to_chat_summary(row)
            out["turns"] = json.loads(row["turns_json"])
            out["totals"] = json.loads(row["totals_json"])
            return out

    def upsert_chat(
        self,
        chat_id: str,
        scope_key: str,
        owner_handle: str,
        *,
        session_id: str,
        project_id: str | None = None,
        title: str = "Untitled Chat",
        model: str = "neon",
        verify_mode: str = "fast",
        turns: list[dict[str, Any]] | None = None,
        totals: dict[str, Any] | None = None,
        verified_count: int = 0,
        preview: str = "",
    ) -> dict[str, Any]:
        clean_turns = turns or []
        clean_totals = totals or {}
        clean_title = (title or "Untitled Chat").strip()[:200] or "Untitled Chat"
        clean_preview = (preview or "").strip()[:300]
        now = time.time()
        with self._lock:
            existing = self._conn.execute(
                "SELECT scope_key, created_at, pinned FROM chats WHERE chat_id = ?",
                (chat_id,),
            ).fetchone()
            if existing is not None and str(existing["scope_key"]) != scope_key:
                raise PermissionError("Chat belongs to another workspace.")
            if project_id:
                proj = self._conn.execute(
                    "SELECT 1 FROM projects WHERE project_id = ? AND scope_key = ?",
                    (project_id, scope_key),
                ).fetchone()
                if proj is None:
                    raise KeyError(f"Unknown project: {project_id}")
            created_at = float(existing["created_at"]) if existing is not None else now
            pinned = int(existing["pinned"]) if existing is not None else 0
            turns_json = json.dumps(clean_turns, ensure_ascii=False, separators=(",", ":"))
            totals_json = json.dumps(clean_totals, ensure_ascii=False, separators=(",", ":"))
            self._conn.execute(
                """
                INSERT INTO chats (
                    chat_id, scope_key, owner_handle, project_id, session_id, title,
                    pinned, model, verify_mode, turns_json, totals_json,
                    turn_count, verified_count, preview, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(chat_id) DO UPDATE SET
                    project_id = excluded.project_id,
                    session_id = excluded.session_id,
                    title = excluded.title,
                    model = excluded.model,
                    verify_mode = excluded.verify_mode,
                    turns_json = excluded.turns_json,
                    totals_json = excluded.totals_json,
                    turn_count = excluded.turn_count,
                    verified_count = excluded.verified_count,
                    preview = excluded.preview,
                    updated_at = excluded.updated_at
                """,
                (
                    chat_id,
                    scope_key,
                    owner_handle,
                    project_id,
                    session_id,
                    clean_title,
                    pinned,
                    model,
                    verify_mode,
                    turns_json,
                    totals_json,
                    len(clean_turns),
                    max(0, int(verified_count)),
                    clean_preview,
                    created_at,
                    now,
                ),
            )
            if project_id:
                self._conn.execute(
                    "UPDATE projects SET updated_at = ? WHERE project_id = ? AND scope_key = ?",
                    (now, project_id, scope_key),
                )
            self._conn.commit()
            row = self._conn.execute(
                """
                SELECT chat_id, project_id, session_id, owner_handle, title, pinned,
                       model, verify_mode, turn_count, verified_count, preview,
                       created_at, updated_at
                FROM chats WHERE chat_id = ?
                """,
                (chat_id,),
            ).fetchone()
            assert row is not None
            return self._row_to_chat_summary(row)

    def update_chat_meta(
        self,
        chat_id: str,
        scope_key: str,
        *,
        title: str | None = None,
        project_id: str | None = None,
        clear_project: bool = False,
        pinned: bool | None = None,
    ) -> dict[str, Any] | None:
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM chats WHERE chat_id = ? AND scope_key = ?",
                (chat_id, scope_key),
            ).fetchone()
            if existing is None:
                return None
            next_project: str | None
            if clear_project:
                next_project = None
            elif project_id is not None:
                if project_id == "":
                    next_project = None
                else:
                    proj = self._conn.execute(
                        "SELECT 1 FROM projects WHERE project_id = ? AND scope_key = ?",
                        (project_id, scope_key),
                    ).fetchone()
                    if proj is None:
                        raise KeyError(f"Unknown project: {project_id}")
                    next_project = project_id
            else:
                next_project = str(existing["project_id"]) if existing["project_id"] else None
            next_title = (
                title.strip()[:200] if title is not None and title.strip() else str(existing["title"])
            )
            next_pinned = int(pinned) if pinned is not None else int(existing["pinned"])
            now = time.time()
            self._conn.execute(
                """
                UPDATE chats SET
                    title = ?,
                    project_id = ?,
                    pinned = ?,
                    updated_at = ?
                WHERE chat_id = ? AND scope_key = ?
                """,
                (next_title, next_project, next_pinned, now, chat_id, scope_key),
            )
            if next_project:
                self._conn.execute(
                    "UPDATE projects SET updated_at = ? WHERE project_id = ? AND scope_key = ?",
                    (now, next_project, scope_key),
                )
            self._conn.commit()
            row = self._conn.execute(
                """
                SELECT chat_id, project_id, session_id, owner_handle, title, pinned,
                       model, verify_mode, turn_count, verified_count, preview,
                       created_at, updated_at
                FROM chats WHERE chat_id = ?
                """,
                (chat_id,),
            ).fetchone()
            assert row is not None
            return self._row_to_chat_summary(row)

    def delete_chat(self, chat_id: str, scope_key: str) -> tuple[bool, str | None]:
        with self._lock:
            row = self._conn.execute(
                "SELECT session_id FROM chats WHERE chat_id = ? AND scope_key = ?",
                (chat_id, scope_key),
            ).fetchone()
            if row is None:
                return False, None
            sid = str(row["session_id"])
            self._conn.execute(
                "DELETE FROM chats WHERE chat_id = ? AND scope_key = ?",
                (chat_id, scope_key),
            )
            self._conn.commit()
            orphaned = sid if sid and not self._is_session_referenced(sid) else None
            return True, orphaned

    # ------------------------------------------------------------------ guest claim & purge guard
    def guest_counts(self, guest_scope_key: str) -> tuple[int, int]:
        with self._lock:
            p = int(
                self._conn.execute(
                    "SELECT COUNT(*) AS n FROM projects WHERE scope_key = ?", (guest_scope_key,)
                ).fetchone()["n"]
            )
            c = int(
                self._conn.execute(
                    "SELECT COUNT(*) AS n FROM chats WHERE scope_key = ?", (guest_scope_key,)
                ).fetchone()["n"]
            )
            return p, c

    def claim_guest_workspace(
        self, guest_scope_key: str, target_scope_key: str, owner_handle: str
    ) -> tuple[int, int]:
        with self._lock:
            p_cur = self._conn.execute(
                "UPDATE projects SET scope_key = ?, owner_handle = ? WHERE scope_key = ?",
                (target_scope_key, owner_handle, guest_scope_key),
            )
            c_cur = self._conn.execute(
                "UPDATE chats SET scope_key = ?, owner_handle = ? WHERE scope_key = ?",
                (target_scope_key, owner_handle, guest_scope_key),
            )
            self._conn.commit()
            return int(p_cur.rowcount or 0), int(c_cur.rowcount or 0)

    def active_session_ids(self) -> set[str]:
        with self._lock:
            out: set[str] = set()
            for r in self._conn.execute("SELECT DISTINCT session_id FROM chats").fetchall():
                if r["session_id"]:
                    out.add(str(r["session_id"]))
            for r in self._conn.execute("SELECT DISTINCT vbm_session_id FROM projects").fetchall():
                if r["vbm_session_id"]:
                    out.add(str(r["vbm_session_id"]))
            return out
