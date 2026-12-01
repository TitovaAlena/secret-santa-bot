"""Последний рубеж.

Сюда попадает всё, что не разобрали другие роутеры:
* фото/стикер, когда бот ждёт текст;
* случайный текст, когда человек не в диалоге.

Роутер подключается последним — см. run.py.
"""

from __future__ import annotations

from aiogram import Router
from aiogram.filters import StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import Message

from santa import texts, ui
from santa.config import Config
from santa.db import Database
from santa.states import (
    Broadcast,
    JoinForm,
    NewRoom,
    ProfileEdit,
    RoomSettings,
)

router = Router(name="fallback")


@router.message(
    StateFilter(
        JoinForm.full_name,
        JoinForm.service,
        JoinForm.address,
        JoinForm.wishes,
        JoinForm.confirm,
        ProfileEdit.name,
        ProfileEdit.service,
        ProfileEdit.address,
        ProfileEdit.wishes,
        RoomSettings.value,
        NewRoom.title,
        Broadcast.composing,
        Broadcast.confirm,
    )
)
async def on_non_text_in_form(message: Message) -> None:
    """В анкете и настройках ждём текст: на фото и стикеры отвечаем подсказкой."""
    await message.answer(texts.TEXT_ONLY_HINT, parse_mode=None)


@router.message(StateFilter(None))
async def on_unknown(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    """Свободный текст вне диалогов — показываем меню."""
    await ui.send_main_menu(message, db, config, header=texts.UNKNOWN)
