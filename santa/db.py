"""Работа с базой данных (SQLite через aiosqlite).

Правила этого файла:
1. **Весь SQL проекта живёт здесь.** Хендлеры не пишут SQL — они вызывают
   методы класса Database. Так проще искать ошибки: сломалось — смотри один файл.
2. **Наружу отдаём dataclass-объекты** (Room, Participant), а не строки.
3. **Асинхронность.** aiosqlite не блокирует event loop, пока диск работает.

Про миграции: база может остаться от прошлой версии бота. Поэтому после
создания таблиц мы проверяем, какие колонки уже есть, и добавляем недостающие
(`ALTER TABLE ... ADD COLUMN`). Это самый простой и предсказуемый способ
обновлять схему без отдельного фреймворка миграций.
"""

from __future__ import annotations

import secrets
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import aiosqlite

# Алфавит для кода комнаты: без похожих символов (0/O, 1/I/L),
# чтобы код можно было продиктовать голосом и не перепутать.
CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
CODE_ATTEMPTS = 20

#: Какие поля комнаты разрешено менять через update_room().
ROOM_EDITABLE_FIELDS = frozenset(
    {"title", "welcome_text", "budget", "gift_deadline", "event_date"}
)

#: Какие поля участника разрешено менять через update_participant().
PARTICIPANT_EDITABLE_FIELDS = frozenset(
    {"full_name", "delivery_service", "pickup_address", "wishes"}
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS rooms (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    code          TEXT    NOT NULL UNIQUE,
    title         TEXT    NOT NULL,
    welcome_text  TEXT    NOT NULL,
    organizer_id  INTEGER NOT NULL,
    budget        TEXT    NOT NULL DEFAULT '',
    gift_deadline TEXT    NOT NULL DEFAULT '',
    event_date    TEXT    NOT NULL DEFAULT '',
    status        TEXT    NOT NULL DEFAULT 'collecting',
    drawn_at      TEXT,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS participants (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id          INTEGER NOT NULL REFERENCES rooms (id) ON DELETE CASCADE,
    tg_id            INTEGER NOT NULL,
    tg_username      TEXT,
    full_name        TEXT    NOT NULL,
    delivery_service TEXT    NOT NULL,
    pickup_address   TEXT    NOT NULL,
    wishes           TEXT    NOT NULL DEFAULT '',
    created_at       TEXT    NOT NULL DEFAULT (datetime('now')),
    -- Один человек не может зарегистрироваться в комнате дважды.
    UNIQUE (room_id, tg_id)
);

CREATE TABLE IF NOT EXISTS assignments (
    room_id              INTEGER NOT NULL REFERENCES rooms (id) ON DELETE CASCADE,
    santa_participant_id INTEGER NOT NULL REFERENCES participants (id) ON DELETE CASCADE,
    target_participant_id INTEGER NOT NULL REFERENCES participants (id) ON DELETE CASCADE,
    created_at           TEXT    NOT NULL DEFAULT (datetime('now')),
    -- У одного Санты ровно один подопечный...
    PRIMARY KEY (room_id, santa_participant_id),
    -- ...и у одного подопечного ровно один Санта.
    UNIQUE (room_id, target_participant_id)
);

-- Журнал анонимных сообщений: только факт отправки, без текста.
CREATE TABLE IF NOT EXISTS message_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id    INTEGER NOT NULL,
    sender_id  INTEGER NOT NULL,
    recipient_id INTEGER NOT NULL,
    kind       TEXT    NOT NULL,
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Кто может управлять игрой. Заполняется автоматически (первый, кто запустил
-- бота) или вручную через ORGANIZER_IDS в .env.
CREATE TABLE IF NOT EXISTS organizers (
    tg_id      INTEGER PRIMARY KEY,
    created_at TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Какая комната «открыта» у человека прямо сейчас (у организатора и у
-- участника это одна и та же запись, но смысл разный).
CREATE TABLE IF NOT EXISTS active_rooms (
    tg_id   INTEGER PRIMARY KEY,
    room_id INTEGER NOT NULL REFERENCES rooms (id) ON DELETE CASCADE
);
"""


@dataclass(frozen=True)
class Room:
    """Комната = одна игра «Тайный Санта»."""

    id: int
    code: str
    title: str
    welcome_text: str
    organizer_id: int
    budget: str
    gift_deadline: str
    event_date: str
    status: str
    drawn_at: str | None

    @property
    def is_drawn(self) -> bool:
        """Жеребьёвка уже проведена? После неё новые участники не принимаются."""
        return self.status == "drawn"


@dataclass(frozen=True)
class Participant:
    """Участник комнаты."""

    id: int
    room_id: int
    tg_id: int
    tg_username: str | None
    full_name: str
    delivery_service: str
    pickup_address: str
    wishes: str


def generate_code() -> str:
    """Случайный код комнаты, например «K7M2QX»."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def _to_room(row: aiosqlite.Row) -> Room:
    return Room(
        id=row["id"],
        code=row["code"],
        title=row["title"],
        welcome_text=row["welcome_text"],
        organizer_id=row["organizer_id"],
        budget=row["budget"],
        gift_deadline=row["gift_deadline"],
        event_date=row["event_date"],
        status=row["status"],
        drawn_at=row["drawn_at"],
    )


def _to_participant(row: aiosqlite.Row) -> Participant:
    return Participant(
        id=row["id"],
        room_id=row["room_id"],
        tg_id=row["tg_id"],
        tg_username=row["tg_username"],
        full_name=row["full_name"],
        delivery_service=row["delivery_service"],
        pickup_address=row["pickup_address"],
        wishes=row["wishes"],
    )


def _build_update(fields: dict[str, str], allowed: frozenset[str]) -> tuple[str, list[str]]:
    """Собирает «SET a = ?, b = ?» из словаря, пропуская только разрешённые поля.

    Имена колонок подставляются в SQL строкой, поэтому берём их ТОЛЬКО из
    белого списка — значения всегда идут параметрами (?), это защита от
    SQL-инъекций.
    """
    unknown = set(fields) - allowed
    if unknown:
        raise ValueError(f"Нельзя обновлять поля: {', '.join(sorted(unknown))}")
    clause = ", ".join(f"{name} = ?" for name in fields)
    return clause, list(fields.values())


class Database:
    """Тонкая обёртка над SQLite. Один экземпляр на всё приложение."""

    def __init__(self, path: Path) -> None:
        self._path = path
        self._conn: aiosqlite.Connection | None = None

    # ------------------------------------------------------------------ жизнь

    async def connect(self) -> None:
        """Открывает файл базы, создаёт таблицы и доводит схему до актуальной."""
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = await aiosqlite.connect(self._path)
        # Строки ведут себя как словари: row["title"].
        self._conn.row_factory = aiosqlite.Row
        # Внешние ключи по умолчанию выключены в SQLite — включаем руками.
        await self._conn.execute("PRAGMA foreign_keys = ON")
        # WAL позволяет читать базу, пока в неё пишут.
        await self._conn.execute("PRAGMA journal_mode = WAL")
        await self._conn.executescript(SCHEMA)
        await self._migrate()
        await self._conn.commit()

    async def _migrate(self) -> None:
        """Догоняет схему старой базы до текущей версии."""
        # В первой версии бота у организатора могла быть только одна комната —
        # это обеспечивал UNIQUE-индекс. Теперь комнат может быть много,
        # поэтому индекс пересоздаём как обычный (не уникальный).
        await self.conn.execute("DROP INDEX IF EXISTS idx_rooms_organizer")
        await self.conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_rooms_organizer ON rooms (organizer_id)"
        )

        # Колонки, которых могло не быть в базе прошлой версии.
        await self._ensure_column("rooms", "budget", "TEXT NOT NULL DEFAULT ''")
        await self._ensure_column("rooms", "gift_deadline", "TEXT NOT NULL DEFAULT ''")
        await self._ensure_column("rooms", "event_date", "TEXT NOT NULL DEFAULT ''")
        await self._ensure_column("participants", "wishes", "TEXT NOT NULL DEFAULT ''")

    async def _ensure_column(self, table: str, column: str, definition: str) -> None:
        cursor = await self.conn.execute(f"PRAGMA table_info({table})")
        rows = await cursor.fetchall()
        await cursor.close()
        if column not in {row["name"] for row in rows}:
            # Имена таблицы и колонки — наши собственные константы из кода,
            # пользователь в них попасть не может.
            await self.conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
            await self.conn.commit()

    async def close(self) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def conn(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise RuntimeError("База не подключена: сначала вызовите await db.connect().")
        return self._conn

    # ------------------------------------------------------------- организаторы

    async def is_organizer(self, tg_id: int) -> bool:
        cursor = await self.conn.execute(
            "SELECT 1 FROM organizers WHERE tg_id = ?", (tg_id,)
        )
        row = await cursor.fetchone()
        await cursor.close()
        return row is not None

    async def add_first_organizer(self, tg_id: int) -> bool:
        """Делает человека организатором, только если организаторов ещё нет.

        Возвращает True, если назначение произошло именно сейчас.
        Один SQL-запрос вместо «проверить и вставить» — так нет гонки, когда
        два человека нажимают /start одновременно и оба становятся
        организаторами.
        """
        cursor = await self.conn.execute(
            "INSERT INTO organizers (tg_id) "
            "SELECT ? WHERE NOT EXISTS (SELECT 1 FROM organizers)",
            (tg_id,),
        )
        await self.conn.commit()
        return cursor.rowcount > 0

    async def has_organizers(self) -> bool:
        cursor = await self.conn.execute("SELECT COUNT(*) AS cnt FROM organizers")
        row = await cursor.fetchone()
        await cursor.close()
        return bool(row and int(row["cnt"]) > 0)

    # ------------------------------------------------------------------ комнаты

    async def get_room_by_id(self, room_id: int) -> Room | None:
        cursor = await self.conn.execute("SELECT * FROM rooms WHERE id = ?", (room_id,))
        row = await cursor.fetchone()
        await cursor.close()
        return _to_room(row) if row else None

    async def get_room_by_code(self, code: str) -> Room | None:
        # Код вводится руками — приводим к верхнему регистру и убираем пробелы.
        normalized = (code or "").strip().upper()
        cursor = await self.conn.execute("SELECT * FROM rooms WHERE code = ?", (normalized,))
        row = await cursor.fetchone()
        await cursor.close()
        return _to_room(row) if row else None

    async def list_rooms_by_organizer(self, organizer_id: int) -> list[Room]:
        cursor = await self.conn.execute(
            "SELECT * FROM rooms WHERE organizer_id = ? ORDER BY id", (organizer_id,)
        )
        rows = await cursor.fetchall()
        await cursor.close()
        return [_to_room(row) for row in rows]

    async def create_room(self, organizer_id: int, title: str, welcome_text: str) -> Room:
        """Создаёт комнату, подбирая свободный код."""
        for _ in range(CODE_ATTEMPTS):
            code = generate_code()
            try:
                cursor = await self.conn.execute(
                    "INSERT INTO rooms (code, title, welcome_text, organizer_id) "
                    "VALUES (?, ?, ?, ?)",
                    (code, title, welcome_text, organizer_id),
                )
                await self.conn.commit()
            except aiosqlite.IntegrityError:
                # Код заняли — пробуем другой.
                await self.conn.rollback()
                continue
            room = await self.get_room_by_id(int(cursor.lastrowid))
            if room is not None:
                return room
        raise RuntimeError("Не удалось подобрать свободный код комнаты. Попробуйте ещё раз.")

    async def update_room(self, room_id: int, **fields: str) -> None:
        """Меняет поля комнаты: title, welcome_text, budget, gift_deadline, event_date."""
        clause, values = _build_update(fields, ROOM_EDITABLE_FIELDS)
        await self.conn.execute(
            f"UPDATE rooms SET {clause} WHERE id = ?", (*values, room_id)
        )
        await self.conn.commit()

    async def set_room_status(self, room_id: int, status: str) -> None:
        await self.conn.execute("UPDATE rooms SET status = ? WHERE id = ?", (status, room_id))
        await self.conn.commit()

    # --------------------------------------------------------------- участники

    async def upsert_participant(
        self,
        room_id: int,
        tg_id: int,
        tg_username: str | None,
        full_name: str,
        delivery_service: str,
        pickup_address: str,
        wishes: str = "",
    ) -> Participant:
        """Создаёт участника или обновляет его данные.

        Одна функция и для регистрации, и для редактирования профиля:
        INSERT ... ON CONFLICT UPDATE. Меньше кода — меньше ошибок.
        """
        await self.conn.execute(
            """
            INSERT INTO participants (room_id, tg_id, tg_username, full_name,
                                      delivery_service, pickup_address, wishes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (room_id, tg_id) DO UPDATE SET
                tg_username      = excluded.tg_username,
                full_name        = excluded.full_name,
                delivery_service = excluded.delivery_service,
                pickup_address   = excluded.pickup_address,
                wishes           = excluded.wishes
            """,
            (
                room_id,
                tg_id,
                tg_username,
                full_name,
                delivery_service,
                pickup_address,
                wishes,
            ),
        )
        await self.conn.commit()
        participant = await self.get_participant(room_id, tg_id)
        if participant is None:
            raise RuntimeError("Участник только что сохранён, но не найден в базе.")
        return participant

    async def update_participant(self, participant_id: int, **fields: str) -> None:
        """Меняет поля участника: full_name, delivery_service, pickup_address, wishes."""
        clause, values = _build_update(fields, PARTICIPANT_EDITABLE_FIELDS)
        await self.conn.execute(
            f"UPDATE participants SET {clause} WHERE id = ?", (*values, participant_id)
        )
        await self.conn.commit()

    async def get_participant(self, room_id: int, tg_id: int) -> Participant | None:
        cursor = await self.conn.execute(
            "SELECT * FROM participants WHERE room_id = ? AND tg_id = ?",
            (room_id, tg_id),
        )
        row = await cursor.fetchone()
        await cursor.close()
        return _to_participant(row) if row else None

    async def get_participant_by_id(self, participant_id: int) -> Participant | None:
        cursor = await self.conn.execute(
            "SELECT * FROM participants WHERE id = ?", (participant_id,)
        )
        row = await cursor.fetchone()
        await cursor.close()
        return _to_participant(row) if row else None

    async def list_participants(self, room_id: int) -> list[Participant]:
        cursor = await self.conn.execute(
            "SELECT * FROM participants WHERE room_id = ? ORDER BY full_name COLLATE NOCASE",
            (room_id,),
        )
        rows = await cursor.fetchall()
        await cursor.close()
        return [_to_participant(row) for row in rows]

    async def count_participants(self, room_id: int) -> int:
        cursor = await self.conn.execute(
            "SELECT COUNT(*) AS cnt FROM participants WHERE room_id = ?", (room_id,)
        )
        row = await cursor.fetchone()
        await cursor.close()
        return int(row["cnt"]) if row else 0

    async def list_participations(self, tg_id: int) -> list[tuple[Room, Participant]]:
        """Все комнаты, где человек участвует (для нескольких игр сразу)."""
        cursor = await self.conn.execute(
            "SELECT * FROM participants WHERE tg_id = ? ORDER BY id", (tg_id,)
        )
        rows = await cursor.fetchall()
        await cursor.close()

        result: list[tuple[Room, Participant]] = []
        for row in rows:
            participant = _to_participant(row)
            room = await self.get_room_by_id(participant.room_id)
            if room is not None:
                result.append((room, participant))
        return result

    # ------------------------------------------------------------ активная комната

    async def set_active_room(self, tg_id: int, room_id: int) -> None:
        await self.conn.execute(
            "INSERT INTO active_rooms (tg_id, room_id) VALUES (?, ?) "
            "ON CONFLICT (tg_id) DO UPDATE SET room_id = excluded.room_id",
            (tg_id, room_id),
        )
        await self.conn.commit()

    async def get_active_room_id(self, tg_id: int) -> int | None:
        cursor = await self.conn.execute(
            "SELECT room_id FROM active_rooms WHERE tg_id = ?", (tg_id,)
        )
        row = await cursor.fetchone()
        await cursor.close()
        return int(row["room_id"]) if row else None

    # --------------------------------------------------------------- жеребьёвка

    async def save_assignments(self, room_id: int, pairs: Sequence[tuple[int, int]]) -> None:
        """Сохраняет результат жеребьёвки и помечает комнату как разыгранную."""
        try:
            await self.conn.execute("DELETE FROM assignments WHERE room_id = ?", (room_id,))
            await self.conn.executemany(
                "INSERT INTO assignments (room_id, santa_participant_id, target_participant_id) "
                "VALUES (?, ?, ?)",
                [(room_id, santa, target) for santa, target in pairs],
            )
            await self.conn.execute(
                "UPDATE rooms SET status = 'drawn', drawn_at = datetime('now') WHERE id = ?",
                (room_id,),
            )
            await self.conn.commit()
        except Exception:
            # Если что-то упало — откатываем, чтобы не осталось «половинок».
            await self.conn.rollback()
            raise

    async def clear_assignments(self, room_id: int) -> None:
        """Сбрасывает жеребьёвку (нужно перед повторной)."""
        try:
            await self.conn.execute("DELETE FROM assignments WHERE room_id = ?", (room_id,))
            await self.conn.execute(
                "UPDATE rooms SET status = 'collecting', drawn_at = NULL WHERE id = ?",
                (room_id,),
            )
            await self.conn.commit()
        except Exception:
            await self.conn.rollback()
            raise

    async def get_target(self, room_id: int, santa_participant_id: int) -> Participant | None:
        """Кого дарит участник. None — если жеребьёвка ещё не проводилась."""
        cursor = await self.conn.execute(
            """
            SELECT p.*
            FROM assignments a
            JOIN participants p ON p.id = a.target_participant_id
            WHERE a.room_id = ? AND a.santa_participant_id = ?
            """,
            (room_id, santa_participant_id),
        )
        row = await cursor.fetchone()
        await cursor.close()
        return _to_participant(row) if row else None

    async def get_santa_of(self, room_id: int, target_participant_id: int) -> Participant | None:
        """Кто дарит подарок этому участнику (его Санта).

        Нужно для кнопки «Ответить Санте»: ответ уходит дарителю,
        при этом его имя получателю не раскрывается.
        """
        cursor = await self.conn.execute(
            """
            SELECT p.*
            FROM assignments a
            JOIN participants p ON p.id = a.santa_participant_id
            WHERE a.room_id = ? AND a.target_participant_id = ?
            """,
            (room_id, target_participant_id),
        )
        row = await cursor.fetchone()
        await cursor.close()
        return _to_participant(row) if row else None

    async def count_assignments(self, room_id: int) -> int:
        cursor = await self.conn.execute(
            "SELECT COUNT(*) AS cnt FROM assignments WHERE room_id = ?", (room_id,)
        )
        row = await cursor.fetchone()
        await cursor.close()
        return int(row["cnt"]) if row else 0

    # ------------------------------------------------------------------ журнал

    async def log_message(
        self, room_id: int, sender_id: int, recipient_id: int, kind: str
    ) -> None:
        """Запоминаем только факт: кто, кому, когда, текст или фото.

        Сам текст не сохраняем — переписка остаётся приватной.
        """
        await self.conn.execute(
            "INSERT INTO message_log (room_id, sender_id, recipient_id, kind) "
            "VALUES (?, ?, ?, ?)",
            (room_id, sender_id, recipient_id, kind),
        )
        await self.conn.commit()
