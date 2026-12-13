from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup, KeyboardButton, ReplyKeyboardMarkup

from bot.i18n import ALL_MENU_BUTTON_TEXTS, BTN_ADMIN, LOCALES, RU, LocaleBundle, get_locale

BTN_HELP = RU.btn_help

MENU_BUTTON_TEXTS: frozenset[str] = ALL_MENU_BUTTON_TEXTS


def main_menu_kb(*, is_admin: bool, lang: str = "ru") -> ReplyKeyboardMarkup:
    loc = get_locale(lang)
    rows = [
        [KeyboardButton(text=loc.btn_media_hub), KeyboardButton(text=loc.btn_movies)],
        [KeyboardButton(text=loc.btn_profile), KeyboardButton(text=loc.btn_language)],
        [KeyboardButton(text=loc.btn_help)],
    ]
    if is_admin:
        rows.append([KeyboardButton(text=BTN_ADMIN)])
    return ReplyKeyboardMarkup(keyboard=rows, resize_keyboard=True)


def registration_reply_kb(lang: str = "ru") -> ReplyKeyboardMarkup:
    loc = get_locale(lang)
    return ReplyKeyboardMarkup(
        keyboard=[
            [KeyboardButton(text=loc.btn_share_contact, request_contact=True)],
            [KeyboardButton(text=loc.btn_back_menu)],
        ],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def language_inline_kb(current_lang: str) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(
            text=("✅ " if code == current_lang else "") + bundle.label,
            callback_data=f"lang:set:{code}",
        )
        for code, bundle in LOCALES.items()
    ]
    return InlineKeyboardMarkup(inline_keyboard=[buttons])


def profile_inline_kb(
    loc: LocaleBundle,
    *,
    is_registered: bool,
    telegram_username: str | None,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if not is_registered and telegram_username:
        rows.append(
            [
                InlineKeyboardButton(
                    text=loc.btn_confirm_my_username.format(username=telegram_username),
                    callback_data="prof:confirm_self",
                )
            ]
        )
    if is_registered:
        rows.append([InlineKeyboardButton(text=loc.btn_update_account, callback_data="prof:edit")])
    rows.append([InlineKeyboardButton(text=loc.btn_language, callback_data="prof:lang")])
    return InlineKeyboardMarkup(inline_keyboard=rows)


def welcome_onboarding_kb(loc: LocaleBundle, *, is_registered: bool) -> InlineKeyboardMarkup | None:
    rows: list[list[InlineKeyboardButton]] = []
    row: list[InlineKeyboardButton] = [InlineKeyboardButton(text=loc.btn_language, callback_data="prof:lang")]
    if not is_registered:
        row.append(InlineKeyboardButton(text=loc.btn_profile, callback_data="prof:start"))
    rows.append(row)
    return InlineKeyboardMarkup(inline_keyboard=rows)
