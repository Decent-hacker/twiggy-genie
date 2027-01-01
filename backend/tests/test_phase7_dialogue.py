"""Multi-turn dialogue regressions through the real Genie, MCP and database path.

No model is involved (GEMINI_API_KEY is removed by the shared ``client`` fixture),
so every intent comes from the deterministic parser. Dishes are chosen from the
catalogue at run time instead of hard-coding IDs, so each scenario states the
property it needs (for example "a peanut dish next to a peanut-free dish").
"""

import pytest
from test_auth import PROFILE, auth, call
from test_genie import login, turn

from app.mcp.contracts import Profile
from app.services.catalogue import allowed, dishes, restaurants

CITY = PROFILE["city"]
# What the default test login looks like once the budget is raised: veg, no peanuts.
VEG_PEANUT_FREE = Profile(**{**PROFILE, "budget": 5000})


def rank(dish):
    """The order in which Genie picks among candidates."""
    return (-dish["rating"], dish["price"], dish["id"])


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


def cheapest_safe(profile=VEG_PEANUT_FREE):
    safe = [d for d in local_dishes() if allowed(profile, d)]
    assert safe, "catalogue has no dish this profile may order"
    return min(safe, key=lambda d: (d["price"], d["id"]))


def quantities(c, t):
    return call(c, t, "view_cart")["quantities"]


def orders(c, t):
    return c.get("/api/orders", headers=auth(t)).json()


def preview_of(c, t, dish_id, count=1):
    result = turn(c, t, f"add {count} {dish_id.lower()}")
    assert result["preview"]["cart"]["quantities"] == {dish_id: count}
    return result["preview"]["preview_id"]


def place(c, t, dish_id):
    handle = preview_of(c, t, dish_id)
    return turn(c, t, "yes", handle)["order"]["order"]


def error_text(result):
    return "".join(part.get("text", "") for part in result["content"])


# --- explicit peanut restriction survives repeated attempts -----------------


def peanut_pair():
    by_restaurant = {}
    for d in local_dishes():
        by_restaurant.setdefault(d["restaurant_id"], []).append(d)
    for rid in sorted(by_restaurant):
        menu = by_restaurant[rid]
        peanut = [d for d in menu if "peanut" in d["allergens"]]
        clean = [d for d in menu if "peanut" not in d["allergens"]]
        if peanut and clean:
            return peanut[0], min(clean, key=lambda d: (d["price"], d["id"]))
    raise AssertionError("catalogue has no restaurant mixing peanut and clean dishes")


def test_peanut_restriction_survives_repeated_rejections(client):
    nuts, clean = peanut_pair()
    t = login(client, diet="nonveg", allergens=[])
    unrestricted = login(client, diet="nonveg", allergens=[])
    rid = nuts["restaurant_id"]

    def ids(who):
        return {
            d["id"] for d in call(client, who, "get_menu", restaurant_id=rid)["dishes"]
        }

    assert {nuts["id"], clean["id"]} <= ids(t)  # nothing restricted yet

    said = turn(client, t, "no peanuts please")
    assert said["reply"].count("?") == 1 and "add_to_cart" not in said["tools"]
    assert nuts["id"] not in ids(t) and clean["id"] in ids(t)
    assert nuts["id"] in ids(unrestricted)  # the restriction is per user

    for message in (f"add {nuts['id']}", f"order 2 {nuts['id']}"):
        result = turn(client, t, message)
        assert "preview" not in result and "add_to_cart" not in result["tools"]
        assert "allergies" in result["reply"] and "fewer" not in result["reply"]
        assert quantities(client, t) == {}

    handle = preview_of(client, t, clean["id"])
    for message in (f"add {nuts['id']}", f"order 3 {nuts['id']}"):
        result = turn(client, t, message)
        assert "preview" not in result and "add_to_cart" not in result["tools"]
        assert quantities(client, t) == {clean["id"]: 1}
    # The rejection also consumed the earlier consent handle.
    assert "order" not in turn(client, t, "yes", handle)
    before = call(client, t, "view_cart")
    for extra in ({}, {"swap_out": clean["id"]}):
        refused = call(
            client, t, "add_to_cart", reject=True, dish_id=nuts["id"], **extra
        )
        assert "conflicts with your dietary restrictions" in error_text(refused)
    assert call(client, t, "view_cart") == before
    assert orders(client, t) == []

    # Only the explicit reset lifts it, and then the same dish is accepted.
    turn(client, t, "reset preferences")
    assert nuts["id"] in ids(t)
    allowed_now = turn(client, t, f"add {nuts['id']}")
    assert nuts["id"] in allowed_now["preview"]["cart"]["quantities"]


