"""Настройки из переменных окружения (.env). Секретов в коде нет."""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_env(path: Path) -> None:
    """Минимальный .env: KEY=VALUE. Уже заданные переменные окружения важнее файла."""
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip().strip("\"'"))


_load_env(ROOT.parent / ".env")


def _env(name: str, default: str = ""):
    return field(default_factory=lambda: os.getenv(name, default))


@dataclass(frozen=True)
class Settings:
    data_dir: Path = ROOT / "data"
    static_dir: Path = field(default_factory=lambda: Path(os.getenv("STATIC_DIR", ROOT.parent / "frontend" / "dist")))
    database_path: str = _env("DATABASE_PATH", str(ROOT / "damai.sqlite3"))
    cors_origins: str = _env("CORS_ORIGINS", "http://localhost:5173")
    rate_limit: int = field(default_factory=lambda: int(os.getenv("RATE_LIMIT_PER_MINUTE", "60")))
    ai_provider: str = _env("AI_PROVIDER", "rules")                # rules | llm (фаза 2)
    whatsapp_enabled: str = _env("WHATSAPP_ENABLED", "0")
    whatsapp_verify_token: str = _env("WHATSAPP_VERIFY_TOKEN")
    whatsapp_access_token: str = _env("WHATSAPP_ACCESS_TOKEN")
    whatsapp_phone_number_id: str = _env("WHATSAPP_PHONE_NUMBER_ID")
    whatsapp_app_secret: str = _env("WHATSAPP_APP_SECRET")
    whatsapp_api_version: str = _env("WHATSAPP_API_VERSION", "v23.0")
