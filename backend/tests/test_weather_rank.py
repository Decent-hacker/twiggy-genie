import pytest

from app.genie.weather_rank import (
    CONDITIONS,
    COOL,
    HOT,
    MILD,
    RAIN,
    classify,
    rank_for_weather,
)


@pytest.mark.parametrize(
    ("temp", "code", "expected"),
    [
        # Temperature boundaries on clear sky (WMO 0): hot >= 32, cool < 20.
        (31.9, 0, MILD),
        (32.0, 0, HOT),
        (44.5, 0, HOT),
        (20.0, 0, MILD),
        (19.9, 0, COOL),
        (4.0, 0, COOL),
        (-3.0, 0, COOL),
        (25, 3, MILD),  # ints are fine
        # Wet weather wins over temperature.
        (40.0, 61, RAIN),
        (12.0, 63, RAIN),
        (25.0, 95, RAIN),
        # Fog and snow are not rain, so temperature decides.
        (10.0, 45, COOL),
        (36.0, 45, HOT),
        (-2.0, 71, COOL),
        (25.0, 73, MILD),
    ],
)
def test_classify(temp, code, expected):
    assert classify(temp, code) == expected


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (0, MILD),
        (50, MILD),
        (51, RAIN),
        (53, RAIN),
        (57, RAIN),
        (58, MILD),
        (60, MILD),
        (61, RAIN),
        (65, RAIN),
        (67, RAIN),
        (68, MILD),
        (77, MILD),
        (80, RAIN),
        (82, RAIN),
        (83, MILD),
        (86, MILD),
        (94, MILD),
        (95, RAIN),
        (96, RAIN),
        (99, RAIN),
        (100, MILD),
        (-1, MILD),
        (999, MILD),
    ],
)
def test_rain_code_ranges(code, expected):
    assert classify(25.0, code) == expected


def test_classify_always_returns_a_known_condition():
    for temp in (-10, 0, 19.99, 20, 31.99, 32, 50):
        for code in (0, 3, 45, 55, 71, 81, 95):
            assert classify(temp, code) in CONDITIONS


@pytest.mark.parametrize(
    "temp",
    [float("nan"), float("inf"), float("-inf"), None, "30", True, [30]],
)
def test_bad_temperature_rejected(temp):
    with pytest.raises(ValueError):
        classify(temp, 0)


@pytest.mark.parametrize("code", [None, "61", 61.0, True, [61]])
def test_bad_weather_code_rejected(code):
    with pytest.raises(ValueError):
        classify(25.0, code)


def dish(name, id_="D", rating=4.0, **extra):
    return {"id": id_, "name": name, "rating": rating, **extra}


CANDIDATES = [
    (dish("Plain Cake", "D1", 4.8), "Bake Shop"),
    (dish("Masala Dosa", "D2", 4.6), "Udupi Cafe"),
    (dish("Veg Samosa", "D3", 4.5), "Chaat Corner"),
    (dish("Mango Lassi", "D4", 4.4), "Punjab Grill"),
    (dish("Dal Makhani", "D5", 4.3), "Punjab Grill"),
    (dish("Masala Chai", "D6", 4.2), "Chai Point"),
]


def ids(pairs):
    return [d["id"] for d, _ in pairs]


@pytest.mark.parametrize(
    ("condition", "expected"),
    [
        (RAIN, ["D3", "D6", "D1", "D2", "D4", "D5"]),
        (HOT, ["D4", "D1", "D2", "D3", "D5", "D6"]),
        (COOL, ["D5", "D6", "D1", "D2", "D3", "D4"]),
        (MILD, ["D1", "D2", "D3", "D4", "D5", "D6"]),
    ],
)
def test_deterministic_ranking(condition, expected):
    assert ids(rank_for_weather(CANDIDATES, condition)) == expected


