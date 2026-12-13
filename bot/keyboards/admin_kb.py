from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from bot.database import MediaRuntimeSettings, MovieRuntimeSettings


def admin_hub_kb() -> InlineKeyboardMarkup:
    """Top-level Admin Hub choosing between Media/Music and Movie Search panels."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🎵 Админка: Музыка и Видео", callback_data="admin:panel:media")],
            [InlineKeyboardButton(text="🎬 Админка: Поиск фильмов", callback_data="admin:panel:movies")],
            [InlineKeyboardButton(text="🔄 Обновить сводку", callback_data="admin:hub")],
        ]
    )


def admin_media_kb(media_settings: MediaRuntimeSettings) -> InlineKeyboardMarkup:
    toggle_text = (
        "🟢 Модуль Музыки/Видео: ВКЛ"
        if media_settings.media_enabled
        else "🔴 Модуль Музыки/Видео: ВЫКЛ"
    )
    max_min = max(1, media_settings.max_audio_duration // 60)
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=toggle_text, callback_data="admin_media:toggle")],
            [InlineKeyboardButton(text=f"⏱ Лимит аудио: {max_min} мин", callback_data="admin_media:duration")],
            [
                InlineKeyboardButton(text="🧹 Очистить temp/", callback_data="admin_media:clear_temp"),
                InlineKeyboardButton(text="🗑 Сбросить file_id кэш", callback_data="admin_media:clear_cache"),
            ],
            [InlineKeyboardButton(text="🔄 Обновить статистику", callback_data="admin_media:home")],
            [InlineKeyboardButton(text="⬅️ В центр управления", callback_data="admin:hub")],
        ]
    )


def admin_media_duration_kb(current_seconds: int) -> InlineKeyboardMarkup:
    presets = (5, 10, 15, 30, 60)
    row = [
        InlineKeyboardButton(
            text=("✅ " if current_seconds == m * 60 else "") + f"{m} мин",
            callback_data=f"admin_media:set_dur:{m * 60}",
        )
        for m in presets
    ]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            row[:3],
            row[3:],
            [InlineKeyboardButton(text="✏️ Ввести своё (в минутах)", callback_data="admin_media:dur_custom")],
            [InlineKeyboardButton(text="⬅️ Назад в админку Музыки", callback_data="admin_media:home")],
        ]
    )


def admin_movies_kb(movie_settings: MovieRuntimeSettings) -> InlineKeyboardMarkup:
    toggle_text = (
        "🟢 Поиск фильмов: ВКЛ"
        if movie_settings.movies_enabled
        else "🔴 Поиск фильмов: ВЫКЛ"
    )
    trailers_text = (
        "🎥 Трейлеры: ВКЛ"
        if movie_settings.trailers_enabled
        else "🎥 Трейлеры: ВЫКЛ"
    )
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=toggle_text, callback_data="admin_movies:toggle")],
            [
                InlineKeyboardButton(
                    text=f"🎯 Источник: {movie_settings.movie_provider.upper()}",
                    callback_data="admin_movies:provider",
                ),
                InlineKeyboardButton(
                    text=trailers_text,
                    callback_data="admin_movies:toggle_trailers",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=f"📊 Результатов в поиске: {movie_settings.results_limit}",
                    callback_data="admin_movies:limit",
                )
            ],
            [
                InlineKeyboardButton(text="🔑 KINOPOISK_API_KEY", callback_data="admin_movies:key:kinopoisk"),
                InlineKeyboardButton(text="🔑 TMDB_API_KEY", callback_data="admin_movies:key:tmdb"),
            ],
            [InlineKeyboardButton(text="🔑 OMDB_API_KEY", callback_data="admin_movies:key:omdb")],
            [InlineKeyboardButton(text="🔄 Обновить", callback_data="admin_movies:home")],
            [InlineKeyboardButton(text="⬅️ В центр управления", callback_data="admin:hub")],
        ]
    )


def admin_movie_provider_kb(current: str) -> InlineKeyboardMarkup:
    providers = [
        ("🤖 Авто (лучший доступный)", "auto"),
        ("🇷🇺 Kinopoisk Unofficial API", "kinopoisk"),
        ("🌍 TMDB API", "tmdb"),
        ("🎬 OMDb API", "omdb"),
        ("🆓 IMDb Public (без ключа)", "imdb"),
    ]
    rows = [
        [
            InlineKeyboardButton(
                text=("✅ " if current == code else "") + label,
                callback_data=f"admin_movies:set_prov:{code}",
            )
        ]
        for label, code in providers
    ]
    rows.append([InlineKeyboardButton(text="⬅️ Назад в админку Фильмов", callback_data="admin_movies:home")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def admin_movie_limit_kb(current: int) -> InlineKeyboardMarkup:
    row = [
        InlineKeyboardButton(
            text=("✅ " if current == n else "") + str(n),
            callback_data=f"admin_movies:set_lim:{n}",
        )
        for n in (3, 5, 6, 8, 10)
    ]
    return InlineKeyboardMarkup(
        inline_keyboard=[
            row,
            [InlineKeyboardButton(text="⬅️ Назад в админку Фильмов", callback_data="admin_movies:home")],
        ]
    )


def admin_cancel_kb(*, back_callback: str = "admin:hub") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text="❌ Отмена", callback_data=back_callback)]]
    )
