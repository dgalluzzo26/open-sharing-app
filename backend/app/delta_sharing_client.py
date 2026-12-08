from __future__ import annotations

import csv
import io
import json
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import unquote, urlparse

import httpx

from backend.app.models import (
    SchemaItem,
    ShareItem,
    TableColumn,
    TableItem,
    TableMetadata,
    TablePreviewResponse,
)

ProgressCallback = Callable[[int, int, int, int], None]
CancelCheck = Callable[[], bool]


class ShareClientError(RuntimeError):
    """Raised when a Delta Sharing server request fails."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.status_code = status_code


class ShareClient(Protocol):
    def list_shares(self) -> list[ShareItem]: ...
    def list_schemas(self, share: str) -> list[SchemaItem]: ...
    def list_tables(self, share: str, schema: str) -> list[TableItem]: ...
    def get_table_metadata(self, share: str, schema: str, table: str) -> TableMetadata: ...
    def preview_table(self, share: str, schema: str, table: str, limit: int = 100) -> TablePreviewResponse: ...
    def export_table_csv(
        self,
        share: str,
        schema: str,
        table: str,
        dest_path: Path,
        *,
        row_limit: int | None = None,
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> tuple[int, int, int]: ...


def _json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, bytes):
        return value.hex()
    if isinstance(value, list):
        return [_json_safe(v) for v in value]
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    return str(value)


def _format_spark_type(raw_type: Any) -> str:
    if isinstance(raw_type, str):
        return raw_type
    if isinstance(raw_type, dict):
        t = raw_type.get("type", "unknown")
        if t == "array":
            return f"array<{_format_spark_type(raw_type.get('elementType'))}>"
        if t == "map":
            k = _format_spark_type(raw_type.get("keyType"))
            v = _format_spark_type(raw_type.get("valueType"))
            return f"map<{k}, {v}>"
        if t == "struct":
            return "struct<...>"
        return str(t)
    return str(raw_type)


def _parse_schema_string(schema_str: str | None) -> list[TableColumn]:
    if not schema_str:
        return []
    try:
        parsed = json.loads(schema_str)
    except json.JSONDecodeError:
        return []
    fields = parsed.get("fields", []) if isinstance(parsed, dict) else []
    columns: list[TableColumn] = []
    for f in fields:
        if not isinstance(f, dict):
            continue
        columns.append(
            TableColumn(
                name=str(f.get("name", "")),
                type=_format_spark_type(f.get("type", "string")),
                nullable=bool(f.get("nullable", True)),
                metadata=f.get("metadata") if isinstance(f.get("metadata"), dict) else {},
            )
        )
    return columns


class DeltaSharingClient:
    """Delta Sharing REST protocol client."""

    def __init__(self, endpoint: str, bearer_token: str, timeout: float = 60.0) -> None:
        self._endpoint = endpoint.rstrip("/")
        self._headers = {
            "Authorization": f"Bearer {bearer_token}",
            "Accept": "application/json",
            "delta-sharing-capabilities": "responseformat=delta;readerfeatures=deletionVectors,columnMapping",
        }
        self._timeout = timeout

    def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        url = f"{self._endpoint}{path}"
        try:
            with httpx.Client(timeout=self._timeout, follow_redirects=True) as client:
                resp = client.request(method, url, headers=self._headers, **kwargs)
        except httpx.HTTPError as exc:
            raise ShareClientError(f"Delta Sharing request failed: {exc}", status_code=502) from exc

        if resp.status_code == 401:
            raise ShareClientError("Unauthorized: check your bearer token or expiration time.", status_code=401)
        if resp.status_code == 403:
            detail = resp.text[:400] if resp.text else "Forbidden: token does not have access to this resource."
            raise ShareClientError(f"Forbidden (403): {detail}", status_code=403)
        if resp.status_code == 404:
            raise ShareClientError(f"Resource not found: {path}", status_code=404)
        if resp.status_code >= 400:
            detail = resp.text[:300] if resp.text else resp.reason_phrase
            raise ShareClientError(f"Delta Sharing error ({resp.status_code}): {detail}", status_code=502)
        return resp

    def _paginated_get(self, path: str) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        next_token: str | None = None
        while True:
            params: dict[str, Any] = {"maxResults": 500}
            if next_token:
                params["pageToken"] = next_token
            resp = self._request("GET", path, params=params)
            payload = resp.json()
            items.extend(payload.get("items", []))
            next_token = payload.get("nextPageToken")
            if not next_token:
                break
        return items

    def list_shares(self) -> list[ShareItem]:
        rows = self._paginated_get("/shares")
        return [ShareItem(name=r["name"], id=r.get("id")) for r in rows]

    def list_schemas(self, share: str) -> list[SchemaItem]:
        rows = self._paginated_get(f"/shares/{share}/schemas")
        return [SchemaItem(name=r["name"], share=r.get("share", share)) for r in rows]

    def list_tables(self, share: str, schema: str) -> list[TableItem]:
        rows = self._paginated_get(f"/shares/{share}/schemas/{schema}/tables")
        return [
            TableItem(
                name=r["name"],
                schema=r.get("schema", schema),
                share=r.get("share", share),
                id=r.get("id"),
                share_id=r.get("shareId"),
            )
            for r in rows
        ]

    @staticmethod
    def _parse_ndjson(text: str) -> list[dict[str, Any]]:
        lines: list[dict[str, Any]] = []
        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                continue
            lines.append(json.loads(line))
        return lines

    def get_table_metadata(self, share: str, schema: str, table: str) -> TableMetadata:
        resp = self._request("GET", f"/shares/{share}/schemas/{schema}/tables/{table}/metadata")
        version_header = resp.headers.get("Delta-Table-Version")
        version = int(version_header) if version_header and version_header.isdigit() else None
        meta: dict[str, Any] = {}
        for entry in self._parse_ndjson(resp.text):
            if "metaData" in entry:
                raw_meta = entry["metaData"]
                meta = raw_meta.get("deltaMetadata", raw_meta) if isinstance(raw_meta, dict) else {}
        fmt = meta.get("format", {})
        return TableMetadata(
            share=share,
            schema=schema,
            name=table,
            id=meta.get("id"),
            format=fmt.get("provider", "parquet") if isinstance(fmt, dict) else "parquet",
            columns=_parse_schema_string(meta.get("schemaString")),
            partition_columns=meta.get("partitionColumns") or [],
            version=version,
            size_bytes=meta.get("size"),
            num_files=meta.get("numFiles"),
            description=meta.get("description"),
        )

    def _query_files(
        self, share: str, schema: str, table: str, limit_hint: int | None = None
    ) -> tuple[list[TableColumn], list[dict[str, Any]], int | None]:
        body: dict[str, Any] = {}
        if limit_hint is not None:
            body["limitHint"] = limit_hint
        resp = self._request(
            "POST",
            f"/shares/{share}/schemas/{schema}/tables/{table}/query",
            json=body,
        )
        version_header = resp.headers.get("Delta-Table-Version")
        version = int(version_header) if version_header and version_header.isdigit() else None
        columns: list[TableColumn] = []
        files: list[dict[str, Any]] = []
        for entry in self._parse_ndjson(resp.text):
            if "metaData" in entry:
                raw_meta = entry["metaData"]
                meta = raw_meta.get("deltaMetadata", raw_meta) if isinstance(raw_meta, dict) else {}
                columns = _parse_schema_string(meta.get("schemaString"))
            elif "file" in entry:
                raw_file = entry["file"]
                if isinstance(raw_file, dict) and "url" in raw_file:
                    files.append(raw_file)
                elif isinstance(raw_file, dict) and "deltaSingleAction" in raw_file:
                    add = raw_file["deltaSingleAction"].get("add")
                    if isinstance(add, dict) and add.get("path"):
                        raw_path = str(add["path"])
                        url = raw_path if raw_path.startswith(("http://", "https://")) else unquote(raw_path)
                        files.append({"url": url, "size": add.get("size")})
        return columns, files, version

    def preview_table(
        self, share: str, schema: str, table: str, limit: int = 100
    ) -> TablePreviewResponse:
        import pyarrow.parquet as pq

        columns, files, version = self._query_files(share, schema, table, limit_hint=limit)
        rows: list[dict[str, Any]] = []
        truncated = False

        with httpx.Client(timeout=self._timeout, follow_redirects=True) as client:
            for f in files:
                if len(rows) >= limit:
                    truncated = True
                    break
                url = f.get("url")
                if not url:
                    continue
                try:
                    resp = client.get(url)
                    resp.raise_for_status()
                except httpx.HTTPError as exc:
                    parsed = urlparse(url)
                    raise ShareClientError(
                        f"Failed to fetch shared Parquet file ({parsed.scheme}://{parsed.netloc}): {exc}",
                        status_code=502,
                    ) from exc
                pq_table = pq.read_table(io.BytesIO(resp.content))
                if not columns:
                    columns = [
                        TableColumn(name=field.name, type=str(field.type), nullable=field.nullable)
                        for field in pq_table.schema
                    ]
                remaining = limit - len(rows)
                if pq_table.num_rows > remaining:
                    pq_table = pq_table.slice(0, remaining)
                    truncated = True
                for row in pq_table.to_pylist():
                    rows.append({k: _json_safe(v) for k, v in row.items()})

        return TablePreviewResponse(
            share=share,
            schema=schema,
            table=table,
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            version=version,
        )

    def export_table_csv(
        self,
        share: str,
        schema: str,
        table: str,
        dest_path: Path,
        *,
        row_limit: int | None = None,
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> tuple[int, int, int]:
        import pyarrow.parquet as pq

        columns, files, _ = self._query_files(share, schema, table, limit_hint=row_limit)
        total_files = len(files)
        rows_written = 0
        files_processed = 0
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        col_names = [c.name for c in columns]

        if on_progress:
            on_progress(0, 0, total_files, 0)

        with dest_path.open("w", newline="", encoding="utf-8") as fh:
            writer: csv.writer | None = None
            if col_names:
                writer = csv.writer(fh)
                writer.writerow(col_names)

            with httpx.Client(timeout=120.0, follow_redirects=True) as client:
                for f in files:
                    if is_cancelled and is_cancelled():
                        raise InterruptedError("Download cancelled by user")
                    if row_limit is not None and rows_written >= row_limit:
                        break
                    url = f.get("url")
                    if not url:
                        files_processed += 1
                        continue
                    resp = client.get(url)
                    resp.raise_for_status()
                    pq_table = pq.read_table(io.BytesIO(resp.content))
                    if writer is None:
                        col_names = list(pq_table.column_names)
                        writer = csv.writer(fh)
                        writer.writerow(col_names)
                    if row_limit is not None:
                        remaining = row_limit - rows_written
                        if pq_table.num_rows > remaining:
                            pq_table = pq_table.slice(0, remaining)
                    for row in pq_table.to_pylist():
                        writer.writerow([_json_safe(row.get(c, "")) for c in col_names])
                        rows_written += 1
                    files_processed += 1
                    fh.flush()
                    if on_progress:
                        on_progress(rows_written, files_processed, total_files, dest_path.stat().st_size)

        bytes_written = dest_path.stat().st_size if dest_path.exists() else 0
        return rows_written, files_processed, bytes_written


class DemoDeltaSharingClient:
    """Built-in sample Delta Share for local exploration and testing."""

    _SHARES: dict[str, dict[str, dict[str, dict[str, Any]]]] = {
        "open_public_datasets": {
            "fema_disasters": {
                "disaster_declarations": {
                    "description": "Federal disaster declarations by state, county, and incident type.",
                    "columns": [
                        TableColumn(name="declaration_id", type="string", nullable=False),
                        TableColumn(name="state", type="string", nullable=False),
                        TableColumn(name="county", type="string", nullable=True),
                        TableColumn(name="incident_type", type="string", nullable=False),
                        TableColumn(name="declaration_date", type="date", nullable=False),
                        TableColumn(name="obligated_usd", type="double", nullable=True),
                    ],
                    "partition_columns": ["state"],
                    "version": 14,
                    "row_count": 1200,
                },
                "assistance_claims": {
                    "description": "Aggregated individual and public assistance claims by region.",
                    "columns": [
                        TableColumn(name="claim_id", type="string", nullable=False),
                        TableColumn(name="region", type="string", nullable=False),
                        TableColumn(name="program", type="string", nullable=False),
                        TableColumn(name="approved_amount", type="double", nullable=False),
                        TableColumn(name="updated_at", type="timestamp", nullable=False),
                    ],
                    "partition_columns": ["region"],
                    "version": 8,
                    "row_count": 850,
                },
            },
            "weather_telemetry": {
                "station_readings": {
                    "description": "Hourly NOAA weather station observations.",
                    "columns": [
                        TableColumn(name="station_id", type="string", nullable=False),
                        TableColumn(name="observed_at", type="timestamp", nullable=False),
                        TableColumn(name="temp_c", type="double", nullable=True),
                        TableColumn(name="wind_kph", type="double", nullable=True),
                        TableColumn(name="precip_mm", type="double", nullable=True),
                    ],
                    "partition_columns": [],
                    "version": 42,
                    "row_count": 1500,
                }
            },
        },
        "partner_analytics": {
            "supply_chain": {
                "shipment_events": {
                    "description": "Near real-time freight and warehouse milestone events.",
                    "columns": [
                        TableColumn(name="shipment_id", type="string", nullable=False),
                        TableColumn(name="carrier", type="string", nullable=False),
                        TableColumn(name="origin_hub", type="string", nullable=False),
                        TableColumn(name="destination_hub", type="string", nullable=False),
                        TableColumn(name="status", type="string", nullable=False),
                        TableColumn(name="event_ts", type="timestamp", nullable=False),
                    ],
                    "partition_columns": ["carrier"],
                    "version": 19,
                    "row_count": 900,
                }
            }
        },
    }

    def _get_spec(self, share: str, schema: str, table: str) -> dict[str, Any]:
        try:
            return self._SHARES[share][schema][table]
        except KeyError as exc:
            raise ShareClientError(f"Table {share}.{schema}.{table} not found", status_code=404) from exc

    def _generate_rows(self, table: str, count: int) -> list[dict[str, Any]]:
        states = ["TX", "FL", "CA", "LA", "NC", "NY", "WA", "CO"]
        counties = ["Harris", "Miami-Dade", "Los Angeles", "Orleans", "Wake", "Kings", "King", "Denver"]
        incidents = ["Hurricane", "Flood", "Severe Storm", "Wildfire", "Tornado"]
        base_date = date(2025, 1, 1)
        rows: list[dict[str, Any]] = []
        for i in range(count):
            if table == "disaster_declarations":
                rows.append(
                    {
                        "declaration_id": f"DR-{4700 + i}",
                        "state": states[i % len(states)],
                        "county": counties[i % len(counties)],
                        "incident_type": incidents[i % len(incidents)],
                        "declaration_date": (base_date + timedelta(days=i % 365)).isoformat(),
                        "obligated_usd": round(125_000.0 + (i * 1843.25) % 2_500_000, 2),
                    }
                )
            elif table == "assistance_claims":
                rows.append(
                    {
                        "claim_id": f"CLM-{100000 + i}",
                        "region": f"Region-{(i % 10) + 1}",
                        "program": ["IA", "PA", "HMGP"][i % 3],
                        "approved_amount": round(4200.0 + (i * 319.5) % 75_000, 2),
                        "updated_at": f"2026-12-0{(i % 7) + 1}T12:{i % 60:02d}:00Z",
                    }
                )
            elif table == "station_readings":
                rows.append(
                    {
                        "station_id": f"USW000{(1000 + (i % 50))}",
                        "observed_at": f"2026-12-0{(i % 7) + 1}T{i % 24:02d}:00:00Z",
                        "temp_c": round(8.5 + (i % 28) * 0.9, 1),
                        "wind_kph": round(4.0 + (i % 35) * 1.1, 1),
                        "precip_mm": round((i % 9) * 1.4, 1),
                    }
                )
            else:
                hubs = ["DFW", "ORD", "ATL", "LAX", "MEM", "EWR"]
                rows.append(
                    {
                        "shipment_id": f"SHP-{900000 + i}",
                        "carrier": ["FedEx", "UPS", "DHL", "JB Hunt"][i % 4],
                        "origin_hub": hubs[i % len(hubs)],
                        "destination_hub": hubs[(i + 2) % len(hubs)],
                        "status": ["IN_TRANSIT", "DELIVERED", "AT_HUB", "CUSTOMS"][i % 4],
                        "event_ts": f"2026-12-0{(i % 7) + 1}T{i % 24:02d}:{i % 60:02d}:00Z",
                    }
                )
        return rows

    def list_shares(self) -> list[ShareItem]:
        return [ShareItem(name=name, id=f"demo-{name}") for name in self._SHARES]

    def list_schemas(self, share: str) -> list[SchemaItem]:
        if share not in self._SHARES:
            raise ShareClientError(f"Share '{share}' not found", status_code=404)
        return [SchemaItem(name=s, share=share) for s in self._SHARES[share]]

    def list_tables(self, share: str, schema: str) -> list[TableItem]:
        try:
            tables = self._SHARES[share][schema]
        except KeyError as exc:
            raise ShareClientError(f"Schema '{share}.{schema}' not found", status_code=404) from exc
        return [
            TableItem(name=t, schema=schema, share=share, id=f"demo-{share}-{schema}-{t}")
            for t in tables
        ]

    def get_table_metadata(self, share: str, schema: str, table: str) -> TableMetadata:
        spec = self._get_spec(share, schema, table)
        return TableMetadata(
            share=share,
            schema=schema,
            name=table,
            id=f"demo-{share}-{schema}-{table}",
            format="parquet",
            columns=spec["columns"],
            partition_columns=spec["partition_columns"],
            version=spec["version"],
            size_bytes=spec["row_count"] * 180,
            num_files=4,
            description=spec["description"],
        )

    def preview_table(
        self, share: str, schema: str, table: str, limit: int = 100
    ) -> TablePreviewResponse:
        spec = self._get_spec(share, schema, table)
        total = spec["row_count"]
        take = min(limit, total)
        rows = self._generate_rows(table, take)
        return TablePreviewResponse(
            share=share,
            schema=schema,
            table=table,
            columns=spec["columns"],
            rows=rows,
            row_count=len(rows),
            truncated=total > take,
            version=spec["version"],
        )

    def export_table_csv(
        self,
        share: str,
        schema: str,
        table: str,
        dest_path: Path,
        *,
        row_limit: int | None = None,
        on_progress: ProgressCallback | None = None,
        is_cancelled: CancelCheck | None = None,
    ) -> tuple[int, int, int]:
        spec = self._get_spec(share, schema, table)
        total = min(spec["row_count"], row_limit) if row_limit is not None else spec["row_count"]
        cols = [c.name for c in spec["columns"]]
        rows = self._generate_rows(table, total)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        total_files = 4
        chunk_size = max(1, (total + total_files - 1) // total_files)
        rows_written = 0
        files_processed = 0

        if on_progress:
            on_progress(0, 0, total_files, 0)

        with dest_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.writer(fh)
            writer.writerow(cols)
            for idx in range(0, total, chunk_size):
                if is_cancelled and is_cancelled():
                    raise InterruptedError("Download cancelled by user")
                time.sleep(0.15)
                for row in rows[idx : idx + chunk_size]:
                    writer.writerow([row.get(c, "") for c in cols])
                    rows_written += 1
                files_processed = min(total_files, files_processed + 1)
                fh.flush()
                if on_progress:
                    on_progress(rows_written, files_processed, total_files, dest_path.stat().st_size)

        return rows_written, files_processed, dest_path.stat().st_size