def test_ranking_preserves_candidates_and_input():
    original = list(CANDIDATES)
    for condition in CONDITIONS:
        out = rank_for_weather(CANDIDATES, condition)
        assert sorted(ids(out)) == sorted(ids(CANDIDATES))
        assert {id(pair) for pair in out} == {id(pair) for pair in CANDIDATES}
        assert out is not CANDIDATES
    assert CANDIDATES == original


def test_stable_fallback_when_nothing_fits():
    plain = [
        (dish("Cake", "A"), "x"),
        (dish("Brownie", "B"), "y"),
        (dish("Pizza", "C"), "z"),
    ]
    for condition in CONDITIONS:
        assert ids(rank_for_weather(plain, condition)) == ["A", "B", "C"]
        assert rank_for_weather([], condition) == []


def test_mild_never_reorders_even_with_fitting_names():
    rows = [
        (dish("Cake", "A"), "x"),
        (dish("Veg Pakora", "B"), "x"),
        (dish("Mango Lassi", "C"), "x"),
    ]
    assert ids(rank_for_weather(rows, MILD)) == ["A", "B", "C"]


def test_rating_order_kept_within_groups():
    rows = [
        (dish("Cake", "A"), "x"),
        (dish("Onion Pakora", "B"), "x"),
        (dish("Pizza", "C"), "x"),
        (dish("Veg Samosa", "D"), "x"),
        (dish("Brownie", "E"), "x"),
    ]
    assert ids(rank_for_weather(rows, RAIN)) == ["B", "D", "A", "C", "E"]


def test_whole_word_matching_plurals_and_whitespace():
    rows = [
        (dish("Spiced Paneer", "A"), "x"),  # "iced" must not match "spiced"
        (dish("Kulfis", "B"), "x"),
        (dish("Ice  Cream Sundae", "C"), "x"),
        (dish("Iced Tea", "D"), "x"),
    ]
    assert ids(rank_for_weather(rows, HOT)) == ["B", "C", "D", "A"]
    samosas = [
        (dish("Cake", "A"), "x"),
        (dish("Samosas (2 pc)", "B"), "x"),
        (dish("Chaat", "C"), "x"),  # "chai" must not match "chaat"
    ]
    assert ids(rank_for_weather(samosas, RAIN)) == ["B", "A", "C"]


def test_case_insensitive():
    rows = [(dish("CAKE", "A"), "x"), (dish("MANGO LASSI", "B"), "x")]
    assert ids(rank_for_weather(rows, HOT)) == ["B", "A"]


def test_malformed_entries_do_not_raise_or_vanish():
    rows = [
        (dish("Cake", "A"), "x"),
        ({"id": "B"}, "x"),
        ({"id": "C", "name": None}, "x"),
        ({"id": "D", "name": 7}, "x"),
        (dish("Veg Pakora", "E"), "x"),
        None,
        "junk",
    ]
    out = rank_for_weather(rows, RAIN)
    assert len(out) == len(rows)
    assert out[0][0]["id"] == "E"
    assert out[1:] == rows[:4] + rows[5:]


def test_dish_data_untouched_and_restaurant_name_ignored():
    # Only the dish name decides; a restaurant called "Chai Point" does not.
    rows = [(dish("Cake", "A", allergens=["nuts"], veg_type="veg"), "Chai Point")]
    before = [({**d}, r) for d, r in rows]
    for condition in CONDITIONS:
        assert rank_for_weather(rows, condition) == before


def test_accepts_any_iterable():
    assert ids(rank_for_weather(iter(CANDIDATES), HOT))[0] == "D4"
    assert ids(rank_for_weather(iter(CANDIDATES), MILD)) == ids(CANDIDATES)


def test_unknown_condition_rejected():
    for bad in ("monsoon", "Rain", "", None):
        with pytest.raises(ValueError):
            rank_for_weather(CANDIDATES, bad)


def test_classify_feeds_rank():
    assert ids(rank_for_weather(CANDIDATES, classify(38.0, 0)))[0] == "D4"
    assert ids(rank_for_weather(CANDIDATES, classify(28.0, 63)))[:2] == ["D3", "D6"]
