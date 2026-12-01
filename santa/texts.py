"""Все тексты бота.

Почему отдельный файл: тексты правятся чаще кода. Когда они в одном месте,
не приходится искать нужную фразу по всем хендлерам.

Важное правило вёрстки: бот отвечает с parse_mode=HTML, поэтому любой текст,
который написал пользователь (ФИО, адрес, пожелания, приветствие), обязательно
пропускаем через esc(). Иначе символ `<` в адресе сломает сообщение,
и Telegram вернёт ошибку «can't parse entities».
"""

from __future__ import annotations

import html

from santa.db import Participant, Room

DEFAULT_TITLE = "Тайный Санта"

DEFAULT_WELCOME = (
    "🎅 {name}, добро пожаловать в игру «{room}»!\n"
    "\n"
    "Что дальше:\n"
    "1. Дождитесь жеребьёвки — её запустит организатор.\n"
    "2. После жеребьёвки нажмите «🎁 Мой подопечный»: увидите ФИО, пункт выдачи "
    "и пожелания.\n"
    "3. Купите подарок и отправьте его в этот пункт выдачи.\n"
    "4. Хотите сохранить интригу — отправьте подопечному анонимное сообщение "
    "кнопкой «✉️ Написать подопечному».\n"
    "\n"
    "Ваши ФИО и адрес пункта выдачи увидит только ваш Санта и организатор."
)

SERVICE_LABELS = {
    "ozon": "Ozon",
    "wb": "Wildberries",
    "other": "другое / уточню у Санты",
}


def esc(value: object) -> str:
    """Безопасный текст для HTML-сообщения."""
    return html.escape(str(value), quote=False)


def service_label(service: str) -> str:
    return SERVICE_LABELS.get(service, service)


# --------------------------------------------------------- бюджет и даты


def rules_lines(room: Room) -> list[str]:
    """Строки с условиями игры — только заполненные."""
    lines: list[str] = []
    if room.budget:
        lines.append(f"💰 Бюджет: {room.budget}")
    if room.gift_deadline:
        lines.append(f"📦 Отправить подарок: {room.gift_deadline}")
    if room.event_date:
        lines.append(f"🎉 Вручение: {room.event_date}")
    return lines


def room_rules(room: Room, *, html: bool = True) -> str:
    """Блок «условия игры» для вставки в сообщение.

    html=True — для сообщений с разметкой (значения экранируются),
    html=False — для обычного текста (приветствие, приглашение в чат).
    """
    lines = rules_lines(room)
    if not lines:
        return ""
    return "\n".join(esc(line) if html else line for line in lines)


def render_welcome(template: str, *, name: str, room: Room) -> str:
    """Подставляет значения в приветствие организатора.

    Не используем str.format: если организатор случайно напишет фигурную
    скобку, format() упадёт с KeyError. Обычная замена безопаснее.
    """
    replacements = {
        "{name}": name,
        "{room}": room.title,
        "{budget}": room.budget or "не указан",
        "{deadline}": room.gift_deadline or "не указан",
        "{event}": room.event_date or "не указан",
    }
    result = template
    for placeholder, value in replacements.items():
        result = result.replace(placeholder, value)
    return result


def welcome_message(room: Room, participant: Participant) -> str:
    """Приветствие + условия игры. Уходит без разметки (текст организатора)."""
    text = render_welcome(room.welcome_text, name=participant.full_name, room=room)
    rules = room_rules(room, html=False)
    return f"{text}\n\n{rules}" if rules else text


# --------------------------------------------------------------------- старт

START_GREETING = (
    "👋 Привет! Это бот «Тайный Санта».\n"
    "\n"
    "Он проводит жеребьёвку и передаёт анонимные сообщения, "
    "не показывая никому лишних данных."
)

BECAME_ORGANIZER = (
    "🎩 <b>Вы стали организатором.</b>\n"
    "\n"
    "Вы первым запустили бота, поэтому управление игрой у вас.\n"
    "Дальше: нажмите «🔗 Приглашение» и отправьте ссылку команде.\n"
    "\n"
    "Если организатор должен быть другой человек — напишите его Telegram ID "
    "в ORGANIZER_IDS в файле .env и перезапустите бота."
)

