from __future__ import annotations

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from backend.app.db import Database, utc_now_iso
from backend.app.delta_sharing_client import ShareClient
from backend.app.models import (
    ACTIVE_DOWNLOAD_STATUSES,
    DownloadJob,
    DownloadJobStatus,
    DownloadListResponse,
)


class ActiveDownloadConflictError(RuntimeError):
    """Raised when a download is already queued or running for the same table."""

    def __init__(self, table_fqn: str, active_job: DownloadJob) -> None:
        super().__init__(
            f"A download for '{table_fqn}' is already {active_job.status.value} (job {active_job.id})."
        )
        self.table_fqn = table_fqn
        self.active_job = active_job


def _safe_file_name(share: str, schema: str, table: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%d_%H%M%S")
    raw = f"{share}__{schema}__{table}__{stamp}.csv"
    return re.sub(r"[^A-Za-z0-9._-]+", "_", raw)


class DownloadManager:
    """Coordinates CSV export jobs with SQLite persistence and per-table active-job locking."""

    def __init__(self, db: Database, downloads_dir: Path, max_workers: int = 3) -> None:
        self._db = db
        self._downloads_dir = downloads_dir
        self._downloads_dir.mkdir(parents=True, exist_ok=True)
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="csv-dl")
        self._enqueue_lock = threading.Lock()
        self._cancel_events: dict[str, threading.Event] = {}

    def enqueue(
        self,
        *,
        client: ShareClient,
        share: str,
        schema: str,
        table: str,
        row_limit: int | None = None,
        requested_by: str = "user",
    ) -> DownloadJob:
        table_fqn = f"{share}.{schema}.{table}"
        with self._enqueue_lock:
            # Only block if an active download is already in progress for the SAME table.
            # Completed/failed/cancelled downloads do NOT block re-downloading updated data.
            existing = self._db.get_active_download_for_table(table_fqn)
            if existing is not None:
                raise ActiveDownloadConflictError(table_fqn, existing)

            file_name = _safe_file_name(share, schema, table)
            file_path = self._downloads_dir / file_name
            job = self._db.create_download_job(
                share=share,
                schema=schema,
                table=table,
                row_limit=row_limit,
                file_path=file_path,
                file_name=file_name,
                requested_by=requested_by,
            )
            cancel_event = threading.Event()
            self._cancel_events[job.id] = cancel_event

        self._executor.submit(self._run_job, job.id, client, share, schema, table, row_limit, file_path, cancel_event)
        return job

    def _run_job(
        self,
        job_id: str,
        client: ShareClient,
        share: str,
        schema: str,
        table: str,
        row_limit: int | None,
        file_path: Path,
        cancel_event: threading.Event,
    ) -> None:
        try:
            if cancel_event.is_set():
                self._db.update_download_job(
                    job_id,
                    status=DownloadJobStatus.CANCELLED,
                    completed_at=utc_now_iso(),
                )
                return

            self._db.update_download_job(
                job_id,
                status=DownloadJobStatus.RUNNING,
                started_at=utc_now_iso(),
            )

            def on_progress(rows: int, files_done: int, total_files: int, size_bytes: int) -> None:
                self._db.update_download_job(
                    job_id,
                    rows_written=rows,
                    files_processed=files_done,
                    total_files=total_files,
                    bytes_written=size_bytes,
                )

            rows, files_done, size_bytes = client.export_table_csv(
                share,
                schema,
                table,
                file_path,
                row_limit=row_limit,
                on_progress=on_progress,
                is_cancelled=cancel_event.is_set,
            )

            self._db.update_download_job(
                job_id,
                status=DownloadJobStatus.COMPLETED,
                rows_written=rows,
                files_processed=files_done,
                bytes_written=size_bytes,
                completed_at=utc_now_iso(),
            )
        except InterruptedError:
            if file_path.exists():
                file_path.unlink(missing_ok=True)
            self._db.update_download_job(
                job_id,
                status=DownloadJobStatus.CANCELLED,
                error="Cancelled by user",
                completed_at=utc_now_iso(),
            )
        except Exception as exc:  # noqa: BLE001
            if file_path.exists():
                file_path.unlink(missing_ok=True)
            self._db.update_download_job(
                job_id,
                status=DownloadJobStatus.FAILED,
                error=str(exc),
                completed_at=utc_now_iso(),
            )
        finally:
            self._cancel_events.pop(job_id, None)

    def cancel(self, job_id: str) -> DownloadJob | None:
        job = self._db.get_download_job(job_id)
        if not job:
            return None
        ev = self._cancel_events.get(job_id)
        if ev:
            ev.set()
        if job.status == DownloadJobStatus.QUEUED:
            return self._db.update_download_job(
                job_id,
                status=DownloadJobStatus.CANCELLED,
                error="Cancelled by user",
                completed_at=utc_now_iso(),
            )
        return job

    def list_downloads(self) -> DownloadListResponse:
        jobs = self._db.list_download_jobs()
        active = [j for j in jobs if j.status in ACTIVE_DOWNLOAD_STATUSES]
        history = [j for j in jobs if j.status not in ACTIVE_DOWNLOAD_STATUSES]
        total_rows = sum(j.rows_written for j in jobs if j.status == DownloadJobStatus.COMPLETED)
        return DownloadListResponse(active=active, history=history, total_rows_exported=total_rows)

    def delete(self, job_id: str) -> bool:
        job = self._db.get_download_job(job_id)
        if not job:
            return False
        if job.status in ACTIVE_DOWNLOAD_STATUSES:
            self.cancel(job_id)
        file_path = self._db.delete_download_job(job_id)
        if file_path and file_path.exists():
            file_path.unlink(missing_ok=True)
        return True

    def shutdown(self) -> None:
        for ev in list(self._cancel_events.values()):
            ev.set()
        self._executor.shutdown(wait=False, cancel_futures=True)
