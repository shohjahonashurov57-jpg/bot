from __future__ import annotations

import asyncio
import contextlib
import logging
import sys
from typing import Any

from aiogram import Bot, Dispatcher, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    BotCommand,
    BotCommandScopeChat,
    BotCommandScopeDefault,
    ErrorEvent,
    Update,
)
from pydantic import ValidationError

from bot.config import Settings
from bot.database import Database
from bot.handlers import (
    admin,
    admin_media,
    admin_movies,
    inline,
    media_callbacks,
    media_links,
    media_upload,
    movies,
    music_search,
    profile,
    user,
)
from bot.i18n import get_locale
from bot.media_utils import cleanup_expired_files, clear_directory, ensure_dirs, resolve_ffmpeg_binaries
from bot.middlewares import ActiveTaskMiddleware
from bot.services import (
    CoverArtService,
    DownloaderService,
    LyricsService,
    MediaCacheService,
    MovieService,
    RecognizerService,
)

logger = logging.getLogger(__name__)


def _setup_logging(level_name: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level_name.upper(), logging.INFO),
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
        stream=sys.stdout,
        force=True,
    )


def _extract_user_id_from_update(update: Update) -> int | None:
    if update.message and update.message.from_user:
        return update.message.from_user.id
    if update.callback_query and update.callback_query.from_user:
        return update.callback_query.from_user.id
    if update.inline_query and update.inline_query.from_user:
        return update.inline_query.from_user.id
    return None


def create_bot(settings: Settings) -> Bot:
    """Create Bot instance with optional Local Bot API Server and proxy."""
    session_kwargs: dict[str, Any] = {}
    if settings.local_api_url:
        session_kwargs["api"] = TelegramAPIServer.from_base(settings.local_api_url)
        logger.info("Using Local Bot API server: %s", settings.local_api_url)
    if settings.bot_proxy_url:
        session_kwargs["proxy"] = settings.bot_proxy_url
        logger.info("Using Telegram Bot API proxy")

    session = AiohttpSession(**session_kwargs)
    return Bot(
        token=settings.bot_token,
        session=session,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )


def _set_throttle_middleware(
    router: Router,
    middleware: ActiveTaskMiddleware,
    *,
    messages: bool = False,
    callbacks: bool = False,
) -> None:
    if messages:
        for existing in list(router.message.middleware):
            if isinstance(existing, ActiveTaskMiddleware):
                router.message.middleware.unregister(existing)
        router.message.middleware(middleware)
    if callbacks:
        for existing in list(router.callback_query.middleware):
            if isinstance(existing, ActiveTaskMiddleware):
                router.callback_query.middleware.unregister(existing)
        router.callback_query.middleware(middleware)


