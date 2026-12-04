"""Сквозные тесты: прогоняем игру через эмулятор Telegram.

Здесь проверяется не отдельная функция, а поведение бота глазами людей:
организатор создаёт комнату, участники записываются с пожеланиями,
проходит жеребьёвка, Санта и подопечный переписываются анонимно.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

from fake_telegram import BOT_USERNAME, BotHarness
from santa import keyboards, texts
from santa.config import Config
from santa.db import Database, Participant, Room

ORGANIZER = 100_001
ALICE, BOB, CAROL = 200_001, 200_002, 200_003
NAMES = {ALICE: "Иванов Иван", BOB: "Петрова Анна", CAROL: "Сидоров Пётр"}
ADDRESS = "г. Москва, ул. Ленина, 5, Ozon ПВЗ №1234"
WISHES = "Люблю чай и настолки, сладости не дарите"


async def _join(
    harness: BotHarness,
    user_id: int,
    code: str,
    *,
    service: str = "ozon",
    wishes: str = WISHES,
) -> None:
    """Полный путь регистрации по приглашению (4 шага + подтверждение)."""
    await harness.send(user_id, f"/start {code}")
    await harness.send(user_id, NAMES.get(user_id, f"Участник {user_id}"))
    await harness.click(user_id, f"{keyboards.CB_SERVICE_PREFIX}{service}")
    await harness.send(user_id, ADDRESS)
    await harness.send(user_id, wishes)
    await harness.click(user_id, keyboards.CB_FORM_CONFIRM)


async def _make_harness(
    tmp_path: Path, organizers: frozenset[int] = frozenset({ORGANIZER})
) -> tuple[Database, BotHarness]:
    db = Database(tmp_path / "santa.db")
    await db.connect()
    config = Config(
        bot_token="123:token",
        organizer_ids=organizers,
        db_path=tmp_path / "santa.db",
    )
    return db, BotHarness(db, config)


def test_full_game_scenario(tmp_path: Path) -> None:
    asyncio.run(_full_game(tmp_path))


async def _full_game(tmp_path: Path) -> None:
    db, harness = await _make_harness(tmp_path)
    try:
        # 1. Организатор открывает бота — комната создаётся автоматически.
        await harness.send(ORGANIZER, "/start")
        rooms = await db.list_rooms_by_organizer(ORGANIZER)
        assert len(rooms) == 1
        room = rooms[0]

        # 2. Приглашение: код и рабочая ссылка.
        await harness.send(ORGANIZER, keyboards.BTN_INVITE)
        invitation = harness.outbox(ORGANIZER)
        assert room.code in invitation
        assert f"https://t.me/{BOT_USERNAME}?start={room.code}" in invitation

        # 3. Регистрация троих — с пожеланиями.
        for user_id in NAMES:
            await _join(harness, user_id, room.code)
            person = await db.get_participant(room.id, user_id)
            assert person is not None
            assert person.full_name == NAMES[user_id]
            assert person.wishes == WISHES, "пожелания должны сохраняться"
            assert "добро пожаловать" in harness.outbox(user_id).lower()

        assert await db.count_participants(room.id) == 3
        menu = harness.last_reply_keyboard(ALICE)
        assert keyboards.BTN_TARGET in menu
        assert keyboards.BTN_WRITE in menu

        # 4. Жеребьёвка.
        await harness.send(ORGANIZER, keyboards.BTN_DRAW)
        assert "Провести жеребьёвку" in harness.last(ORGANIZER)
        await harness.click(ORGANIZER, keyboards.CB_DRAW_RUN)
        assert await db.count_assignments(room.id) == 3

        participation = await db.list_participations(ALICE)
        alice_room, alice = participation[0]
        target = await db.get_target(alice_room.id, alice.id)
        assert target is not None and target.tg_id != ALICE

        # 5. Карточка подопечного: ФИО, адрес и пожелания.
        await harness.send(ALICE, keyboards.BTN_TARGET)
        card = harness.last(ALICE)
        assert target.full_name in card
        assert target.pickup_address in card
        assert target.wishes in card, "Санта должен видеть пожелания"

        # 6. Анонимное сообщение текстом.
        await harness.send(ALICE, keyboards.BTN_WRITE)
        await harness.send(ALICE, "Привет! Это твой Тайный Санта 🎁")
        await harness.click(ALICE, keyboards.CB_SEND_CONFIRM)
        target_outbox = harness.outbox(target.tg_id)
        assert "Анонимное сообщение" in target_outbox
        assert NAMES[ALICE] not in target_outbox, "личность Санты раскрываться не должна"

        # 7. Фото с подписью.
        await harness.send(BOB, keyboards.BTN_WRITE)
        await harness.send_photo(BOB, "PHOTO_FILE_ID", "Смотри, что нашёл")
        await harness.click(BOB, keyboards.CB_SEND_CONFIRM)
        photos = harness.sent_methods("SendPhoto")
        assert photos
        assert any("Смотри, что нашёл" in (call.caption or "") for call in photos)

        # 8. Рассылка.
        await harness.send(ORGANIZER, keyboards.BTN_BROADCAST)
        await harness.send(ORGANIZER, "Напоминаю: вручение 25 декабря")
        await harness.click(ORGANIZER, keyboards.CB_BC_CONFIRM)
        for user_id in NAMES:
            assert "вручение 25 декабря" in harness.outbox(user_id)
        assert "Отправлено: 3" in harness.outbox(ORGANIZER)

        # 9. Список участников и CSV.
        await harness.send(ORGANIZER, keyboards.BTN_PARTICIPANTS)
        list_text = harness.outbox(ORGANIZER)
        for name in NAMES.values():
            assert name in list_text
        assert WISHES in list_text, "пожелания видны организатору"
        await harness.click(ORGANIZER, keyboards.CB_CSV)
        assert harness.sent_methods("SendDocument")

        # 10. После жеребьёвки новые участники не принимаются.
        stranger = 300_001
        await harness.send(stranger, f"/start {room.code}")
        assert "закрыта" in harness.outbox(stranger)
    finally:
        await db.close()


def test_reply_conversation(tmp_path: Path) -> None:
    """Переписка в обе стороны: Санта ↔ подопечный, без раскрытия личности."""
    asyncio.run(_reply_conversation(tmp_path))


async def _reply_conversation(tmp_path: Path) -> None:
    db, harness = await _make_harness(tmp_path)
    try:
        await harness.send(ORGANIZER, "/start")
        room = (await db.list_rooms_by_organizer(ORGANIZER))[0]
        for user_id in NAMES:
            await _join(harness, user_id, room.code)
        await harness.send(ORGANIZER, keyboards.BTN_DRAW)
        await harness.click(ORGANIZER, keyboards.CB_DRAW_RUN)

        _, alice = (await db.list_participations(ALICE))[0]
        target = await db.get_target(room.id, alice.id)
        assert target is not None

        # Санта → подопечный. У получателя должна быть кнопка «Ответить Санте»,
        # и она несёт комнату, чтобы ответ вернулся в ту же игру.
        await harness.send(ALICE, keyboards.BTN_WRITE)
        await harness.send(ALICE, "Какой подарок тебе приятнее?")
        await harness.click(ALICE, keyboards.CB_SEND_CONFIRM)

        to_target = [
            call
            for call in harness.sent_methods("SendMessage")
            if call.chat_id == target.tg_id and texts.ANON_HEADER in (call.text or "")
        ]
        assert to_target, "сообщение должно уйти подопечному"
        buttons = to_target[-1].reply_markup.inline_keyboard
        assert buttons[0][0].callback_data == (
            f"{keyboards.CB_REPLY_SANTA_PREFIX}{room.id}"
        )

        # Подопечный отвечает Санте.
        await harness.click(target.tg_id, buttons[0][0].callback_data)
        await harness.send(target.tg_id, "Люблю настолки!")
        await harness.click(target.tg_id, keyboards.CB_SEND_CONFIRM)

        to_santa = [
            call
            for call in harness.sent_methods("SendMessage")
            if call.chat_id == ALICE and texts.REPLY_HEADER in (call.text or "")
        ]
        assert to_santa, "ответ должен дойти до Санты"
        assert "Люблю настолки" in (to_santa[-1].text or "")
        assert to_santa[-1].reply_markup.inline_keyboard[0][0].callback_data == (
            f"{keyboards.CB_REPLY_TARGET_PREFIX}{room.id}"
        )
        # Санта по-прежнему анонимен: своего имени он не писал.
        assert NAMES[ALICE] not in (to_santa[-1].text or "")

        # Санта пишет ещё раз — снова анонимно.
        await harness.click(ALICE, f"{keyboards.CB_REPLY_TARGET_PREFIX}{room.id}")
        await harness.send(ALICE, "Отлично, тогда будет игра!")
        await harness.click(ALICE, keyboards.CB_SEND_CONFIRM)

        again = [
            call
            for call in harness.sent_methods("SendMessage")
            if call.chat_id == target.tg_id and "тогда будет игра" in (call.text or "")
        ]
        assert again, "повторное сообщение должно уйти подопечному"
        assert texts.ANON_HEADER in (again[-1].text or "")
    finally:
        await db.close()


def test_budget_and_dates(tmp_path: Path) -> None:
    """Бюджет и даты вводятся в боте и попадают во все нужные сообщения."""
    asyncio.run(_budget_and_dates(tmp_path))


async def _budget_and_dates(tmp_path: Path) -> None:
    db, harness = await _make_harness(tmp_path)
    try:
        await harness.send(ORGANIZER, "/start")
        room = (await db.list_rooms_by_organizer(ORGANIZER))[0]

        await harness.send(ORGANIZER, keyboards.BTN_SETTINGS)
        await harness.click(ORGANIZER, keyboards.CB_SET_BUDGET)
        await harness.send(ORGANIZER, "до 1000 ₽")

        await harness.click(ORGANIZER, keyboards.CB_SET_DEADLINE)
        await harness.send(ORGANIZER, "до 20 декабря")

        await harness.click(ORGANIZER, keyboards.CB_SET_EVENT)
        await harness.send(ORGANIZER, "25 декабря, 18:00, переговорка «Ёлка»")

        updated = await db.get_room_by_id(room.id)
        assert updated is not None
        assert updated.budget == "до 1000 ₽"
        assert updated.gift_deadline == "до 20 декабря"
        assert updated.event_date.startswith("25 декабря")

        # Условия видны в карточке комнаты (после сохранения приходит меню).
        assert "до 1000 ₽" in harness.outbox(ORGANIZER)
        assert "до 20 декабря" in harness.outbox(ORGANIZER)

        # И в приглашении для чата.
        await harness.send(ORGANIZER, keyboards.BTN_INVITE)
        invitation = harness.outbox(ORGANIZER)
        assert "до 1000 ₽" in invitation
        assert "25 декабря" in invitation

        # И в уведомлении после жеребьёвки.
        for user_id in NAMES:
            await _join(harness, user_id, room.code)
        await harness.send(ORGANIZER, keyboards.BTN_DRAW)
        await harness.click(ORGANIZER, keyboards.CB_DRAW_RUN)
        for user_id in NAMES:
            outbox = harness.outbox(user_id)
            assert "до 1000 ₽" in outbox
            assert "до 20 декабря" in outbox

        # Очистка поля через «-».
        await harness.click(ORGANIZER, keyboards.CB_SET_BUDGET)
        await harness.send(ORGANIZER, "-")
        cleared = await db.get_room_by_id(room.id)
        assert cleared is not None and cleared.budget == ""
    finally:
        await db.close()


def test_multiple_rooms(tmp_path: Path) -> None:
    """Несколько игр у одного организатора живут независимо."""
    asyncio.run(_multiple_rooms(tmp_path))


async def _multiple_rooms(tmp_path: Path) -> None:
    db, harness = await _make_harness(tmp_path)
    try:
        await harness.send(ORGANIZER, "/start")
        first = (await db.list_rooms_by_organizer(ORGANIZER))[0]

        # Создаём вторую комнату через «🏠 Комнаты».
        await harness.send(ORGANIZER, keyboards.BTN_ROOMS)
        await harness.click(ORGANIZER, keyboards.CB_ROOM_NEW)
        await harness.send(ORGANIZER, "Семья")
        rooms = await db.list_rooms_by_organizer(ORGANIZER)
        assert len(rooms) == 2
        second = next(room for room in rooms if room.title == "Семья")
        assert second.id != first.id

        # Активной стала новая комната — приглашение выдаёт именно её код.
        await harness.send(ORGANIZER, keyboards.BTN_INVITE)
        assert second.code in harness.outbox(ORGANIZER)

        # Участники второй комнаты не пересекаются с первой.
        for user_id in NAMES:
            await _join(harness, user_id, second.code)
        assert await db.count_participants(second.id) == 3
        assert await db.count_participants(first.id) == 0

        # Жеребьёвка во второй комнате не трогает первую.
        await harness.send(ORGANIZER, keyboards.BTN_DRAW)
        await harness.click(ORGANIZER, keyboards.CB_DRAW_RUN)
        assert await db.count_assignments(second.id) == 3
        assert await db.count_assignments(first.id) == 0

        # Переключаемся обратно на первую кнопкой из списка.
        await harness.click(ORGANIZER, f"{keyboards.CB_ROOM_SWITCH_PREFIX}{first.id}")
        assert await db.get_active_room_id(ORGANIZER) == first.id
        await harness.send(ORGANIZER, keyboards.BTN_PARTICIPANTS)
        assert "Пока никто не записался" in harness.outbox(ORGANIZER)

        # А участник видит, что играет в двух комнатах, и может переключаться.
        await _join(harness, ALICE, first.code)
        await harness.click(ALICE, f"{keyboards.CB_ROOM_SWITCH_PREFIX}{second.id}")
        alice_rooms = await db.list_participations(ALICE)
        assert {room.title for room, _ in alice_rooms} == {first.title, "Семья"}
        assert keyboards.BTN_ROOMS in harness.last_reply_keyboard(ALICE)
    finally:
        await db.close()


def test_first_start_becomes_organizer(tmp_path: Path) -> None:
    """Если ORGANIZER_IDS пуст, организатором становится первый запустивший бота."""
    asyncio.run(_first_start(tmp_path))


async def _first_start(tmp_path: Path) -> None:
    db, harness = await _make_harness(tmp_path, organizers=frozenset())
    try:
        # Первый /start без кода комнаты — становимся организатором.
        await harness.send(ALICE, "/start")
        assert await db.is_organizer(ALICE)
        assert "стали организатором" in harness.outbox(ALICE)
        assert keyboards.BTN_INVITE in harness.last_reply_keyboard(ALICE)

        # Второй человек организатором уже не становится.
        await harness.send(BOB, "/start")
        assert not await db.is_organizer(BOB)
        await harness.send(BOB, keyboards.BTN_DRAW)
        assert "только организатору" in harness.last(BOB)

        # Участник, пришедший по ссылке, тоже не становится организатором.
        room = (await db.list_rooms_by_organizer(ALICE))[0]
        await harness.send(CAROL, f"/start {room.code}")
        assert not await db.is_organizer(CAROL)
        await harness.send(CAROL, NAMES[CAROL])
        await harness.click(CAROL, f"{keyboards.CB_SERVICE_PREFIX}wb")
        await harness.send(CAROL, ADDRESS)
        await harness.click(CAROL, keyboards.CB_WISHES_SKIP)
        await harness.click(CAROL, keyboards.CB_FORM_CONFIRM)
        assert await db.get_participant(room.id, CAROL) is not None
    finally:
        await db.close()


def test_guards_and_hints(tmp_path: Path) -> None:
    asyncio.run(_guards(tmp_path))


async def _guards(tmp_path: Path) -> None:
    db, harness = await _make_harness(tmp_path)
    try:
        # Права проверяются на сервере: можно прислать текст кнопки руками.
        await harness.send(ALICE, keyboards.BTN_DRAW)
        assert "только организатору" in harness.last(ALICE)
        await harness.send(ALICE, keyboards.BTN_SETTINGS)
        assert "только организатору" in harness.last(ALICE)

        await harness.send(ORGANIZER, "/start")
        room = (await db.list_rooms_by_organizer(ORGANIZER))[0]

        # Жеребьёвка на двоих невозможна по правилам.
        await _join(harness, ALICE, room.code, service="wb")
        await harness.send(ORGANIZER, keyboards.BTN_DRAW)
        assert "минимум 3" in harness.last(ORGANIZER)

        # Короткое имя не принимается.
        newcomer = 200_009
        await harness.send(newcomer, f"/start {room.code}")
        await harness.send(newcomer, "Я")
        assert "коротко" in harness.last(newcomer).lower()

        # До жеребьёвки подопечного нет и писать ему нельзя.
        await harness.send(ALICE, keyboards.BTN_TARGET)
        assert "Жеребьёвка ещё не проведена" in harness.last(ALICE)
        await harness.send(ALICE, keyboards.BTN_WRITE)
        assert "Жеребьёвка ещё не проведена" in harness.last(ALICE)

        # Неверный код комнаты.
        stranger = 200_010
        await harness.send(stranger, "/start ZZZZZZ")
        assert "не найдена" in harness.outbox(stranger)

        # Неизвестный текст вне диалога — меню, а не молчание.
        await harness.send(stranger, "абракадабра")
        assert "Не понял сообщение" in harness.outbox(stranger)

        await harness.send(stranger, "/help")
        assert "Как пользоваться ботом" in harness.outbox(stranger)
        await harness.send(stranger, "/privacy")
        assert "Какие данные хранит бот" in harness.outbox(stranger)

        # Отмена в середине анкеты.
        canceller = 200_011
        await harness.send(canceller, f"/start {room.code}")
        await harness.send(canceller, "/cancel")
        assert await db.get_participant(room.id, canceller) is None
        assert "Отменил" in harness.outbox(canceller)

        # Фото вместо текста в анкете — подсказка, а не падение.
        await harness.send(canceller, f"/start {room.code}")
        await harness.send_photo(canceller, "P1", None)
        assert "текстом" in harness.last(canceller)

        # Редактирование профиля: меняем только пожелания.
        await _join(harness, BOB, room.code)
        await harness.send(BOB, keyboards.BTN_MY_DATA)
        await harness.click(BOB, keyboards.CB_PROFILE_WISHES)
        await harness.send(BOB, "Только книги, пожалуйста")
        bob = await db.get_participant(room.id, BOB)
        assert bob is not None and bob.wishes == "Только книги, пожалуйста"
        assert bob.full_name == NAMES[BOB], "остальные поля не должны меняться"
    finally:
        await db.close()


def test_organizer_plays_too(tmp_path: Path) -> None:
    """Организатор — тоже участник: у него обе группы кнопок и свой подопечный."""
    asyncio.run(_organizer_plays(tmp_path))


async def _organizer_plays(tmp_path: Path) -> None:
    db, harness = await _make_harness(tmp_path)
    try:
        await harness.send(ORGANIZER, "/start")
        room = (await db.list_rooms_by_organizer(ORGANIZER))[0]

        await harness.send(ORGANIZER, f"/start {room.code}")
        assert "Это ваша комната" in harness.outbox(ORGANIZER)

        await harness.click(ORGANIZER, keyboards.CB_JOIN_START)
        await harness.send(ORGANIZER, "Организатор Ольга")
        await harness.click(ORGANIZER, f"{keyboards.CB_SERVICE_PREFIX}wb")
        await harness.send(ORGANIZER, "Санкт-Петербург, Невский пр., 1, WB")
        await harness.click(ORGANIZER, keyboards.CB_WISHES_SKIP)
        await harness.click(ORGANIZER, keyboards.CB_FORM_CONFIRM)

        organizer_person = await db.get_participant(room.id, ORGANIZER)
        assert organizer_person is not None
        assert organizer_person.full_name == "Организатор Ольга"

        menu = harness.last_reply_keyboard(ORGANIZER)
        assert keyboards.BTN_DRAW in menu
        assert keyboards.BTN_TARGET in menu

        await _join(harness, ALICE, room.code)
        await _join(harness, BOB, room.code, service="other")
        await harness.send(ORGANIZER, keyboards.BTN_DRAW)
        await harness.click(ORGANIZER, keyboards.CB_DRAW_RUN)

        assert await db.count_assignments(room.id) == 3
        assert "Ваш подопечный" in harness.outbox(ORGANIZER)

        # Смена приветствия — новый текст сохраняется и уходит новичкам.
        await harness.send(ORGANIZER, keyboards.BTN_SETTINGS)
        await harness.click(ORGANIZER, keyboards.CB_SET_WELCOME)
        await harness.send(ORGANIZER, "Привет, {name}! Это «{room}», бюджет 1000 ₽")
        updated = await db.get_room_by_id(room.id)
        assert updated is not None
        assert "бюджет 1000" in updated.welcome_text
        assert "Приветствие обновлено" in harness.outbox(ORGANIZER)
    finally:
        await db.close()


def test_join_by_room_code_text(tmp_path: Path) -> None:
    """Код комнаты можно просто прислать текстом — это обещают тексты бота."""
    asyncio.run(_join_by_room_code_text(tmp_path))


async def _join_by_room_code_text(tmp_path: Path) -> None:
    db, harness = await _make_harness(tmp_path)
    try:
        await harness.send(ORGANIZER, "/start")
        room = (await db.list_rooms_by_organizer(ORGANIZER))[0]

        # Люди копируют код как удобно: мелкими буквами и с пробелами.
        await harness.send(ALICE, f"  {room.code.lower()}  ")
        assert "Как вас зовут" in harness.last(ALICE), "код текстом должен открыть анкету"

        await harness.send(ALICE, NAMES[ALICE])
        await harness.click(ALICE, f"{keyboards.CB_SERVICE_PREFIX}ozon")
        await harness.send(ALICE, ADDRESS)
        await harness.click(ALICE, keyboards.CB_WISHES_SKIP)
        await harness.click(ALICE, keyboards.CB_FORM_CONFIRM)
        assert await db.get_participant(room.id, ALICE) is not None

        # Похожий на код, но несуществующий — понятная ошибка, а не меню.
        await harness.send(BOB, "ZZZZZZ")
        assert "не найдена" in harness.outbox(BOB)

        # Обычный текст кодом не считается и по-прежнему попадает в fallback.
        await harness.send(BOB, "просто привет")
        assert "Не понял" in harness.last(BOB)
    finally:
        await db.close()


async def _fill_and_draw(
    db: Database, room: Room, *, alice_santa: int, filler: int
) -> dict[int, Participant]:
    """Наполняет комнату тремя участниками и сохраняет жеребьёвку.

    Расклад: alice_santa → Алиса → filler → alice_santa. Так у Алисы есть
    заведомо известный Санта в каждой комнате.
    """
    for tg_id, name in (
        (ALICE, "Алиса"),
        (alice_santa, f"Санта {room.title}"),
        (filler, f"Третий {room.title}"),
    ):
        await db.upsert_participant(room.id, tg_id, None, name, "ozon", f"ПВЗ {tg_id}")

    people = {person.tg_id: person for person in await db.list_participants(room.id)}
    pairs = [
        (people[alice_santa].id, people[ALICE].id),
        (people[ALICE].id, people[filler].id),
        (people[filler].id, people[alice_santa].id),
    ]
    await db.save_assignments(room.id, pairs)
    return people


def test_reply_goes_to_room_of_message(tmp_path: Path) -> None:
    """Ответ уходит Санте из комнаты сообщения, а не из «активной» комнаты."""
    asyncio.run(_reply_goes_to_room_of_message(tmp_path))


async def _reply_goes_to_room_of_message(tmp_path: Path) -> None:
    db, harness = await _make_harness(tmp_path)
    try:
        room_a = await db.create_room(ORGANIZER, "Комната A", "Привет")
        room_b = await db.create_room(ORGANIZER, "Комната B", "Привет")
        people_a = await _fill_and_draw(db, room_a, alice_santa=300_001, filler=300_003)
        people_b = await _fill_and_draw(db, room_b, alice_santa=300_002, filler=300_004)
        santa_a = people_a[300_001]
        santa_b = people_b[300_002]

        # Алиса уже переключилась на комнату B...
        await db.set_active_room(ALICE, room_b.id)

        # ...но нажала кнопку под сообщением из комнаты A.
        await harness.click(ALICE, f"{keyboards.CB_REPLY_SANTA_PREFIX}{room_a.id}")
        await harness.send(ALICE, "Уточнение по комнате A")
        await harness.click(ALICE, keyboards.CB_SEND_CONFIRM)

        assert texts.REPLY_HEADER in harness.outbox(santa_a.tg_id), (
            "ответ должен уйти Санте из комнаты A"
        )
        assert texts.REPLY_HEADER not in harness.outbox(santa_b.tg_id), (
            "Санта из комнаты B не должен получить чужой ответ"
        )

        # Подделать room_id в кнопке бесполезно: доступ проверяется на сервере.
        await harness.click(BOB, f"{keyboards.CB_REPLY_SANTA_PREFIX}{room_a.id}")
        alerts = [call.text or "" for call in harness.sent_methods("AnswerCallbackQuery")]
        assert any("не могу передать" in alert for alert in alerts)

        # Старые кнопки без комнаты (из сообщений до обновления) продолжают
        # работать по активной комнате.
        await harness.click(ALICE, keyboards.CB_REPLY_SANTA_LEGACY)
        assert texts.REPLY_PROMPT in harness.last(ALICE)
    finally:
        await db.close()
