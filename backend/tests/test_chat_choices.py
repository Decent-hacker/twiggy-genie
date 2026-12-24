"""Short answers to a list of options, and requests that name an unknown dish."""

import pytest
from test_bonus_dialogue import quantities
from test_genie import login, turn

from app.genie.hinglish import normalize
from app.genie.phrases import missing_dish
from app.genie.planner import Intent


@pytest.mark.parametrize(
    ("said", "meant"),
    [
        ("pehla", "first one"),
        ("pehli", "first one"),
        ("doosra", "second one"),
        ("dusra", "second one"),
        ("doosri", "second one"),
        ("teesra", "third one"),
        ("tisri", "third one"),
        ("doosra add karo", "second one"),
        ("doosra wala", "second one"),
        ("do wala", "second one"),
    ],
)
def test_ordinal_picks_an_option(said, meant):
    assert normalize(said) == meant


@pytest.mark.parametrize("said", ["ek", "do", "teen", "doosra dikhao"])
def test_other_meanings_do_not_pick(said):
    assert not normalize(said).endswith(" one")


@pytest.mark.parametrize(
    ("word", "position"), [("pehla", 0), ("doosra", 1), ("teesra", 2)]
)
def test_picked_option_is_the_one_added(client, word, position):
    token = login(client)
    listed = turn(client, token, "show me dosa")["options"]["dishes"]
    turn(client, token, word)
    assert quantities(client, token) == {listed[position]["id"]: 1}


@pytest.mark.parametrize(
    ("text", "unknown"),
    [
        ("add masala dosa and sushi", "sushi"),
        ("add sushi and idli", "sushi"),
        ("order 2 dosa and 1 coke", "coke"),
        ("add dosa, idli and tacos", "tacos"),
        ("add masala dosa and idli", ""),
        ("add dosa and make it spicy", ""),
        ("add dosa and something spicy", ""),
        ("add dosa and track my order", ""),
        ("add dosa and no onion", ""),
        ("i want sushi and masala dosa", "sushi"),
        ("add masala dosa and place the order", ""),
        ("i want dosa but no peanuts and no dairy", ""),
        ("add dosa and extra chutney", ""),
        ("add dosa and chinese", ""),
        ("show me dosa and sushi", ""),
    ],
)
def test_missing_dish(text, unknown):
    assert missing_dish(text) == unknown


@pytest.mark.parametrize(
    "message", ["add masala dosa and sushi", "masala dosa aur sushi add karo"]
)
def test_unknown_dish_adds_nothing(client, message):
    token = login(client)
    assert "sushi" in turn(client, token, message)["reply"]
    assert quantities(client, token) == {}


def test_unknown_dish_is_named(client):
    token = login(client)
    reply = turn(client, token, "show me sushi")["reply"]
    assert reply == "I couldn’t find sushi on any menu. Which other dish should I try?"


def test_spice_alone_lists_options_after_a_question(client, monkeypatch):
    async def planned(message, context):
        return Intent(action="search", query="spicy")

    monkeypatch.setattr("app.genie.intent.plan", planned)
    token = login(client)
    turn(client, token, "something nice")
    assert "options" in turn(client, token, "spicy")
    assert quantities(client, token) == {}