def create_dispatcher(
    *,
    settings: Settings,
    db: Database,
    downloader: DownloaderService,
    recognizer: RecognizerService,
    lyrics_service: LyricsService,
    movie_service: MovieService,
    media_cache: MediaCacheService,
    cover_service: CoverArtService | None = None,
) -> Dispatcher:
    """Assemble unified media Dispatcher with isolated routers and conflict-free middlewares."""
    dp = Dispatcher(storage=MemoryStorage())
    dp["settings"] = settings
    dp["db"] = db
    dp["downloader"] = downloader
    dp["recognizer"] = recognizer
    dp["lyrics_service"] = lyrics_service
    dp["movie_service"] = movie_service
    dp["media_cache"] = media_cache
    dp["cover_service"] = cover_service or CoverArtService(proxy_url=settings.effective_proxy_url)

    # Throttle heavy media/movie operations per user without blocking Profile/Admin/Inline typing.
    throttle_mw = ActiveTaskMiddleware(default_lang=settings.default_lang)
    _set_throttle_middleware(inline.router, throttle_mw, messages=True)
    _set_throttle_middleware(media_links.router, throttle_mw, messages=True)
    _set_throttle_middleware(media_upload.router, throttle_mw, messages=True)
    _set_throttle_middleware(music_search.router, throttle_mw, messages=True)
    _set_throttle_middleware(media_callbacks.router, throttle_mw, callbacks=True)
    _set_throttle_middleware(movies.router, throttle_mw, messages=True, callbacks=True)

    # Strict router order prevents FSM inputs or menu buttons from colliding with search/links
    dp.include_router(admin.router)
    dp.include_router(admin_media.router)
    dp.include_router(admin_movies.router)
    dp.include_router(profile.router)
    dp.include_router(user.router)
    dp.include_router(inline.router)
    dp.include_router(movies.router)
    dp.include_router(media_links.router)
    dp.include_router(media_upload.router)
    dp.include_router(media_callbacks.router)
    dp.include_router(music_search.router)

    @dp.errors()
    async def global_error_handler(event: ErrorEvent) -> bool:
        user_id = _extract_user_id_from_update(event.update)
        logger.exception(
            "Unhandled error while processing update_id=%s user_id=%s",
            event.update.update_id,
            user_id,
            exc_info=event.exception,
        )
        lang = settings.default_lang
        if user_id is not None:
            with contextlib.suppress(Exception):
                lang = await db.get_user_language(user_id, default=settings.default_lang)
        loc = get_locale(lang)
        with contextlib.suppress(TelegramBadRequest, TelegramForbiddenError, Exception):
            if event.update.callback_query:
                await event.update.callback_query.answer(loc.error_unexpected, show_alert=True)
            elif event.update.message:
                await event.update.message.answer(loc.error_unexpected)
        return True

    return dp


async def _configure_bot_commands(bot: Bot, settings: Settings) -> None:
    """Register localized BotCommand menus for users and scoped admin menus."""
    ru_commands = [
        BotCommand(command="start", description="Главное меню"),
        BotCommand(command="music", description="Видео, Shazam и музыка"),
        BotCommand(command="movies", description="Поиск фильмов (КП / IMDb)"),
        BotCommand(command="profile", description="Мой аккаунт / регистрация"),
        BotCommand(command="lang", description="Выбор языка / Language"),
        BotCommand(command="help", description="Справка"),
    ]
    uz_commands = [
        BotCommand(command="start", description="Bosh menyu"),
        BotCommand(command="music", description="Video, Shazam va musiqa"),
        BotCommand(command="movies", description="Filmlar qidiruvi (KP / IMDb)"),
        BotCommand(command="profile", description="Mening akkauntim"),
        BotCommand(command="lang", description="Tilni tanlash"),
        BotCommand(command="help", description="Yordam"),
    ]
    en_commands = [
        BotCommand(command="start", description="Main menu"),
        BotCommand(command="music", description="Video, Shazam & music"),
        BotCommand(command="movies", description="Movie search (KP / IMDb)"),
        BotCommand(command="profile", description="My account"),
        BotCommand(command="lang", description="Language"),
        BotCommand(command="help", description="Help"),
    ]

    with contextlib.suppress(Exception):
        await bot.set_my_commands(ru_commands, scope=BotCommandScopeDefault())
        await bot.set_my_commands(ru_commands, scope=BotCommandScopeDefault(), language_code="ru")
        await bot.set_my_commands(uz_commands, scope=BotCommandScopeDefault(), language_code="uz")
        await bot.set_my_commands(en_commands, scope=BotCommandScopeDefault(), language_code="en")

    admin_commands = ru_commands + [
        BotCommand(command="admin", description="Центр управления (админ)"),
        BotCommand(command="admin_media", description="Админка: Музыка и Видео"),
        BotCommand(command="admin_movies", description="Админка: Фильмы"),
    ]
    for admin_id in settings.admin_ids:
        with contextlib.suppress(Exception):
            await bot.set_my_commands(admin_commands, scope=BotCommandScopeChat(chat_id=admin_id))


