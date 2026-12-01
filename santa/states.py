"""Состояния диалогов (FSM — finite state machine).

Идея: бот помнит, на каком шаге находится конкретный пользователь.
Пока пользователь «в состоянии», его сообщения попадают не в меню,
а в нужный обработчик.

Состояния хранятся в памяти процесса (MemoryStorage). Это значит, что
после перезапуска бота начатые, но не законченные анкеты сбросятся.
Для нашей задачи это нормально: сами данные уже сохранены в SQLite.
"""

from aiogram.fsm.state import State, StatesGroup


class JoinForm(StatesGroup):
    """Анкета участника: ФИО → пункт выдачи → пожелания → подтверждение."""

    full_name = State()
    service = State()
    address = State()
    wishes = State()
    confirm = State()


class ProfileEdit(StatesGroup):
    """Точечное редактирование одного поля профиля."""

    name = State()
    service = State()
    address = State()
    wishes = State()


class MessageToTarget(StatesGroup):
    """Анонимное сообщение: черновик → отправка."""

    composing = State()
    confirm = State()


class RoomSettings(StatesGroup):
    """Одно состояние на все текстовые настройки комнаты.

    Какое именно поле меняем — лежит в FSM-данных под ключом «setting».
    Так вместо пяти почти одинаковых состояний получается одно.
    """

    value = State()


class NewRoom(StatesGroup):
    """Создание новой комнаты: спрашиваем название."""

    title = State()


class Broadcast(StatesGroup):
    """Рассылка сообщения всем участникам."""

    composing = State()
    confirm = State()
