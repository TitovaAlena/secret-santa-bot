"""Кнопки: обычная клавиатура снизу и inline-кнопки под сообщением.

Разница, которую важно понимать новичку:
* ReplyKeyboardMarkup (нижняя клавиатура) — кнопки заменяют клавиатуру
  телефона, нажатие приходит боту как обычный текст сообщения.
* InlineKeyboardMarkup (под сообщением) — нажатие приходит как callback
  с данными callback_data. Сообщение при этом можно отредактировать.

Тексты кнопок вынесены в константы, чтобы их использовали и хендлеры,
и тесты: одна опечатка — и кнопка «перестаёт работать» только в одном месте.
"""

from __future__ import annotations

from collections.abc import Sequence

from aiogram.types import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
)

from santa.db import Room

# ------------------------------------------------------------------ подписи

BTN_INVITE = "🔗 Приглашение"
BTN_PARTICIPANTS = "👥 Участники"
BTN_BROADCAST = "📣 Рассылка"
BTN_DRAW = "🎲 Жеребьёвка"
BTN_ROOMS = "🏠 Комнаты"
BTN_SETTINGS = "⚙️ Настройки"
BTN_TARGET = "🎁 Мой подопечный"
BTN_WRITE = "✉️ Написать подопечному"
BTN_MY_DATA = "📝 Мои данные"
BTN_HELP = "ℹ️ Помощь"

#: Подписи кнопок под сообщениями (ответ Санте и наоборот).
BTN_REPLY_SANTA = "↩️ Ответить Санте"
BTN_REPLY_TARGET = "↩️ Написать ещё"

#: callback_data. Формат «область:действие» — так удобно фильтровать.
CB_CANCEL = "cancel"
CB_SERVICE_PREFIX = "svc:"
CB_FORM_CONFIRM = "form:confirm"
CB_WISHES_SKIP = "wish:skip"
CB_PROFILE_PREFIX = "pedit:"
CB_PROFILE_NAME = "pedit:name"
CB_PROFILE_ADDRESS = "pedit:address"
CB_PROFILE_WISHES = "pedit:wishes"
CB_JOIN_START = "join:start"
CB_JOIN_SKIP = "join:skip"
CB_ROOM_SWITCH_PREFIX = "room:sw:"
CB_ROOM_NEW = "room:new"
CB_DRAW_RUN = "draw:run"
CB_DRAW_AGAIN = "draw:again"
CB_SET_TITLE = "set:title"
CB_SET_WELCOME = "set:welcome"
CB_SET_BUDGET = "set:budget"
CB_SET_DEADLINE = "set:deadline"
CB_SET_EVENT = "set:event"
CB_SET_SHOW = "set:show_welcome"
CB_SET_RESET = "set:reset_welcome"
CB_CSV = "csv:download"
CB_SEND_CONFIRM = "send:confirm"
CB_SEND_AGAIN = "send:again"
CB_BC_CONFIRM = "bc:confirm"

#: Ответные кнопки несут id комнаты: сообщение и ответ всегда про одну игру.
#: Без него ответ уходил бы в «активную» комнату — а она у человека, который
#: играет в нескольких играх, могла уже переключиться.
CB_REPLY_SANTA_PREFIX = "rply:s:"
CB_REPLY_TARGET_PREFIX = "rply:t:"

#: Кнопки из сообщений, отправленных до этого обновления: без комнаты.
#: Поддерживаем их, чтобы переписка в уже идущей игре не сломалась.
CB_REPLY_SANTA_LEGACY = "rply:s"
CB_REPLY_TARGET_LEGACY = "rply:t"

#: Настройки комнаты, которые вводятся текстом: callback → поле в базе.
SETTING_CALLBACKS = {
    CB_SET_TITLE: "title",
    CB_SET_WELCOME: "welcome_text",
    CB_SET_BUDGET: "budget",
    CB_SET_DEADLINE: "gift_deadline",
    CB_SET_EVENT: "event_date",
}


def _button(text: str) -> KeyboardButton:
    return KeyboardButton(text=text)


def main_menu(
    *, is_organizer: bool, is_participant: bool, show_rooms: bool
) -> ReplyKeyboardMarkup:
    """Собирает меню под роль человека.

    Организатор может быть и участником — тогда показываем оба блока кнопок.
    show_rooms включает кнопку «🏠 Комнаты» (организатору или тому, кто играет
    в нескольких комнатах).
    """
    rows: list[list[KeyboardButton]] = []
    if is_organizer:
        rows.append([_button(BTN_INVITE), _button(BTN_PARTICIPANTS)])
        rows.append([_button(BTN_DRAW), _button(BTN_BROADCAST)])
        rows.append([_button(BTN_SETTINGS)])
    if is_participant:
        rows.append([_button(BTN_TARGET), _button(BTN_WRITE)])
        rows.append([_button(BTN_MY_DATA)])
    if show_rooms:
        rows.append([_button(BTN_ROOMS)])
    rows.append([_button(BTN_HELP)])
    return ReplyKeyboardMarkup(
        keyboard=rows,
        resize_keyboard=True,
        input_field_placeholder="Выберите действие",
    )


