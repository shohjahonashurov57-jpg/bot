from __future__ import annotations

import html
import logging

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from bot.config import Settings
from bot.database import Database
from bot.i18n import LOCALES, get_locale
from bot.keyboards.media_kb import media_hub_inline_kb
from bot.keyboards.movie_kb import movies_prompt_inline_kb
from bot.keyboards.user_kb import main_menu_kb, welcome_onboarding_kb

logger = logging.getLogger(__name__)
router = Router(name="user")

HELP_TEXTS = frozenset(loc.btn_help for loc in LOCALES.values())


def _is_admin(user_id: int, settings: Settings) -> bool:
    return user_id in settings.admin_ids


async def _register_user(db: Database, message: Message) -> None:
    if message.from_user is None:
        return
    await db.upsert_user(
        user_id=message.from_user.id,
        username=message.from_user.username,
        full_name=message.from_user.full_name,
    )


@router.message(CommandStart())
@router.message(Command("menu"))
async def cmd_start(
    message: Message,
    state: FSMContext,
    db: Database,
    settings: Settings,
    command: CommandObject | None = None,
) -> None:
    await state.clear()
    await _register_user(db, message)
    user = message.from_user
    is_admin = user is not None and _is_admin(user.id, settings)
    lang = await db.get_user_language(user.id, default=settings.default_lang) if user else settings.default_lang
    loc = get_locale(lang)

    deep_arg = (command.args or "").strip().lower() if command and command.args else ""
    if deep_arg == "movies":
        from bot.handlers.movies import MoviesFSM

        movie_cfg = await db.get_movie_settings()
        if not movie_cfg.movies_enabled and not is_admin:
            await message.answer(loc.movies_disabled, reply_markup=main_menu_kb(is_admin=is_admin, lang=lang))
            return
        await state.set_state(MoviesFSM.waiting_query)
        await message.answer(loc.movies_prompt, reply_markup=movies_prompt_inline_kb(loc))
        return
    if deep_arg == "music":
        await message.answer(loc.media_hub_prompt, reply_markup=media_hub_inline_kb(loc))
        return

    profile = await db.get_user_profile(user.id) if user else None
    is_registered = bool(profile and profile.is_registered)

    name = html.escape(user.first_name if user else "друг")
    reg_hint = ""
    if not is_registered:
        reg_hint = f"\n\n💡 <i>{loc.btn_profile}: /register | {loc.btn_language}: /lang</i>"

    id_hint = ""
    if not settings.admin_ids and user is not None:
        id_hint = (
            f"\n\n🆔 <b>Ваш Telegram ID:</b> <code>{user.id}</code>\n"
            f"<i>Добавьте его в ADMIN_IDS в .env, чтобы получить доступ к админ-панели.</i>"
        )

    await message.answer(
        loc.welcome_text.format(name=name, reg_hint=reg_hint, id_hint=id_hint),
        reply_markup=main_menu_kb(is_admin=is_admin, lang=lang),
    )
    if not is_registered:
        onboarding_kb = welcome_onboarding_kb(loc, is_registered=False)
        if onboarding_kb is not None:
            await message.answer(loc.choose_language_title, reply_markup=onboarding_kb)


@router.message(Command("help"))
@router.message(F.text.in_(HELP_TEXTS))
async def cmd_help(message: Message, state: FSMContext, db: Database, settings: Settings) -> None:
    await state.clear()
    user_id = message.from_user.id if message.from_user else None
    lang = await db.get_user_language(user_id, default=settings.default_lang) if user_id else settings.default_lang
    loc = get_locale(lang)
    media_cfg = await db.get_media_settings(settings.max_audio_duration)

    support = (
        f"\n\n🆘 Support: {html.escape(settings.support_contact)}"
        if settings.support_contact.strip()
        else ""
    )
    await message.answer(
        loc.help_text.format(
            upload_mb=settings.max_upload_bytes // (1024 * 1024),
            getfile_mb=settings.max_getfile_bytes // (1024 * 1024),
            max_minutes=max(1, media_cfg.max_audio_duration // 60),
            support=support,
        )
    )
