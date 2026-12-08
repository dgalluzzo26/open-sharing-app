from __future__ import annotations

import time
from pathlib import Path

from fastapi.testclient import TestClient

from backend.app.config import AppConfig
from backend.app.main import create_app


def _make_client(tmp_path: Path) -> TestClient:
    cfg = AppConfig(
        data_dir=tmp_path,
        downloads_dir=tmp_path / "downloads",
        db_path=tmp_path / "open_sharing.db",
        static_dir=tmp_path / "no_static",
        default_profile_path=None,
        default_endpoint=None,
        default_bearer_token=None,
    )
    return TestClient(create_app(cfg))


def test_demo_explore_preview_and_download_queue_rules(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        assert client.get("/api/connection").json()["connected"] is False

        # Connect demo share
        conn = client.post("/api/connection/demo")
        assert conn.status_code == 200
        assert conn.json()["connected"] is True

        # Explore shares -> schemas -> tables
        shares = client.get("/api/shares").json()
        assert len(shares) >= 1
        share = shares[0]["name"]

        schemas = client.get(f"/api/shares/{share}/schemas").json()
        assert len(schemas) >= 1
        schema = schemas[0]["name"]

        tables = client.get(f"/api/shares/{share}/schemas/{schema}/tables").json()
        assert len(tables) >= 1
        table = tables[0]["name"]

        # Metadata & preview
        meta = client.get(f"/api/shares/{share}/schemas/{schema}/tables/{table}/metadata").json()
        assert len(meta["columns"]) > 0

        preview = client.get(
            f"/api/shares/{share}/schemas/{schema}/tables/{table}/preview", params={"limit": 10}
        ).json()
        assert preview["rowCount"] == 10
        assert len(preview["rows"]) == 10

        # Enqueue first download
        dl1 = client.post(
            "/api/downloads",
            json={"share": share, "schema": schema, "table": table, "rowLimit": 50},
        )
        assert dl1.status_code == 202
        job1_id = dl1.json()["id"]

        # Duplicate active download for SAME table must be blocked (409)
        dl_dup = client.post(
            "/api/downloads",
            json={"share": share, "schema": schema, "table": table, "rowLimit": 50},
        )
        assert dl_dup.status_code == 409
        assert dl_dup.json()["activeJobId"] == job1_id

        # Wait for job 1 to finish
        for _ in range(40):
            st = client.get(f"/api/downloads/{job1_id}").json()
            if st["status"] == "completed":
                break
            time.sleep(0.1)
        assert st["status"] == "completed"
        assert st["rowsWritten"] == 50
        assert st["hasFile"] is True

        # Download the CSV file
        csv_resp = client.get(f"/api/downloads/{job1_id}/file")
        assert csv_resp.status_code == 200
        lines = csv_resp.text.strip().splitlines()
        assert len(lines) == 51  # header + 50 rows

        # Once completed, downloading the SAME table again MUST be allowed (data can be updated)
        dl2 = client.post(
            "/api/downloads",
            json={"share": share, "schema": schema, "table": table, "rowLimit": 25},
        )
        assert dl2.status_code == 202
        assert dl2.json()["id"] != job1_id


def test_upload_invalid_config_share_rejected(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        resp = client.post(
            "/api/connection/upload",
            json={"fileName": "bad.share", "content": "not-json"},
        )
        assert resp.status_code == 422
