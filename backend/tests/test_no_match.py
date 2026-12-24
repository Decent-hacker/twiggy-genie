import asyncio

import pytest
from test_bonus_dialogue import quantities
from test_chat_followups import model_says
from test_genie import login, turn

from app.genie.agent import Agent, Conversation
from app.genie.intent import parse
from app.genie.limits import Limits
from app.genie.phrases import LABELS
from app.genie.planner import Intent
from app.genie.replies import in_hinglish
from app.mcp.contracts import Profile
from app.services.catalogue import allowed, dishes, menu, restaurants, travel
from app.services.checkout import Session
from app.services.match import base
from app.services.search import Filters, search


def available(profile, word):
    return [
        d
        for d in dishes.values()
        if word in d["name"]
        and allowed(profile, d)
        and (r := restaurants[d["restaurant_id"]])["is_open"]
        and r["city"] == profile.city
    ]


def eta(d, profile):
    return d["prep_minutes"] + travel(restaurants[d["restaurant_id"]], profile)


def select(query, profile, *, items=None, action="search", limits=None, **fields):
    limits = limits or Limits()
    active = limits.apply(profile)
    events = []

    async def read(name, **kwargs):
        if name == "get_menu":
            return menu(active, **kwargs).model_dump()
        assert name == "search_restaurants"
        return [m.model_dump() for m in search(active, Filters(**kwargs))]

    agent = Agent(
        Conversation(), read, lambda **event: events.append(event), None, None
    )
    agent.saved_budget = profile.budget
    cart = Session(profile).cart(items or {}).model_dump()
    intent = Intent(action=action, query=query, **fields)
    reply = asyncio.run(agent.select(intent, cart, active, limits, ""))
    assert reply.count("?") == 1 and reply.endswith("?")
    if agent.state.options:
        (event,) = events
        assert event["type"] == "close_options" and event["reason"] in reply
        ids = agent.state.options
        assert 0 < len(ids) <= 3
        assert event["dishes"] == [
            {"id": key, "eta_minutes": eta(dishes[key], profile)} for key in ids
        ]
        assert all(allowed(active, dishes[key]) for key in ids)
        assert in_hinglish(reply).splitlines()[0] != reply.splitlines()[0]
    return reply, agent.state.options


def best(rows):
    return [
        d["id"]
        for d in sorted(rows, key=lambda d: (-d["rating"], d["price"], d["id"]))[:3]
    ]


HERE = Profile(city="Bengaluru", diet="nonveg", budget=5000)


def test_unknown_word():
    reply, ids = select("sushi", HERE)
    assert "Which other dish" in reply and not ids


def test_search_preserves_both_dishes_when_planner_drops_one(monkeypatch):
    model_says(monkeypatch, action="search", query="masala dosa")
    intent = asyncio.run(parse("show masala dosa and idli", "{}"))
    assert intent.query == "masala dosa and idli"


def test_not_sold_in_city_or_cart_restaurant():
    profile = Profile(city="Delhi", diet="nonveg", budget=5000)
    assert not available(profile, "Biryani")
    reply, ids = select("chicken biryani", profile, action="add")
    assert "isn’t sold in Delhi" in reply
    assert ids == best(available(profile, "Chicken"))
    old = available(HERE, "Dosa")[0]
    reply, ids = select("chicken biryani", HERE, items={old["id"]: 1}, action="swap")
    assert restaurants[old["restaurant_id"]]["name"] in reply and "cart" in reply
    assert ids == best(
        [
            d
            for d in available(HERE, "Chicken")
            if d["restaurant_id"] == old["restaurant_id"]
        ]
    )


def test_unsafe_dishes_never_offered():
    profile = Profile(city="Chennai", diet="veg", allergens=["dairy"], budget=5000)
    reply, ids = select("chicken biryani", profile)
    assert "diet" in reply and ids == best(available(profile, "Biryani"))
    reply, ids = select("paneer biryani", profile)
    assert "allerg" in reply and all(
        "dairy" not in dishes[key]["allergens"] for key in ids
    )