def _inline(rows: list[list[tuple[str, str]]]) -> InlineKeyboardMarkup:
    """Короткая запись: [[("Текст", "callback"), ...], ...]."""
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text=text, callback_data=data) for text, data in row]
            for row in rows
        ]
    )


def cancel_kb() -> InlineKeyboardMarkup:
    return _inline([[("✖️ Отмена", CB_CANCEL)]])


def self_join_kb() -> InlineKeyboardMarkup:
    """Организатор открыл свою же ссылку: участвовать или только управлять."""
    return _inline(
        [
            [("🙋 Участвовать", CB_JOIN_START)],
            [("⚙️ Только управлять", CB_JOIN_SKIP)],
        ]
    )


def services_kb() -> InlineKeyboardMarkup:
    return _inline(
        [
            [("🟦 Ozon", f"{CB_SERVICE_PREFIX}ozon")],
            [("🟪 Wildberries", f"{CB_SERVICE_PREFIX}wb")],
            [("🏠 Другое", f"{CB_SERVICE_PREFIX}other")],
            [("✖️ Отмена", CB_CANCEL)],
        ]
    )


def wishes_kb() -> InlineKeyboardMarkup:
    return _inline(
        [
            [("⏭ Пропустить", CB_WISHES_SKIP)],
            [("✖️ Отмена", CB_CANCEL)],
        ]
    )


def join_summary_kb() -> InlineKeyboardMarkup:
    return _inline(
        [
            [("✅ Всё верно", CB_FORM_CONFIRM)],
            [("✖️ Отмена", CB_CANCEL)],
        ]
    )


def profile_kb() -> InlineKeyboardMarkup:
    return _inline(
        [
            [("✏️ ФИО", CB_PROFILE_NAME)],
            [("🏠 Пункт выдачи", CB_PROFILE_ADDRESS)],
            [("🎁 Пожелания", CB_PROFILE_WISHES)],
        ]
    )


def rooms_kb(rooms: Sequence[Room], *, active_room_id: int | None) -> InlineKeyboardMarkup:
    """Список комнат: нажатие переключает активную, снизу — создание новой."""
    rows: list[list[tuple[str, str]]] = []
    for room in rooms:
        mark = "✅" if room.id == active_room_id else "▫️"
        rows.append([(f"{mark} {room.title}", f"{CB_ROOM_SWITCH_PREFIX}{room.id}")])
    rows.append([("➕ Новая комната", CB_ROOM_NEW)])
    return _inline(rows)


def draw_confirm_kb() -> InlineKeyboardMarkup:
    return _inline(
        [
            [("✅ Провести жеребьёвку", CB_DRAW_RUN)],
            [("✖️ Отмена", CB_CANCEL)],
        ]
    )


def draw_again_kb() -> InlineKeyboardMarkup:
    return _inline(
        [
            [("🔄 Провести заново", CB_DRAW_AGAIN)],
            [("✖️ Не сейчас", CB_CANCEL)],
        ]
    )


def settings_kb() -> InlineKeyboardMarkup:
    return _inline(
        [
            [("✏️ Название", CB_SET_TITLE)],
            [("👋 Приветствие", CB_SET_WELCOME)],
            [("💰 Бюджет", CB_SET_BUDGET)],
            [("📦 Отправить до", CB_SET_DEADLINE)],
            [("🎉 Дата вручения", CB_SET_EVENT)],
            [("📄 Показать приветствие", CB_SET_SHOW)],
            [("↩️ Стандартное приветствие", CB_SET_RESET)],
        ]
    )


def participants_kb() -> InlineKeyboardMarkup:
    return _inline([[("📊 Скачать CSV", CB_CSV)]])


def send_preview_kb() -> InlineKeyboardMarkup:
    return _inline(
        [
            [("✅ Отправить", CB_SEND_CONFIRM)],
            [("✏️ Другое сообщение", CB_SEND_AGAIN)],
            [("✖️ Отмена", CB_CANCEL)],
        ]
    )


def reply_to_santa_kb(room_id: int) -> InlineKeyboardMarkup:
    """Кнопка под сообщением Санты: подопечный может ответить.

    room_id едет в callback_data, чтобы ответ ушёл Санте именно из той комнаты,
    в которой пришло сообщение (см. handlers/participant.py).
    """
    return _inline([[(BTN_REPLY_SANTA, f"{CB_REPLY_SANTA_PREFIX}{room_id}")]])


def reply_to_target_kb(room_id: int) -> InlineKeyboardMarkup:
    """Кнопка под ответом подопечного: Санта может написать ещё."""
    return _inline([[(BTN_REPLY_TARGET, f"{CB_REPLY_TARGET_PREFIX}{room_id}")]])


def broadcast_kb() -> InlineKeyboardMarkup:
    return _inline(
        [
            [("✅ Отправить всем", CB_BC_CONFIRM)],
            [("✖️ Отмена", CB_CANCEL)],
        ]
    )
