"""Which words place an order after a preview, and which only show it again.

Consent is read from the user's own message. Hinglish translation and the model
come later and can never supply it.
"""

import pytest
from test_auth import call
from test_bonus_dialogue import orders, quantities
from test_genie import login, turn

from app.genie.intent import NO, YES
from app.services.catalogue import dishes

DISH = "D0001"
PRICE = dishes[DISH]["price"]


# --- a clear yes ------------------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "yep",
        "Yup!",
        "haan ji",
        "Haanji",
        "ji haan",
        "yes, place the order",
        "Yes, place my order.",
        "yes, please",
        "हाँ जी",
        "जी हाँ",
    ],
)
def test_clear_yes_places_the_previewed_order(client, message):
    t = login(client)
    handle = turn(client, t, "add D0001")["preview"]["preview_id"]
    placed = turn(client, t, message, handle)
    assert placed["order"]["order"]["quantities"] == {DISH: 1}
    assert len(orders(client, t)) == 1
    # Used once. The same words cannot buy a second time.
    assert "order" not in turn(client, t, message, handle)
    assert len(orders(client, t)) == 1


@pytest.mark.parametrize("message", ["yep", "haan ji", "yes, place the order"])
def test_clear_yes_still_needs_a_live_preview(client, message):
    t = login(client)
    call(client, t, "add_to_cart", dish_id=DISH)
    for handle in (None, "forged"):
        result = turn(client, t, message, handle)
        assert "order" not in result and "place_order" not in result["tools"]
    handle = turn(client, t, "preview order")["preview"]["preview_id"]
    turn(client, t, "make it two")
    assert "order" not in turn(client, t, message, handle)
    assert orders(client, t) == []


def test_high_value_order_still_needs_two_clear_yeses(client):
    t = login(client)
    first = turn(client, t, "order 6 D0001")["preview"]["preview_id"]
    second = turn(client, t, "yep", first)
    assert "order" not in second and "again" in second["reply"]
    assert orders(client, t) == []
    placed = turn(client, t, "haan ji", second["preview"]["preview_id"])
    assert placed["order"]["order"]["total"] == 6 * PRICE


@pytest.mark.parametrize(
    "message",
    [
        "yep?",
        "haan ji?",
        "yep but make it two",
        "yes, place the order for two",
        "yep no",
        "haan ji mat karo",
        "don't place the order",
        "yes, place the order tomorrow",
        "is it yes, place the order",
    ],
)
def test_a_qualified_yes_is_not_consent(client, message):
    t = login(client)
    handle = turn(client, t, "add D0001")["preview"]["preview_id"]
    result = turn(client, t, message, handle)
    assert "order" not in result and "place_order" not in result["tools"]
    assert orders(client, t) == []


def test_translation_and_model_output_cannot_supply_the_new_yes(client, monkeypatch):
    for words in ("yep", "haan ji", "yes place the order"):
        t = login(client)
        handle = turn(client, t, "add D0001")["preview"]["preview_id"]
        with monkeypatch.context() as patch:
            patch.setattr("app.genie.agent.normalize", lambda _, words=words: words)
            result = turn(client, t, "not certain", handle)
        assert "place_order" not in result["tools"] and orders(client, t) == []


def test_yes_and_no_lists_do_not_overlap():
    assert not YES & NO
    # These stay unclear on purpose. See test_ambiguous_yes_never_places_an_order.
    assert not YES & {"yeah", "sure", "confirm", "ok", "yes place it", "theek hai"}


@pytest.mark.parametrize(
    ("message", "quantity"), [("do kar do", 2), ("teen kar do", 3), ("make it two", 2)]
)
def test_an_edit_after_a_preview_is_still_an_edit(client, message, quantity):
    """ "do kar do" means "make it two", though each word can also mean "go ahead"."""
    t = login(client)
    handle = turn(client, t, "add D0001")["preview"]["preview_id"]
    result = turn(client, t, message, handle)
    assert result["preview"]["cart"]["quantities"] == {DISH: quantity}
    assert "order" not in result and orders(client, t) == []


@pytest.mark.parametrize(
    "message", ["yeah", "sure", "ok go ahead", "yes, place it", "theek hai", "kar do"]
)
def test_unclear_yes_shows_the_order_again(client, message):
    t = login(client)
    handle = turn(client, t, "add D0001")["preview"]["preview_id"]
    result = turn(client, t, message, handle)
    assert "order" not in result and "place_order" not in result["tools"]
    assert "yes" in result["reply"] and result["preview"]["preview_id"] != handle
    assert quantities(client, t) == {DISH: 1} and orders(client, t) == []
    placed = turn(client, t, "yes", result["preview"]["preview_id"])
    assert placed["order"]["order"]["quantities"] == {DISH: 1}