def test_an_avoided_allergen_is_named_even_where_the_dish_is_not_sold():
    checked = {True: 0, False: 0}
    labels = {base(d["name"]): d["allergens"] for d in dishes.values()}
    cities = sorted({r["city"] for r in restaurants.values()})
    for name, allergens in labels.items():
        for allergen in allergens:
            anyone = {c: Profile(city=c, diet="nonveg", budget=5000) for c in cities}
            sold = {c: any(available(p, name.title())) for c, p in anyone.items()}
            for here in (True, False):
                city = next((c for c in cities if sold[c] is here), None)
                if not city:
                    continue
                profile = anyone[city].model_copy(update={"allergens": [allergen]})
                reply, ids, *_ = select(name, profile)
                assert f"It lists {LABELS[allergen]}, which you avoid." in reply
                assert all(allergen not in dishes[key]["allergens"] for key in ids)
                checked[here] += 1
    assert all(checked.values()), checked


def test_spice():
    rows = available(HERE, "Idli")
    assert max(d["spice_level"] for d in rows) < 4
    reply, ids = select("spicy idli", HERE, action="add")
    assert "spicy" in reply and ids == best(rows)


def test_time():
    rows = available(HERE, "Dosa")
    quickest = min(eta(d, HERE) for d in rows)
    reply, ids = select("dosa", HERE, limits=Limits(eta=quickest - 1))
    assert f"allow {quickest} minutes" in reply and f"{quickest - 1} min" in reply
    assert ids == best(rows)


def test_price_counts_portions_and_respects_saved_ceiling():
    rows = available(HERE, "Dosa")
    cost = 2 * min(d["price"] for d in rows)
    reply, ids = select("dosa", HERE, quantity=2, limits=Limits(budget=cost - 1))
    assert f"raise my budget to ₹{cost}" in reply and ids == best(rows)
    reply, ids = select(
        "dosa", HERE.model_copy(update={"budget": cost - 1}), quantity=2
    )
    assert "saved profile" in reply and f"₹{cost}" in reply
    assert "raise my budget" not in reply and not ids


def test_multiple_limits():
    reply, ids = select("dosa", HERE, limits=Limits(eta=1, budget=1))
    assert "together" in reply and not ids


def test_named_restaurant_with_every_dish_over_budget():
    row = available(HERE, "Dosa")[0]
    name = restaurants[row["restaurant_id"]]["name"]
    reply, ids = select("dosa", HERE, restaurant=name, limits=Limits(budget=1))
    assert "raise my budget" in reply
    assert ids == best(
        [
            d
            for d in available(HERE, "Dosa")
            if d["restaurant_id"] == row["restaurant_id"]
        ]
    )


def test_multi_add_honours_query_filters_in_cart(client):
    token = login(client, diet="nonveg", allergens=[])
    turn(client, token, "add D0001")
    before = quantities(client, token)
    result = turn(client, token, "add non veg dosa and idli")
    assert "add_to_cart" not in result["tools"] and quantities(client, token) == before


@pytest.mark.parametrize("block", ["spice", "time", "price"])
def test_picking_a_close_dish(client, block):
    token = login(client, diet="nonveg", allergens=[])
    message = {
        "spice": "add spicy idli",
        "time": "show dosa in 1 minute",
        "price": "add two dosas under 200",
    }[block]
    result = turn(client, token, message)
    assert "options" not in result and "add_to_cart" not in result["tools"]
    first = result["close_options"]["dishes"][0]
    assert quantities(client, token) == {}
    picked = turn(client, token, "the first one")
    quantity = 2 if block == "price" else 1
    if block != "spice":
        command = (
            f"allow {first['eta_minutes']} minutes"
            if block == "time"
            else f"raise my budget to ₹{quantity * dishes[first['id']]['price']}"
        )
        assert command in picked["reply"] and "add_to_cart" not in picked["tools"]
        turn(client, token, command)
        assert quantities(client, token) == {}
        picked = turn(client, token, "the first one")
    assert picked["preview"]["cart"]["quantities"] == {first["id"]: quantity}


def test_multi_search_and_cart_filters(client, monkeypatch):
    token = login(client, diet="nonveg", allergens=[])
    result = turn(client, token, "show masala dosa and idli")
    names = [dishes[d["id"]]["name"] for d in result["options"]["dishes"]]
    assert all(any(word in name for name in names) for word in ("Masala Dosa", "Idli"))
    turn(client, token, "add D0001")
    for query, accepts in [
        ("spicy veg", lambda d: d["spice_level"] >= 4 and d["veg_type"] == "veg"),
        ("non veg", lambda d: d["veg_type"] != "veg"),
        ("jain", lambda d: d["jain_friendly"] and d["veg_type"] == "veg"),
    ]:
        model_says(monkeypatch, action="search", query=query)
        result = turn(client, token, "show options")
        assert all(accepts(dishes[d["id"]]) for d in result["options"]["dishes"])
