from __future__ import annotations

import time
from dataclasses import dataclass
from pathlib import Path

import aiosqlite


@dataclass(slots=True)
class UserProfile:
    user_id: int
    username: str | None
    full_name: str
    language: str
    account_username: str | None
    phone: str | None
    is_registered: bool
    registered_at: int | None
    created_at: int
    last_seen_at: int


@dataclass(slots=True)
class MediaRuntimeSettings:
    media_enabled: bool
    max_audio_duration: int


@dataclass(slots=True)
class MovieRuntimeSettings:
    movies_enabled: bool
    movie_provider: str
    trailers_enabled: bool
    results_limit: int


def _row_to_user(row: aiosqlite.Row) -> UserProfile:
    keys = row.keys()
    return UserProfile(
        user_id=int(row["user_id"]),
        username=row["username"],
        full_name=str(row["full_name"]),
        language=str(row["language"]) if "language" in keys and row["language"] else "ru",
        account_username=row["account_username"] if "account_username" in keys else None,
        phone=row["phone"] if "phone" in keys else None,
        is_registered=bool(row["is_registered"]) if "is_registered" in keys else False,
        registered_at=int(row["registered_at"]) if "registered_at" in keys and row["registered_at"] is not None else None,
        created_at=int(row["created_at"]),
        last_seen_at=int(row["last_seen_at"]),
    )


