"""Durable SQLite store for user/team Projects, Chat History, and Research Teams.

Supports three isolated workspace scopes:
- ``gl:<handle>`` for signed-in GigaLean researchers (Personal workspace)
- ``guest:<client_id>`` for anonymous browsers (via ``X-Vbm-Client-Id``)
- ``team:<team_id>`` for collaborative lab/research teams (shared projects, chats & VBM stores)

Projects optionally share a single VBM ``.olean`` session store (``vbm_session_id``)
so verified blocks accumulate cumulatively across every chat inside a project.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from typing import Any
import uuid


_VALID_ROLES = frozenset({"owner", "member", "viewer"})


def _normalize_handle(handle: str) -> str:
    return (handle or "").strip().lstrip("@").lower()


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (name or "").strip().lower()).strip("-")
    return (s or "lab")[:48]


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
                    instructions_rev INTEGER NOT NULL DEFAULT 0,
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
                    version INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_chats_scope ON chats(scope_key, pinned DESC, updated_at DESC);
                CREATE INDEX IF NOT EXISTS idx_chats_project ON chats(project_id, updated_at DESC);

                CREATE TABLE IF NOT EXISTS teams (
                    team_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    slug TEXT NOT NULL,
                    description TEXT NOT NULL DEFAULT '',
                    created_by TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );

                CREATE TABLE IF NOT EXISTS team_members (
                    team_id TEXT NOT NULL,
                    handle TEXT NOT NULL,
                    display_name TEXT NOT NULL DEFAULT '',
                    avatar_url TEXT NOT NULL DEFAULT '',
                    affiliation TEXT NOT NULL DEFAULT '',
                    role TEXT NOT NULL DEFAULT 'member',
                    joined_at REAL NOT NULL,
                    PRIMARY KEY (team_id, handle)
                );
                CREATE INDEX IF NOT EXISTS idx_tm_handle ON team_members(handle);

                CREATE TABLE IF NOT EXISTS team_invites (
                    token TEXT PRIMARY KEY,
                    team_id TEXT NOT NULL,
                    created_by TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'member',
                    target_handle TEXT NOT NULL DEFAULT '',
                    max_uses INTEGER NOT NULL DEFAULT 0,
                    uses INTEGER NOT NULL DEFAULT 0,
                    expires_at REAL NULL,
                    revoked INTEGER NOT NULL DEFAULT 0,
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ti_team ON team_invites(team_id, created_at DESC);
                """
            )
            self._migrate_columns()
            self._conn.commit()

    def _migrate_columns(self) -> None:
        proj_cols = {
            str(r["name"]) for r in self._conn.execute("PRAGMA table_info(projects)").fetchall()
        }
        if "instructions_rev" not in proj_cols:
            self._conn.execute(
                "ALTER TABLE projects ADD COLUMN instructions_rev INTEGER NOT NULL DEFAULT 0"
            )
        chat_cols = {
            str(r["name"]) for r in self._conn.execute("PRAGMA table_info(chats)").fetchall()
        }
        if "version" not in chat_cols:
            self._conn.execute(
                "ALTER TABLE chats ADD COLUMN version INTEGER NOT NULL DEFAULT 0"
            )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _row_to_project(row: sqlite3.Row, chat_count: int = 0) -> dict[str, Any]:
        keys = row.keys()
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
            "instructions_rev": int(row["instructions_rev"]) if "instructions_rev" in keys else 0,
            "chat_count": int(chat_count),
            "active_blocks": 0,
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }

    @staticmethod
    def _row_to_chat_summary(row: sqlite3.Row) -> dict[str, Any]:
        keys = row.keys()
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
            "version": int(row["version"]) if "version" in keys else 0,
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
                    instructions_rev = CASE WHEN ? THEN instructions_rev + 1 ELSE instructions_rev END,
                    updated_at = ?
                WHERE project_id = ? AND scope_key = ?
                """,
                (
                    name.strip() if name is not None else str(existing["name"]),
                    description.strip() if description is not None else str(existing["description"]),
                    default_model if default_model is not None else str(existing["default_model"]),
                    default_verify_mode if default_verify_mode is not None else str(existing["default_verify_mode"]),
                    instructions if instructions is not None else str(existing["instructions"]),
                    1 if instructions is not None and instructions != str(existing["instructions"]) else 0,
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
                       version, created_at, updated_at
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
                    turn_count, verified_count, preview, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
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
                    version = chats.version + 1,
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
                       version, created_at, updated_at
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
                       version, created_at, updated_at
                FROM chats WHERE chat_id = ?
                """,
                (chat_id,),
            ).fetchone()
            assert row is not None
            return self._row_to_chat_summary(row)

    def append_or_update_turn(
        self,
        chat_id: str,
        scope_key: str,
        owner_handle: str,
        turn: dict[str, Any],
        *,
        session_id: str,
        project_id: str | None = None,
        title: str | None = None,
        model: str = "neon",
        verify_mode: str = "fast",
        verified_count: int | None = None,
    ) -> dict[str, Any]:
        """Atomically append or update a single turn in ``turns_json`` without clobbering concurrent turns."""
        now = time.time()
        turn_id = str(turn.get("turnId") or "")
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM chats WHERE chat_id = ?", (chat_id,)
            ).fetchone()
            if existing is not None and str(existing["scope_key"]) != scope_key:
                raise PermissionError("Chat belongs to another workspace.")
            if existing is not None:
                turns = json.loads(existing["turns_json"] or "[]")
                totals = json.loads(existing["totals_json"] or "{}")
                eff_project = (
                    project_id
                    if project_id is not None
                    else (str(existing["project_id"]) if existing["project_id"] else None)
                )
                eff_title = str(existing["title"] or "Untitled Chat")
                if eff_title == "Untitled Chat" and title:
                    eff_title = title.strip()[:200] or eff_title
                eff_session = str(existing["session_id"] or session_id)
                pinned = int(existing["pinned"])
                created_at = float(existing["created_at"])
                prev_verified = int(existing["verified_count"])
            else:
                if project_id:
                    proj = self._conn.execute(
                        "SELECT 1 FROM projects WHERE project_id = ? AND scope_key = ?",
                        (project_id, scope_key),
                    ).fetchone()
                    if proj is None:
                        project_id = None
                turns = []
                totals = {}
                eff_project = project_id
                q_text = str(turn.get("question") or "").strip()
                eff_title = (
                    (title or (q_text[:69] + "…" if len(q_text) > 72 else q_text) or "Untitled Chat")
                    .strip()[:200]
                )
                eff_session = session_id
                pinned = 0
                created_at = now
                prev_verified = 0

            idx = next(
                (i for i, t in enumerate(turns) if turn_id and str(t.get("turnId") or "") == turn_id),
                -1,
            )
            if idx >= 0:
                turns[idx] = turn
            else:
                turns.append(turn)
            turns = turns[-100:]

            seen_claims: set[str] = set()
            for t in turns:
                for c in (t.get("right") or {}).get("claims") or []:
                    if c.get("trust_level") in ("T0_KERNEL", "T0_CACHED"):
                        seen_claims.add(str(c.get("const_name") or c.get("block_id") or c.get("claim_id") or ""))
            eff_verified = max(len(seen_claims), prev_verified, int(verified_count or 0))
            raw_prev = (
                ((turn.get("right") or {}).get("text") or "")
                or ((turn.get("left") or {}).get("text") or "")
                or str(turn.get("question") or "")
            )
            clean_preview = re.sub(r"\s+", " ", re.sub(r"[#*`_$]+", "", raw_prev)).strip()[:180]
            turns_json = json.dumps(turns, ensure_ascii=False, separators=(",", ":"))
            totals_json = json.dumps(totals, ensure_ascii=False, separators=(",", ":"))

            self._conn.execute(
                """
                INSERT INTO chats (
                    chat_id, scope_key, owner_handle, project_id, session_id, title,
                    pinned, model, verify_mode, turns_json, totals_json,
                    turn_count, verified_count, preview, version, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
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
                    version = chats.version + 1,
                    updated_at = excluded.updated_at
                """,
                (
                    chat_id,
                    scope_key,
                    owner_handle,
                    eff_project,
                    eff_session,
                    eff_title,
                    pinned,
                    model,
                    verify_mode,
                    turns_json,
                    totals_json,
                    len(turns),
                    eff_verified,
                    clean_preview,
                    created_at,
                    now,
                ),
            )
            if eff_project:
                self._conn.execute(
                    "UPDATE projects SET updated_at = ? WHERE project_id = ? AND scope_key = ?",
                    (now, eff_project, scope_key),
                )
            self._conn.commit()
            row = self._conn.execute(
                """
                SELECT chat_id, project_id, session_id, owner_handle, title, pinned,
                       model, verify_mode, turn_count, verified_count, preview,
                       version, created_at, updated_at
                FROM chats WHERE chat_id = ?
                """,
                (chat_id,),
            ).fetchone()
            assert row is not None
            return self._row_to_chat_summary(row)

    def get_chat_scope(self, chat_id: str) -> tuple[str, str | None, str] | None:
        """Return ``(scope_key, project_id, session_id)`` for ``chat_id`` if it exists."""
        with self._lock:
            row = self._conn.execute(
                "SELECT scope_key, project_id, session_id FROM chats WHERE chat_id = ?",
                (chat_id,),
            ).fetchone()
            if row is None:
                return None
            return (
                str(row["scope_key"]),
                str(row["project_id"]) if row["project_id"] else None,
                str(row["session_id"]),
            )

    def get_project_by_id(self, project_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM projects WHERE project_id = ?",
                (project_id,),
            ).fetchone()
            if row is None:
                return None
            out = self._row_to_project(row, 0)
            out["scope_key"] = str(row["scope_key"])
            return out

    def save_project_instructions(
        self, project_id: str, scope_key: str, instructions: str, rev: int
    ) -> bool:
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE projects
                SET instructions = ?, instructions_rev = ?, updated_at = ?
                WHERE project_id = ? AND scope_key = ?
                """,
                (instructions[:8000], int(rev), time.time(), project_id, scope_key),
            )
            self._conn.commit()
            return bool(cur.rowcount)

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

    # ------------------------------------------------------------------ teams, members & invites
    @staticmethod
    def _row_to_member(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "handle": str(row["handle"]),
            "display_name": str(row["display_name"] or ""),
            "avatar_url": str(row["avatar_url"] or ""),
            "affiliation": str(row["affiliation"] or ""),
            "role": str(row["role"] or "member"),
            "joined_at": float(row["joined_at"]),
        }

    @staticmethod
    def _row_to_invite(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "token": str(row["token"]),
            "team_id": str(row["team_id"]),
            "created_by": str(row["created_by"]),
            "role": str(row["role"] or "member"),
            "target_handle": str(row["target_handle"] or ""),
            "max_uses": int(row["max_uses"] or 0),
            "uses": int(row["uses"] or 0),
            "expires_at": float(row["expires_at"]) if row["expires_at"] is not None else None,
            "revoked": bool(row["revoked"]),
            "created_at": float(row["created_at"]),
        }

    def _team_summary_from_row(self, row: sqlite3.Row, my_role: str) -> dict[str, Any]:
        tid = str(row["team_id"])
        scope = f"team:{tid}"
        member_count = int(
            self._conn.execute(
                "SELECT COUNT(*) AS n FROM team_members WHERE team_id = ?", (tid,)
            ).fetchone()["n"]
        )
        project_count = int(
            self._conn.execute(
                "SELECT COUNT(*) AS n FROM projects WHERE scope_key = ?", (scope,)
            ).fetchone()["n"]
        )
        chat_count = int(
            self._conn.execute(
                "SELECT COUNT(*) AS n FROM chats WHERE scope_key = ?", (scope,)
            ).fetchone()["n"]
        )
        return {
            "team_id": tid,
            "name": str(row["name"]),
            "slug": str(row["slug"]),
            "description": str(row["description"] or ""),
            "created_by": str(row["created_by"]),
            "my_role": my_role,
            "member_count": member_count,
            "project_count": project_count,
            "chat_count": chat_count,
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
        }

    def create_team(
        self,
        *,
        name: str,
        description: str = "",
        creator_handle: str,
        creator_display_name: str = "",
        creator_avatar_url: str = "",
        creator_affiliation: str = "",
    ) -> dict[str, Any]:
        handle = _normalize_handle(creator_handle)
        if not handle:
            raise ValueError("creator_handle is required")
        clean_name = (name or "").strip()[:100]
        if not clean_name:
            raise ValueError("Team name is required")
        now = time.time()
        team_id = f"team_{uuid.uuid4().hex[:12]}"
        slug = _slugify(clean_name)
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO teams (team_id, name, slug, description, created_by, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (team_id, clean_name, slug, (description or "").strip()[:600], handle, now, now),
            )
            self._conn.execute(
                """
                INSERT INTO team_members (team_id, handle, display_name, avatar_url, affiliation, role, joined_at)
                VALUES (?, ?, ?, ?, ?, 'owner', ?)
                """,
                (
                    team_id,
                    handle,
                    creator_display_name or handle,
                    creator_avatar_url or "",
                    creator_affiliation or "",
                    now,
                ),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM teams WHERE team_id = ?", (team_id,)).fetchone()
            assert row is not None
            return self._team_summary_from_row(row, "owner")

    def list_teams_for_handle(self, handle: str) -> list[dict[str, Any]]:
        norm = _normalize_handle(handle)
        if not norm:
            return []
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT t.*, m.role AS my_role
                FROM teams t
                JOIN team_members m ON m.team_id = t.team_id
                WHERE m.handle = ?
                ORDER BY t.updated_at DESC
                """,
                (norm,),
            ).fetchall()
            return [self._team_summary_from_row(r, str(r["my_role"])) for r in rows]

    def get_member_role(self, team_id: str, handle: str) -> str | None:
        norm = _normalize_handle(handle)
        if not team_id or not norm:
            return None
        with self._lock:
            row = self._conn.execute(
                "SELECT role FROM team_members WHERE team_id = ? AND handle = ?",
                (team_id, norm),
            ).fetchone()
            return str(row["role"]) if row is not None else None

    def get_team_detail(self, team_id: str, viewer_handle: str) -> dict[str, Any] | None:
        norm = _normalize_handle(viewer_handle)
        with self._lock:
            role_row = self._conn.execute(
                "SELECT role FROM team_members WHERE team_id = ? AND handle = ?",
                (team_id, norm),
            ).fetchone()
            if role_row is None:
                return None
            my_role = str(role_row["role"])
            row = self._conn.execute("SELECT * FROM teams WHERE team_id = ?", (team_id,)).fetchone()
            if row is None:
                return None
            summary = self._team_summary_from_row(row, my_role)
            m_rows = self._conn.execute(
                """
                SELECT * FROM team_members
                WHERE team_id = ?
                ORDER BY CASE role WHEN 'owner' THEN 0 WHEN 'member' THEN 1 ELSE 2 END, joined_at ASC
                """,
                (team_id,),
            ).fetchall()
            summary["members"] = [self._row_to_member(m) for m in m_rows]
            if my_role == "owner":
                i_rows = self._conn.execute(
                    """
                    SELECT * FROM team_invites
                    WHERE team_id = ? AND revoked = 0
                    ORDER BY created_at DESC
                    LIMIT 50
                    """,
                    (team_id,),
                ).fetchall()
                summary["invites"] = [self._row_to_invite(i) for i in i_rows]
            else:
                summary["invites"] = []
            return summary

    def update_team(
        self, team_id: str, *, name: str | None = None, description: str | None = None
    ) -> dict[str, Any] | None:
        with self._lock:
            existing = self._conn.execute(
                "SELECT * FROM teams WHERE team_id = ?", (team_id,)
            ).fetchone()
            if existing is None:
                return None
            next_name = name.strip()[:100] if name is not None and name.strip() else str(existing["name"])
            next_desc = (
                description.strip()[:600] if description is not None else str(existing["description"])
            )
            now = time.time()
            self._conn.execute(
                "UPDATE teams SET name = ?, slug = ?, description = ?, updated_at = ? WHERE team_id = ?",
                (next_name, _slugify(next_name), next_desc, now, team_id),
            )
            self._conn.commit()
            row = self._conn.execute("SELECT * FROM teams WHERE team_id = ?", (team_id,)).fetchone()
            assert row is not None
            return self._team_summary_from_row(row, "owner")

    def delete_team(self, team_id: str) -> tuple[bool, list[str]]:
        scope = f"team:{team_id}"
        with self._lock:
            existing = self._conn.execute(
                "SELECT 1 FROM teams WHERE team_id = ?", (team_id,)
            ).fetchone()
            if existing is None:
                return False, []
            candidates: set[str] = set()
            for r in self._conn.execute(
                "SELECT vbm_session_id FROM projects WHERE scope_key = ?", (scope,)
            ).fetchall():
                candidates.add(str(r["vbm_session_id"]))
            for r in self._conn.execute(
                "SELECT session_id FROM chats WHERE scope_key = ?", (scope,)
            ).fetchall():
                candidates.add(str(r["session_id"]))
            self._conn.execute("DELETE FROM chats WHERE scope_key = ?", (scope,))
            self._conn.execute("DELETE FROM projects WHERE scope_key = ?", (scope,))
            self._conn.execute("DELETE FROM team_invites WHERE team_id = ?", (team_id,))
            self._conn.execute("DELETE FROM team_members WHERE team_id = ?", (team_id,))
            self._conn.execute("DELETE FROM teams WHERE team_id = ?", (team_id,))
            self._conn.commit()
            orphaned = [sid for sid in candidates if sid and not self._is_session_referenced(sid)]
            return True, orphaned

    def add_or_update_member(
        self,
        team_id: str,
        *,
        handle: str,
        role: str = "member",
        display_name: str = "",
        avatar_url: str = "",
        affiliation: str = "",
    ) -> dict[str, Any]:
        norm = _normalize_handle(handle)
        if not norm:
            raise ValueError("Invalid handle")
        if role not in _VALID_ROLES:
            raise ValueError(f"Invalid role: {role}")
        now = time.time()
        with self._lock:
            team = self._conn.execute("SELECT 1 FROM teams WHERE team_id = ?", (team_id,)).fetchone()
            if team is None:
                raise KeyError(f"Unknown team: {team_id}")
            self._conn.execute(
                """
                INSERT INTO team_members (team_id, handle, display_name, avatar_url, affiliation, role, joined_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(team_id, handle) DO UPDATE SET
                    role = excluded.role,
                    display_name = CASE WHEN excluded.display_name != '' THEN excluded.display_name ELSE team_members.display_name END,
                    avatar_url = CASE WHEN excluded.avatar_url != '' THEN excluded.avatar_url ELSE team_members.avatar_url END,
                    affiliation = CASE WHEN excluded.affiliation != '' THEN excluded.affiliation ELSE team_members.affiliation END
                """,
                (team_id, norm, display_name, avatar_url, affiliation, role, now),
            )
            self._conn.execute("UPDATE teams SET updated_at = ? WHERE team_id = ?", (now, team_id))
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM team_members WHERE team_id = ? AND handle = ?",
                (team_id, norm),
            ).fetchone()
            assert row is not None
            return self._row_to_member(row)

    def sync_member_profile(
        self, handle: str, *, display_name: str = "", avatar_url: str = "", affiliation: str = ""
    ) -> None:
        """Refresh cached member profile metadata across all teams when a user connects."""
        norm = _normalize_handle(handle)
        if not norm:
            return
        with self._lock:
            self._conn.execute(
                """
                UPDATE team_members
                SET display_name = CASE WHEN ? != '' THEN ? ELSE display_name END,
                    avatar_url = CASE WHEN ? != '' THEN ? ELSE avatar_url END,
                    affiliation = CASE WHEN ? != '' THEN ? ELSE affiliation END
                WHERE handle = ?
                """,
                (display_name, display_name, avatar_url, avatar_url, affiliation, affiliation, norm),
            )
            self._conn.commit()

    def _owner_count(self, team_id: str) -> int:
        return int(
            self._conn.execute(
                "SELECT COUNT(*) AS n FROM team_members WHERE team_id = ? AND role = 'owner'",
                (team_id,),
            ).fetchone()["n"]
        )

    def update_member_role(self, team_id: str, handle: str, role: str) -> dict[str, Any]:
        norm = _normalize_handle(handle)
        if role not in _VALID_ROLES:
            raise ValueError(f"Invalid role: {role}")
        with self._lock:
            cur = self._conn.execute(
                "SELECT * FROM team_members WHERE team_id = ? AND handle = ?",
                (team_id, norm),
            ).fetchone()
            if cur is None:
                raise KeyError(f"Member @{norm} not found in team")
            if str(cur["role"]) == "owner" and role != "owner" and self._owner_count(team_id) <= 1:
                raise ValueError("Cannot demote the last owner of the team")
            self._conn.execute(
                "UPDATE team_members SET role = ? WHERE team_id = ? AND handle = ?",
                (role, team_id, norm),
            )
            self._conn.execute(
                "UPDATE teams SET updated_at = ? WHERE team_id = ?", (time.time(), team_id)
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM team_members WHERE team_id = ? AND handle = ?",
                (team_id, norm),
            ).fetchone()
            assert row is not None
            return self._row_to_member(row)

    def remove_member(self, team_id: str, handle: str) -> bool:
        norm = _normalize_handle(handle)
        with self._lock:
            cur = self._conn.execute(
                "SELECT role FROM team_members WHERE team_id = ? AND handle = ?",
                (team_id, norm),
            ).fetchone()
            if cur is None:
                return False
            if str(cur["role"]) == "owner" and self._owner_count(team_id) <= 1:
                raise ValueError("Cannot remove the last owner; delete the team or promote another owner first")
            self._conn.execute(
                "DELETE FROM team_members WHERE team_id = ? AND handle = ?",
                (team_id, norm),
            )
            self._conn.execute(
                "UPDATE teams SET updated_at = ? WHERE team_id = ?", (time.time(), team_id)
            )
            self._conn.commit()
            return True

    def create_invite(
        self,
        team_id: str,
        *,
        created_by: str,
        role: str = "member",
        target_handle: str = "",
        max_uses: int = 0,
        expires_in_hours: float | None = 168.0,
    ) -> dict[str, Any]:
        if role not in ("member", "viewer"):
            raise ValueError("Invite role must be 'member' or 'viewer'")
        now = time.time()
        token = f"inv_{secrets.token_urlsafe(16)}"
        expires_at = now + float(expires_in_hours) * 3600.0 if expires_in_hours else None
        norm_target = _normalize_handle(target_handle)
        with self._lock:
            team = self._conn.execute("SELECT 1 FROM teams WHERE team_id = ?", (team_id,)).fetchone()
            if team is None:
                raise KeyError(f"Unknown team: {team_id}")
            self._conn.execute(
                """
                INSERT INTO team_invites (
                    token, team_id, created_by, role, target_handle,
                    max_uses, uses, expires_at, revoked, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, 0, ?, 0, ?)
                """,
                (
                    token,
                    team_id,
                    _normalize_handle(created_by),
                    role,
                    norm_target,
                    max(0, int(max_uses)),
                    expires_at,
                    now,
                ),
            )
            self._conn.commit()
            row = self._conn.execute(
                "SELECT * FROM team_invites WHERE token = ?", (token,)
            ).fetchone()
            assert row is not None
            return self._row_to_invite(row)

    def revoke_invite(self, team_id: str, token: str) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE team_invites SET revoked = 1 WHERE team_id = ? AND token = ?",
                (team_id, token),
            )
            self._conn.commit()
            return bool(cur.rowcount)

    def get_invite_preview(self, token: str) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM team_invites WHERE token = ?", (token,)
            ).fetchone()
            if row is None:
                return {"valid": False, "reason": "Invite link not found"}
            team = self._conn.execute(
                "SELECT * FROM teams WHERE team_id = ?", (str(row["team_id"]),)
            ).fetchone()
            if team is None:
                return {"valid": False, "reason": "Team no longer exists"}
            valid = True
            reason = ""
            if int(row["revoked"]):
                valid, reason = False, "Invite has been revoked"
            elif row["expires_at"] is not None and float(row["expires_at"]) < now:
                valid, reason = False, "Invite has expired"
            elif int(row["max_uses"]) > 0 and int(row["uses"]) >= int(row["max_uses"]):
                valid, reason = False, "Invite usage limit reached"
            m_count = int(
                self._conn.execute(
                    "SELECT COUNT(*) AS n FROM team_members WHERE team_id = ?",
                    (str(row["team_id"]),),
                ).fetchone()["n"]
            )
            return {
                "valid": valid,
                "reason": reason,
                "team_id": str(team["team_id"]),
                "team_name": str(team["name"]),
                "team_description": str(team["description"] or ""),
                "member_count": m_count,
                "role": str(row["role"] or "member"),
                "created_by": str(row["created_by"] or ""),
                "target_handle": str(row["target_handle"] or ""),
                "expires_at": float(row["expires_at"]) if row["expires_at"] is not None else None,
            }

    def accept_invite(
        self,
        token: str,
        *,
        handle: str,
        display_name: str = "",
        avatar_url: str = "",
        affiliation: str = "",
    ) -> dict[str, Any]:
        norm = _normalize_handle(handle)
        if not norm:
            raise ValueError("handle is required")
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM team_invites WHERE token = ?", (token,)
            ).fetchone()
            if row is None:
                raise KeyError("Invite link not found")
            if int(row["revoked"]):
                raise ValueError("Invite has been revoked")
            if row["expires_at"] is not None and float(row["expires_at"]) < now:
                raise ValueError("Invite has expired")
            if int(row["max_uses"]) > 0 and int(row["uses"]) >= int(row["max_uses"]):
                raise ValueError("Invite usage limit reached")
            target = str(row["target_handle"] or "")
            if target and target != norm:
                raise PermissionError(f"This invite is restricted to @{target}")
            team_id = str(row["team_id"])
            team = self._conn.execute("SELECT * FROM teams WHERE team_id = ?", (team_id,)).fetchone()
            if team is None:
                raise KeyError("Team no longer exists")
            existing_member = self._conn.execute(
                "SELECT role FROM team_members WHERE team_id = ? AND handle = ?",
                (team_id, norm),
            ).fetchone()
            if existing_member is None:
                self._conn.execute(
                    """
                    INSERT INTO team_members (team_id, handle, display_name, avatar_url, affiliation, role, joined_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        team_id,
                        norm,
                        display_name or norm,
                        avatar_url or "",
                        affiliation or "",
                        str(row["role"] or "member"),
                        now,
                    ),
                )
                self._conn.execute(
                    "UPDATE team_invites SET uses = uses + 1 WHERE token = ?", (token,)
                )
                self._conn.execute(
                    "UPDATE teams SET updated_at = ? WHERE team_id = ?", (now, team_id)
                )
                self._conn.commit()
                my_role = str(row["role"] or "member")
            else:
                my_role = str(existing_member["role"])
            return self._team_summary_from_row(team, my_role)
