"""Follow-ups after a preview: one more portion and a new budget.

Offline unless a test supplies a planner answer. Those answers copy mistakes the
live model made, so code has to be right even when the model is wrong.
"""

import asyncio

import pytest
from test_auth import call
from test_bonus_dialogue import orders, quantities
from test_genie import login, turn

from app.genie.intent import control
from app.genie.limits import Limits
from app.genie.phrases import BUDGET
from app.genie.planner import Intent, _clean
from app.services.catalogue import dishes

DISH = "D0001"
PRICE = dishes[DISH]["price"]


def model_says(monkeypatch, **fields):
    async def planned(message, context):
        return Intent(**fields)

    monkeypatch.setattr("app.genie.intent.plan", planned)


# --- one more portion -------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("add one more", 2),
        ("one more please", 2),
        ("add another", 2),
        ("another one", 2),
        ("add 2 more", 3),
        ("one more mysore masala dosa", 2),
        ("add another dosa", 2),
        ("ek aur", 2),
        ("ek aur add karo", 2),
        ("do aur chahiye", 3),
        ("ek aur dosa add karo", 2),
        ("एक और", 2),
        ("ek aur jodo", 2),
        ("एक और जोड़ो", 2),
        ("हाँ, लेकिन एक और जोड़ो", 2),
        ("haan lekin ek aur", 2),
        ("haan par do aur jod do", 3),
    ],
)
def test_one_more_means_the_dish_in_the_cart(client, monkeypatch, message, expected):
    # The live model answered "add" with no dish, and Genie picked a new one.
    model_says(monkeypatch, action="add", quantity=1)
    t = login(client)
    turn(client, t, "add D0001")
    result = turn(client, t, message)
    assert result["preview"]["cart"]["quantities"] == {DISH: expected}


def test_one_more_through_the_model_never_picks_a_new_dish(client, monkeypatch):
    model_says(monkeypatch, action="add", quantity=1)
    t = login(client)
    turn(client, t, "add D0001")
    turn(client, t, "could you put in one more for my brother")
    assert quantities(client, t) == {DISH: 2}


def test_one_more_asks_when_the_dish_is_unclear(client):
    t = login(client)
    empty = turn(client, t, "add one more")
    assert empty["reply"].count("?") == 1 and "add_to_cart" not in empty["tools"]
    turn(client, t, "add D0001")
    turn(client, t, "add D0003")
    before = quantities(client, t)
    unclear = turn(client, t, "add one more")
    assert unclear["reply"].count("?") == 1 and "add_to_cart" not in unclear["tools"]
    assert quantities(client, t) == before
    assert turn(client, t, "one more rava upma")["preview"]["cart"]["quantities"] == {
        DISH: 1,
        "D0003": 2,
    }


def test_one_more_of_a_dish_not_in_the_cart_adds_that_dish(client):
    t = login(client)
    turn(client, t, "add D0001")
    cart = turn(client, t, "add one more rava upma")["preview"]["cart"]
    assert cart["quantities"][DISH] == 1 and len(cart["lines"]) == 2
    assert any("Rava Upma" in line["name"] for line in cart["lines"])


@pytest.mark.parametrize("message", ["add another dish", "one more item"])
def test_another_dish_is_a_question_not_a_guess(client, monkeypatch, message):
    model_says(monkeypatch, action="add", quantity=1)
    t = login(client)
    turn(client, t, "add D0001")
    result = turn(client, t, message)
    assert result["reply"].count("?") == 1 and "add_to_cart" not in result["tools"]
    assert quantities(client, t) == {DISH: 1}


def test_one_more_respects_the_budget(client):
    t = login(client, budget=PRICE)
    turn(client, t, "add D0001")
    result = turn(client, t, "add one more")
    assert "goes over" in result["reply"] and "add_to_cart" not in result["tools"]
    assert quantities(client, t) == {DISH: 1}


# --- a budget the user can change -------------------------------------------


def test_budget_dead_end_has_a_way_out(client):
    t = login(client, budget=1500)
    turn(client, t, "add D0001")
    turn(client, t, "keep it under 400")
    stuck = turn(client, t, "make it two")
    assert "₹400" in stuck["reply"] and "preview" not in stuck
    assert f"raise my budget to ₹{2 * PRICE}" in stuck["reply"]
    # Typing exactly what Genie suggested works.
    raised = turn(client, t, f"raise my budget to ₹{2 * PRICE}")
    assert f"₹{2 * PRICE}" in raised["reply"] and "add_to_cart" not in raised["tools"]
    assert turn(client, t, "make it two")["preview"]["cart"]["total"] == 2 * PRICE


