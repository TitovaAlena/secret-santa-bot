"""Тесты слоя данных: комнаты (их теперь может быть много), участники,
пожелания, бюджет/даты, жеребьёвка, организаторы и миграция старой базы."""

from __future__ import annotations

import asyncio
from pathlib import Path

import aiosqlite
import pytest

from santa.db import Database


def _run(coro):  # noqa: ANN001, ANN202
    return asyncio.run(coro)


def test_room_lifecycle(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = Database(tmp_path / "santa.db")
        await db.connect()
        try:
            room = await db.create_room(1, "Новый год", "Привет, {name}!")
            assert len(room.code) == 6
            assert room.status == "collecting"
            assert not room.is_drawn
            assert room.budget == "" and room.gift_deadline == ""

            # Код ищем без учёта регистра — люди вводят его руками.
            found = await db.get_room_by_code(room.code.lower())
            assert found is not None and found.id == room.id

            await db.update_room(
                room.id,
                title="Новый год 2026",
                welcome_text="Здравствуйте, {name}",
                budget="до 1000 ₽",
                gift_deadline="до 20 декабря",
                event_date="25 декабря",
            )
            updated = await db.get_room_by_id(room.id)
            assert updated is not None
            assert updated.title == "Новый год 2026"
            assert updated.budget == "до 1000 ₽"
            assert updated.event_date == "25 декабря"

            # Незнакомое поле обновлять нельзя — защита от опечаток и инъекций.
            with pytest.raises(ValueError):
                await db.update_room(room.id, hacker="x")
        finally:
            await db.close()

    _run(scenario())


def test_several_rooms_per_organizer(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = Database(tmp_path / "santa.db")
        await db.connect()
        try:
            first = await db.create_room(1, "Команда", "Привет")
            second = await db.create_room(1, "Семья", "Привет")
            assert first.id != second.id

            rooms = await db.list_rooms_by_organizer(1)
            assert [room.title for room in rooms] == ["Команда", "Семья"]
            assert await db.list_rooms_by_organizer(2) == []

            # Активная комната хранится отдельно и переключается.
            await db.set_active_room(1, first.id)
            assert await db.get_active_room_id(1) == first.id
            await db.set_active_room(1, second.id)
            assert await db.get_active_room_id(1) == second.id
        finally:
            await db.close()

    _run(scenario())


def test_organizers_bootstrap(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = Database(tmp_path / "santa.db")
        await db.connect()
        try:
            assert not await db.has_organizers()
            # Первый становится организатором, второй — уже нет.
            assert await db.add_first_organizer(10) is True
            assert await db.add_first_organizer(20) is False
            assert await db.is_organizer(10)
            assert not await db.is_organizer(20)
        finally:
            await db.close()

    _run(scenario())


def test_participant_upsert_and_draw(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = Database(tmp_path / "santa.db")
        await db.connect()
        try:
            room = await db.create_room(1, "Игра", "Привет")

            first = await db.upsert_participant(
                room.id, 501, "user_501", "Иванов Иван", "ozon", "ПВЗ №1", "чай"
            )
            # Повторная запись — это обновление, а не дубль.
            second = await db.upsert_participant(
                room.id, 501, "user_501", "Иванов И. И.", "wb", "ПВЗ №2", "настолки"
            )
            assert first.id == second.id
            assert second.full_name == "Иванов И. И."
            assert second.delivery_service == "wb"
            assert second.wishes == "настолки"
            assert await db.count_participants(room.id) == 1

            await db.upsert_participant(room.id, 502, None, "Петрова Анна", "wb", "ПВЗ №3")
            await db.upsert_participant(room.id, 503, None, "Сидоров Пётр", "ozon", "ПВЗ №4")
            participants = await db.list_participants(room.id)
            assert [p.full_name for p in participants] == [
                "Иванов И. И.",
                "Петрова Анна",
                "Сидоров Пётр",
            ]

            # Точечное обновление одного поля не трогает остальные.
            await db.update_participant(participants[0].id, wishes="только книги")
            refreshed = await db.get_participant(room.id, 501)
            assert refreshed is not None
            assert refreshed.wishes == "только книги"
            assert refreshed.full_name == "Иванов И. И."

            pairs = [
                (person.id, participants[(index + 1) % 3].id)
                for index, person in enumerate(participants)
            ]
            await db.save_assignments(room.id, pairs)

            drawn = await db.get_room_by_id(room.id)
            assert drawn is not None and drawn.is_drawn
            assert await db.count_assignments(room.id) == 3

            target = await db.get_target(room.id, participants[0].id)
            assert target is not None and target.id == participants[1].id

            # Обратный поиск: кто Санта этого участника.
            santa = await db.get_santa_of(room.id, participants[1].id)
            assert santa is not None and santa.id == participants[0].id

            await db.clear_assignments(room.id)
            assert await db.count_assignments(room.id) == 0
            cleared = await db.get_room_by_id(room.id)
            assert cleared is not None and not cleared.is_drawn

            await db.log_message(room.id, 501, 502, "text")
        finally:
            await db.close()

    _run(scenario())


def test_participations_in_several_rooms(tmp_path: Path) -> None:
    async def scenario() -> None:
        db = Database(tmp_path / "santa.db")
        await db.connect()
        try:
            team = await db.create_room(1, "Команда", "Привет")
            family = await db.create_room(1, "Семья", "Привет")

            assert await db.list_participations(777) == []
            await db.upsert_participant(team.id, 777, "u777", "Тестов Тест", "other", "ПВЗ")
            await db.upsert_participant(family.id, 777, "u777", "Тестов Тест", "other", "ПВЗ")

            participations = await db.list_participations(777)
            assert [room.title for room, _ in participations] == ["Команда", "Семья"]
        finally:
            await db.close()

    _run(scenario())


#: Схема «старой» версии бота: без бюджета, дат, пожеланий и с UNIQUE-индексом,
#: который запрещал организатору иметь больше одной комнаты.
OLD_SCHEMA = """
CREATE TABLE rooms (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    code          TEXT    NOT NULL UNIQUE,
    title         TEXT    NOT NULL,
    welcome_text  TEXT    NOT NULL,
    organizer_id  INTEGER NOT NULL,
    status        TEXT    NOT NULL DEFAULT 'collecting',
    drawn_at      TEXT,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);
CREATE UNIQUE INDEX idx_rooms_organizer ON rooms (organizer_id);
CREATE TABLE participants (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id          INTEGER NOT NULL,
    tg_id            INTEGER NOT NULL,
    tg_username      TEXT,
    full_name        TEXT    NOT NULL,
    delivery_service TEXT    NOT NULL,
    pickup_address   TEXT    NOT NULL,
    created_at       TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (room_id, tg_id)
);
"""


def test_migration_from_old_database(tmp_path: Path) -> None:
    """База прошлой версии должна «догнаться» до новой схемы без потери данных."""

    async def scenario() -> None:
        path = tmp_path / "old.db"
        async with aiosqlite.connect(path) as conn:
            await conn.executescript(OLD_SCHEMA)
            await conn.execute(
                "INSERT INTO rooms (code, title, welcome_text, organizer_id) "
                "VALUES ('OLD123', 'Старая игра', 'Привет', 42)"
            )
            await conn.execute(
                "INSERT INTO participants (room_id, tg_id, full_name, delivery_service, "
                "pickup_address) VALUES (1, 555, 'Старый Участник', 'ozon', 'ПВЗ №9')"
            )
            await conn.commit()

        db = Database(path)
        await db.connect()
        try:
            # Данные на месте, новые колонки добавились с пустыми значениями.
            old_room = await db.get_room_by_code("OLD123")
            assert old_room is not None
            assert old_room.title == "Старая игра"
            assert old_room.budget == "" and old_room.gift_deadline == ""

            old_person = await db.get_participant(old_room.id, 555)
            assert old_person is not None
            assert old_person.wishes == ""

            # Главное: старого UNIQUE-индекса больше нет — можно вторую комнату.
            second = await db.create_room(42, "Вторая игра", "Привет")
            assert len(await db.list_rooms_by_organizer(42)) == 2
            assert second.id != old_room.id
        finally:
            await db.close()

    _run(scenario())