ROOM_NOT_FOUND = (
    "🤔 Комната с кодом <code>{code}</code> не найдена.\n"
    "Проверьте код или попросите у организатора новую ссылку."
)

ORGANIZER_OWN_ROOM = (
    "Это ваша комната <b>{room}</b>.\n"
    "Код: <code>{code}</code>\n"
    "Ссылка: {link}\n"
    "\n"
    "Хотите участвовать сами или только управлять?"
)

ALREADY_JOINED = (
    "Вы уже участвуете как <b>{name}</b>.\n"
    "Данные можно поправить кнопкой «📝 Мои данные»."
)

REGISTRATION_CLOSED = (
    "🔒 Регистрация в комнате «{room}» закрыта: жеребьёвка уже проведена.\n"
    "Напишите организатору — он может провести жеребьёвку заново."
)

ROOM_SWITCHED = "Переключились на комнату «{room}»."

NOT_ORGANIZER = "Эта кнопка доступна только организатору игры."

NOT_IN_GAME = (
    "Вы пока не участвуете в игре.\n"
    "Откройте ссылку от организатора или пришлите код комнаты — "
    "я запишу вас в игру."
)

CANCELLED = "Отменил. Вернулись в меню."

UNKNOWN = "Не понял сообщение. Вот меню 👇"

# ---------------------------------------------------------------------- меню

MAIN_MENU_HINT_ORGANIZER = (
    "Выберите действие кнопками ниже. Сначала отправьте команде «🔗 Приглашение»."
)

MAIN_MENU_HINT_PARTICIPANT = "Выберите действие кнопками ниже."

MAIN_MENU_HINT_BOTH = (
    "Вы организатор и участник одновременно: сверху — управление игрой, "
    "ниже — ваши личные кнопки."
)


def org_room_card(room: Room, participants_count: int) -> str:
    status = "жеребьёвка проведена" if room.is_drawn else "набор участников"
    lines = [
        f"⚙️ <b>Комната: {esc(room.title)}</b>",
        f"Код: <code>{room.code}</code>",
        f"Участников: {participants_count}",
        f"Статус: {status}",
    ]
    rules = room_rules(room)
    if rules:
        lines.append(rules)
    return "\n".join(lines)


def participant_card(participant: Participant) -> str:
    lines = [
        "📝 <b>Ваши данные</b>",
        f"ФИО: {esc(participant.full_name)}",
        f"Пункт выдачи: {esc(service_label(participant.delivery_service))} — "
        f"{esc(participant.pickup_address)}",
    ]
    if participant.wishes:
        lines.append(f"Пожелания: {esc(participant.wishes)}")
    else:
        lines.append("Пожелания: не заполнены — Санте будет сложнее с выбором 🙂")
    return "\n".join(lines)


def participants_header(room: Room, count: int) -> str:
    mode = "после жеребьёвки" if room.is_drawn else "до жеребьёвки"
    return (
        f"👥 <b>Участники «{esc(room.title)}»</b> — {count} чел., {mode}\n"
        "\n"
    )


def participant_line(index: int, participant: Participant, drawn: bool) -> str:
    mark = "🎁" if drawn else "⏳"
    username = f" @{participant.tg_username}" if participant.tg_username else ""
    lines = [
        f"{index}. {mark} <b>{esc(participant.full_name)}</b>{esc(username)}",
        f"    {esc(service_label(participant.delivery_service))}: "
        f"{esc(participant.pickup_address)}",
    ]
    if participant.wishes:
        lines.append(f"    💭 {esc(participant.wishes)}")
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------- комнаты

ROOMS_HEADER = "🏠 <b>Ваши комнаты</b>"

ROOMS_EMPTY = (
    "Пока нет ни одной комнаты.\n"
    "Создайте первую — и приглашайте команду."
)

ROOMS_FOOTER = "Выберите комнату кнопкой ниже или создайте новую."


def room_line(index: int, room: Room, count: int, *, active: bool) -> str:
    mark = "✅" if active else "▫️"
    status = "жеребьёвка проведена" if room.is_drawn else "набор"
    return (
        f"{mark} <b>{esc(room.title)}</b> — код <code>{room.code}</code>, "
        f"{count} чел., {status}"
    )


