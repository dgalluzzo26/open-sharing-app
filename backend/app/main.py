from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from backend.app.config import AppConfig
from backend.app.db import Database
from backend.app.delta_sharing_client import (
    DeltaSharingClient,
    DemoDeltaSharingClient,
    ShareClient,
    ShareClientError,
)
from backend.app.download_manager import ActiveDownloadConflictError, DownloadManager
from backend.app.models import (
    ConnectionSource,
    ConnectManualRequest,
    CreateDownloadRequest,
    DownloadJob,
    DownloadListResponse,
    SchemaItem,
    ShareConnectionStatus,
    ShareItem,
    TableItem,
    TableMetadata,
    TablePreviewResponse,
)


def _load_env_connection_if_needed(config: AppConfig, db: Database) -> None:
    if db.get_active_connection_record() is not None:
        return
    if config.default_profile_path:
        profile_path = Path(config.default_profile_path)
        if profile_path.is_file():
            raw = json.loads(profile_path.read_text(encoding="utf-8"))
            endpoint = str(raw.get("endpoint") or "").strip()
            token = str(raw.get("bearerToken") or "").strip()
            if endpoint and token:
                db.save_connection(
                    name=profile_path.name,
                    endpoint=endpoint,
                    bearer_token=token,
                    expiration_time=raw.get("expirationTime"),
                    source=ConnectionSource.ENV,
                )
                return
    if config.default_endpoint and config.default_bearer_token:
        db.save_connection(
            name="Environment Share",
            endpoint=config.default_endpoint,
            bearer_token=config.default_bearer_token,
            source=ConnectionSource.ENV,
        )


def _client_from_db(db: Database) -> ShareClient:
    rec = db.get_active_connection_record()
    if not rec:
        raise HTTPException(
            status_code=400,
            detail="No Delta Sharing connection configured. Upload a config.share file or enter an endpoint and token.",
        )
    if rec["source"] == ConnectionSource.DEMO.value:
        return DemoDeltaSharingClient()
    return DeltaSharingClient(endpoint=rec["endpoint"], bearer_token=rec["bearer_token"])


def _actor_from_request(request: Request) -> str:
    return (
        request.headers.get("x-forwarded-email")
        or request.headers.get("x-forwarded-preferred-username")
        or "user"
    )


