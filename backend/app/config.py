from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class AppConfig:
    """Runtime configuration for the Open Sharing App."""

    data_dir: Path
    downloads_dir: Path
    db_path: Path
    static_dir: Path
    default_profile_path: str | None
    default_endpoint: str | None
    default_bearer_token: str | None
    preview_default_limit: int = 100
    preview_max_limit: int = 500
    max_concurrent_downloads: int = 3

    @classmethod
    def from_env(cls) -> AppConfig:
        repo_root = Path(__file__).resolve().parents[2]
        data_dir = Path(os.environ.get("DATA_DIR", str(repo_root / "data"))).resolve()
        downloads_dir = data_dir / "downloads"
        db_path = data_dir / "open_sharing.db"
        static_dir = Path(
            os.environ.get("STATIC_DIR", str(repo_root / "frontend" / "dist"))
        ).resolve()
        return cls(
            data_dir=data_dir,
            downloads_dir=downloads_dir,
            db_path=db_path,
            static_dir=static_dir,
            default_profile_path=os.environ.get("DELTA_SHARING_PROFILE_PATH") or None,
            default_endpoint=os.environ.get("DELTA_SHARING_ENDPOINT") or None,
            default_bearer_token=os.environ.get("DELTA_SHARING_BEARER_TOKEN") or None,
        )
