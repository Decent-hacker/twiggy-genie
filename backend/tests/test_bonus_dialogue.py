"""Bonus dialogue regressions: suggestions, Hinglish turns and spoken constraints.

Everything runs offline through the real Genie, MCP and database path. The shared
``client`` fixture removes GEMINI_API_KEY, so intents come from the deterministic
parser only. Each test asserts the commerce invariants (no cart change, no order,
no consent) alongside the reply, so a friendly answer can never hide a mutation.
"""

import pytest
from test_auth import PROFILE, auth, call
from test_genie import login, turn

from app.mcp.contracts import Cart, Order, Profile
from app.services.catalogue import allowed, dishes, restaurants

CITY = PROFILE["city"]
DISH = "D0001"  # The dish the existing Genie tests order by ID.
READ_ONLY_TOOLS = {"view_cart", "search_restaurants", "get_menu"}
MUTATING_TOOLS = {"add_to_cart", "preview_order", "place_order", "cancel_order"}


def quantities(c, t):
    return call(c, t, "view_cart")["quantities"]


def orders(c, t):
    return c.get("/api/orders", headers=auth(t)).json()


def error_text(result):
    return "".join(part.get("text", "") for part in result["content"])


def local_dishes():
    return sorted(
        (
            d
            for d in dishes.values()
            if restaurants[d["restaurant_id"]]["is_open"]
            and restaurants[d["restaurant_id"]]["city"] == CITY
        ),
        key=lambda d: d["id"],
    )


def check_cart(cart):
    """The cart payload matches the MCP schema and its own arithmetic."""
    parsed = Cart.model_validate(cart)
    assert parsed.quantities == {line.dish_id: line.quantity for line in parsed.lines}
    assert parsed.total == sum(line.subtotal for line in parsed.lines)
    for line in parsed.lines:
        assert line.subtotal == line.quantity * line.unit_price
        assert line.unit_price == dishes[line.dish_id]["price"]
        assert dishes[line.dish_id]["restaurant_id"] == parsed.restaurant_id
    return parsed


def check_preview(event):
    assert set(event) == {"type", "preview_id", "cart"}
    assert event["preview_id"] and "confirmation" not in str(event)
    return check_cart(event["cart"])


def check_options(event, profile):
    assert set(event) == {"type", "dishes"}
    assert 1 <= len(event["dishes"]) <= 3
    for option in event["dishes"]:
        assert set(option) == {"id", "eta_minutes"}
        assert option["eta_minutes"] > 0 and option["id"] in dishes
        assert allowed(profile, dishes[option["id"]])
    ids = [option["id"] for option in event["dishes"]]
    assert len(set(ids)) == len(ids)
    return ids


def check_order(event):
    order = Order.model_validate(event["order"])
    check_cart(event["order"])
    return order


def untouched(c, t, result, before):
    """The turn read state only: no mutating tool, preview, order, or cart change."""
    assert not MUTATING_TOOLS & set(result["tools"]), result["tools"]
    assert "preview" not in result and "order" not in result
    assert call(c, t, "view_cart") == before


# --- "suggest for now" is read-only until an explicit choice ----------------


def test_time_changes_ranking_without_relaxing_constraints(client, monkeypatch):
    token = login(client, budget=300)
    profile = Profile(**{**PROFILE, "budget": 300})
    suggestions = []
    for meal in ("breakfast", "dinner"):
        monkeypatch.setattr("app.genie.agent.meal_now", lambda meal=meal: meal)
        response = turn(client, token, "suggest for now")
        ids = check_options(response["options"], profile)
        assert all(dishes[i]["price"] <= 300 for i in ids)
        assert meal in response["reply"] and "search_restaurants" in response["tools"]
        suggestions.append(ids)
    assert suggestions[0] != suggestions[1]
    assert quantities(client, token) == {} and orders(client, token) == []


def test_normalization_cannot_grant_checkout_consent(client, monkeypatch):
    token = login(client)
    handle = turn(client, token, "add D0001")["preview"]["preview_id"]
    monkeypatch.setattr("app.genie.agent.normalize", lambda _: "yes")
    result = turn(client, token, "not sure", handle)
    assert "place_order" not in result["tools"] and orders(client, token) == []