# --- vegetarian profile with unsafe swaps -----------------------------------


def swap_scenario():
    """A safe spicy dish, the safe dish a mild swap must pick, and unsafe dishes."""
    chosen = None
    for rid in sorted({d["restaurant_id"] for d in local_dishes()}):
        menu = [d for d in local_dishes() if d["restaurant_id"] == rid]
        safe = [d for d in menu if allowed(VEG_PEANUT_FREE, d) and d["price"] <= 5000]
        unsafe = [d for d in menu if not allowed(VEG_PEANUT_FREE, d)]
        if not unsafe:
            continue
        for old in safe:
            lower = [d for d in safe if d["spice_level"] < old["spice_level"]]
            if not lower:
                continue
            expected = min(lower, key=rank)
            milder_unsafe = [
                u
                for u in unsafe
                if u["spice_level"] < old["spice_level"] and rank(u) < rank(expected)
            ]
            scenario = (old, expected, unsafe)
            if milder_unsafe:  # an unfiltered swap would have picked the unsafe dish
                return scenario
            chosen = chosen or scenario
    assert chosen, "catalogue has no restaurant with safe and unsafe dishes to swap"
    return chosen


def test_vegetarian_profile_never_swaps_into_unsafe_dish(client):
    old, expected, unsafe = swap_scenario()
    t = login(client)  # vegetarian, peanut allergy
    first = preview_of(client, t, old["id"])

    conflict = turn(client, t, "add chicken biryani")
    assert "diet" in conflict["reply"] and "add_to_cart" not in conflict["tools"]
    assert "preview" not in conflict and quantities(client, t) == {old["id"]: 1}

    before = call(client, t, "view_cart")
    kinds = {("nonveg" if d["veg_type"] != "veg" else "peanut"): d for d in unsafe}
    assert kinds, "scenario needs an unsafe dish"
    for dish in kinds.values():
        for extra in ({"swap_out": old["id"]}, {}):
            call(client, t, "add_to_cart", reject=True, dish_id=dish["id"], **extra)
    assert call(client, t, "view_cart") == before

    swapped = turn(client, t, f"swap {old['id'].lower()} for something less spicy")
    lines = swapped["preview"]["cart"]["lines"]
    assert [(l["dish_id"], l["quantity"]) for l in lines] == [(expected["id"], 1)]
    picked = dishes[lines[0]["dish_id"]]
    assert (
        allowed(VEG_PEANUT_FREE, picked) and picked["spice_level"] < old["spice_level"]
    )
    assert quantities(client, t) == {expected["id"]: 1}
    # The preview shown before the swap is stale and must not check out.
    assert "order" not in turn(client, t, "yes", first)
    assert orders(client, t) == []


# --- quantity edits that cross the budget -----------------------------------


def test_quantity_edits_stop_at_budget_and_recover(client):
    dish = cheapest_safe()
    price = dish["price"]
    t = login(client, budget=2 * price)

    over = turn(client, t, f"add 3 {dish['id'].lower()}")
    assert "preview" not in over and "add_to_cart" not in over["tools"]
    assert f"₹{2 * price}" in over["reply"] and quantities(client, t) == {}

    preview_of(client, t, dish["id"])
    at_limit = turn(client, t, "make it two")["preview"]  # exactly the budget
    assert at_limit["cart"]["total"] == 2 * price
    for message in ("make it three", "make it 100", "set it to 5"):
        result = turn(client, t, message)
        assert "goes over" in result["reply"] and f"₹{2 * price}" in result["reply"]
        assert "preview" not in result and "add_to_cart" not in result["tools"]
        assert quantities(client, t) == {dish["id"]: 2}
    refused = call(
        client,
        t,
        "add_to_cart",
        reject=True,
        dish_id=dish["id"],
        quantity=3,
        replace=True,
    )
    assert "budget" in error_text(refused).lower() and quantities(client, t) == {
        dish["id"]: 2
    }
    # A refused edit still leaves no usable consent for the earlier preview.
    assert "order" not in turn(client, t, "yes", at_limit["preview_id"])
    assert orders(client, t) == []

    assert turn(client, t, "make it one")["preview"]["cart"]["total"] == price
    final = turn(client, t, "make it two")["preview"]
    placed = turn(client, t, "yes", final["preview_id"])["order"]["order"]
    assert placed["total"] == 2 * price and placed["quantities"] == {dish["id"]: 2}
    assert [o["order_id"] for o in orders(client, t)] == [placed["order_id"]]


# --- stale yes after an edit ------------------------------------------------