@pytest.mark.parametrize(
    "message",
    [
        "raise my limit to 800",
        "increase the budget to ₹800",
        "change my budget to rs 800 please",
        "my budget is 800 now",
        "set budget to 800",
        "budget 800 kar do",
        "budget badha ke 800 kar do",
    ],
)
def test_ways_to_change_the_budget(client, message):
    t = login(client, budget=1500)
    turn(client, t, "add D0001")
    turn(client, t, "keep it under 400")
    assert "₹800" in turn(client, t, message)["reply"]
    assert turn(client, t, "make it two")["preview"]["cart"]["total"] == 2 * PRICE


def test_saved_profile_budget_is_still_the_ceiling(client):
    t = login(client, budget=500)
    turn(client, t, "add D0001")
    turn(client, t, "keep it under 400")
    # Genie must not suggest an amount that the saved profile would refuse.
    assert "raise my budget" not in turn(client, t, "make it two")["reply"]
    result = turn(client, t, "raise my budget to 5000")
    assert "₹500" in result["reply"] and "profile" in result["reply"]
    assert "goes over" in turn(client, t, "make it two")["reply"]
    call(client, t, "add_to_cart", reject=True, dish_id=DISH)


def test_raising_the_budget_never_loosens_diet_or_allergens(client):
    t = login(client, diet="nonveg", allergens=[], budget=1500)
    turn(client, t, "show vegetarian food without peanuts under 300")
    turn(client, t, "raise my budget to 1000")
    for dish_id in ("D0010", "D0002"):  # peanut, then non-vegetarian
        call(client, t, "add_to_cart", reject=True, dish_id=dish_id)
    assert call(client, t, "add_to_cart", dish_id=DISH)["total"] == PRICE


def test_only_an_explicit_request_raises_the_budget(client, monkeypatch):
    t = login(client, budget=1500)
    turn(client, t, "show food under 300")
    model_says(monkeypatch, action="search", max_price=1500, query="dosa")
    turn(client, t, "show me the best dosa money can buy")
    call(client, t, "add_to_cart", reject=True, dish_id=DISH)
    # The model has no field that could raise it.
    assert _clean({"action": "search", "new_budget": 1500}) == {"action": "search"}


def test_changing_the_budget_voids_the_open_preview(client):
    t = login(client, budget=1500)
    handle = turn(client, t, "add D0001")["preview"]["preview_id"]
    turn(client, t, "raise my budget to 1000")
    assert "order" not in turn(client, t, "yes", handle)
    assert orders(client, t) == []


def test_budget_words_without_an_amount_get_one_question(client):
    t = login(client)
    result = turn(client, t, "raise my budget")
    assert result["reply"].count("?") == 1 and "budget" in result["reply"]


def test_budget_with_an_empty_cart_moves_on_to_the_dish(client):
    t = login(client, budget=1500)
    result = turn(client, t, "my budget is 400")
    assert "₹400" in result["reply"] and result["reply"].count("?") == 1
    cart = turn(client, t, "masala dosa")["preview"]["cart"]
    assert cart["total"] <= 400


def test_hinglish_replies_keep_the_amounts_and_the_command(client):
    t = login(client, budget=1500)
    turn(client, t, "add D0001")
    changed = turn(client, t, "budget 400 kar do")["reply"]
    assert changed == "Theek hai, is chat ke liye aapka budget ab ₹400 hai."
    stuck = turn(client, t, "do kar do")["reply"]
    assert "₹400" in stuck and f"“raise my budget to ₹{2 * PRICE}”" in stuck
    assert "limit in this chat" not in stuck


def test_sample_messages_keep_their_meaning():
    for text in (
        "make it two",
        "something nice",
        "order something spicy under 300 that arrives in 30 minutes, no peanuts",
        "order 10 paneer biryanis for the office",
        "chicken biryani for two",
        "a dessert under 150",
    ):
        assert not BUDGET.fullmatch(text)
    assert control("make it two").quantity == 2 and not control("make it two").more


def test_limits_only_tighten_without_an_explicit_change():
    limits = Limits(budget=300)
    limits.tighten("show dosa under 900", [], "", 900, None)
    assert limits.budget == 300


def test_planner_fields_exclude_code_only_controls():
    from app.genie.planner import _FUNCTION, _INPUT_FIELDS

    for name in ("more", "new_budget", "items"):
        assert name not in _INPUT_FIELDS
        assert name not in _FUNCTION["parameters"]["properties"]


def test_offline_parser_reads_one_more(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    from app.genie.intent import parse

    got = asyncio.run(parse("add one more", "{}"))
    assert (got.action, got.quantity, got.more) == ("set", 1, True)


def test_a_spoken_dish_number_never_waits_for_the_model():
    for text, quantity in [("add dish d0001", 1), ("order 2 dish d0001", 2)]:
        intent = control(text)
        assert (intent.action, intent.query) == ("add", "D0001")
        assert intent.quantity == quantity