ASK_NEW_ROOM_TITLE = (
    "🏠 <b>Новая комната</b>\n"
    "Как назвать игру? Например: <i>Новый год, отдел аналитики</i>\n"
    "\n"
    "До 64 символов. /cancel — отмена."
)


def room_created(room: Room) -> str:
    return (
        f"✅ Комната <b>{esc(room.title)}</b> создана.\n"
        f"Код: <code>{room.code}</code>\n"
        "\n"
        "Дальше: «⚙️ Настройки», чтобы задать бюджет и даты, "
        "и «🔗 Приглашение» — для команды."
    )


# ----------------------------------------------------------------- анкета

JOIN_STEP_NAME = (
    "Записываю вас в игру «{room}».\n"
    "\n"
    "<b>Шаг 1 из 4.</b> Как вас зовут?\n"
    "Напишите ФИО так, как вас узнают коллеги: это имя увидят на подарке."
)

JOIN_STEP_SERVICE = (
    "Принято: <b>{name}</b>.\n"
    "\n"
    "<b>Шаг 2 из 4.</b> Где вам удобно получить подарок?"
)

JOIN_STEP_ADDRESS = (
    "<b>Шаг 3 из 4.</b> Напишите адрес пункта выдачи одним сообщением.\n"
    "\n"
    "Например: <i>г. Москва, ул. Ленина, 5, Ozon ПВЗ №1234</i>\n"
    "Этот адрес увидит только ваш Санта."
)

JOIN_STEP_WISHES = (
    "<b>Шаг 4 из 4.</b> Пожелания для Санты.\n"
    "\n"
    "Напишите о себе: увлечения, идеи подарков и что лучше не дарить.\n"
    "Например: <i>Люблю чай и настолки, буду рад скетчбуку. Сладости и свечи "
    "не дарите.</i>\n"
    "\n"
    "Можно пропустить кнопкой ниже — но с пожеланиями подарок обычно удачнее."
)


def join_summary(
    *, name: str, service: str, address: str, wishes: str, room: Room
) -> str:
    lines = [
        "Проверьте данные:",
        "",
        f"ФИО: <b>{esc(name)}</b>",
        f"Пункт выдачи: <b>{esc(service_label(service))}</b> — {esc(address)}",
        f"Пожелания: {esc(wishes) if wishes else 'не заполнены'}",
    ]
    rules = room_rules(room)
    if rules:
        lines.extend(["", rules])
    lines.extend(["", "Всё верно?"])
    return "\n".join(lines)


JOIN_SAVED = "Готово, вы в игре! 🎉"
JOIN_SAVED_EDIT = "Данные обновлены ✅"

TEXT_ONLY_HINT = "Пожалуйста, отправьте ответ текстом."

# --------------------------------------------------------- редактирование

PROFILE_EDIT_NAME = (
    "✏️ Новое ФИО. Сейчас записано: <b>{current}</b>\n"
    "Напишите, как подписывать подарок. /cancel — отмена."
)

PROFILE_EDIT_ADDRESS = (
    "✏️ Новый пункт выдачи.\n"
    "Сначала выберите службу кнопкой ниже, потом пришлите адрес.\n"
    "Сейчас: {current}"
)

PROFILE_EDIT_WISHES = (
    "✏️ Пожелания для Санты. Сейчас записано:\n"
    "{current}\n"
    "\n"
    "Напишите новый текст или отправьте «-», чтобы очистить."
)

PROFILE_UPDATED = "Сохранено ✅"


def profile_card(room: Room, participant: Participant) -> str:
    return f"{participant_card(participant)}\n\nКомната: {esc(room.title)}"


# ------------------------------------------------------------- подопечный

TARGET_NOT_YET = (
    "⏳ Жеребьёвка ещё не проведена.\n"
    "Организатор запустит её, и вы сразу получите своего подопечного."
)

TARGET_MISSING = (
    "Не нашёл вашего подопечного в базе. Напишите организатору — "
    "похоже, жеребьёвку нужно провести заново."
)