def test_suggest_for_now_reads_through_mcp_then_explicit_choice_and_yes(client):
    t = login(client)
    profile = Profile(**{**PROFILE, "budget": 5000})
    before = call(client, t, "view_cart")
    assert before["quantities"] == {}

    suggested = turn(client, t, "suggest for now")
    # Options come from MCP reads only; nothing was added, previewed or placed.
    assert {"search_restaurants", "get_menu"} & set(suggested["tools"])
    assert set(suggested["tools"]) <= READ_ONLY_TOOLS
    untouched(client, t, suggested, before)
    ids = check_options(suggested["options"], profile)
    assert "1." in suggested["reply"] and suggested["reply"].count("?") == 1
    assert all(dishes[i]["name"] in suggested["reply"] for i in ids)
    assert orders(client, t) == []

    # Consent needs a preview that does not exist yet, whatever handle is sent.
    for handle in (None, "forged"):
        premature = turn(client, t, "yes", handle)
        assert "order" not in premature and "place_order" not in premature["tools"]
    assert call(client, t, "view_cart") == before and orders(client, t) == []

    # Naming the option is the explicit choice; it still stops at a preview.
    words = ["first one", "second one", "third one"]
    index = min(1, len(ids) - 1)
    chosen = ids[index]
    selected = turn(client, t, words[index])
    assert "add_to_cart" in selected["tools"] and "place_order" not in selected["tools"]
    assert "order" not in selected
    cart = check_preview(selected["preview"])
    assert cart.quantities == {chosen: 1}
    assert cart.total == dishes[chosen]["price"]
    assert quantities(client, t) == {chosen: 1} and orders(client, t) == []

    placed = turn(client, t, "yes", selected["preview"]["preview_id"])
    order = check_order(placed["order"])
    assert order.status == "PLACED" and order.quantities == {chosen: 1}
    assert order.total == dishes[chosen]["price"]
    assert [o["order_id"] for o in orders(client, t)] == [order.order_id]


@pytest.mark.parametrize(
    "message", ["suggest for now", "suggest some options", "show me options"]
)
def test_suggestions_never_add_anything_by_themselves(client, message):
    t = login(client)
    before = call(client, t, "view_cart")
    result = turn(client, t, message)
    untouched(client, t, result, before)
    assert "options" in result and orders(client, t) == []
    # Asking again, or answering with no choice, still changes nothing.
    again = turn(client, t, message)
    untouched(client, t, again, before)
    assert orders(client, t) == []


@pytest.mark.parametrize("message", ["first one", "second one", "option 3", "2"])
def test_choosing_an_option_before_any_suggestion_adds_nothing(client, message):
    t = login(client)
    before = call(client, t, "view_cart")
    result = turn(client, t, message)
    untouched(client, t, result, before)
    assert orders(client, t) == []


# --- Hinglish turns, in order ------------------------------------------------


def test_hinglish_add_edit_cart_track_and_confirm_in_order(client):
    price = dishes[DISH]["price"]
    t = login(client)

    added = turn(client, t, "D0001 add karo")
    assert "add_to_cart" in added["tools"] and "place_order" not in added["tools"]
    first = check_preview(added["preview"])
    assert first.quantities == {DISH: 1} and "order" not in added
    assert quantities(client, t) == {DISH: 1} and orders(client, t) == []

    doubled = turn(client, t, "do kar do")
    second = check_preview(doubled["preview"])
    assert second.quantities == {DISH: 2} and second.total == 2 * price
    assert doubled["preview"]["preview_id"] != added["preview"]["preview_id"]
    assert "order" not in doubled and quantities(client, t) == {DISH: 2}

    shown = turn(client, t, "cart dikhao")
    assert not MUTATING_TOOLS & set(shown["tools"])
    assert "preview" not in shown and "order" not in shown
    assert check_cart(shown["cart"]["cart"]).quantities == {DISH: 2}
    assert f"₹{2 * price}" in shown["reply"]
    assert quantities(client, t) == {DISH: 2} and orders(client, t) == []
    # Looking at the cart used up the consent the doubled preview carried.
    assert "order" not in turn(client, t, "haan", doubled["preview"]["preview_id"])
    assert orders(client, t) == []

    # Nothing has been ordered yet, so there is nothing to find.
    missing = turn(client, t, "order kahan hai")
    assert "order" not in missing and not MUTATING_TOOLS & set(missing["tools"])
    assert "koi order nahi hai" in missing["reply"] and quantities(client, t) == {
        DISH: 2
    }
    assert orders(client, t) == []

    fresh = turn(client, t, "preview order")["preview"]
    assert check_preview(fresh).quantities == {DISH: 2}
    placed = turn(client, t, "haan", fresh["preview_id"])
    order = check_order(placed["order"])
    assert order.status == "PLACED" and order.total == 2 * price
    assert order.quantities == {DISH: 2}
    assert [o["order_id"] for o in orders(client, t)] == [order.order_id]

    found = turn(client, t, "order kahan hai")
    assert not MUTATING_TOOLS & set(found["tools"]) and "preview" not in found
    located = check_order(found["order"])
    assert located.order_id == order.order_id and located.status == "PLACED"
    assert len(orders(client, t)) == 1


