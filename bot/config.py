from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Annotated, Any
from urllib.parse import urlparse

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

logger = logging.getLogger(__name__)

PROJECT_DIR = Path(__file__).resolve().parent.parent
VALID_LOG_LEVELS = {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}
STANDARD_MAX_UPLOAD_BYTES = 50 * 1024 * 1024  # 50 MiB Telegram Bot API limit
STANDARD_MAX_GETFILE_BYTES = 20 * 1024 * 1024  # 20 MiB Telegram Bot API getFile limit
LOCAL_API_MAX_BYTES = 2000 * 1024 * 1024  # 2000 MiB Local Bot API Server limit


class Settings(BaseSettings):
    """Application settings loaded from environment variables / ``.env``."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Telegram Bot
    bot_token: str = Field(..., min_length=10)
    admin_ids: Annotated[list[int], NoDecode] = Field(default_factory=list)
    support_contact: str = ""
    local_api_url: str = ""
    bot_proxy_url: str = ""
    default_lang: str = "ru"
    log_level: str = "INFO"

    # Media Downloader, Shazam & Music Search
    proxy_url: str = ""
    instagram_cookies: str = ""
    youtube_cookies: str = ""
    tiktok_cookies: str = ""
    max_concurrent_downloads: int = Field(default=3, ge=1, le=20)
    download_timeout: int = Field(default=120, ge=10, le=600)
    ffmpeg_timeout: int = Field(default=60, ge=5, le=300)
    max_audio_duration: int = Field(default=900, ge=30, le=7200)
    snippet_duration: int = Field(default=20, ge=5, le=45)
    cache_ttl_seconds: int = Field(default=3600, ge=60)
    callback_ttl_seconds: int = Field(default=86400, ge=60)
    cleanup_interval_seconds: int = Field(default=600, ge=30)
    temp_dir: Path = Path("temp")
    db_path: Path = Path("data/bot.db")
    media_cache_db_path: Path = Path("data/media_cache.db")

    # Movie Search (Kinopoisk / TMDB / OMDb)
    kinopoisk_api_key: str = ""
    tmdb_api_key: str = ""
    omdb_api_key: str = ""

    @field_validator("admin_ids", mode="before")
    @classmethod
    def _parse_admin_ids(cls, value: Any) -> list[int]:
        if value is None or value == "":
            return []
        if isinstance(value, int):
            return [value]
        if isinstance(value, list):
            return [int(item) for item in value]
        if isinstance(value, str):
            raw = value.strip()
            if raw.startswith("["):
                return [int(item) for item in json.loads(raw)]
            parts = [part.strip() for part in raw.replace(";", ",").split(",") if part.strip()]
            return [int(part) for part in parts]
        raise ValueError("ADMIN_IDS must be a comma-separated list of integer Telegram IDs")

    @field_validator("local_api_url", "bot_proxy_url", "proxy_url", mode="before")
    @classmethod
    def _normalize_optional_url(cls, value: Any) -> str:
        if value is None:
            return ""
        raw = str(value).strip()
        if not raw:
            return ""
        parsed = urlparse(raw)
        if parsed.scheme not in {"http", "https", "socks4", "socks5", "socks5h"} or not parsed.netloc:
            raise ValueError(f"Invalid URL format: {raw!r}")
        return raw.rstrip("/")

    @field_validator("log_level", mode="before")
    @classmethod
    def _validate_log_level(cls, value: Any) -> str:
        lvl = str(value or "INFO").strip().upper() or "INFO"
        if lvl not in VALID_LOG_LEVELS:
            raise ValueError(f"LOG_LEVEL must be one of {sorted(VALID_LOG_LEVELS)}, got {lvl!r}")
        return lvl

    @field_validator("default_lang", mode="before")
    @classmethod
    def _normalize_lang(cls, value: Any) -> str:
        lang = str(value or "ru").strip().lower()
        return lang if lang in {"ru", "uz", "en"} else "ru"

    @property
    def is_local_api(self) -> bool:
        return bool(self.local_api_url.strip())

    @property
    def max_upload_bytes(self) -> int:
        return LOCAL_API_MAX_BYTES if self.is_local_api else STANDARD_MAX_UPLOAD_BYTES

    @property
    def max_getfile_bytes(self) -> int:
        return LOCAL_API_MAX_BYTES if self.is_local_api else STANDARD_MAX_GETFILE_BYTES

    @property
    def yt_dlp_target_size_mb(self) -> int:
        return 1900 if self.is_local_api else 45

    @property
    def snippet_cache_dir(self) -> Path:
        return self.temp_dir / "cache"

    @property
    def effective_proxy_url(self) -> str | None:
        val = self.proxy_url.strip()
        return val or None

    @property
    def env_file_path(self) -> Path:
        return PROJECT_DIR / ".env"

    @property
    def env_example_path(self) -> Path:
        return PROJECT_DIR / ".env.example"

    def resolve_cookie_file(self, platform: str | None) -> Path | None:
        raw_map = {
            "instagram": self.instagram_cookies,
            "youtube": self.youtube_cookies,
            "tiktok": self.tiktok_cookies,
        }
        raw = raw_map.get(platform or "", "").strip()
        if not raw:
            return None
        path = Path(raw).expanduser()
        if not path.is_absolute():
            rel_candidate = PROJECT_DIR / path
            if rel_candidate.is_file():
                return rel_candidate
        if not path.is_file():
            logger.warning("Cookie file for %s not found: %s", platform, path)
            return None
        return path
