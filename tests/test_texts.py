"""Тесты текстов и выгрузки: экранирование, условия игры, нарезка, CSV."""

from __future__ import annotations

import csv
import io

from santa import texts
from santa.db import Participant, Room
from santa.export import participants_csv


def _room(**overrides: object) -> Room:
    values: dict[str, object] = {
        "id": 1,
        "code": "ABC123",
        "title": "Новый год",
        "welcome_text": "Привет, {name}!",
        "organizer_id": 1,
        "budget": "",
        "gift_deadline": "",
        "event_date": "",
        "status": "collecting",
        "drawn_at": None,
    }
    values.update(overrides)
    return Room(**values)  # type: ignore[arg-type]


def _participant(index: int = 1, **overrides: object) -> Participant:
    values: dict[str, object] = {
        "id": index,
        "room_id": 1,
        "tg_id": 1000 + index,
        "tg_username": f"user_{index}" if index % 2 else None,
        "full_name": f"Участник {index}",
        "delivery_service": "ozon",
        "pickup_address": f"ПВЗ №{index}",
        "wishes": "Люблю чай и настолки",
    }
    values.update(overrides)
    return Participant(**values)  # type: ignore[arg-type]


def test_escaping_protects_html() -> None:
    # Если не экранировать, Telegram ответит «can't parse entities».
    assert texts.esc("<b>не жирный</b>") == "&lt;b&gt;не жирный&lt;/b&gt;"
    assert texts.esc("Мария & Ко") == "Мария &amp; Ко"


def test_render_welcome_substitutes_placeholders() -> None:
    room = _room(budget="до 1000 ₽", gift_deadline="до 20 декабря", event_date="25 декабря")
    template = "{name}, играем в «{room}». Бюджет {budget}, отправить {deadline}, вручение {event}."
    result = texts.render_welcome(template, name="Иванов Иван", room=room)
    assert "Иванов Иван" in result
    assert "Новый год" in result
    assert "до 1000 ₽" in result
    assert "25 декабря" in result
    assert "{" not in result


def test_render_welcome_survives_broken_braces() -> None:
    # Организатор может написать что угодно — str.format здесь бы упал.
    template = "Привет, {name}! Твой бюджет {1000} ₽ и {странная скобка"
    result = texts.render_welcome(template, name="Аня", room=_room())
    assert result.startswith("Привет, Аня!")
    assert "{1000}" in result


def test_room_rules_are_optional() -> None:
    assert texts.room_rules(_room()) == ""
    assert texts.rules_lines(_room()) == []

    filled = _room(budget="до 1000 ₽", event_date="25 декабря")
    rules = texts.room_rules(filled)
    assert "до 1000 ₽" in rules
    assert "25 декабря" in rules
    assert "Отправить" not in rules, "пустые условия не показываем"


def test_room_rules_escape_only_for_html() -> None:
    room = _room(budget="<1000 ₽>")
    assert "&lt;1000 ₽&gt;" in texts.room_rules(room, html=True)
    assert "<1000 ₽>" in texts.room_rules(room, html=False)


def test_welcome_message_adds_rules() -> None:
    room = _room(budget="до 1000 ₽")
    message = texts.welcome_message(room, _participant(1))
    assert "Привет, Участник 1!" in message
    assert "до 1000 ₽" in message


def test_split_message_respects_limit() -> None:
    long_text = "\n".join(f"Строка номер {index}" for index in range(500))
    parts = texts.split_message(long_text, limit=500)
    assert len(parts) > 1
    assert all(len(part) <= 500 for part in parts)
    assert "".join(parts) == long_text


def test_split_message_keeps_short_text_whole() -> None:
    assert texts.split_message("коротко") == ["коротко"]


def test_csv_is_excel_friendly() -> None:
    payload = participants_csv([_participant(1), _participant(2)])
    # BOM в начале — иначе Excel покажет кириллицу «кракозябрами».
    assert payload.startswith("\ufeff".encode())

    decoded = payload.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(decoded), delimiter=";"))
    assert rows[0] == [
        "№",
        "ФИО",
        "Служба доставки",
        "Пункт выдачи",
        "Пожелания",
        "Telegram ID",
        "Username",
    ]
    assert rows[1][1] == "Участник 1"
    assert rows[1][2] == "Ozon"
    assert rows[1][4] == "Люблю чай и настолки"
    assert rows[1][6] == "@user_1"
    assert rows[2][6] == ""


def test_target_card_shows_wishes_and_rules() -> None:
    room = _room(budget="до 1000 ₽", gift_deadline="до 20 декабря")
    card = texts.target_card(_participant(3), room)
    assert "Участник 3" in card
    assert "Ozon" in card
    assert "ПВЗ №3" in card
    assert "Люблю чай и настолки" in card
    assert "до 1000 ₽" in card
    assert "до 20 декабря" in card


def test_target_card_without_wishes_says_so() -> None:
    card = texts.target_card(_participant(4, wishes=""), _room())
    assert "Пожелания не заполнены" in card


def test_participant_card_reminds_about_wishes() -> None:
    assert "не заполнены" in texts.participant_card(_participant(5, wishes=""))
    assert "Люблю чай и настолки" in texts.participant_card(_participant(5))


def test_invitation_for_chat_contains_rules() -> None:
    room = _room(budget="до 1000 ₽", gift_deadline="до 20 декабря")
    invitation = texts.invitation_for_chat(room=room, link="https://t.me/bot?start=ABC123")
    assert "до 1000 ₽" in invitation
    assert "до 20 декабря" in invitation
    assert room.code in invitation
    assert "https://t.me/bot?start=ABC123" in invitation