def test_hinglish_quantity_edit_without_a_clear_dish_changes_nothing(client):
    t = login(client)
    empty = turn(client, t, "do kar do")
    assert "?" in empty["reply"]
    untouched(client, t, empty, call(client, t, "view_cart"))
    assert quantities(client, t) == {}

    other = next(
        d["id"]
        for d in local_dishes()
        if d["id"] != DISH
        and d["restaurant_id"] == dishes[DISH]["restaurant_id"]
        and allowed(Profile(**{**PROFILE, "budget": 5000}), d)
    )
    turn(client, t, f"add {DISH.lower()}")
    turn(client, t, f"add {other.lower()}")
    before = call(client, t, "view_cart")
    assert before["quantities"] == {DISH: 1, other: 1}
    ambiguous = turn(client, t, "do kar do")
    assert "?" in ambiguous["reply"]
    untouched(client, t, ambiguous, before)
    assert orders(client, t) == []


@pytest.mark.parametrize(
    "message", ["haan mat karo", "haan, mat karo", "haan nahi", "haan?", "yes?", "हाँ?"]
)
def test_haan_with_a_negation_never_places_an_order(client, message):
    price = dishes[DISH]["price"]
    t = login(client)
    handle = turn(client, t, f"add {DISH.lower()}")["preview"]["preview_id"]

    refused = turn(client, t, message, handle)
    assert "order" not in refused and "place_order" not in refused["tools"]
    assert quantities(client, t) == {DISH: 1} and orders(client, t) == []
    # The refused turn consumed the consent, so the old handle cannot be replayed.
    replay = turn(client, t, "haan", handle)
    assert "order" not in replay and orders(client, t) == []

    # A plain haan on a fresh preview does place it, so the checks above are real.
    fresh = turn(client, t, "preview order")["preview"]
    placed = check_order(turn(client, t, "haan", fresh["preview_id"])["order"])
    assert placed.total == price and placed.quantities == {DISH: 1}
    assert len(orders(client, t)) == 1


@pytest.mark.parametrize("message", ["cart dikhao", "order kahan hai"])
def test_hinglish_lookups_leave_a_real_cart_untouched(client, message):
    t = login(client)
    call(client, t, "add_to_cart", dish_id=DISH)
    before = call(client, t, "view_cart")
    result = turn(client, t, message)
    untouched(client, t, result, before)
    assert quantities(client, t) == {DISH: 1} and orders(client, t) == []


# --- spoken price, spice and allergen constraints ---------------------------


def test_rupee_spice_and_moongfali_constraints_hold_across_mcp(client):
    t = login(client, diet="nonveg", allergens=[])
    other = login(client, diet="nonveg", allergens=[])
    nuts = min(
        (d for d in local_dishes() if "peanut" in d["allergens"] and d["price"] <= 300),
        key=lambda d: (d["price"], d["id"]),
    )
    pricey = next(
        d
        for d in local_dishes()
        if d["price"] > 300 and not set(d["allergens"]) & {"peanut"}
    )
    before = call(client, t, "view_cart")

    result = turn(client, t, "₹300 ke andar kuch teekha dikhao, moongfali nahi")
    assert "search_restaurants" in result["tools"]
    untouched(client, t, result, before)
    profile = Profile(**{**PROFILE, "diet": "nonveg", "allergens": [], "budget": 5000})
    ids = check_options(result["options"], profile)
    for dish_id in ids:
        dish = dishes[dish_id]
        assert dish["price"] <= 300, dish
        assert dish["spice_level"] >= 4, dish
        assert "peanut" not in dish["allergens"], dish
    assert "1." in result["reply"] and orders(client, t) == []

    # The restrictions live in the server, not only in the wording of the reply.
    def menu_ids(who):
        rid = nuts["restaurant_id"]
        menu = call(client, who, "get_menu", restaurant_id=rid)
        return {d["id"] for d in menu["dishes"]}

    assert nuts["id"] not in menu_ids(t) and nuts["id"] in menu_ids(other)
    refused = call(client, t, "add_to_cart", reject=True, dish_id=nuts["id"])
    assert "conflicts with your dietary restrictions" in error_text(refused)
    over = call(client, t, "add_to_cart", reject=True, dish_id=pricey["id"])
    assert "budget" in error_text(over).lower()
    assert call(client, t, "view_cart") == before

    # Picking from the listed options stays inside the constraints.
    picked = turn(client, t, "first one")
    cart = check_preview(picked["preview"])
    assert cart.quantities == {ids[0]: 1} and cart.total <= 300
    assert "order" not in picked and orders(client, t) == []
    assert quantities(client, t) == {ids[0]: 1}


def test_hinglish_dish_lookup_and_mixed_negation_are_read_only(client):
    t = login(client)
    before = call(client, t, "view_cart")
    lookup = turn(client, t, "D0001 dikhao")
    untouched(client, t, lookup, before)
    assert [d["id"] for d in lookup["options"]["dishes"]] == [DISH]
    for message in (
        "do not add paneer karo",
        "D0001 add mat karo",
        "don't order dosa bhai",
    ):
        untouched(client, t, turn(client, t, message), before)
