"""Настройки бота.

Все секреты и «переключатели» живут в файле .env рядом с проектом
(образец — .env.example). В коде мы их только читаем.

Почему так: токен нельзя хранить в репозитории. Если токен попадёт
в git — бота сможет перехватить любой.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

# Корень проекта: .../secret-santa-bot (на уровень выше пакета santa/)
BASE_DIR = Path(__file__).resolve().parent.parent
ENV_PATH = BASE_DIR / ".env"

DEFAULT_DB_PATH = "data/santa.db"


class ConfigError(RuntimeError):
    """Настройки отсутствуют или заполнены неверно."""


@dataclass(frozen=True)
class Config:
    """Настройки, которые нужны боту во время работы."""

    bot_token: str
    organizer_ids: frozenset[int]
    db_path: Path
    log_level: str = "INFO"

    def is_organizer(self, tg_id: int) -> bool:
        """Организатор ли это по «ручному» списку из .env.

        Полная проверка (список из .env + база) — в `ui.is_organizer`,
        потому что базе нужен await.
        """
        return tg_id in self.organizer_ids


def _parse_organizer_ids(raw: str) -> frozenset[int]:
    # Разрешаем и запятые, и точки с запятой — чтобы не спотыкаться на раскладке.
    parts = [p.strip() for p in raw.replace(";", ",").split(",")]
    ids: set[int] = set()
    for part in parts:
        if not part:
            continue
        if not part.lstrip("-").isdigit():
            raise ConfigError(
                f"ORGANIZER_IDS: «{part}» не похоже на Telegram ID. "
                "ID — это число, например 123456789."
            )
        ids.add(int(part))
    return frozenset(ids)


def load_config(env_path: Path | None = None) -> Config:
    """Читает .env и возвращает готовый Config.

    Функция падает с понятным текстом, если что-то не заполнено:
    лучше упасть на старте, чем получить загадочную ошибку в середине игры.
    """
    path = env_path or ENV_PATH
    load_dotenv(path)

    token = (os.getenv("BOT_TOKEN") or "").strip()
    if not token:
        raise ConfigError(
            "Не задан BOT_TOKEN. Скопируйте .env.example в .env и вставьте токен, "
            "который выдал @BotFather."
        )
    if ":" not in token or not token.split(":", 1)[0].isdigit():
        raise ConfigError(
            "BOT_TOKEN выглядит неправильно. Ожидается строка вида "
            "123456789:AAH... (число, двоеточие, длинный набор символов)."
        )

    organizer_ids = _parse_organizer_ids(os.getenv("ORGANIZER_IDS") or "")
    # ORGANIZER_IDS — необязательный «ручной» список. Если он пуст, бот сам
    # назначит организатором того, кто первым запустит его командой /start
    # (без кода комнаты). Подробности — в santa/ui.py, функция
    # try_bootstrap_organizer.

    raw_db_path = (os.getenv("DB_PATH") or DEFAULT_DB_PATH).strip()
    db_path = Path(raw_db_path)
    if not db_path.is_absolute():
        db_path = BASE_DIR / db_path

    return Config(
        bot_token=token,
        organizer_ids=organizer_ids,
        db_path=db_path,
        log_level=(os.getenv("LOG_LEVEL") or "INFO").strip().upper(),
    )
