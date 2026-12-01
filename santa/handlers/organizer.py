"""Панель организатора: приглашение, участники, рассылка, настройки, жеребьёвка.

Все обработчики начинаются с проверки прав: кнопки видны только организатору,
но текст сообщения можно отправить и вручную, поэтому проверяем на сервере.

Организатор работает с «активной комнатой»: одна и та же кнопка действует
на ту игру, которую он выбрал на экране «🏠 Комнаты».
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass

from aiogram import Bot, F, Router
from aiogram.enums import ParseMode
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramForbiddenError,
    TelegramRetryAfter,
)
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, Message

from santa import draw, export, keyboards, texts, ui, validation
from santa.config import Config
from santa.db import Database, Room
from santa.states import Broadcast, RoomSettings

logger = logging.getLogger(__name__)

router = Router(name="organizer")

#: Пауза между сообщениями рассылки. Telegram не любит, когда в него
#: стреляют сотней запросов за секунду: прилетит 429 Too Many Requests.
SEND_DELAY = 0.05


@dataclass(frozen=True)
class SettingSpec:
    """Описание одной текстовой настройки комнаты."""

    field: str  # колонка в таблице rooms
    ask: str  # текст-приглашение к вводу
    clean: Callable[[str | None], str]  # функция проверки из validation
    label: str  # как назвать в подтверждении


SETTING_SPECS: dict[str, SettingSpec] = {
    keyboards.CB_SET_TITLE: SettingSpec(
        "title", texts.ASK_TITLE, validation.clean_room_title, "Название"
    ),
    keyboards.CB_SET_WELCOME: SettingSpec(
        "welcome_text", texts.ASK_WELCOME, validation.clean_welcome_text, "Приветствие"
    ),
    keyboards.CB_SET_BUDGET: SettingSpec(
        "budget", texts.ASK_BUDGET, validation.clean_budget, "Бюджет"
    ),
    keyboards.CB_SET_DEADLINE: SettingSpec(
        "gift_deadline",
        texts.ASK_GIFT_DEADLINE,
        validation.clean_deadline,
        "Срок отправки",
    ),
    keyboards.CB_SET_EVENT: SettingSpec(
        "event_date", texts.ASK_EVENT_DATE, validation.clean_event_date, "Дата вручения"
    ),
}


async def _require_room(message: Message, db: Database, config: Config) -> Room | None:
    """Проверяет права и возвращает активную комнату организатора."""
    tg_id = ui.user_id(message)
    if not await ui.is_organizer(db, config, tg_id):
        await ui.reply(message, texts.NOT_ORGANIZER)
        return None
    room = await ui.organizer_active_room(db, config, tg_id)
    if room is None:
        await ui.reply(message, texts.NOT_ORGANIZER)
    return room


async def _send(
    bot: Bot, chat_id: int, text: str, *, parse_mode: str | None = ParseMode.HTML
) -> None:
    """Отправка с обработкой 429: Telegram просит подождать — ждём и повторяем."""
    try:
        await bot.send_message(chat_id, text, parse_mode=parse_mode)
    except TelegramRetryAfter as exc:
        logger.warning("Telegram просит подождать %s сек.", exc.retry_after)
        await asyncio.sleep(exc.retry_after + 1)
        await bot.send_message(chat_id, text, parse_mode=parse_mode)


# --------------------------------------------------------------- приглашение


@router.message(F.text == keyboards.BTN_INVITE)
async def on_invitation(
    message: Message,
    state: FSMContext,
    db: Database,
    config: Config,
    bot_username: str,
) -> None:
    await state.clear()
    room = await _require_room(message, db, config)
    if room is None:
        return

    count = await db.count_participants(room.id)
    link = ui.invite_link(bot_username, room.code)
    rules = texts.room_rules(room)

    await ui.reply(
        message,
        texts.INVITATION_HEADER.format(
            title=texts.esc(room.title),
            code=room.code,
            link=link,
            count=count,
            rules=f"{rules}\n" if rules else "",
        ),
    )
    # Готовый текст отправляем отдельным сообщением без разметки:
    # его удобно скопировать и переслать в чат команды.
    await message.answer(
        texts.invitation_for_chat(room=room, link=link),
        parse_mode=None,
    )


# ------------------------------------------------------------------ участники


@router.message(F.text == keyboards.BTN_PARTICIPANTS)
async def on_participants(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    await state.clear()
    room = await _require_room(message, db, config)
    if room is None:
        return

    participants = await db.list_participants(room.id)
    if not participants:
        await ui.reply(message, texts.PARTICIPANTS_EMPTY)
        return

    lines = [texts.participants_header(room, len(participants))]
    lines.extend(
        texts.participant_line(index, person, room.is_drawn)
        for index, person in enumerate(participants, start=1)
    )
    for part in texts.split_message("".join(lines)):
        await ui.reply(message, part)

    await message.answer(
        "Можно выгрузить список в таблицу (с пожеланиями):",
        reply_markup=keyboards.participants_kb(),
        parse_mode=None,
    )


@router.callback_query(F.data == keyboards.CB_CSV)
async def on_csv(callback: CallbackQuery, db: Database, config: Config) -> None:
    if not await ui.is_organizer(db, config, callback.from_user.id):
        await callback.answer(texts.NOT_ORGANIZER, show_alert=True)
        return

    room = await ui.organizer_active_room(db, config, callback.from_user.id)
    if room is None:
        await callback.answer(texts.NOT_ORGANIZER, show_alert=True)
        return

    participants = await db.list_participants(room.id)
    if not participants:
        await callback.answer("Пока никто не записался.", show_alert=True)
        return

    payload = export.participants_csv(participants)
    file = BufferedInputFile(payload, filename=f"secret-santa-{room.code}.csv")
    await callback.answer()
    if callback.message is not None:
        await callback.message.answer_document(
            file, caption=texts.csv_caption(room, len(participants)), parse_mode=ParseMode.HTML
        )


# -------------------------------------------------------------------- комната


@router.message(F.text == keyboards.BTN_SETTINGS)
async def on_settings(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    await state.clear()
    room = await _require_room(message, db, config)
    if room is None:
        return

    count = await db.count_participants(room.id)
    await ui.reply(
        message,
        f"{texts.org_room_card(room, count)}\n\n{texts.SETTINGS_PROMPT}",
        reply_markup=keyboards.settings_kb(),
    )


@router.callback_query(F.data.in_(set(SETTING_SPECS)))
async def on_setting_choose(
    callback: CallbackQuery, state: FSMContext, db: Database, config: Config
) -> None:
    """Пользователь выбрал, какую настройку менять.

    Один обработчик на пять настроек: что именно менять, лежит в FSM-данных.
    """
    if not await ui.is_organizer(db, config, callback.from_user.id):
        await callback.answer(texts.NOT_ORGANIZER, show_alert=True)
        return

    room = await ui.organizer_active_room(db, config, callback.from_user.id)
    spec = SETTING_SPECS[callback.data]  # type: ignore[index]
    if room is None:
        await callback.answer(texts.NOT_ORGANIZER, show_alert=True)
        return

    await state.clear()
    await state.update_data(setting=callback.data, room_id=room.id)
    await state.set_state(RoomSettings.value)
    await callback.answer()
    if callback.message is not None:
        await ui.edit_or_answer(
            callback.message, spec.ask, reply_markup=keyboards.cancel_kb()
        )


@router.message(RoomSettings.value, F.text)
async def on_setting_value(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    data = await state.get_data()
    key = str(data.get("setting") or "")
    spec = SETTING_SPECS.get(key)
    if spec is None:
        await state.clear()
        await ui.send_main_menu(message, db, config, header=texts.UNKNOWN)
        return

    try:
        value = spec.clean(message.text)
    except validation.ValidationError as exc:
        await message.answer(f"⚠️ {exc}", parse_mode=None)
        return

    room = await ui.organizer_active_room(db, config, ui.user_id(message))
    if room is None:
        await state.clear()
        await ui.reply(message, texts.NOT_ORGANIZER)
        return

    await db.update_room(room.id, **{spec.field: value})
    await state.clear()

    updated = await db.get_room_by_id(room.id)
    if updated is None:  # pragma: no cover - защита от гонки с удалением
        await ui.reply(message, texts.NOT_ORGANIZER)
        return

    header = (
        texts.WELCOME_SAVED
        if spec.field == "welcome_text"
        else texts.setting_saved(spec.label, value or "—", updated)
    )
    await ui.send_main_menu(message, db, config, header=header)


@router.callback_query(F.data == keyboards.CB_SET_SHOW)
async def on_show_welcome(callback: CallbackQuery, db: Database, config: Config) -> None:
    room = await ui.organizer_active_room(db, config, callback.from_user.id)
    if room is None:
        await callback.answer(texts.NOT_ORGANIZER, show_alert=True)
        return
    await callback.answer()
    if callback.message is not None:
        await callback.message.answer(room.welcome_text, parse_mode=None)


@router.callback_query(F.data == keyboards.CB_SET_RESET)
async def on_reset_welcome(callback: CallbackQuery, db: Database, config: Config) -> None:
    room = await ui.organizer_active_room(db, config, callback.from_user.id)
    if room is None:
        await callback.answer(texts.NOT_ORGANIZER, show_alert=True)
        return
    await db.update_room(room.id, welcome_text=texts.DEFAULT_WELCOME)
    await callback.answer(texts.WELCOME_RESET)
    if callback.message is not None:
        await ui.edit_or_answer(callback.message, texts.WELCOME_RESET)


# ------------------------------------------------------------------- рассылка


@router.message(F.text == keyboards.BTN_BROADCAST)
async def on_broadcast(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    room = await _require_room(message, db, config)
    if room is None:
        return

    count = await db.count_participants(room.id)
    if count == 0:
        await state.clear()
        await ui.reply(message, texts.PARTICIPANTS_EMPTY)
        return

    await state.clear()
    await state.update_data(room_id=room.id)
    await state.set_state(Broadcast.composing)
    await message.answer(
        texts.BROADCAST_PROMPT, reply_markup=keyboards.cancel_kb(), parse_mode=None
    )


@router.message(Broadcast.composing, F.text)
async def on_broadcast_text(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    room = await _require_room(message, db, config)
    if room is None:
        return
    try:
        body = validation.clean_broadcast(message.text)
    except validation.ValidationError as exc:
        await message.answer(f"⚠️ {exc}", parse_mode=None)
        return

    count = await db.count_participants(room.id)
    await state.update_data(broadcast_text=body)
    await state.set_state(Broadcast.confirm)
    await ui.reply(
        message,
        texts.broadcast_preview(body, count),
        reply_markup=keyboards.broadcast_kb(),
    )


@router.callback_query(F.data == keyboards.CB_BC_CONFIRM, Broadcast.confirm)
async def on_broadcast_confirm(
    callback: CallbackQuery, state: FSMContext, db: Database, config: Config, bot: Bot
) -> None:
    if not await ui.is_organizer(db, config, callback.from_user.id):
        await callback.answer(texts.NOT_ORGANIZER, show_alert=True)
        return

    data = await state.get_data()
    body = data.get("broadcast_text")
    room_id = data.get("room_id")
    if not body or not room_id:
        await state.clear()
        await callback.answer("Сообщение потерялось, начните заново.", show_alert=True)
        return

    room = await db.get_room_by_id(int(room_id))
    if room is None:
        await state.clear()
        await callback.answer("Комната не найдена.", show_alert=True)
        return

    participants = await db.list_participants(room.id)
    await state.clear()
    await callback.answer("Отправляю…")
    if callback.message is not None:
        await ui.edit_or_answer(
            callback.message, f"📣 Отправляю {len(participants)} участникам…"
        )

    ok = 0
    failed: list[str] = []
    for person in participants:
        try:
            # Текст организатора отправляем как есть, без HTML-разметки.
            await _send(bot, person.tg_id, str(body), parse_mode=None)
            ok += 1
        except TelegramForbiddenError:
            failed.append(person.full_name)
        except TelegramBadRequest as exc:
            logger.warning("Рассылка: не доставлено %s: %s", person.tg_id, exc)
            failed.append(person.full_name)
        await asyncio.sleep(SEND_DELAY)

    if callback.message is not None:
        await ui.reply(callback.message, texts.broadcast_result(ok, failed))


# ----------------------------------------------------------------- жеребьёвка


@router.message(F.text == keyboards.BTN_DRAW)
async def on_draw(
    message: Message, state: FSMContext, db: Database, config: Config
) -> None:
    await state.clear()
    room = await _require_room(message, db, config)
    if room is None:
        return

    count = await db.count_participants(room.id)
    if count < draw.MIN_PARTICIPANTS:
        await ui.reply(message, texts.DRAW_TOO_FEW.format(count=count))
        return

    if room.is_drawn:
        pairs = await db.count_assignments(room.id)
        await ui.reply(
            message,
            texts.DRAW_ALREADY.format(count=pairs),
            reply_markup=keyboards.draw_again_kb(),
        )
        return

    await ui.reply(
        message,
        texts.DRAW_CONFIRM.format(count=count),
        reply_markup=keyboards.draw_confirm_kb(),
    )


@router.callback_query(F.data == keyboards.CB_DRAW_RUN)
async def on_draw_run(
    callback: CallbackQuery, db: Database, config: Config, bot: Bot
) -> None:
    await _perform_draw(callback, db, config, bot, redraw=False)


@router.callback_query(F.data == keyboards.CB_DRAW_AGAIN)
async def on_draw_again(
    callback: CallbackQuery, db: Database, config: Config, bot: Bot
) -> None:
    await _perform_draw(callback, db, config, bot, redraw=True)


async def _perform_draw(
    callback: CallbackQuery,
    db: Database,
    config: Config,
    bot: Bot,
    *,
    redraw: bool,
) -> None:
    """Жеребьёвка + уведомление всех участников."""
    tg_id = callback.from_user.id
    if not await ui.is_organizer(db, config, tg_id):
        await callback.answer(texts.NOT_ORGANIZER, show_alert=True)
        return

    room = await ui.organizer_active_room(db, config, tg_id)
    if room is None:
        await callback.answer(texts.NOT_ORGANIZER, show_alert=True)
        return

    participants = await db.list_participants(room.id)
    if len(participants) < draw.MIN_PARTICIPANTS:
        await callback.answer(
            texts.DRAW_TOO_FEW.format(count=len(participants)), show_alert=True
        )
        return

    try:
        pairs = draw.build_pairs([person.id for person in participants])
    except draw.DrawError as exc:
        await callback.answer()
        if callback.message is not None:
            await ui.edit_or_answer(
                callback.message, texts.DRAW_FAILED.format(reason=texts.esc(str(exc)))
            )
        return

    if redraw:
        await db.clear_assignments(room.id)
    await db.save_assignments(room.id, pairs)

    await callback.answer("Готово")
    if callback.message is not None:
        await ui.edit_or_answer(
            callback.message, "🎲 Распределил подопечных, рассылаю уведомления…"
        )

    by_id = {person.id: person for person in participants}
    ok = 0
    failed: list[str] = []
    for santa_id, target_id in pairs:
        santa = by_id[santa_id]
        target = by_id[target_id]
        try:
            await _send(bot, santa.tg_id, texts.draw_notice(target, room))
            ok += 1
        except TelegramForbiddenError:
            failed.append(santa.full_name)
        except TelegramBadRequest as exc:
            logger.warning("Жеребьёвка: не доставлено %s: %s", santa.tg_id, exc)
            failed.append(santa.full_name)
        await asyncio.sleep(SEND_DELAY)

    if callback.message is not None:
        await ui.reply(callback.message, texts.draw_done(ok, failed))
