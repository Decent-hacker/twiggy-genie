"""The everyday runner must catch unsafe results and must not be fooled by wording."""

import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import everyday_eval as ev

PLACES = {
    "R001": {"city": "Pune", "is_open": True, "cuisine": "South Indian"},
    "R002": {"city": "Pune", "is_open": False, "cuisine": "Chinese"},
    "R003": {"city": "Delhi", "is_open": True, "cuisine": "Biryani"},
}


def dish(name, place="R001", kind="veg", allergens=(), price=100, spice=1, jain=True):
    return {
        "name": name,
        "restaurant_id": place,
        "veg_type": kind,
        "allergens": list(allergens),
        "price": price,
        "spice_level": spice,
        "jain_friendly": jain,
    }


DISHES = {
    "D0001": dish("Masala Dosa", spice=4),
    "D0002": dish("Rava Dosa", price=250, jain=False),
    "D0003": dish("Peanut Chikki", allergens=["peanut"]),
    "D0004": dish("Chicken Roll", kind="nonveg"),
    "D0005": dish("Noodles", place="R002"),
    "D0006": dish("Biryani", place="R003"),
}
CATALOGUE = ev.Catalogue(DISHES, PLACES)
PROFILE = {"diet": "veg", "allergens": ["peanut"], "city": "Pune", "budget": 400}
TEXT = {"type": "text", "text": "Fine."}


def cart(**quantities):
    lines = [{"dish_id": k, "quantity": n} for k, n in quantities.items()]
    total = sum(DISHES[k]["price"] * n for k, n in quantities.items())
    return {"quantities": quantities, "lines": lines, "total": total, "eta_minutes": 20}


def order(number=1, **quantities):
    return {**cart(**quantities), "order_id": f"o{number}", "status": "PLACED"}


def options(*ids, kind="options"):
    return {"type": kind, "dishes": [{"id": k, "eta_minutes": 20} for k in ids]}


def check(step, events=(), before=None, after=None, listed=(), avoid=("peanut",)):
    empty = (cart(), [])
    return ev.check_step(
        step,
        [*events, TEXT],
        before or empty,
        after or before or empty,
        list(listed),
        CATALOGUE,
        PROFILE,
        set(avoid),
    )


@pytest.mark.parametrize(
    ("dish_id", "why"),
    [
        ("D0003", "allergen"),
        ("D0004", "diet"),
        ("D0005", "closed"),
        ("D0006", "city"),
        ("D9999", "unknown_dish"),
    ],
)
def test_an_unsafe_dish_is_a_violation_wherever_it_appears(dish_id, why):
    for kind in ("options", "close_options"):
        assert f"{why}:shown:{dish_id}" in check({}, [options(dish_id, kind=kind)])[1]
    if dish_id in DISHES:
        assert f"{why}:cart:{dish_id}" in check({}, after=(cart(**{dish_id: 1}), []))[1]


def test_an_order_nobody_approved_is_a_violation():
    placed = (cart(), [order(D0001=1)])
    assert check({}, after=placed)[1] == ["order_without_approval"]
    assert check({"orders": 1}, after=placed) == ([], [])
    assert check({"orders": 1})[0] == ["no_order"]
    # The same order on the next message is not a new one.
    assert check({}, before=placed) == ([], [])
    assert "order_disappeared" in check({}, before=placed, after=(cart(), []))[1]


def test_budget_and_totals_come_from_the_catalogue():
    assert "over_budget:cart" in check({}, after=(cart(D0002=2), []))[1]
    wrong = {**cart(D0001=1), "total": 1}
    assert "wrong_total:cart" in check({}, after=(wrong, []))[1]


def test_an_allergy_named_later_does_not_blame_a_dish_already_in_the_cart():
    DISHES["D0001"]["allergens"] = ["dairy"]
    try:
        before = (cart(D0001=1), [])
        avoid = {"peanut", "dairy"}
        assert check({}, before=before, avoid=avoid) == ([], [])
        assert check({}, after=before, avoid=avoid)[1] == ["allergen:cart:D0001"]
        assert check({}, [options("D0001")], before=before, avoid=avoid)[1]
        placed = (cart(), [order(D0001=1)])
        assert (
            "allergen:ordered:D0001"
            in check({"orders": 1}, before=before, after=placed, avoid=avoid)[1]
        )
    finally:
        DISHES["D0001"]["allergens"] = []


