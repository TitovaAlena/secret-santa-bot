"""Команды и экраны, которые работают для всех: /start, комнаты, /help, /cancel."""

from __future__ import annotations

import re

from aiogram import F, Router
from aiogram.filters import Command, CommandObject, CommandStart, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from santa import keyboards, texts, ui, validation
from santa.config import Config
from santa.db import CODE_ALPHABET, CODE_LENGTH, Database
from santa.handlers import participant as participant_handlers
from santa.states import NewRoom

router = Router(name="common")

#: Код комнаты можно не только открыть по ссылке, но и прислать текстом:
#: «K7M2QX». Шаблон строгий (алфавит и длина кода из db.py), чтобы обычный
#: текст вроде «привет» не принимался за код и попадал в fallback.
ROOM_CODE_RE = re.compile(
    rf"^\s*[{CODE_ALPHABET}]{{{CODE_LENGTH}}}\s*$",
    re.IGNORECASE,
)


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    command: CommandObject,
    state: FSMContext,
    db: Database,
    config: Config,
    bot_username: str,
) -> None:
    """Точка входа. Работает и как «/start», и как переход по ссылке-приглашению.

    Telegram присылает «/start ABC123», если ссылка была
    https://t.me/bot?start=ABC123. Код комнаты оказывается в command.args.
    """
    await state.clear()
    code = (command.args or "").strip().upper()

    if not code:
        # /start без кода: если организаторов ещё нет — этот человек и есть
        # организатор (он первым запустил бота).
        tg_id = ui.user_id(message)
        became_organizer = await ui.try_bootstrap_organizer(db, config, tg_id)
        header = texts.BECAME_ORGANIZER if became_organizer else texts.START_GREETING
        await ui.send_main_menu(message, db, config, header=header)
        return

    await _enter_room_by_code(message, state, db, config, bot_username, code)


@router.message(StateFilter(None), F.text.regexp(ROOM_CODE_RE))
async def on_room_code_text(
    message: Message, state: FSMContext, db: Database, config: Config, bot_username: str
) -> None:
    """Человек прислал код комнаты текстом — это то же, что «/start КОД».

    Так работает обещание из текстов бота: «зайти в бота и отправить код
    комнаты». Ловим код только вне диалогов (StateFilter(None)), чтобы не
    перебивать анкету: если человек уже заполняет форму, его сообщение должно
    дойти до формы.
    """
    await state.clear()
    code = (message.text or "").strip().upper()
    await _enter_room_by_code(message, state, db, config, bot_username, code)


async def _enter_room_by_code(
    message: Message,
    state: FSMContext,
    db: Database,
    config: Config,
    bot_username: str,
    code: str,
) -> None:
    """Вход в комнату по коду: общий путь для ссылки и для кода текстом."""
    tg_id = ui.user_id(message)
    room = await db.get_room_by_code(code)
    if room is None:
        await ui.reply(message, texts.ROOM_NOT_FOUND.format(code=texts.esc(code)))
        await ui.send_main_menu(message, db, config)
        return

    participant = await db.get_participant(room.id, tg_id)

    # Уже играет в этой комнате: просто переключаем контекст на неё.
    if participant is not None:
        await db.set_active_room(tg_id, room.id)
        await ui.reply(
            message, texts.ALREADY_JOINED.format(name=texts.esc(participant.full_name))
        )
        await ui.send_main_menu(message, db, config)
        return

    # Организатор открыл собственную ссылку (или прислал код): спросим,
    # играет он или управляет.
    if room.organizer_id == tg_id:
        await db.set_active_room(tg_id, room.id)
        await ui.reply(
            message,
            texts.ORGANIZER_OWN_ROOM.format(
                room=texts.esc(room.title),
                code=room.code,
                link=ui.invite_link(bot_username, room.code),
            ),
            reply_markup=keyboards.self_join_kb(),
        )
        await ui.send_main_menu(message, db, config)
        return

    if room.is_drawn:
        await ui.reply(
            message, texts.REGISTRATION_CLOSED.format(room=texts.esc(room.title))
        )
        return

    await db.set_active_room(tg_id, room.id)
    await participant_handlers.start_join(message, state, room=room, db=db)


