#!/usr/bin/env python3
"""Точка входа. Запуск: python run.py

Что здесь происходит по шагам:
1. читаем .env → получаем токен и ID организатора;
2. открываем SQLite и создаём таблицы, если их нет;
3. создаём Bot и Dispatcher;
4. подключаем роутеры с обработчиками (порядок важен!);
5. запускаем long polling — бот сам спрашивает у Telegram новые сообщения.
"""

from __future__ import annotations

import asyncio
import logging
import sys

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import BotCommand, ErrorEvent

from santa import texts
from santa.config import ConfigError, load_config
from santa.db import Database
from santa.handlers import common, fallback, organizer, participant

logger = logging.getLogger(__name__)

#: Команды в меню «/» у поля ввода.
BOT_COMMANDS = [
    BotCommand(command="start", description="Главное меню"),
    BotCommand(command="help", description="Как пользоваться ботом"),
    BotCommand(command="cancel", description="Отменить ввод"),
    BotCommand(command="privacy", description="Какие данные хранит бот"),
]


def setup_logging(level: str) -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s  %(levelname)-8s %(name)s: %(message)s",
    )
    # Логи aiogram бывают очень шумными — приглушаем до предупреждений.
    logging.getLogger("aiogram.event").setLevel(logging.WARNING)


async def on_error(event: ErrorEvent) -> None:
    """Глобальный перехватчик: бот не «падает» от одной ошибки в хендлере."""
    logger.exception("Ошибка при обработке апдейта", exc_info=event.exception)
    message = event.update.message
    if message is not None:
        try:
            # parse_mode=None: текст с эмодзи и без разметки — точно отправится.
            await message.answer(texts.SOMETHING_WENT_WRONG, parse_mode=None)
        except Exception:  # noqa: BLE001 - сообщить об ошибке тоже может не выйти
            logger.debug("Не удалось сообщить пользователю об ошибке")


def build_dispatcher(db: Database, config: object, bot_username: str) -> Dispatcher:
    """Собирает Dispatcher со всеми роутерами.

    Вынесено в отдельную функцию, чтобы это можно было проверить в тестах
    и в проверочных скриптах — без подключения к Telegram.
    """
    dp = Dispatcher(storage=MemoryStorage())
    # Всё, что положено в Dispatcher по ключу, приходит в хендлеры
    # параметрами с тем же именем (db, config, bot_username).
    dp["db"] = db
    dp["config"] = config
    dp["bot_username"] = bot_username

    # Порядок роутеров = порядок проверки. Общие команды идут первыми,
    # «ловушка для всего непонятного» — последней.
    dp.include_router(common.router)
    dp.include_router(participant.router)
    dp.include_router(organizer.router)
    dp.include_router(fallback.router)
    return dp


async def main() -> None:
    try:
        config = load_config()
    except ConfigError as exc:
        print(f"❌ {exc}", file=sys.stderr)
        raise SystemExit(1) from exc

    setup_logging(config.log_level)

    db = Database(config.db_path)
    await db.connect()
    logger.info("База данных: %s", config.db_path)

    bot = Bot(
        token=config.bot_token,
        default=DefaultBotProperties(
            # HTML по умолчанию: жирный текст и ссылки в сообщениях.
            parse_mode=ParseMode.HTML,
            # Не разворачивать превью ссылок — сообщения выглядят аккуратнее.
            link_preview_is_disabled=True,
        ),
    )

    me = await bot.me()
    logger.info("Запускаюсь как @%s (id=%s)", me.username, me.id)

    dp = build_dispatcher(db, config, me.username)

    error_observer = getattr(dp, "errors", None)
    if error_observer is not None and hasattr(error_observer, "register"):
        error_observer.register(on_error)
    else:  # pragma: no cover - зависит от версии aiogram
        logger.warning("Глобальный обработчик ошибок недоступен в этой версии aiogram")

    await bot.set_my_commands(BOT_COMMANDS)
    # Long polling: снимаем вебхук, чтобы Telegram не мешал получать апдейты.
    await bot.delete_webhook(drop_pending_updates=True)

    logger.info("Слушаю Telegram. Остановить — Ctrl+C")
    try:
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        await db.close()
        await bot.session.close()
        logger.info("Бот остановлен, база закрыта")


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nОстановлено пользователем.")