def create_app(config: AppConfig | None = None) -> FastAPI:
    cfg = config or AppConfig.from_env()
    db = Database(cfg.db_path)
    downloads = DownloadManager(db, cfg.downloads_dir, max_workers=cfg.max_concurrent_downloads)
    _load_env_connection_if_needed(cfg, db)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        yield
        downloads.shutdown()

    app = FastAPI(title="Open Sharing App", version="0.1.0", lifespan=lifespan)
    app.state.config = cfg
    app.state.db = db
    app.state.downloads = downloads

    @app.exception_handler(ShareClientError)
    async def _handle_share_error(_request: Request, exc: ShareClientError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": str(exc)})

    @app.exception_handler(ActiveDownloadConflictError)
    async def _handle_conflict(_request: Request, exc: ActiveDownloadConflictError) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={
                "detail": str(exc),
                "activeJobId": exc.active_job.id,
                "tableFqn": exc.table_fqn,
            },
        )

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "connected": db.get_connection_status().connected}

    # --- Connection endpoints ---

    @app.get("/api/connection", response_model=ShareConnectionStatus)
    def get_connection() -> ShareConnectionStatus:
        return db.get_connection_status()

    @app.post("/api/connection/manual", response_model=ShareConnectionStatus)
    def connect_manual(body: ConnectManualRequest) -> ShareConnectionStatus:
        endpoint = body.endpoint.strip().rstrip("/")
        if not endpoint.startswith(("http://", "https://")):
            raise HTTPException(status_code=422, detail="Endpoint must start with http:// or https://")
        # Validate credentials by listing shares before saving
        client = DeltaSharingClient(endpoint=endpoint, bearer_token=body.bearer_token.strip())
        client.list_shares()
        db.save_connection(
            name=body.name.strip() or "Delta Share",
            endpoint=endpoint,
            bearer_token=body.bearer_token.strip(),
            expiration_time=body.expiration_time,
            source=ConnectionSource.MANUAL,
        )
        return db.get_connection_status()

    @app.post("/api/connection/upload", response_model=ShareConnectionStatus)
    async def connect_upload(request: Request) -> ShareConnectionStatus:
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(
                status_code=422, detail="Uploaded file is not valid JSON (expected a config.share file)."
            ) from exc

        if not isinstance(body, dict):
            raise HTTPException(status_code=422, detail="Invalid config.share format.")
        file_name = str(body.get("fileName") or "config.share")
        raw_content = body.get("content")
        if isinstance(raw_content, str):
            try:
                payload = json.loads(raw_content)
            except Exception as exc:
                raise HTTPException(
                    status_code=422,
                    detail="Uploaded file is not valid JSON (expected a config.share file).",
                ) from exc
        elif isinstance(raw_content, dict):
            payload = raw_content
        else:
            payload = body

        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="Invalid config.share format.")
        endpoint = str(payload.get("endpoint") or "").strip().rstrip("/")
        bearer_token = str(payload.get("bearerToken") or "").strip()
        expiration_time = payload.get("expirationTime")
        if not endpoint or not bearer_token:
            raise HTTPException(
                status_code=422,
                detail="config.share must contain 'endpoint' and 'bearerToken' fields.",
            )
        client = DeltaSharingClient(endpoint=endpoint, bearer_token=bearer_token)
        client.list_shares()
        db.save_connection(
            name=file_name,
            endpoint=endpoint,
            bearer_token=bearer_token,
            expiration_time=str(expiration_time) if expiration_time else None,
            source=ConnectionSource.FILE,
        )
        return db.get_connection_status()

    @app.post("/api/connection/demo", response_model=ShareConnectionStatus)
    def connect_demo() -> ShareConnectionStatus:
        db.save_connection(
            name="Built-in Demo Share",
            endpoint="demo://open-sharing-sample",
            bearer_token="demo-token",
            source=ConnectionSource.DEMO,
        )
        return db.get_connection_status()

    @app.delete("/api/connection", response_model=ShareConnectionStatus)
    def disconnect() -> ShareConnectionStatus:
        db.clear_active_connection()
        return db.get_connection_status()

    # --- Share Explorer endpoints ---

    @app.get("/api/shares", response_model=list[ShareItem])
    def list_shares() -> list[ShareItem]:
        return _client_from_db(db).list_shares()

    @app.get("/api/shares/{share}/schemas", response_model=list[SchemaItem])
    def list_schemas(share: str) -> list[SchemaItem]:
        return _client_from_db(db).list_schemas(share)

    @app.get("/api/shares/{share}/schemas/{schema}/tables", response_model=list[TableItem])
    def list_tables(share: str, schema: str) -> list[TableItem]:
        return _client_from_db(db).list_tables(share, schema)

    @app.get("/api/shares/{share}/schemas/{schema}/tables/{table}/metadata", response_model=TableMetadata)
    def table_metadata(share: str, schema: str, table: str) -> TableMetadata:
        return _client_from_db(db).get_table_metadata(share, schema, table)

    @app.get("/api/shares/{share}/schemas/{schema}/tables/{table}/preview", response_model=TablePreviewResponse)
    def table_preview(
        share: str,
        schema: str,
        table: str,
        limit: int = Query(default=cfg.preview_default_limit, ge=1, le=cfg.preview_max_limit),
    ) -> TablePreviewResponse:
        return _client_from_db(db).preview_table(share, schema, table, limit=limit)

    # --- Download Queue endpoints ---

    @app.get("/api/downloads", response_model=DownloadListResponse)
    def list_downloads() -> DownloadListResponse:
        return downloads.list_downloads()

    @app.post("/api/downloads", response_model=DownloadJob, status_code=202)
    def create_download(body: CreateDownloadRequest, request: Request) -> DownloadJob:
        client = _client_from_db(db)
        return downloads.enqueue(
            client=client,
            share=body.share,
            schema=body.schema_name,
            table=body.table,
            row_limit=body.row_limit,
            requested_by=_actor_from_request(request),
        )

    @app.get("/api/downloads/{job_id}", response_model=DownloadJob)
    def get_download(job_id: str) -> DownloadJob:
        job = db.get_download_job(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Download job not found")
        return job

    @app.post("/api/downloads/{job_id}/cancel", response_model=DownloadJob)
    def cancel_download(job_id: str) -> DownloadJob:
        job = downloads.cancel(job_id)
        if not job:
            raise HTTPException(status_code=404, detail="Download job not found")
        return job

    @app.get("/api/downloads/{job_id}/file")
    def download_csv_file(job_id: str) -> FileResponse:
        info = db.get_download_file_path(job_id)
        if not info:
            raise HTTPException(status_code=404, detail="Download file not found")
        file_path, file_name = info
        if not file_path.is_file():
            raise HTTPException(status_code=404, detail="CSV file is no longer available on disk")
        return FileResponse(path=file_path, filename=file_name, media_type="text/csv")

    @app.delete("/api/downloads/{job_id}")
    def delete_download(job_id: str) -> dict[str, bool]:
        deleted = downloads.delete(job_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Download job not found")
        return {"deleted": True}

    # --- Static SPA serving ---
    if cfg.static_dir.is_dir():
        assets_dir = cfg.static_dir / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

        index_html = cfg.static_dir / "index.html"

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str) -> FileResponse:
            if full_path.startswith("api/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = cfg.static_dir / full_path
            if full_path and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(index_html)

    return app


app = create_app()
