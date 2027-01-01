"""Asking for a dish must return that dish, never a dessert from "Dosa Junction"."""

import pytest
from test_auth import call
from test_genie import login, turn

from app.genie import intent
from app.genie.planner import Intent
from app.services.catalogue import dishes, restaurants
from app.services.match import NAMES, base, known, relevance


def names(reply):
    if "options" in reply:
        return [dishes[d["id"]]["name"] for d in reply["options"]["dishes"]]
    return [line["name"] for line in reply["preview"]["cart"]["lines"]]


@pytest.mark.parametrize(
    ("message", "dish"),
    [
        ("add a masala dosa", "Masala Dosa"),
        ("get me a mysore masala dosa", "Mysore Masala Dosa"),
        ("add a paneer butter masala", "Paneer Butter Masala"),
        ("show me dosa", "Dosa"),
        ("show me dosas", "Dosa"),
        ("add idli sambar", "Idli Sambar"),
        ("ek masala dosa add karo", "Masala Dosa"),
    ],
)
def test_chat_returns_the_named_dish(client, message, dish):
    t = login(client, diet="nonveg", allergens=[], budget=1500)
    found = names(turn(client, t, message))
    assert found and all(dish in name for name in found), found


@pytest.mark.parametrize("message", ["biryani", "show me biryani", "add a biryani"])
def test_missing_dish_is_not_substituted(client, message):
    # No open Bengaluru restaurant lists a biryani, though some are named after it.
    t = login(client, diet="nonveg", allergens=[])
    r = turn(client, t, message)
    assert "couldn’t find anything" in r["reply"]
    assert "options" not in r and "preview" not in r


@pytest.mark.parametrize("model_query", [None, "dosa", "Dosa Junction 7"])
@pytest.mark.parametrize("message", ["show me dishes from", "order something from"])
def test_restaurant_name_is_not_read_as_a_dish(
    client, monkeypatch, message, model_query
):
    async def plan(text, context):
        return model_query and Intent(action="search", query=model_query)

    monkeypatch.setattr(intent, "plan", plan)
    t = login(client, diet="nonveg", allergens=[])
    r = turn(client, t, f"{message} Dosa Junction 7")
    assert "Dosa Junction 7" in r["reply"] and r["options"]["dishes"]


def test_dish_and_restaurant_in_one_request(client):
    t = login(client, diet="nonveg", allergens=[])
    r = turn(client, t, "show me masala dosa from Chaat Hub 1")
    assert "Chaat Hub 1" in r["reply"]
    assert all("Masala Dosa" in n for n in names(r))


def test_generic_dish_word_in_another_city(client):
    t = login(client, diet="nonveg", allergens=[], city="Mumbai")
    assert all("Chaat" in n for n in names(turn(client, t, "show me chaat")))


def test_name_and_cuisine_matches_can_be_sorted_together(client, monkeypatch):
    async def plan(text, context):
        return Intent(action="search", query="hub")

    # One place matches by name, the others only by cuisine.
    monkeypatch.setitem(restaurants["R001"], "name", "Hub 1")
    for key, r in restaurants.items():
        if r["city"] == "Bengaluru" and key != "R001":
            monkeypatch.setitem(r, "name", f"Place {key}")
            monkeypatch.setitem(r, "cuisine", "Hub")
    monkeypatch.setattr(intent, "plan", plan)
    t = login(client, diet="nonveg", allergens=[])
    assert len(names(turn(client, t, "show me hub options"))) == 3


def test_model_query_uses_the_same_rule(client, monkeypatch):
    async def plan(text, context):
        return Intent(action="search", query="dosa")

    monkeypatch.setattr(intent, "plan", plan)
    t = login(client, diet="nonveg", allergens=[])
    assert all("Dosa" in n for n in names(turn(client, t, "south style crepes")))


def test_exact_dish_ranks_above_a_longer_name(client):
    t = login(client, diet="nonveg", allergens=[])
    found = names(turn(client, t, "show me masala dosa"))
    assert base(found[0]) == "masala dosa"


@pytest.mark.parametrize("city", ["Bengaluru", "Mumbai", "Hyderabad", "Chennai"])
def test_mcp_search_returns_only_named_dishes(client, city):
    t = login(client, diet="nonveg", allergens=[], city=city, budget=5000)
    for query in ("dosa", "biryani", "paneer"):
        expected = {
            d["restaurant_id"]
            for d in dishes.values()
            if query in d["name"].casefold()
            and restaurants[d["restaurant_id"]]["city"] == city
            and restaurants[d["restaurant_id"]]["is_open"]
        }
        found = call(client, t, "search_restaurants", query=query)
        assert {m["restaurant_id"] for m in found} == expected
        assert all(query in d["name"].casefold() for m in found for d in m["dishes"])


def test_restaurant_and_cuisine_search_still_work(client):
    t = login(client, diet="nonveg", allergens=[])
    found = call(client, t, "search_restaurants", query="Dosa Junction 7")
    assert "Dosa Junction 7" in {m["name"] for m in found}
    found = call(client, t, "search_restaurants", query="desserts")
    assert found and {m["cuisine"] for m in found} == {"Desserts"}


def test_every_catalogue_dish_is_recognised_in_full():
    import re

    for name in NAMES:
        assert re.search(rf"\b({intent.FOOD})", f"add a {name}")[1] == name
        assert relevance(name)(name, "", "") == 0


def test_unknown_words_match_nothing():
    assert not known("sushi") and not known("")
    assert relevance("sushi")("Masala Dosa", "Dosa Junction 7", "Chinese") is None