async def _background_cleanup_loop(
    settings: Settings,
    media_cache: MediaCacheService,
    stop_event: asyncio.Event,
) -> None:
    """Periodically clean expired temp files and SQLite callback entries."""
    logger.info(
        "Started temp cleanup loop (dir=%s, ttl=%ss, interval=%ss)",
        settings.temp_dir,
        settings.cache_ttl_seconds,
        settings.cleanup_interval_seconds,
    )
    while not stop_event.is_set():
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=settings.cleanup_interval_seconds)
            break
        except asyncio.TimeoutError:
            pass

        try:
            removed_files = await cleanup_expired_files(settings.temp_dir, settings.cache_ttl_seconds)
            purged_keys = await media_cache.purge_expired()
            if removed_files or purged_keys:
                logger.info(
                    "Cleanup removed %d expired file(s) and %d callback key(s)",
                    removed_files,
                    purged_keys,
                )
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Unexpected error in background cleanup loop")


async def run_bot() -> None:
    _setup_logging()
    try:
        settings = Settings()
    except ValidationError as exc:
        logger.error("Ошибка конфигурации .env:\n%s", exc)
        print(
            "\n[!] Не удалось загрузить настройки из файла .env.\n"
            "Скопируйте .env.example в .env и заполните BOT_TOKEN.\n"
            f"\nДетали:\n{exc}\n",
            file=sys.stderr,
        )
        raise SystemExit(1) from exc

    _setup_logging(settings.log_level)

    ffmpeg_bin, ffprobe_bin = resolve_ffmpeg_binaries()
    logger.info("Media binaries ready: ffmpeg=%s ffprobe=%s", ffmpeg_bin, ffprobe_bin)

    removed_on_start = clear_directory(settings.temp_dir)
    ensure_dirs(
        settings.temp_dir,
        settings.snippet_cache_dir,
        settings.db_path.parent,
        settings.media_cache_db_path.parent,
    )
    if removed_on_start:
        logger.info("Cleared %d leftover temp item(s) at startup", removed_on_start)

    db = Database(settings.db_path)
    await db.connect()

    media_cache = MediaCacheService(
        settings.media_cache_db_path,
        callback_ttl_seconds=settings.callback_ttl_seconds,
    )
    await media_cache.init()

    bot = create_bot(settings)
    downloader = DownloaderService(settings)
    media_cfg = await db.get_media_settings(settings.max_audio_duration)
    downloader.set_max_audio_duration(media_cfg.max_audio_duration)
    recognizer = RecognizerService(proxy_url=settings.effective_proxy_url)
    lyrics_service = LyricsService(proxy_url=settings.effective_proxy_url)
    movie_service = MovieService(settings)
    cover_service = CoverArtService(proxy_url=settings.effective_proxy_url)

    dp = create_dispatcher(
        settings=settings,
        db=db,
        downloader=downloader,
        recognizer=recognizer,
        lyrics_service=lyrics_service,
        movie_service=movie_service,
        media_cache=media_cache,
        cover_service=cover_service,
    )

    await _configure_bot_commands(bot, settings)
    with contextlib.suppress(Exception):
        await bot.delete_webhook(drop_pending_updates=False)

    stop_event = asyncio.Event()
    cleanup_task = asyncio.create_task(
        _background_cleanup_loop(settings, media_cache, stop_event),
        name="temp_cleanup_loop",
    )

    logger.info(
        "Media bot started! MovieProvider=%s | UploadLimit=%dMB | Admins=%s",
        movie_service.active_provider_name,
        settings.max_upload_bytes // (1024 * 1024),
        settings.admin_ids,
    )

    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        logger.info("Shutting down bot...")
        stop_event.set()
        cleanup_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await cleanup_task
        await bot.session.close()
        await media_cache.close()
        await db.close()
        logger.info("Shutdown complete.")


def main() -> None:
    try:
        asyncio.run(run_bot())
    except KeyboardInterrupt:
        pass
