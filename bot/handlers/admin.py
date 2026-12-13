from __future__ import annotations

import logging
import time

from aiogram import F, Router
from aiogram.filters import BaseFilter, Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, InlineKeyboardMarkup, Message, TelegramObject

from bot.config import Settings
from bot.database import Database
from bot.i18n import BTN_ADMIN
from bot.keyboards.admin_kb import admin_hub_kb
from bot.services.media_cache import MediaCacheService
from bot.services.movie_service import MovieService

logger = logging.getLogger(__name__)


class IsAdminFilter(BaseFilter):
    """Allow access only to Telegram user IDs configured in ADMIN_IDS."""

    async def __call__(self, event: TelegramObject, settings: Settings) -> bool:
        user = getattr(event, "from_user", None)
        return user is not None and user.id in settings.admin_ids


router = Router(name="admin")
router.message.filter(IsAdminFilter())
router.callback_query.filter(IsAdminFilter())


async def _render_admin_hub(
    db: Database,
    settings: Settings,
    media_cache: MediaCacheService | None,
    movie_service: MovieService | None,
) -> tuple[str, InlineKeyboardMarkup]:
    media_cfg = await db.get_media_settings(settings.max_audio_duration)
    movie_cfg = await db.get_movie_settings()
    total_users = await db.get_user_count()
    reg_users = await db.get_registered_user_count()
    now_ts = int(time.time())
    dau = await db.get_active_users_since(now_ts - 86400)
    lang_stats = await db.get_language_stats()
    lang_summary = ", ".join(f"{k}:{v}" for k, v in sorted(lang_stats.items())) or "—"

    media_state = "🟢 ВКЛ" if media_cfg.media_enabled else "🔴 ВЫКЛ"
    movie_state = "🟢 ВКЛ" if movie_cfg.movies_enabled else "🔴 ВЫКЛ"

    cache_line = ""
    if media_cache is not None:
        cs = await media_cache.get_stats()
        cache_line = (
            f" (кэш: {cs.video_count} видео, {cs.audio_count} MP3, {cs.video_note_count} кружков)"
        )

    movie_prov = movie_service.resolve_provider(movie_cfg.movie_provider).upper() if movie_service else "IMDB"

    text = (
        f"🛠 <b>Центр управления ботом</b>\n\n"
        f"👥 Пользователей: <b>{total_users}</b> (актив. за 24ч: <b>{dau}</b>, зарег.: <b>{reg_users}</b>)\n"
        f"🌐 Языки: <code>{lang_summary}</code>\n\n"
        f"1️⃣ <b>Музыка и Видео:</b> {media_state}{cache_line}\n"
        f"2️⃣ <b>Поиск фильмов:</b> {movie_state} (источник: <b>{movie_prov}</b>)\n\n"
        f"Выберите нужную админ-панель ниже 👇"
    )
    return text, admin_hub_kb()


@router.message(Command("admin"))
@router.message(F.text == BTN_ADMIN)
async def cmd_admin(
    message: Message,
    state: FSMContext,
    db: Database,
    settings: Settings,
    media_cache: MediaCacheService | None = None,
    movie_service: MovieService | None = None,
) -> None:
    await state.clear()
    text, kb = await _render_admin_hub(db, settings, media_cache, movie_service)
    await message.answer(text, reply_markup=kb)


@router.callback_query(F.data == "admin:hub")
async def cb_admin_hub(
    callback: CallbackQuery,
    state: FSMContext,
    db: Database,
    settings: Settings,
    media_cache: MediaCacheService | None = None,
    movie_service: MovieService | None = None,
) -> None:
    await state.clear()
    text, kb = await _render_admin_hub(db, settings, media_cache, movie_service)
    if callback.message:
        try:
            await callback.message.edit_text(text, reply_markup=kb)
        except Exception:
            await callback.message.answer(text, reply_markup=kb)
    await callback.answer()