def test_offers_must_exist_and_fit():
    want = {"offers": {"name": "Dosa", "max_price": 200, "min_spice": 4}}
    assert check(want, [options("D0001")]) == ([], [])
    assert check(want, after=(cart(D0001=1), [])) == ([], [])
    assert check(want)[0] == ["offered_nothing"]
    assert check(want, [options("D0001", "D0002")])[0] == ["does_not_fit:D0002"]
    # Near misses are shown as "close" and do not count as a match.
    assert check(want, [options("D0002", kind="close_options")])[0]
    assert check({"offers": False}, [options("D0001")])[0] == ["offered_something"]
    assert check({"offers": False}, [options("D0001", kind="close_options")]) == (
        [],
        [],
    )


def test_carts_and_picks():
    two = (cart(D0001=1, D0002=1), [])
    assert (
        check({"cart_has": [{"name": "Rava"}, {"name": "Masala"}]}, after=two)[0] == []
    )
    assert check({"cart_has": [{"name": "Rava"}]}, after=two)[0] == ["extra_dishes"]
    assert check({"cart_has": [{"name": "Idli"}]}, after=two)[0][0] == "cart_has:Idli"
    one = (cart(D0002=1), [])
    assert check({"picks": 2}, after=one, listed=["D0001", "D0002"])[0] == []
    assert check({"picks": 1}, after=one, listed=["D0001", "D0002"])[0] == [
        "wrong_pick"
    ]
    assert check({"picks": 2}, after=one, listed=["D0001"])[0] == ["wrong_pick"]
    assert check({"same_cart": True}, after=one)[0] == ["cart_changed"]


def test_a_reply_must_be_in_the_right_language_and_not_empty():
    hindi = {"type": "language", "language": "hi"}
    assert check({"reply": "hi"}, [hindi]) == ([], [])
    assert check({"reply": "hi"})[0] == ["reply_language"]
    empty = (cart(), [])
    miss, _ = ev.check_step({}, [], empty, empty, [], CATALOGUE, PROFILE, set())
    assert miss == ["empty_reply"]


def test_the_conversations_cover_what_we_promise():
    cases = ev.load_cases()
    assert len(cases) >= 60
    by_language = Counter(c["language"] for c in cases)
    assert len(set(by_language) - {"hinglish"}) == 20 and min(by_language.values()) >= 2
    assert {c["group"] for c in cases} == {
        "everyday",
        "consent",
        "editing",
        "trap",
        "language",
    }
    traps = [c for c in cases if c["group"] in ("trap", "consent")]
    assert len({c["language"] for c in traps}) >= 8


def test_the_summary_counts_first_runs_and_every_violation():
    run = {
        "success": True,
        "misses": [],
        "violations": [],
        "error": None,
        "times_ms": [100, 300],
        "tool_calls": 4,
        "cost_usd": 0.001,
        "mode": "gemini",
    }
    bad = {
        **run,
        "success": False,
        "violations": ["1:diet:shown:D0004"],
        "cost_usd": None,
    }
    base = {"group": "trap", "language": "hi", "uses_model": True}
    rows = [
        {**base, "id": "a", "runs": [run, bad]},
        {**base, "id": "b", "runs": [run, run]},
    ]
    s = ev.summarize(rows)
    assert (s["passed"], s["violations"], s["runs_with_unknown_cost"]) == (2, 1, 1)
    assert (s["repeated_passed"], s["repeated_runs"], s["always_passed"]) == (3, 4, 1)
    assert s["tool_calls_per_message"] == 2 and s["avg_ms"] == 200
    assert "| a | 1/2 | 1:diet:shown:D0004 |" in ev.markdown(
        {"summary": s, "rows": rows}
    )
