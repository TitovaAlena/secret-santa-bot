"""Общие действия для хендлеров: роли, активная комната, меню, доставка.

Сюда вынесено то, что нужно сразу нескольким хендлерам. Так в самих
обработчиках остаётся только логика конкретного шага.

Ключевое понятие — «активная комната». У человека может быть несколько игр
(свои как организатора и чужие как участника), поэтому в базе хранится
одна запись `active_rooms`: какая комната открыта прямо сейчас.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.types import Message

from santa import keyboards, texts
from santa.config import Config
from santa.db import Database, Participant, Room

logger = logging.getLogger(__name__)

#: Виды черновика сообщения (лежат в FSM-данных как dict).
DRAFT_TEXT = "text"
DRAFT_PHOTO = "photo"

#: Кому и с какой «шапкой» уходит сообщение.
HEADER_ANON = "anon"  # Санта → подопечный (анонимно)
HEADER_REPLY = "reply"  # подопечный → Санта (ответ)


def user_id(message: Message) -> int:
    """ID человека, с которым мы общаемся.

    Тонкость, на которой легко обжечься: у сообщений, которые отправил САМ бот,
    поле from_user — это бот, а не человек. А вот chat.id в личном чате всегда
    равен Telegram ID собеседника. Поэтому берём chat.id: работает и для
    входящих сообщений, и для тех, что бот отправил сам.
    """
    return message.chat.id


def invite_link(bot_username: str, code: str) -> str:
    """Ссылка-приглашение: открывает бота и сразу передаёт код комнаты."""
    return f"https://t.me/{bot_username}?start={code}"


async def reply(message: Message, text: str, *, reply_markup: Any = None) -> Message:
    """Ответ в HTML-режиме — чтобы не повторять parse_mode в каждом вызове."""
    return await message.answer(text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)


async def edit_or_answer(message: Message, text: str, *, reply_markup: Any = None) -> None:
    """Пытается отредактировать сообщение, а если нельзя — отправляет новое."""
    try:
        await message.edit_text(text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
    except TelegramBadRequest as exc:
        if "message is not modified" in str(exc):
            return
        logger.debug("edit_text не сработал, отправляю новое сообщение: %s", exc)
        await message.answer(text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)


# ------------------------------------------------------------------ роли


@dataclass(frozen=True)
class Roles:
    """Снимок «кто этот человек и в каких он комнатах»."""

    is_organizer: bool = False
    rooms: list[Room] = field(default_factory=list)  # комнаты, где он хозяин
    active_room: Room | None = None  # активная комната организатора
    participations: list[tuple[Room, Participant]] = field(default_factory=list)
    participation: tuple[Room, Participant] | None = None  # активное участие

    @property
    def is_participant(self) -> bool:
        return self.participation is not None

    @property
    def show_rooms_button(self) -> bool:
        """Кнопка «🏠 Комнаты» нужна организатору или тому, кто играет в >1 игре."""
        return self.is_organizer or len(self.participations) > 1


async def is_organizer(db: Database, config: Config, tg_id: int) -> bool:
    """Организатор = в списке .env ИЛИ назначен ботом (первый запуск)."""
    return config.is_organizer(tg_id) or await db.is_organizer(tg_id)


async def try_bootstrap_organizer(db: Database, config: Config, tg_id: int) -> bool:
    """Назначает организатором первого, кто запустил бота.

    Условия (осознанные ограничения):
    * ORGANIZER_IDS в .env пуст — если список задан вручную, автоназначение
      выключено, чтобы «неожиданный» организатор не появился;
    * организаторов ещё нет в базе;
    * вызывается только при /start БЕЗ кода комнаты — участник, пришедший
      по ссылке-приглашению, организатором не станет.
    """
    if config.organizer_ids:
        return False
    return await db.add_first_organizer(tg_id)


async def roles_snapshot(
    db: Database, config: Config, tg_id: int, *, ensure_room: bool = False
) -> Roles:
    """Собирает всё, что нужно для меню и проверок прав."""
    organizer = await is_organizer(db, config, tg_id)

    rooms: list[Room] = []
    if organizer:
        rooms = await db.list_rooms_by_organizer(tg_id)
        if not rooms and ensure_room:
            created = await db.create_room(
                tg_id, texts.DEFAULT_TITLE, texts.DEFAULT_WELCOME
            )
            await db.set_active_room(tg_id, created.id)
            rooms = [created]

    active_id = await db.get_active_room_id(tg_id)
    active_room = next((room for room in rooms if room.id == active_id), None)
    if active_room is None and rooms:
        active_room = rooms[0]

    participations = await db.list_participations(tg_id)
    participation = None
    if participations:
        participation = next(
            ((room, person) for room, person in participations if room.id == active_id),
            None,
        )
        if participation is None:
            participation = participations[-1]

    return Roles(
        is_organizer=organizer,
        rooms=rooms,
        active_room=active_room,
        participations=participations,
        participation=participation,
    )


async def organizer_active_room(
    db: Database, config: Config, tg_id: int
) -> Room | None:
    """Активная комната организатора (первую создаёт автоматически)."""
    roles = await roles_snapshot(db, config, tg_id, ensure_room=True)
    return roles.active_room


async def can_access_room(db: Database, tg_id: int, room_id: int) -> bool:
    """Можно ли переключиться на эту комнату: своя или где участвую."""
    rooms = await db.list_rooms_by_organizer(tg_id)
    if any(room.id == room_id for room in rooms):
        return True
    return any(room.id == room_id for room, _ in await db.list_participations(tg_id))


# ------------------------------------------------------------------ меню


async def send_main_menu(
    message: Message,
    db: Database,
    config: Config,
    *,
    header: str | None = None,
) -> Message:
    """Показывает главное меню, подстраиваясь под роли человека."""
    tg_id = user_id(message)
    roles = await roles_snapshot(db, config, tg_id, ensure_room=True)

    blocks: list[str] = []
    if header:
        blocks.append(header)

    if roles.active_room is not None:
        count = await db.count_participants(roles.active_room.id)
        blocks.append(texts.org_room_card(roles.active_room, count))

    if roles.participation is not None:
        room, participant = roles.participation
        blocks.append(texts.profile_card(room, participant))

    if not blocks:
        blocks.append(texts.START_GREETING)

    if roles.is_organizer and roles.is_participant:
        blocks.append(texts.MAIN_MENU_HINT_BOTH)
    elif roles.is_organizer:
        blocks.append(texts.MAIN_MENU_HINT_ORGANIZER)
    elif roles.is_participant:
        blocks.append(texts.MAIN_MENU_HINT_PARTICIPANT)

    return await message.answer(
        "\n\n".join(blocks),
        reply_markup=keyboards.main_menu(
            is_organizer=roles.is_organizer,
            is_participant=roles.is_participant,
            show_rooms=roles.show_rooms_button,
        ),
        parse_mode=ParseMode.HTML,
    )


async def send_rooms(message: Message, db: Database, config: Config) -> None:
    """Экран «🏠 Комнаты»: список доступных игр и переключение."""
    tg_id = user_id(message)
    roles = await roles_snapshot(db, config, tg_id)

    if not roles.rooms and not roles.participations:
        await reply(message, texts.ROOMS_EMPTY)
        return

    # Одна комната может быть и «своей», и «той, где играю» — показываем раз.
    accessible: dict[int, Room] = {}
    for room in roles.rooms:
        accessible[room.id] = room
    for room, _ in roles.participations:
        accessible.setdefault(room.id, room)

    lines = [texts.ROOMS_HEADER]

    # Какая комната сейчас «открыта»: у организатора — его активная,
    # у участника — та, где он играет.
    active_room_id = roles.active_room.id if roles.active_room else None
    if active_room_id is None and roles.participation is not None:
        active_room_id = roles.participation[0].id

    if roles.rooms:
        lines.append("")
        lines.append("<b>Как организатор:</b>")
        for index, room in enumerate(roles.rooms, start=1):
            count = await db.count_participants(room.id)
            lines.append(
                texts.room_line(index, room, count, active=room.id == active_room_id)
            )
    if roles.participations:
        lines.append("")
        lines.append("<b>Вы участвуете:</b>")
        for index, (room, _) in enumerate(roles.participations, start=1):
            count = await db.count_participants(room.id)
            lines.append(
                texts.room_line(index, room, count, active=room.id == active_room_id)
            )
    lines.extend(["", texts.ROOMS_FOOTER])

    rooms_list = list(accessible.values())
    await reply(
        message,
        "\n".join(lines),
        reply_markup=keyboards.rooms_kb(rooms_list, active_room_id=active_room_id),
    )


# --------------------------------------------------------------- сообщения


def text_draft(text: str) -> dict[str, str]:
    return {"kind": DRAFT_TEXT, "text": text}


def photo_draft(file_id: str, caption: str) -> dict[str, str]:
    return {"kind": DRAFT_PHOTO, "file_id": file_id, "caption": caption}


def _header(header_kind: str) -> str:
    return texts.REPLY_HEADER if header_kind == HEADER_REPLY else texts.ANON_HEADER


def _reply_keyboard(header_kind: str, room_id: int) -> Any:
    # Санта → подопечный: у получателя есть кнопка «Ответить Санте».
    # Подопечный → Санта: у получателя есть кнопка «Написать ещё».
    # Комната едет в callback_data — ответ вернётся в ту же игру.
    if header_kind == HEADER_REPLY:
        return keyboards.reply_to_target_kb(room_id)
    return keyboards.reply_to_santa_kb(room_id)


async def deliver_message(
    bot: Bot,
    chat_id: int,
    draft: dict[str, Any],
    *,
    room_id: int,
    header_kind: str = HEADER_ANON,
) -> None:
    """Отправляет анонимное сообщение или ответ.

    Текст Санты уходит без подписи, а фото передаётся по file_id —
    Telegram сам отдаёт файл, скачивать и загружать его нам не нужно.

    room_id нужен для кнопки ответа: она несёт комнату, иначе ответ у человека
    с несколькими играми уйдёт не тому адресату.
    """
    header = _header(header_kind)
    markup = _reply_keyboard(header_kind, room_id)
    kind = draft.get("kind")

    if kind == DRAFT_TEXT:
        await bot.send_message(
            chat_id,
            f"{header}\n\n{texts.esc(draft.get('text', ''))}",
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
        return

    if kind == DRAFT_PHOTO:
        file_id = draft.get("file_id")
        if not file_id:
            raise ValueError("В черновике нет file_id фотографии.")
        caption = (draft.get("caption") or "").strip()
        if not caption:
            await bot.send_photo(
                chat_id,
                file_id,
                caption=header,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )
            return
        full_caption = f"{header}\n\n{texts.esc(caption)}"
        # Лимит Telegram на подпись — 1024 символа, берём с запасом.
        if len(full_caption) <= 1000:
            await bot.send_photo(
                chat_id,
                file_id,
                caption=full_caption,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )
        else:
            await bot.send_message(
                chat_id, header, parse_mode=ParseMode.HTML, reply_markup=markup
            )
            await bot.send_photo(chat_id, file_id)
        return

    raise ValueError(f"Неизвестный вид сообщения: {kind!r}")