def target_card(target: Participant, room: Room) -> str:
    lines = [
        "🎁 <b>Ваш подопечный</b>",
        f"ФИО: <b>{esc(target.full_name)}</b>",
        f"Пункт выдачи: <b>{esc(service_label(target.delivery_service))}</b>",
        f"Адрес: {esc(target.pickup_address)}",
    ]
    if target.wishes:
        lines.extend(["", f"💭 <b>Пожелания:</b> {esc(target.wishes)}"])
    else:
        lines.extend(["", "💭 Пожелания не заполнены — придётся угадывать."])
    rules = room_rules(room)
    if rules:
        lines.extend(["", rules])
    lines.extend(
        [
            "",
            "Подпишите подарок именем подопечного. Своё имя не раскрывайте.",
            "Нужно что-то уточнить? Нажмите «✉️ Написать подопечному» — "
            "сообщение придёт анонимно.",
        ]
    )
    return "\n".join(lines)


# --------------------------------------------------- анонимные сообщения

WRITE_PROMPT = (
    "✉️ Напишите сообщение подопечному.\n"
    "\n"
    "Можно отправить текст или фото (по желанию с подписью). "
    "Ваше имя получатель не увидит.\n"
    "\n"
    "Отменить — /cancel."
)

REPLY_PROMPT = (
    "💌 Ответ вашему Санте.\n"
    "\n"
    "Можно отправить текст или фото. Санта увидит сообщение, "
    "но не узнает, кто вы, — если вы сами не напишете своё имя 🙂\n"
    "\n"
    "Отменить — /cancel."
)

WRITE_UNSUPPORTED = "Пока я умею передавать только текст или фото 🙂"

ANON_HEADER = "🎁 <b>Анонимное сообщение от вашего Тайного Санты</b>"
REPLY_HEADER = "💌 <b>Ответ от вашего подопечного</b>"

NO_SANTA_YET = (
    "Пока не могу передать сообщение: жеребьёвка не проведена "
    "или вы ещё не участник этой комнаты."
)

NO_TARGET_YET = (
    "Пока некому отвечать: жеребьёвка не проведена "
    "или вы ещё не участник этой комнаты."
)


def message_preview_text(text: str) -> str:
    return (
        "Черновик сообщения:\n"
        "\n"
        f"{esc(text)}\n"
        "\n"
        "Отправляем?"
    )


def message_preview_photo(caption: str) -> str:
    if caption:
        return (
            "Черновик: фото с подписью.\n"
            "\n"
            f"{esc(caption)}\n"
            "\n"
            "Отправляем?"
        )
    return "Черновик: фото без подписи.\n\nОтправляем?"


MESSAGE_SENT = "Отправлено ✅ Можно прислать ещё одно сообщение."

MESSAGE_DELIVERY_FAILED = (
    "Не удалось доставить сообщение: похоже, собеседник заблокировал бота.\n"
    "Напишите организатору."
)

# ------------------------------------------------------------- организатор

INVITATION_HEADER = (
    "🔗 <b>Приглашение в игру</b>\n"
    "\n"
    "Комната: <b>{title}</b>\n"
    "Код: <code>{code}</code>\n"
    "Ссылка: {link}\n"
    "Участников: {count} (нужно минимум 3)\n"
    "{rules}"
    "\n"
    "Ниже — готовый текст для чата команды 👇"
)


def invitation_for_chat(*, room: Room, link: str) -> str:
    rules = room_rules(room, html=False)
    rules_block = f"\n{rules}\n" if rules else ""
    return (
        f"🎅 Играем в «Тайного Санты» — {room.title}!\n"
        "\n"
        "Каждый получит одного человека, которому готовит подарок, "
        "и сам получит сюрприз от тайного Санты. Участие добровольное.\n"
        f"{rules_block}"
        "\n"
        f"Как присоединиться: открыть ссылку {link}\n"
        f"или зайти в бота и отправить код комнаты: {room.code}\n"
        "\n"
        "В анкете нужны ФИО (его увидят на подарке), удобный пункт выдачи "
        "Ozon или Wildberries и пожелания для Санты. Данные видит только ваш "
        "Санта и организатор.\n"
        "\n"
        "Когда все запишутся, проведём жеребьёвку. После неё каждый увидит "
        "своего подопечного в боте и сможет переписываться с ним анонимно."
    )


