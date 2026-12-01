"""Выгрузка списка участников в CSV.

CSV открывается в Excel/Google Sheets — удобно распечатать список
или отметить, кто уже принёс подарок. Пожелания тоже выгружаем:
по ним удобно проверять, что Санта всё учёл.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Sequence

from santa.db import Participant
from santa.texts import service_label


def participants_csv(participants: Sequence[Participant]) -> bytes:
    """Возвращает готовый файл в байтах (aiogram отправит его как документ)."""
    buffer = io.StringIO()
    # delimiter=";" — так Excel с русской локалью разложит по столбцам.
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow(
        [
            "№",
            "ФИО",
            "Служба доставки",
            "Пункт выдачи",
            "Пожелания",
            "Telegram ID",
            "Username",
        ]
    )
    for index, participant in enumerate(participants, start=1):
        writer.writerow(
            [
                index,
                participant.full_name,
                service_label(participant.delivery_service),
                participant.pickup_address,
                participant.wishes,
                participant.tg_id,
                f"@{participant.tg_username}" if participant.tg_username else "",
            ]
        )
    # BOM нужен, чтобы Excel не превращал кириллицу в «кракозябры».
    return ("\ufeff" + buffer.getvalue()).encode("utf-8")