def test_stale_handle_after_quantity_edit_cannot_order(client):
    dish = cheapest_safe()
    t = login(client)
    old_handle = preview_of(client, t, dish["id"])
    new = turn(client, t, "make it two")["preview"]
    assert new["preview_id"] != old_handle

    stale = turn(client, t, "yes", old_handle)
    assert "order" not in stale and "fresh preview" in stale["reply"]
    assert quantities(client, t) == {dish["id"]: 2} and orders(client, t) == []
    # Consent is single-use: the newer handle was dropped by the stale attempt.
    assert "order" not in turn(client, t, "yes", new["preview_id"])
    assert orders(client, t) == []

    fresh = turn(client, t, "preview order")["preview"]
    placed = turn(client, t, "yes", fresh["preview_id"])["order"]["order"]
    assert placed["total"] == 2 * dish["price"]
    assert placed["quantities"] == {dish["id"]: 2}


def test_confirmation_issued_before_edit_is_rejected_by_server(client):
    dish = cheapest_safe()
    t = login(client)
    call(client, t, "add_to_cart", dish_id=dish["id"])
    old = call(client, t, "preview_order")["confirmation_id"]
    turn(client, t, "make it two")
    refused = call(client, t, "place_order", reject=True, confirmation_id=old)
    assert "confirmation" in error_text(refused).lower()
    assert quantities(client, t) == {dish["id"]: 2} and orders(client, t) == []
    # The edit's own preview is still valid, so the refusal was about staleness.
    fresh = call(client, t, "preview_order")
    assert (
        call(client, t, "place_order", confirmation_id=fresh["confirmation_id"])[
            "total"
        ]
        == 2 * dish["price"]
    )


# --- ambiguous yes and cancellation -----------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "yes but make it two",
        "yes please confirm",
        "yes, place it",
        "yes no",
        "sure",
        "yeah",
        "confirm",
    ],
)
def test_ambiguous_yes_never_places_an_order(client, message):
    dish = cheapest_safe()
    t = login(client)
    handle = preview_of(client, t, dish["id"])
    result = turn(client, t, message, handle)
    assert "order" not in result
    assert quantities(client, t) == {dish["id"]: 1} and orders(client, t) == []
    # The attempt used up the consent, so a plain yes cannot reuse the handle...
    assert "order" not in turn(client, t, "yes", handle)
    assert orders(client, t) == []
    # ...but the normal path still works, so nothing above passed vacuously.
    fresh = turn(client, t, "preview order")["preview"]
    placed = turn(client, t, "yes", fresh["preview_id"])["order"]["order"]
    assert placed["total"] == dish["price"] and len(orders(client, t)) == 1


@pytest.mark.parametrize("message", ["cancel", "stop", "no thanks", "nahi"])
def test_cancelling_during_preview_places_nothing(client, message):
    dish = cheapest_safe()
    t = login(client)
    handle = preview_of(client, t, dish["id"])
    result = turn(client, t, message, handle)
    none = "Order place nahi kiya" if message == "nahi" else "No order placed"
    assert none in result["reply"] and "order" not in result
    assert "order" not in turn(client, t, "yes", handle)
    assert quantities(client, t) == {dish["id"]: 1} and orders(client, t) == []
    nothing = turn(client, t, "cancel my order")
    assert "no order" in nothing["reply"].lower() and "order" not in nothing


def test_only_exact_cancel_command_cancels_a_placed_order(client):
    dish = cheapest_safe()
    t = login(client)
    placed = place(client, t, dish["id"])
    assert placed["status"] == "PLACED"

    # "cancel" is also the preview-decline word, so it must not cancel the order.
    declined = turn(client, t, "cancel")
    assert "cancel my order" in declined["reply"]
    assert "order" not in declined and "cancelled" not in declined["reply"].lower()
    assert turn(client, t, "track order")["order"]["order"]["status"] == "PLACED"
    # A free-form request is not enough either; only the exact command is.
    vague = turn(client, t, "please cancel it")
    assert "order" not in vague
    assert turn(client, t, "track order")["order"]["order"]["status"] == "PLACED"

    cancelled = turn(client, t, "cancel my order")["order"]["order"]
    assert cancelled["order_id"] == placed["order_id"]
    assert cancelled["status"] == "CANCELLED"
    # A later yes with no live preview cannot resurrect or re-place anything.
    again = turn(client, t, "yes")
    assert "order" not in again and "fresh preview" in again["reply"]
    assert [(o["order_id"], o["status"]) for o in orders(client, t)] == [
        (placed["order_id"], "CANCELLED")
    ]