PARTICIPANTS_EMPTY = (
    "Пока никто не записался.\n"
    "Отправьте команде приглашение: кнопка «🔗 Приглашение»."
)

BROADCAST_PROMPT = (
    "📣 Напишите сообщение для всех участников активной комнаты.\n"
    "Отправлю его от имени бота. Отменить — /cancel."
)


def broadcast_preview(text: str, count: int) -> str:
    return (
        f"Сообщение получат {count} участник(ов):\n"
        "\n"
        f"{esc(text)}\n"
        "\n"
        "Отправляем?"
    )


def broadcast_result(ok: int, failed: list[str]) -> str:
    lines = [f"📣 Отправлено: {ok}"]
    if failed:
        lines.append("Не доставлено: " + ", ".join(esc(name) for name in failed))
        lines.append("Обычно это значит, что человек заблокировал бота.")
    return "\n".join(lines)


# --------------------------------------------------------- настройки комнаты

SETTINGS_PROMPT = "⚙️ <b>Настройки комнаты</b>\nЧто меняем?"

CLEAR_HINT = "Чтобы очистить значение, отправьте «-»."

ASK_TITLE = (
    "Напишите новое название комнаты (до 64 символов).\n"
    "Например: <i>Новый год, отдел аналитики</i>"
)

ASK_WELCOME = (
    "Напишите приветствие, которое участник получает сразу после регистрации.\n"
    "\n"
    "Можно использовать подстановки:\n"
    "<code>{name}</code> — имя участника\n"
    "<code>{room}</code> — название комнаты\n"
    "<code>{budget}</code>, <code>{deadline}</code>, <code>{event}</code> — "
    "бюджет, срок отправки и дата вручения\n"
    "\n"
    "До 1000 символов. /cancel — отмена."
)

ASK_BUDGET = (
    "💰 <b>Бюджет подарка</b>\n"
    "Напишите так, как удобно договориться. Например: <i>до 1000 ₽</i> "
    "или <i>800–1000 ₽ без учёта доставки</i>.\n"
    "\n"
    f"{CLEAR_HINT} /cancel — отмена."
)

ASK_GIFT_DEADLINE = (
    "📦 <b>До какого числа отправить подарок</b>\n"
    "Например: <i>до 20 декабря</i>.\n"
    "\n"
    f"{CLEAR_HINT} /cancel — отмена."
)

ASK_EVENT_DATE = (
    "🎉 <b>Дата вручения подарков</b>\n"
    "Например: <i>25 декабря, 18:00, переговорка «Ёлка»</i>.\n"
    "\n"
    f"{CLEAR_HINT} /cancel — отмена."
)


def setting_saved(label: str, value: str, room: Room) -> str:
    lines = [f"✅ {label}: <b>{esc(value)}</b>"]
    rules = room_rules(room)
    if rules:
        lines.extend(["", "Теперь в комнате:", rules])
    return "\n".join(lines)


WELCOME_SAVED = "Приветствие обновлено ✅"
WELCOME_RESET = "Вернул стандартное приветствие ✅"

# ----------------------------------------------------------------- жеребьёвка

DRAW_CONFIRM = (
    "🎲 Провести жеребьёвку для {count} участников?\n"
    "\n"
    "Каждый получит одного подопечного и увидит его ФИО, пункт выдачи "
    "и пожелания. После жеребьёвки новые участники уже не смогут "
    "присоединиться."
)

DRAW_TOO_FEW = (
    "Для жеребьёвки нужно минимум 3 участника, а сейчас {count}.\n"
    "Отправьте команде приглашение и дождитесь остальных."
)

DRAW_ALREADY = (
    "Жеребьёвка уже проведена ({count} пар).\n"
    "\n"
    "Провести заново? Участники получат новые назначения, "
    "а уже отправленные анонимные сообщения останутся у старых подопечных."
)

DRAW_FAILED = "Жеребьёвка не удалась: {reason}"