class Database:
    """Async SQLite repository for user profiles, language preferences, and runtime module settings."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._conn: aiosqlite.Connection | None = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("Database is not initialized. Call connect() first.")
        return self._conn

    async def connect(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self.path)
        self._conn.row_factory = aiosqlite.Row
        await self._conn.execute("PRAGMA journal_mode=WAL;")
        await self._conn.execute("PRAGMA synchronous=NORMAL;")
        await self._conn.execute("PRAGMA foreign_keys=ON;")
        await self._create_schema()
        await self._migrate_schema()
        await self._seed_defaults()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    async def _create_schema(self) -> None:
        await self.conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                user_id INTEGER PRIMARY KEY,
                username TEXT,
                full_name TEXT NOT NULL,
                language TEXT NOT NULL DEFAULT 'ru',
                account_username TEXT,
                phone TEXT,
                is_registered INTEGER NOT NULL DEFAULT 0,
                registered_at INTEGER,
                created_at INTEGER NOT NULL,
                last_seen_at INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            );
            """
        )
        await self.conn.commit()

    async def _migrate_schema(self) -> None:
        async with self.conn.execute("PRAGMA table_info(users)") as cursor:
            user_rows = await cursor.fetchall()
        existing_users = {str(r["name"]) for r in user_rows}
        user_migrations = {
            "language": "ALTER TABLE users ADD COLUMN language TEXT NOT NULL DEFAULT 'ru'",
            "account_username": "ALTER TABLE users ADD COLUMN account_username TEXT",
            "phone": "ALTER TABLE users ADD COLUMN phone TEXT",
            "is_registered": "ALTER TABLE users ADD COLUMN is_registered INTEGER NOT NULL DEFAULT 0",
            "registered_at": "ALTER TABLE users ADD COLUMN registered_at INTEGER",
        }
        for col, ddl in user_migrations.items():
            if col not in existing_users:
                await self.conn.execute(ddl)
        await self.conn.commit()

    async def _seed_defaults(self) -> None:
        defaults = {
            "media_enabled": "1",
            "movies_enabled": "1",
            "movie_provider": "auto",
            "movies_trailers_enabled": "1",
            "movies_results_limit": "6",
        }
        for key, value in defaults.items():
            await self.conn.execute(
                "INSERT OR IGNORE INTO settings(key, value) VALUES (?, ?)",
                (key, value),
            )
        await self.conn.commit()

    async def upsert_user(self, user_id: int, username: str | None, full_name: str) -> None:
        now = int(time.time())
        await self.conn.execute(
            """
            INSERT INTO users(user_id, username, full_name, created_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = excluded.username,
                full_name = excluded.full_name,
                last_seen_at = excluded.last_seen_at
            """,
            (user_id, username, full_name, now, now),
        )
        await self.conn.commit()

    async def get_user_profile(self, user_id: int) -> UserProfile | None:
        async with self.conn.execute("SELECT * FROM users WHERE user_id = ?", (user_id,)) as cursor:
            row = await cursor.fetchone()
        return _row_to_user(row) if row else None

    async def get_user_language(self, user_id: int, default: str = "ru") -> str:
        async with self.conn.execute("SELECT language FROM users WHERE user_id = ?", (user_id,)) as cursor:
            row = await cursor.fetchone()
        if row and row["language"]:
            lang = str(row["language"]).lower()
            if lang in {"ru", "uz", "en"}:
                return lang
        return default

    async def set_user_language(
        self,
        user_id: int,
        language: str,
        *,
        username: str | None = None,
        full_name: str = "User",
    ) -> None:
        lang = language.lower() if language.lower() in {"ru", "uz", "en"} else "ru"
        now = int(time.time())
        await self.conn.execute(
            """
            INSERT INTO users(user_id, username, full_name, language, created_at, last_seen_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                language = excluded.language,
                last_seen_at = excluded.last_seen_at
            """,
            (user_id, username, full_name, lang, now, now),
        )
        await self.conn.commit()

    async def register_user_account(
        self,
        *,
        user_id: int,
        username: str | None,
        full_name: str,
        account_username: str | None = None,
        phone: str | None = None,
    ) -> UserProfile:
        now = int(time.time())
        await self.conn.execute(
            """
            INSERT INTO users(
                user_id, username, full_name, account_username, phone,
                is_registered, registered_at, created_at, last_seen_at
            )
            VALUES (?, ?, ?, ?, ?, 1, ?, ?, ?)
            ON CONFLICT(user_id) DO UPDATE SET
                username = COALESCE(excluded.username, users.username),
                full_name = excluded.full_name,
                account_username = COALESCE(excluded.account_username, users.account_username),
                phone = COALESCE(excluded.phone, users.phone),
                is_registered = 1,
                registered_at = COALESCE(users.registered_at, excluded.registered_at),
                last_seen_at = excluded.last_seen_at
            """,
            (user_id, username, full_name, account_username, phone, now, now, now),
        )
        await self.conn.commit()
        profile = await self.get_user_profile(user_id)
        assert profile is not None
        return profile

    async def get_media_settings(self, default_max_audio_duration: int = 900) -> MediaRuntimeSettings:
        async with self.conn.execute("SELECT key, value FROM settings") as cursor:
            rows = await cursor.fetchall()
        raw = {str(r["key"]): str(r["value"]) for r in rows}
        raw_dur = raw.get("media_max_audio_duration", "")
        try:
            max_dur = max(30, int(raw_dur)) if raw_dur else default_max_audio_duration
        except ValueError:
            max_dur = default_max_audio_duration
        return MediaRuntimeSettings(
            media_enabled=raw.get("media_enabled", "1") == "1",
            max_audio_duration=max_dur,
        )

    async def get_movie_settings(self) -> MovieRuntimeSettings:
        async with self.conn.execute("SELECT key, value FROM settings") as cursor:
            rows = await cursor.fetchall()
        raw = {str(r["key"]): str(r["value"]) for r in rows}
        provider = raw.get("movie_provider", "auto").strip().lower()
        if provider not in {"auto", "kinopoisk", "tmdb", "omdb", "imdb"}:
            provider = "auto"
        try:
            limit = min(10, max(1, int(raw.get("movies_results_limit", "6"))))
        except ValueError:
            limit = 6
        return MovieRuntimeSettings(
            movies_enabled=raw.get("movies_enabled", "1") == "1",
            movie_provider=provider,
            trailers_enabled=raw.get("movies_trailers_enabled", "1") == "1",
            results_limit=limit,
        )

    async def get_user_count(self) -> int:
        async with self.conn.execute("SELECT COUNT(*) AS cnt FROM users") as cursor:
            row = await cursor.fetchone()
        return int(row["cnt"]) if row else 0

    async def get_registered_user_count(self) -> int:
        async with self.conn.execute("SELECT COUNT(*) AS cnt FROM users WHERE is_registered = 1") as cursor:
            row = await cursor.fetchone()
        return int(row["cnt"]) if row else 0

    async def get_active_users_since(self, since_ts: int) -> int:
        async with self.conn.execute(
            "SELECT COUNT(*) AS cnt FROM users WHERE last_seen_at >= ?",
            (since_ts,),
        ) as cursor:
            row = await cursor.fetchone()
        return int(row["cnt"]) if row else 0

    async def get_language_stats(self) -> dict[str, int]:
        async with self.conn.execute("SELECT language, COUNT(*) AS cnt FROM users GROUP BY language") as cursor:
            rows = await cursor.fetchall()
        return {str(r["language"] or "ru"): int(r["cnt"]) for r in rows}

    async def set_setting(self, key: str, value: str) -> None:
        await self.conn.execute(
            """
            INSERT INTO settings(key, value) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
        await self.conn.commit()
