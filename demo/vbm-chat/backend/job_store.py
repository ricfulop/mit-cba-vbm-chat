"""Durable SQLite ledger for long-horizon VBM Autoresearch jobs.

Stores job metadata, serialized ``_RunState`` checkpoints, append-only SSE event logs
(supporting ``after_seq`` replay), work-point trajectories, and GigaLean promotion
records. Strictly never stores BYOK API keys or GigaLean write tokens.
"""

from __future__ import annotations

import json
from pathlib import Path
import sqlite3
import threading
import time
from typing import Any


class JobStore:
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
                CREATE TABLE IF NOT EXISTS jobs (
                    run_id TEXT PRIMARY KEY,
                    challenge_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    problem TEXT NOT NULL,
                    mode TEXT NOT NULL,
                    verification_mode TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    max_hours REAL NOT NULL,
                    max_rounds INTEGER NOT NULL,
                    max_work_tokens INTEGER NOT NULL,
                    enable_t4_synthesis INTEGER NOT NULL DEFAULT 1,
                    auto_publish_gigalean INTEGER NOT NULL DEFAULT 0,
                    owner_handle TEXT NOT NULL DEFAULT '',
                    state_json TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS job_events (
                    run_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    event_name TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (run_id, seq)
                );
                CREATE TABLE IF NOT EXISTS job_work_points (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_jwp_run_id ON job_work_points(run_id, id);
                CREATE TABLE IF NOT EXISTS job_promotions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id TEXT NOT NULL,
                    const_name TEXT NOT NULL,
                    statement_sha256 TEXT NOT NULL,
                    status TEXT NOT NULL,
                    submission_id TEXT NOT NULL DEFAULT '',
                    vbm_block_id TEXT NOT NULL DEFAULT '',
                    reason TEXT NOT NULL DEFAULT '',
                    created_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_jprom_run_id ON job_promotions(run_id, id);
                CREATE INDEX IF NOT EXISTS idx_jprom_sha ON job_promotions(statement_sha256);
                """
            )
            cols = {str(r["name"]) for r in self._conn.execute("PRAGMA table_info(jobs)").fetchall()}
            if "owner_handle" not in cols:
                self._conn.execute("ALTER TABLE jobs ADD COLUMN owner_handle TEXT NOT NULL DEFAULT ''")
            self._conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_owner ON jobs(owner_handle, updated_at DESC)"
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def upsert_job(
        self,
        *,
        run_id: str,
        challenge_id: str,
        title: str,
        problem: str,
        mode: str,
        verification_mode: str,
        status: str,
        max_hours: float,
        max_rounds: int,
        max_work_tokens: int,
        enable_t4_synthesis: bool,
        auto_publish_gigalean: bool,
        state: dict[str, Any],
        owner_handle: str = "",
        created_at: float | None = None,
    ) -> None:
        now = time.time()
        c_at = created_at if created_at is not None else now
        norm_owner = (owner_handle or "").strip().lstrip("@").lower()
        state_json = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO jobs (
                    run_id, challenge_id, title, problem, mode, verification_mode,
                    status, created_at, updated_at, max_hours, max_rounds, max_work_tokens,
                    enable_t4_synthesis, auto_publish_gigalean, owner_handle, state_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    challenge_id = excluded.challenge_id,
                    title = excluded.title,
                    problem = excluded.problem,
                    mode = excluded.mode,
                    verification_mode = excluded.verification_mode,
                    status = excluded.status,
                    updated_at = excluded.updated_at,
                    max_hours = excluded.max_hours,
                    max_rounds = excluded.max_rounds,
                    max_work_tokens = excluded.max_work_tokens,
                    enable_t4_synthesis = excluded.enable_t4_synthesis,
                    auto_publish_gigalean = excluded.auto_publish_gigalean,
                    owner_handle = excluded.owner_handle,
                    state_json = excluded.state_json
                """,
                (
                    run_id,
                    challenge_id,
                    title,
                    problem,
                    mode,
                    verification_mode,
                    status,
                    c_at,
                    now,
                    float(max_hours),
                    int(max_rounds),
                    int(max_work_tokens),
                    1 if enable_t4_synthesis else 0,
                    1 if auto_publish_gigalean else 0,
                    norm_owner,
                    state_json,
                ),
            )
            self._conn.commit()

    def _row_to_job(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            "run_id": row["run_id"],
            "challenge_id": row["challenge_id"],
            "title": row["title"],
            "problem": row["problem"],
            "mode": row["mode"],
            "verification_mode": row["verification_mode"],
            "status": row["status"],
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
            "max_hours": float(row["max_hours"]),
            "max_rounds": int(row["max_rounds"]),
            "max_work_tokens": int(row["max_work_tokens"]),
            "enable_t4_synthesis": bool(row["enable_t4_synthesis"]),
            "auto_publish_gigalean": bool(row["auto_publish_gigalean"]),
            "owner_handle": str(row["owner_handle"] or ""),
            "state": json.loads(row["state_json"]),
        }

    def get_job(self, run_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM jobs WHERE run_id = ?", (run_id,)).fetchone()
            return self._row_to_job(row) if row is not None else None

    def list_jobs(self, limit: int = 50, owner_handle: str | None = None) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 200))
        with self._lock:
            if owner_handle is not None:
                norm = owner_handle.strip().lstrip("@").lower()
                rows = self._conn.execute(
                    "SELECT * FROM jobs WHERE owner_handle = ? ORDER BY updated_at DESC LIMIT ?",
                    (norm, safe_limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    "SELECT * FROM jobs ORDER BY updated_at DESC LIMIT ?", (safe_limit,)
                ).fetchall()
            return [self._row_to_job(r) for r in rows]

    def append_event(self, run_id: str, seq: int, event_name: str, payload: dict[str, Any]) -> None:
        now = time.time()
        payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO job_events (run_id, seq, event_name, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (run_id, int(seq), event_name, payload_json, now),
            )
            self._conn.execute("UPDATE jobs SET updated_at = ? WHERE run_id = ?", (now, run_id))
            self._conn.commit()

    def get_events_after(
        self, run_id: str, after_seq: int = 0, limit: int = 500
    ) -> list[tuple[int, str, dict[str, Any]]]:
        safe_limit = max(1, min(int(limit), 2000))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT seq, event_name, payload_json
                FROM job_events
                WHERE run_id = ? AND seq > ?
                ORDER BY seq ASC
                LIMIT ?
                """,
                (run_id, int(after_seq), safe_limit),
            ).fetchall()
            return [(int(r["seq"]), str(r["event_name"]), json.loads(r["payload_json"])) for r in rows]

    def get_last_seq(self, run_id: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(MAX(seq), 0) AS m FROM job_events WHERE run_id = ?", (run_id,)
            ).fetchone()
            return int(row["m"]) if row is not None else 0

    def append_work_point(self, run_id: str, payload: dict[str, Any]) -> None:
        payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        with self._lock:
            self._conn.execute(
                "INSERT INTO job_work_points (run_id, payload_json) VALUES (?, ?)",
                (run_id, payload_json),
            )
            self._conn.commit()

    def get_work_points(self, run_id: str, limit: int = 1000) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 5000))
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT payload_json FROM (
                    SELECT id, payload_json FROM job_work_points
                    WHERE run_id = ?
                    ORDER BY id DESC
                    LIMIT ?
                ) ORDER BY id ASC
                """,
                (run_id, safe_limit),
            ).fetchall()
            return [json.loads(r["payload_json"]) for r in rows]

    def record_promotion(
        self,
        *,
        run_id: str,
        const_name: str,
        statement_sha256: str,
        status: str,
        submission_id: str = "",
        vbm_block_id: str = "",
        reason: str = "",
    ) -> dict[str, Any]:
        now = time.time()
        with self._lock:
            cur = self._conn.execute(
                """
                INSERT INTO job_promotions (
                    run_id, const_name, statement_sha256, status,
                    submission_id, vbm_block_id, reason, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    run_id,
                    const_name,
                    statement_sha256,
                    status,
                    submission_id,
                    vbm_block_id,
                    reason,
                    now,
                ),
            )
            self._conn.commit()
            return {
                "id": int(cur.lastrowid or 0),
                "run_id": run_id,
                "const_name": const_name,
                "statement_sha256": statement_sha256,
                "status": status,
                "submission_id": submission_id,
                "vbm_block_id": vbm_block_id,
                "reason": reason,
                "created_at": now,
            }

    def list_promotions(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM job_promotions WHERE run_id = ? ORDER BY id ASC", (run_id,)
            ).fetchall()
            return [
                {
                    "id": int(r["id"]),
                    "run_id": r["run_id"],
                    "const_name": r["const_name"],
                    "statement_sha256": r["statement_sha256"],
                    "status": r["status"],
                    "submission_id": r["submission_id"],
                    "vbm_block_id": r["vbm_block_id"],
                    "reason": r["reason"],
                    "created_at": float(r["created_at"]),
                }
                for r in rows
            ]

    def has_promoted_sha(self, statement_sha256: str) -> bool:
        if not statement_sha256:
            return False
        with self._lock:
            row = self._conn.execute(
                """
                SELECT 1 FROM job_promotions
                WHERE statement_sha256 = ? AND status IN ('submitted', 'registered', 'global_cached')
                LIMIT 1
                """,
                (statement_sha256,),
            ).fetchone()
            return row is not None

    def promoted_shas(self) -> set[str]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT DISTINCT statement_sha256 FROM job_promotions
                WHERE status IN ('submitted', 'registered', 'global_cached')
                """
            ).fetchall()
            return {str(r["statement_sha256"]) for r in rows if r["statement_sha256"]}

    def mark_interrupted_jobs_paused(self) -> int:
        now = time.time()
        with self._lock:
            cur = self._conn.execute(
                """
                UPDATE jobs SET status = 'paused', updated_at = ?
                WHERE status = 'running'
                """,
                (now,),
            )
            self._conn.commit()
            return int(cur.rowcount or 0)

    def delete_job(self, run_id: str) -> bool:
        with self._lock:
            self._conn.execute("DELETE FROM job_events WHERE run_id = ?", (run_id,))
            self._conn.execute("DELETE FROM job_work_points WHERE run_id = ?", (run_id,))
            self._conn.execute("DELETE FROM job_promotions WHERE run_id = ?", (run_id,))
            cur = self._conn.execute("DELETE FROM jobs WHERE run_id = ?", (run_id,))
            self._conn.commit()
            return bool(cur.rowcount)