def draw_notice(target: Participant, room: Room) -> str:
    lines = [
        "🎉 <b>Жеребьёвка прошла!</b>",
        "",
        f"Ваш подопечный: <b>{esc(target.full_name)}</b>",
        f"Пункт выдачи: <b>{esc(service_label(target.delivery_service))}</b>",
        f"Адрес: {esc(target.pickup_address)}",
    ]
    if target.wishes:
        lines.extend(["", f"💭 <b>Пожелания:</b> {esc(target.wishes)}"])
    rules = room_rules(room)
    if rules:
        lines.extend(["", rules])
    lines.extend(
        [
            "",
            "Купите подарок и отправьте его в этот пункт выдачи. "
            "Подпишите подарок именем подопечного, а своё имя держите в секрете.",
            "",
            "Что-то уточнить? Кнопка «✉️ Написать подопечному» — "
            "сообщение придёт анонимно.",
        ]
    )
    return "\n".join(lines)


def draw_done(ok: int, failed: list[str]) -> str:
    lines = [f"✅ Жеребьёвка проведена. Подопечных получили: {ok}"]
    if failed:
        lines.append("Не смог написать: " + ", ".join(esc(name) for name in failed))
        lines.append(
            "Передайте им данные вручную или попросите открыть бота и нажать "
            "«🎁 Мой подопечный»."
        )
    return "\n".join(lines)


# ------------------------------------------------------------------- помощь

HELP_TEXT = (
    "ℹ️ <b>Как пользоваться ботом</b>\n"
    "\n"
    "<b>Участнику</b>\n"
    "• «🎁 Мой подопечный» — ФИО, пункт выдачи и пожелания после жеребьёвки\n"
    "• «✉️ Написать подопечному» — анонимное сообщение: текст и/или фото\n"
    "• «📝 Мои данные» — ФИО, адрес пункта выдачи и пожелания\n"
    "• «🏠 Комнаты» — если вы играете в нескольких играх сразу\n"
    "\n"
    "<b>Организатору</b>\n"
    "• «🔗 Приглашение» — ссылка, код комнаты и готовый текст для чата\n"
    "• «👥 Участники» — список и выгрузка в CSV (с пожеланиями)\n"
    "• «📣 Рассылка» — сообщение всем участникам активной комнаты\n"
    "• «🎲 Жеребьёвка» — распределить подопечных и разослать уведомления\n"
    "• «🏠 Комнаты» — переключение и создание новых игр\n"
    "• «⚙️ Настройки» — название, приветствие, бюджет и даты\n"
    "\n"
    "Команды: /start — меню, /cancel — отменить ввод, /privacy — про данные."
)

PRIVACY_TEXT = (
    "🔐 <b>Какие данные хранит бот</b>\n"
    "\n"
    "• ФИО — чтобы подписать подарок\n"
    "• служба доставки и адрес пункта выдачи — чтобы подарок дошёл\n"
    "• пожелания — чтобы Санте было проще выбрать подарок\n"
    "• ваш Telegram ID и username — чтобы бот мог вам написать\n"
    "\n"
    "Кто что видит:\n"
    "• ваш Санта — ваше ФИО, пункт выдачи и пожелания;\n"
    "• организатор — список всех участников (включая пожелания);\n"
    "• остальные — ничего.\n"
    "\n"
    "Переписку бот не хранит: в журнале остаётся только факт отправки "
    "сообщения (кто, кому, когда, текст или фото).\n"
    "\n"
    "Данные лежат в файле SQLite на вашем сервере. Удалить их можно, "
    "удалив файл базы или попросив организатора."
)

SOMETHING_WENT_WRONG = (
    "😔 Что-то пошло не так. Попробуйте ещё раз или напишите организатору."
)


def csv_caption(room: Room, count: int) -> str:
    return f"📊 Участники комнаты «{esc(room.title)}» — {count} чел."


def split_message(text: str, limit: int = 3500) -> list[str]:
    """Telegram не принимает сообщения длиннее 4096 символов.

    Режем по строкам, чтобы не порвать HTML-разметку и не разорвать
    строку участника посередине.
    """
    if len(text) <= limit:
        return [text]

    parts: list[str] = []
    current: list[str] = []
    length = 0
    for line in text.splitlines(keepends=True):
        if length + len(line) > limit and current:
            parts.append("".join(current))
            current = []
            length = 0
        current.append(line)
        length += len(line)
    if current:
        parts.append("".join(current))
    return parts