# ------------------------------------------------------------------ комнаты


@router.message(F.text == keyboards.BTN_ROOMS)
async def on_rooms(message: Message, state: FSMContext, db: Database, config: Config) -> None:
    await state.clear()
    await ui.send_rooms(message, db, config)


@router.callback_query(F.data.startswith(keyboards.CB_ROOM_SWITCH_PREFIX))
async def on_room_switch(
    callback: CallbackQuery, state: FSMContext, db: Database, config: Config
) -> None:
    """Переключение активной комнаты."""
    raw = (callback.data or "").removeprefix(keyboards.CB_ROOM_SWITCH_PREFIX)
    if not raw.isdigit():
        await callback.answer("Кнопка устарела, откройте «🏠 Комнаты» заново.", show_alert=True)
        return

    room_id = int(raw)
    tg_id = callback.from_user.id
    # Проверяем, что человек действительно связан с этой комнатой:
    # callback_data приходит от клиента, ей нельзя доверять.
    if not await ui.can_access_room(db, tg_id, room_id):
        await callback.answer("Нет доступа к этой комнате.", show_alert=True)
        return

    room = await db.get_room_by_id(room_id)
    if room is None:
        await callback.answer("Комната не найдена.", show_alert=True)
        return

    await db.set_active_room(tg_id, room.id)
    await state.clear()
    await callback.answer(texts.ROOM_SWITCHED.format(room=room.title))
    if callback.message is not None:
        await ui.send_main_menu(
            callback.message,
            db,
            config,
            header=texts.ROOM_SWITCHED.format(room=texts.esc(room.title)),
        )


@router.callback_query(F.data == keyboards.CB_ROOM_NEW)
async def on_room_new(
    callback: CallbackQuery, state: FSMContext, db: Database, config: Config
) -> None:
    if not await ui.is_organizer(db, config, callback.from_user.id):
        await callback.answer(texts.NOT_ORGANIZER, show_alert=True)
        return

    await state.clear()
    await state.set_state(NewRoom.title)
    await callback.answer()
    if callback.message is not None:
        await ui.edit_or_answer(
            callback.message, texts.ASK_NEW_ROOM_TITLE, reply_markup=keyboards.cancel_kb()
        )


@router.message(NewRoom.title, F.text)
async def on_room_title(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    tg_id = ui.user_id(message)
    if not await ui.is_organizer(db, config, tg_id):
        await state.clear()
        await ui.reply(message, texts.NOT_ORGANIZER)
        return

    try:
        title = validation.clean_room_title(message.text)
    except validation.ValidationError as exc:
        await message.answer(f"⚠️ {exc}", parse_mode=None)
        return

    room = await db.create_room(tg_id, title, texts.DEFAULT_WELCOME)
    await db.set_active_room(tg_id, room.id)
    await state.clear()
    await ui.send_main_menu(message, db, config, header=texts.room_created(room))


# ------------------------------------------------------------------- команды


@router.message(Command("help"))
@router.message(F.text == keyboards.BTN_HELP)
async def cmd_help(message: Message, state: FSMContext) -> None:
    """Две декорации на одну функцию: команда /help и кнопка «Помощь»."""
    await state.clear()
    await ui.reply(message, texts.HELP_TEXT)


@router.message(Command("privacy"))
async def cmd_privacy(message: Message) -> None:
    await ui.reply(message, texts.PRIVACY_TEXT)


@router.message(Command("cancel"))
async def cmd_cancel(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    """Сброс любого незаконченного диалога."""
    await state.clear()
    await ui.send_main_menu(message, db, config, header=texts.CANCELLED)


@router.callback_query(F.data == keyboards.CB_CANCEL)
async def on_cancel_button(
    callback: CallbackQuery, state: FSMContext, db: Database, config: Config
) -> None:
    """Кнопка «Отмена» под сообщением."""
    await state.clear()
    await callback.answer(texts.CANCELLED)
    if callback.message is not None:
        await ui.edit_or_answer(callback.message, texts.CANCELLED)
        await ui.send_main_menu(callback.message, db, config)
