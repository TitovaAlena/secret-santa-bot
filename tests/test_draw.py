"""Тесты жеребьёвки — самой важной части игры.

Проверяем три свойства распределения:
1. каждый участник кому-то дарит;
2. каждый получает ровно одного Санту;
3. никто не дарит сам себе.
"""

from __future__ import annotations

import random

import pytest

from santa.draw import MIN_PARTICIPANTS, DrawError, build_pairs


@pytest.mark.parametrize("size", range(MIN_PARTICIPANTS, 13))
def test_permutation_without_self_gifts(size: int) -> None:
    ids = list(range(1, size + 1))
    for attempt in range(50):
        pairs = build_pairs(ids, rng=random.Random(size * 100 + attempt))

        santas = [santa for santa, _ in pairs]
        targets = [target for _, target in pairs]

        assert sorted(santas) == ids, "каждый должен кому-то дарить ровно раз"
        assert sorted(targets) == ids, "у каждого должен быть ровно один Санта"
        assert all(santa != target for santa, target in pairs), "подарок себе запрещён"


def test_too_few_participants() -> None:
    with pytest.raises(DrawError):
        build_pairs([1, 2])


def test_duplicates_are_rejected() -> None:
    with pytest.raises(DrawError):
        build_pairs([1, 2, 2, 3])


def test_three_participants_minimum() -> None:
    pairs = build_pairs([7, 8, 9], rng=random.Random(42))
    assert len(pairs) == 3
    assert sorted(target for _, target in pairs) == [7, 8, 9]


def test_order_of_input_does_not_matter() -> None:
    pairs = build_pairs([30, 10, 20], rng=random.Random(7))
    assert {santa for santa, _ in pairs} == {10, 20, 30}
