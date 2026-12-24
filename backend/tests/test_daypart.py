from datetime import UTC, datetime, timedelta, timezone

import pytest

from app.genie import daypart
from app.genie.daypart import (
    BREAKFAST,
    DINNER,
    IST,
    LATE_NIGHT,
    LUNCH,
    MEALS,
    SNACK,
    meal_at,
    meal_now,
    rank_for_meal,
)


def ist(hour, minute=0, day=24):
    return datetime(2026, 12, day, hour, minute, tzinfo=IST)


@pytest.mark.parametrize(
    ("hour", "minute", "meal"),
    [
        (0, 0, LATE_NIGHT),
        (4, 59, LATE_NIGHT),
        (5, 0, BREAKFAST),
        (10, 59, BREAKFAST),
        (11, 0, LUNCH),
        (14, 59, LUNCH),
        (15, 0, SNACK),
        (18, 59, SNACK),
        (19, 0, DINNER),
        (22, 59, DINNER),
        (23, 0, LATE_NIGHT),
        (23, 59, LATE_NIGHT),
    ],
)
def test_ist_boundaries(hour, minute, meal):
    assert meal_at(ist(hour, minute)) == meal


def test_other_zones_are_converted_to_ist():
    # 2026-12-24 00:00 UTC is 05:30 IST.
    assert meal_at(datetime(2026, 12, 24, 0, 0, tzinfo=UTC)) == BREAKFAST
    assert meal_at(datetime(2026, 12, 23, 23, 29, tzinfo=UTC)) == LATE_NIGHT  # 04:59
    assert meal_at(datetime(2026, 12, 23, 23, 30, tzinfo=UTC)) == BREAKFAST  # 05:00
    assert meal_at(datetime(2026, 12, 24, 17, 29, tzinfo=UTC)) == DINNER  # 22:59
    assert meal_at(datetime(2026, 12, 24, 17, 30, tzinfo=UTC)) == LATE_NIGHT  # 23:00
    # A UTC-8 clock reading is converted to IST before mapping.
    pacific = timezone(timedelta(hours=-8))
    assert meal_at(datetime(2026, 12, 24, 3, 0, tzinfo=pacific)) == SNACK  # 16:30 IST


def test_naive_and_non_datetime_rejected():
    with pytest.raises(ValueError):
        meal_at(datetime(2026, 12, 24, 12, 0))
    with pytest.raises(ValueError):
        meal_at("2026-12-24T12:00+05:30")  # type: ignore[arg-type]


def test_meal_now_uses_ist_clock(monkeypatch):
    monkeypatch.setattr(daypart, "_now", lambda: ist(8, 15))
    assert meal_now() == BREAKFAST
    monkeypatch.setattr(daypart, "_now", lambda: ist(23, 30))
    assert meal_now() == LATE_NIGHT
    assert meal_now() in MEALS


def test_real_clock_returns_a_known_meal():
    assert meal_now() in MEALS


def dish(name, id_="D", rating=4.0, **extra):
    return {"id": id_, "name": name, "rating": rating, **extra}


CANDIDATES = [
    (dish("Dal Makhani", "D1", 4.8), "Punjab Grill"),
    (dish("Masala Dosa", "D2", 4.6), "Udupi Cafe"),
    (dish("Veg Samosa", "D3", 4.5), "Chaat Corner"),
    (dish("Chicken Biryani", "D4", 4.4), "Biryani House"),
    (dish("Plain Cake", "D5", 4.3), "Bake Shop"),
]


def ids(pairs):
    return [d["id"] for d, _ in pairs]


@pytest.mark.parametrize(
    ("meal", "expected"),
    [
        (BREAKFAST, ["D2", "D1", "D3", "D4", "D5"]),
        (LUNCH, ["D1", "D4", "D2", "D3", "D5"]),
        (SNACK, ["D3", "D1", "D2", "D4", "D5"]),
        (DINNER, ["D1", "D4", "D2", "D3", "D5"]),
        (LATE_NIGHT, ["D3", "D4", "D1", "D2", "D5"]),
    ],
)
def test_deterministic_ranking(meal, expected):
    assert ids(rank_for_meal(CANDIDATES, meal)) == expected


def test_ranking_preserves_candidates_and_input():
    original = list(CANDIDATES)
    for meal in MEALS:
        out = rank_for_meal(CANDIDATES, meal)
        assert sorted(ids(out)) == sorted(ids(CANDIDATES))
        assert {id(pair) for pair in out} == {id(pair) for pair in CANDIDATES}
    assert CANDIDATES == original
    assert rank_for_meal(CANDIDATES, LUNCH) is not CANDIDATES


def test_stable_fallback_when_nothing_fits():
    plain = [
        (dish("Cake", "A"), "x"),
        (dish("Brownie", "B"), "y"),
        (dish("Pizza", "C"), "z"),
    ]
    for meal in MEALS:
        assert ids(rank_for_meal(plain, meal)) == ["A", "B", "C"]
    assert rank_for_meal([], DINNER) == []


def test_rating_order_kept_within_groups():
    rows = [
        (dish("Cake", "A"), "x"),
        (dish("Plain Idli", "B"), "x"),
        (dish("Pizza", "C"), "x"),
        (dish("Medu Vada", "D"), "x"),
    ]
    assert ids(rank_for_meal(rows, BREAKFAST)) == ["B", "D", "A", "C"]


def test_whole_word_matching_and_plurals():
    rows = [
        (dish("Dalia Porridge", "A"), "x"),  # "dal" must not match "dalia"
        (dish("Idlis (2 pc)", "B"), "x"),
        (dish("Sev Puri", "C"), "x"),
        (dish("Pani  Puri", "D"), "x"),
    ]
    assert ids(rank_for_meal(rows, BREAKFAST)) == ["B", "A", "C", "D"]
    assert ids(rank_for_meal(rows, LUNCH)) == ["A", "B", "C", "D"]
    assert ids(rank_for_meal(rows, SNACK)) == ["C", "D", "A", "B"]


def test_malformed_entries_do_not_raise_or_vanish():
    rows = [
        (dish("Cake", "A"), "x"),
        ({"id": "B"}, "x"),
        ({"id": "C", "name": None}, "x"),
        ({"id": "D", "name": 7}, "x"),
        (dish("Masala Dosa", "E"), "x"),
        None,
        "junk",
    ]
    out = rank_for_meal(rows, BREAKFAST)
    assert len(out) == len(rows)
    assert out[0][0]["id"] == "E"
    assert out[1:] == rows[:4] + rows[5:]


def test_dish_data_untouched_and_restaurant_name_ignored():
    # Only the dish name decides; a restaurant called "Biryani House" does not.
    rows = [(dish("Cake", "A", allergens=["nuts"], veg_type="veg"), "Biryani House")]
    before = [({**d}, r) for d, r in rows]
    assert rank_for_meal(rows, LUNCH) == before


def test_unknown_meal_rejected():
    with pytest.raises(ValueError):
        rank_for_meal(CANDIDATES, "brunch")
    with pytest.raises(ValueError):
        rank_for_meal(CANDIDATES, "Lunch")
