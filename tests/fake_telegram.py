"""Тестовый «эмулятор Telegram».

Настоящий бот общается с Telegram по HTTPS. В тестах сеть не нужна:
мы подменяем транспортный слой aiogram (Session) своей заглушкой —
она записывает все исходящие сообщения в список и ничего не отправляет.

Так можно проверить весь сценарий игры: регистрацию, жеребьёвку,
анонимные сообщения и рассылку — без токена и без реального Telegram.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import CallbackQuery, Chat, Message, PhotoSize, Update, User

BOT_ID = 999_000_111
BOT_USERNAME = "santa_test_bot"
BOT_TOKEN = "123456789:TEST-TOKEN-fake"


class FakeSession(AiohttpSession):
    """Заглушка сети: складывает вызовы методов в self.calls."""

    def __init__(self) -> None:
        # super().__init__() создаёт объект сессии aiohttp, но соединение
        # не открывается, пока не сделают первый запрос. Мы его подменяем.
        super().__init__()
        self.calls: list[Any] = []

    async def make_request(self, bot, method, timeout=None):  # type: ignore[override]
        self.calls.append(method)
        return self._build_result(method)

    def _build_result(self, method: Any) -> Any:
        name = type(method).__name__
        chat_id = getattr(method, "chat_id", None)
        if name in {"SendMessage", "SendPhoto", "SendDocument", "EditMessageText"}:
            return Message(
                message_id=len(self.calls),
                date=dt.datetime.now(),
                chat=Chat(id=int(chat_id or 0), type="private"),
                text=getattr(method, "text", None),
                caption=getattr(method, "caption", None),
                from_user=User(
                    id=BOT_ID, is_bot=True, first_name="SantaBot", username=BOT_USERNAME
                ),
            )
        if name == "GetMe":
            return User(
                id=BOT_ID, is_bot=True, first_name="SantaBot", username=BOT_USERNAME
            )
        # AnswerCallbackQuery, EditMessageReplyMarkup, DeleteWebhook и т.п.
        return True


class BotHarness:
    """Управляет «ботом» в тесте: отправляет апдейты и читает исходящие."""

    def __init__(self, db: Any, config: Any) -> None:
        from santa.handlers import common, fallback, organizer, participant

        self.session = FakeSession()
        self.bot = Bot(token=BOT_TOKEN, session=self.session)
        self.dp = Dispatcher(storage=MemoryStorage())
        self.dp["db"] = db
        self.dp["config"] = config
        self.dp["bot_username"] = BOT_USERNAME

        # Порядок как в run.py — тест проверяет реальную маршрутизацию.
        routers = (common.router, participant.router, organizer.router, fallback.router)
        for router in routers:
            # aiogram разрешает подключить роутер только к одному Dispatcher.
            # Роутеры у нас модульные (как в run.py), поэтому в тестах
            # «отстёгиваем» их от Dispatcher предыдущего теста.
            router._parent_router = None  # noqa: SLF001 - только для тестов

        self.dp.include_router(common.router)
        self.dp.include_router(participant.router)
        self.dp.include_router(organizer.router)
        self.dp.include_router(fallback.router)

        self._update_id = 0

    # ----------------------------------------------------------- внутреннее

    def _next_id(self) -> int:
        self._update_id += 1
        return self._update_id

    def _user(self, user_id: int) -> User:
        return User(
            id=user_id,
            is_bot=False,
            first_name=f"user{user_id}",
            username=f"user_{user_id}",
        )

    def _bind(self, *objects: Any) -> None:
        """Привязывает Bot к объектам — иначе message.answer() не знает, куда слать."""
        for obj in objects:
            if obj is None:
                continue
            as_method = getattr(obj, "as_", None)
            if callable(as_method):
                as_method(self.bot)

    async def feed(self, update: Update) -> None:
        await self.dp.feed_update(self.bot, update)

    # --------------------------------------------------------------- действия

    async def send(self, user_id: int, text: str) -> None:
        """Пользователь отправил текстовое сообщение."""
        update_id = self._next_id()
        message = Message(
            message_id=update_id,
            date=dt.datetime.now(),
            chat=Chat(id=user_id, type="private"),
            from_user=self._user(user_id),
            text=text,
        )
        self._bind(message)
        await self.feed(Update(update_id=update_id, message=message))

    async def send_photo(
        self, user_id: int, file_id: str = "PHOTO_FILE_ID", caption: str | None = None
    ) -> None:
        """Пользователь отправил фото (возможно, с подписью)."""
        update_id = self._next_id()
        message = Message(
            message_id=update_id,
            date=dt.datetime.now(),
            chat=Chat(id=user_id, type="private"),
            from_user=self._user(user_id),
            caption=caption,
            photo=[
                PhotoSize(
                    file_id=file_id, file_unique_id=f"u{file_id}", width=100, height=100
                )
            ],
        )
        self._bind(message)
        await self.feed(Update(update_id=update_id, message=message))

    async def click(self, user_id: int, callback_data: str) -> None:
        """Пользователь нажал inline-кнопку."""
        update_id = self._next_id()
        message = Message(
            message_id=update_id,
            date=dt.datetime.now(),
            chat=Chat(id=user_id, type="private"),
            from_user=User(
                id=BOT_ID, is_bot=True, first_name="SantaBot", username=BOT_USERNAME
            ),
            text="(сообщение бота)",
        )
        callback = CallbackQuery(
            id=str(update_id),
            from_user=self._user(user_id),
            chat_instance="test-chat-instance",
            message=message,
            data=callback_data,
        )
        self._bind(message, callback)
        await self.feed(Update(update_id=update_id, callback_query=callback))

    # ---------------------------------------------------------------- чтение

    def sent(self, user_id: int) -> list[str]:
        """Все тексты/подписи, отправленные этому пользователю."""
        result: list[str] = []
        for call in self.session.calls:
            if getattr(call, "chat_id", None) != user_id:
                continue
            text = getattr(call, "text", None) or getattr(call, "caption", None)
            if isinstance(text, str):
                result.append(text)
        return result

    def outbox(self, user_id: int) -> str:
        """Всё, что бот отправил пользователю, одной строкой — удобно искать."""
        return "\n".join(self.sent(user_id))

    def last(self, user_id: int) -> str:
        texts = self.sent(user_id)
        return texts[-1] if texts else ""

    def sent_methods(self, name: str) -> list[Any]:
        return [call for call in self.session.calls if type(call).__name__ == name]

    def reply_labels(self, user_id: int) -> list[str]:
        """Подписи всех кнопок нижней клавиатуры, которые получал пользователь."""
        labels: list[str] = []
        for call in self.session.calls:
            if getattr(call, "chat_id", None) != user_id:
                continue
            keyboard = getattr(getattr(call, "reply_markup", None), "keyboard", None)
            if keyboard:
                labels.extend(button.text for row in keyboard for button in row)
        return labels

    def last_reply_keyboard(self, user_id: int) -> list[str]:
        """Кнопки последней присланной клавиатуры (актуальное меню)."""
        labels: list[str] = []
        for call in self.session.calls:
            if getattr(call, "chat_id", None) != user_id:
                continue
            keyboard = getattr(getattr(call, "reply_markup", None), "keyboard", None)
            if keyboard:
                labels = [button.text for row in keyboard for button in row]
        return labels
