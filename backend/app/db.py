from __future__ import annotations

import sqlite3
import threading
import uuid
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Iterator

from backend.app.models import (
    ConnectionSource,
    DownloadJob,
    DownloadJobStatus,
    ShareConnectionStatus,
)


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


class Database:
    """Thread-safe SQLite store for share connections and the CSV download queue."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        with self._lock:
            conn = sqlite3.connect(self._db_path, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            except Exception:
                conn.rollback()
                raise
            finally:
                conn.close()

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS connections (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    endpoint TEXT NOT NULL,
                    bearer_token TEXT NOT NULL,
                    expiration_time TEXT,
                    source TEXT NOT NULL,
                    is_active INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS download_jobs (
                    id TEXT PRIMARY KEY,
                    share TEXT NOT NULL,
                    schema_name TEXT NOT NULL,
                    table_name TEXT NOT NULL,
                    table_fqn TEXT NOT NULL,
                    status TEXT NOT NULL,
                    row_limit INTEGER,
                    rows_written INTEGER NOT NULL DEFAULT 0,
                    files_processed INTEGER NOT NULL DEFAULT 0,
                    total_files INTEGER NOT NULL DEFAULT 0,
                    bytes_written INTEGER NOT NULL DEFAULT 0,
                    file_path TEXT,
                    file_name TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    started_at TEXT,
                    completed_at TEXT,
                    requested_by TEXT NOT NULL DEFAULT 'user'
                );

                CREATE INDEX IF NOT EXISTS idx_download_jobs_fqn_status
                    ON download_jobs (table_fqn, status);
                CREATE INDEX IF NOT EXISTS idx_download_jobs_created
                    ON download_jobs (created_at DESC);
                """
            )
            # Mark any orphaned jobs from a prior server restart as failed
            conn.execute(
                """
                UPDATE download_jobs
                SET status = ?, error = ?, completed_at = ?
                WHERE status IN (?, ?)
                """,
                (
                    DownloadJobStatus.FAILED.value,
                    "Interrupted by server restart",
                    utc_now_iso(),
                    DownloadJobStatus.QUEUED.value,
                    DownloadJobStatus.RUNNING.value,
                ),
            )

    # --- Connection methods ---

    def save_connection(
        self,
        *,
        name: str,
        endpoint: str,
        bearer_token: str,
        source: ConnectionSource,
        expiration_time: str | None = None,
    ) -> dict[str, Any]:
        conn_id = str(uuid.uuid4())
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute("UPDATE connections SET is_active = 0")
            conn.execute(
                """
                INSERT INTO connections
                    (id, name, endpoint, bearer_token, expiration_time, source, is_active, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 1, ?)
                """,
                (conn_id, name, endpoint.rstrip("/"), bearer_token, expiration_time, source.value, now),
            )
        return self.get_active_connection_record() or {}

    def get_active_connection_record(self) -> dict[str, Any] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM connections WHERE is_active = 1 ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            return dict(row) if row else None

    def get_connection_status(self) -> ShareConnectionStatus:
        rec = self.get_active_connection_record()
        if not rec:
            return ShareConnectionStatus(connected=False)
        return ShareConnectionStatus(
            connected=True,
            id=rec["id"],
            name=rec["name"],
            endpoint=rec["endpoint"],
            expiration_time=rec["expiration_time"],
            source=ConnectionSource(rec["source"]),
            created_at=rec["created_at"],
        )

    def clear_active_connection(self) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE connections SET is_active = 0")

    # --- Download queue methods ---

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> DownloadJob:
        file_path = row["file_path"]
        has_file = bool(file_path and Path(file_path).is_file())
        return DownloadJob(
            id=row["id"],
            share=row["share"],
            schema=row["schema_name"],
            table=row["table_name"],
            table_fqn=row["table_fqn"],
            status=DownloadJobStatus(row["status"]),
            row_limit=row["row_limit"],
            rows_written=row["rows_written"],
            files_processed=row["files_processed"],
            total_files=row["total_files"],
            bytes_written=row["bytes_written"],
            file_name=row["file_name"],
            has_file=has_file,
            error=row["error"],
            created_at=row["created_at"],
            started_at=row["started_at"],
            completed_at=row["completed_at"],
            requested_by=row["requested_by"],
        )

    def get_active_download_for_table(self, table_fqn: str) -> DownloadJob | None:
        with self._connect() as conn:
            row = conn.execute(
                """
                SELECT * FROM download_jobs
                WHERE table_fqn = ? AND status IN (?, ?)
                ORDER BY created_at DESC LIMIT 1
                """,
                (table_fqn, DownloadJobStatus.QUEUED.value, DownloadJobStatus.RUNNING.value),
            ).fetchone()
            return self._row_to_job(row) if row else None

    def create_download_job(
        self,
        *,
        share: str,
        schema: str,
        table: str,
        row_limit: int | None,
        file_path: Path,
        file_name: str,
        requested_by: str = "user",
    ) -> DownloadJob:
        job_id = str(uuid.uuid4())
        table_fqn = f"{share}.{schema}.{table}"
        now = utc_now_iso()
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO download_jobs (
                    id, share, schema_name, table_name, table_fqn, status,
                    row_limit, file_path, file_name, created_at, requested_by
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    share,
                    schema,
                    table,
                    table_fqn,
                    DownloadJobStatus.QUEUED.value,
                    row_limit,
                    str(file_path),
                    file_name,
                    now,
                    requested_by,
                ),
            )
            row = conn.execute("SELECT * FROM download_jobs WHERE id = ?", (job_id,)).fetchone()
            assert row is not None
            return self._row_to_job(row)

    def update_download_job(self, job_id: str, **fields: Any) -> DownloadJob | None:
        if not fields:
            return self.get_download_job(job_id)
        allowed = {
            "status",
            "rows_written",
            "files_processed",
            "total_files",
            "bytes_written",
            "error",
            "started_at",
            "completed_at",
        }
        updates = {k: (v.value if isinstance(v, DownloadJobStatus) else v) for k, v in fields.items() if k in allowed}
        if not updates:
            return self.get_download_job(job_id)
        set_clause = ", ".join(f"{k} = ?" for k in updates)
        params = [*updates.values(), job_id]
        with self._connect() as conn:
            conn.execute(f"UPDATE download_jobs SET {set_clause} WHERE id = ?", params)
            row = conn.execute("SELECT * FROM download_jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_job(row) if row else None

    def get_download_job(self, job_id: str) -> DownloadJob | None:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM download_jobs WHERE id = ?", (job_id,)).fetchone()
            return self._row_to_job(row) if row else None

    def get_download_file_path(self, job_id: str) -> tuple[Path, str] | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT file_path, file_name FROM download_jobs WHERE id = ?", (job_id,)
            ).fetchone()
            if not row or not row["file_path"]:
                return None
            return Path(row["file_path"]), row["file_name"] or f"{job_id}.csv"

    def list_download_jobs(self) -> list[DownloadJob]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM download_jobs ORDER BY created_at DESC LIMIT 200"
            ).fetchall()
            return [self._row_to_job(r) for r in rows]

    def delete_download_job(self, job_id: str) -> Path | None:
        with self._connect() as conn:
            row = conn.execute("SELECT file_path FROM download_jobs WHERE id = ?", (job_id,)).fetchone()
            if not row:
                return None
            file_path = Path(row["file_path"]) if row["file_path"] else None
            conn.execute("DELETE FROM download_jobs WHERE id = ?", (job_id,))
            return file_path
