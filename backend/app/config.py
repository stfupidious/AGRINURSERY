"""Environment-backed settings. No Wi-Fi secrets are read or logged here."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from dotenv import load_dotenv


ROOT = Path(__file__).resolve().parents[1]
from agrinursery_ml.config import DATASET_PATH

load_dotenv(ROOT / ".env")


def _configured_path(name: str, default: Path) -> Path:
    value = os.getenv(name)
    path = Path(value) if value else default
    return path if path.is_absolute() else (ROOT / path).resolve()


@dataclass(frozen=True)
class Settings:
    host: str = os.getenv("SERVER_HOST", "0.0.0.0")
    port: int = int(os.getenv("SERVER_PORT", "8000"))
    public_url: str = os.getenv("SERVER_PUBLIC_URL", "http://192.168.51.150:8000")
    frontend_origins: tuple[str, ...] = tuple(
        value.strip() for value in os.getenv(
            "FRONTEND_ORIGINS",
            "http://192.168.51.150:5173,http://localhost:5173,http://127.0.0.1:5173",
        ).split(",") if value.strip()
    )
    frontend_origin_regex: str = os.getenv(
        "FRONTEND_ORIGIN_REGEX",
        r"^https?://(?:localhost|127\.0\.0\.1|10(?:\.\d{1,3}){3}|192\.168(?:\.\d{1,3}){2}|172\.(?:1[6-9]|2\d|3[01])(?:\.\d{1,3}){2}):51(?:7[3-9]|[89]\d)$",
    )
    database_path: Path = _configured_path("DATABASE_PATH", ROOT / "data" / "agrinursery.db")
    data_manager_token: str = os.getenv("DATA_MANAGER_TOKEN", "")
    ai_enabled: bool = os.getenv("AI_ENABLED", "false").strip().casefold() == "true"
    data_source_timezone: str = os.getenv("DATA_SOURCE_TIMEZONE", "Asia/Manila")
    device_id: str = os.getenv("DEVICE_ID", "AGRINURSERY_ESP32_01")
    device_online_timeout_seconds: int = int(os.getenv("DEVICE_ONLINE_TIMEOUT_SECONDS", "90"))
    default_monitoring_area: str = os.getenv("DEFAULT_MONITORING_AREA", "Main Nursery")


settings = Settings()
