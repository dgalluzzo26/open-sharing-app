from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class ApiModel(BaseModel):
    """Base model with camelCase JSON serialization."""

    model_config = ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        from_attributes=True,
    )


class ConnectionSource(StrEnum):
    FILE = "file"
    MANUAL = "manual"
    ENV = "env"
    DEMO = "demo"


class ShareConnectionStatus(ApiModel):
    connected: bool
    id: str | None = None
    name: str | None = None
    endpoint: str | None = None
    expiration_time: str | None = None
    source: ConnectionSource | None = None
    created_at: str | None = None


class ConnectManualRequest(ApiModel):
    name: str = Field(default="Delta Share", min_length=1, max_length=120)
    endpoint: str = Field(min_length=1)
    bearer_token: str = Field(min_length=1)
    expiration_time: str | None = None


class ShareItem(ApiModel):
    name: str
    id: str | None = None


class SchemaItem(ApiModel):
    name: str
    share: str


class TableItem(ApiModel):
    name: str
    schema_name: str = Field(alias="schema")
    share: str
    id: str | None = None
    share_id: str | None = None


class TableColumn(ApiModel):
    name: str
    type: str
    nullable: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)


class TableMetadata(ApiModel):
    share: str
    schema_name: str = Field(alias="schema")
    name: str
    id: str | None = None
    format: str = "parquet"
    columns: list[TableColumn] = Field(default_factory=list)
    partition_columns: list[str] = Field(default_factory=list)
    version: int | None = None
    size_bytes: int | None = None
    num_files: int | None = None
    description: str | None = None


class TablePreviewResponse(ApiModel):
    share: str
    schema_name: str = Field(alias="schema")
    table: str
    columns: list[TableColumn]
    rows: list[dict[str, Any]]
    row_count: int
    truncated: bool = False
    version: int | None = None


class DownloadJobStatus(StrEnum):
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


ACTIVE_DOWNLOAD_STATUSES = frozenset({DownloadJobStatus.QUEUED, DownloadJobStatus.RUNNING})


class DownloadJob(ApiModel):
    id: str
    share: str
    schema_name: str = Field(alias="schema")
    table: str
    table_fqn: str
    status: DownloadJobStatus
    row_limit: int | None = None
    rows_written: int = 0
    files_processed: int = 0
    total_files: int = 0
    bytes_written: int = 0
    file_name: str | None = None
    has_file: bool = False
    error: str | None = None
    created_at: str
    started_at: str | None = None
    completed_at: str | None = None
    requested_by: str = "user"


class CreateDownloadRequest(ApiModel):
    share: str = Field(min_length=1)
    schema_name: str = Field(alias="schema", min_length=1)
    table: str = Field(min_length=1)
    row_limit: int | None = Field(default=None, ge=1, le=5_000_000)


class DownloadListResponse(ApiModel):
    active: list[DownloadJob]
    history: list[DownloadJob]
    total_rows_exported: int
