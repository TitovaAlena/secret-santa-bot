"""Обработчики событий, разложенные по файлам.

* common.py     — /start, /help, /cancel, отмена по кнопке
* participant.py — анкета участника, подопечный, анонимные сообщения
* organizer.py   — приглашение, участники, рассылка, настройки, жеребьёвка
* fallback.py    — что отвечать на всё непонятное

Порядок подключения роутеров важен: см. run.py.
"""

from santa.handlers import common, fallback, organizer, participant

__all__ = ["common", "fallback", "organizer", "participant"]
