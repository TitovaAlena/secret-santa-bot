"""Жеребьёвка.

Правила игры (см. статью «Мой Санта»):
1. у каждого участника ровно один подопечный;
2. у каждого подопечного ровно один Санта;
3. никто не дарит сам себе.

Такое распределение называется «перестановка без неподвижных точек»
(derangement). Мы получаем его простым способом: перемешиваем список
и проверяем, что никто не попал сам на себя. Если попал — перемешиваем
заново. Для 3+ участников удачных перемешиваний примерно 37% (1/e),
то есть в среднем хватает 2–3 попыток.

Модуль не знает ни про Telegram, ни про базу — только про числа.
Поэтому его легко покрыть тестами (tests/test_draw.py).
"""

from __future__ import annotations

import random
from collections.abc import Sequence

# Минимум участников: вдвоём играть можно, но подарок друг другу
# предсказуем, а по правилам статьи нужно хотя бы трое.
MIN_PARTICIPANTS = 3

# Страховка от бесконечного цикла (на практике хватает 2–3 попыток).
MAX_ATTEMPTS = 1000


class DrawError(RuntimeError):
    """Жеребьёвку провести нельзя — текст ошибки покажем организатору."""


def build_pairs(
    participant_ids: Sequence[int],
    rng: random.Random | None = None,
) -> list[tuple[int, int]]:
    """Возвращает список пар (santa_id, target_id).

    participant_ids — внутренние id участников (participants.id).
    rng — источник случайности; в тестах подменяем на random.Random(seed).
    """
    ids = list(participant_ids)

    if len(set(ids)) != len(ids):
        raise DrawError("В списке участников есть повторы — жеребьёвку провести нельзя.")
    if len(ids) < MIN_PARTICIPANTS:
        raise DrawError(
            f"Для жеребьёвки нужно хотя бы {MIN_PARTICIPANTS} участника, "
            f"а сейчас {len(ids)}."
        )

    # SystemRandom берёт случайность у операционной системы — предсказать нельзя.
    rng = rng or random.SystemRandom()

    for _ in range(MAX_ATTEMPTS):
        targets = ids.copy()
        rng.shuffle(targets)
        if all(santa != target for santa, target in zip(ids, targets, strict=True)):
            return list(zip(ids, targets, strict=True))

    raise DrawError(
        "Не удалось подобрать распределение без «подарков себе». "
        "Попробуйте нажать жеребьёвку ещё раз."
    )
