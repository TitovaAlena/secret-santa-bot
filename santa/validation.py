"""Проверка того, что написал пользователь.

Зачем отдельный модуль: правила проверки должны быть в одном месте,
чтобы одинаково работать и при регистрации, и при редактировании данных,
и в тестах. Здесь нет Telegram — только строки.
"""

from __future__ import annotations

MIN_NAME_LEN = 2
MAX_NAME_LEN = 100

MIN_ADDRESS_LEN = 5
MAX_ADDRESS_LEN = 300

MAX_WISHES_LEN = 600
MAX_TITLE_LEN = 64
MAX_WELCOME_LEN = 1000
MAX_BUDGET_LEN = 100
MAX_DATE_LEN = 64
MAX_BROADCAST_LEN = 3500
MAX_TARGET_MESSAGE_LEN = 3000
MAX_TARGET_CAPTION_LEN = 900

#: Коды служб доставки, которые понимает бот.
DELIVERY_SERVICES = ("ozon", "wb", "other")

#: Что можно прислать вместо значения, чтобы стереть поле.
CLEAR_TOKENS = frozenset({"-", "—", "нет", "очистить"})


class ValidationError(ValueError):
    """Ввод не подошёл; текст исключения можно показать пользователю."""


def _normalize(raw: str | None) -> str:
    """Убирает лишние пробелы и переводы строк по краям и внутри."""
    return " ".join((raw or "").split())


def _is_clear(raw: str | None) -> bool:
    return (raw or "").strip().lower() in CLEAR_TOKENS


def _optional_text(raw: str | None, *, max_len: int, what: str) -> str:
    """Необязательное поле: пустое значение разрешено, «-» очищает."""
    if _is_clear(raw):
        return ""
    value = " ".join((raw or "").split())
    if len(value) > max_len:
        raise ValidationError(f"{what}: слишком длинно, до {max_len} символов.")
    return value


def clean_full_name(raw: str | None) -> str:
    """ФИО для подписи подарка: «Иванов Иван» или имя, которое знают коллеги."""
    value = _normalize(raw)
    if len(value) < MIN_NAME_LEN:
        raise ValidationError("Слишком коротко: напишите имя и фамилию, чтобы вас узнали.")
    if len(value) > MAX_NAME_LEN:
        raise ValidationError(f"Слишком длинно: до {MAX_NAME_LEN} символов.")
    if not any(ch.isalpha() for ch in value):
        raise ValidationError("В имени должны быть буквы.")
    return value


def clean_pickup_address(raw: str | None) -> str:
    """Адрес пункта выдачи: свободный текст, но с разумными границами."""
    value = " ".join((raw or "").split())
    if len(value) < MIN_ADDRESS_LEN:
        raise ValidationError(
            "Слишком коротко. Напишите город, улицу, номер пункта выдачи — "
            "так подарок точно дойдёт."
        )
    if len(value) > MAX_ADDRESS_LEN:
        raise ValidationError(f"Слишком длинно: до {MAX_ADDRESS_LEN} символов.")
    return value


def clean_service(raw: str | None) -> str:
    value = (raw or "").strip().lower()
    if value not in DELIVERY_SERVICES:
        raise ValidationError("Выберите службу доставки кнопкой ниже.")
    return value


def clean_wishes(raw: str | None) -> str:
    """Пожелания для Санты. Поле необязательное: пусто или «-» — значит нет."""
    return _optional_text(raw, max_len=MAX_WISHES_LEN, what="Пожелания")


def clean_room_title(raw: str | None) -> str:
    value = _normalize(raw)
    if not value:
        raise ValidationError("Название не может быть пустым.")
    if len(value) > MAX_TITLE_LEN:
        raise ValidationError(f"Название короче: до {MAX_TITLE_LEN} символов.")
    return value


def clean_welcome_text(raw: str | None) -> str:
    value = (raw or "").strip()
    if not value:
        raise ValidationError("Приветствие не может быть пустым.")
    if len(value) > MAX_WELCOME_LEN:
        raise ValidationError(f"Приветствие короче: до {MAX_WELCOME_LEN} символов.")
    return value


def clean_budget(raw: str | None) -> str:
    """Бюджет — свободный текст: «до 1000 ₽», «800–1000 ₽ без доставки»."""
    return _optional_text(raw, max_len=MAX_BUDGET_LEN, what="Бюджет")


def clean_deadline(raw: str | None) -> str:
    """Срок отправки подарка — свободный текст: «до 20 декабря»."""
    return _optional_text(raw, max_len=MAX_DATE_LEN, what="Срок отправки")


def clean_event_date(raw: str | None) -> str:
    """Дата вручения — свободный текст: «25 декабря, 18:00, переговорка»."""
    return _optional_text(raw, max_len=MAX_DATE_LEN, what="Дата вручения")


def clean_broadcast(raw: str | None) -> str:
    value = (raw or "").strip()
    if not value:
        raise ValidationError("Пустое сообщение отправлять не будем — напишите текст.")
    if len(value) > MAX_BROADCAST_LEN:
        raise ValidationError(f"Слишком длинно: до {MAX_BROADCAST_LEN} символов.")
    return value


def clean_target_message(raw: str | None) -> str:
    value = (raw or "").strip()
    if not value:
        raise ValidationError("Пустое сообщение отправлять не будем.")
    if len(value) > MAX_TARGET_MESSAGE_LEN:
        raise ValidationError(f"Слишком длинно: до {MAX_TARGET_MESSAGE_LEN} символов.")
    return value


def clean_target_caption(raw: str | None) -> str:
    value = (raw or "").strip()
    if len(value) > MAX_TARGET_CAPTION_LEN:
        raise ValidationError(f"Подпись к фото слишком длинная: до {MAX_TARGET_CAPTION_LEN} символов.")
    return value
