"""Questions and longer requests: allergens, a clash in the cart, ETA and two dishes.

Expected answers come from the catalogue at run time. Every question is also
checked for side effects, because a helpful reply must never hide a cart change.
"""

import pytest
from test_auth import PROFILE, call
from test_bonus_dialogue import MUTATING_TOOLS, orders, quantities, untouched
from test_genie import login, turn

from app.genie.hinglish import normalize
from app.mcp.contracts import Profile
from app.services.catalogue import allowed, dishes, restaurants
from app.services.match import base

PLAIN = "D0001"  # No allergen label.
NUTTY = "D0003"  # Gluten and tree nut labels.
DAIRY = next(
    d["id"]
    for d in dishes.values()
    if d["allergens"] == ["dairy"]
    and allowed(Profile(**PROFILE), d)
    and d["price"] <= 500
    and restaurants[d["restaurant_id"]]["is_open"]
    and restaurants[d["restaurant_id"]]["city"] == PROFILE["city"]
)


def add(c, t, *ids):
    for dish_id in ids:
        call(c, t, "add_to_cart", dish_id=dish_id)
    return call(c, t, "view_cart")


# --- allergen questions -----------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "does it contain peanuts?",
        "Does this have any peanuts in it?",
        "is it peanut free?",
        "are there peanuts in it?",
        "does the dosa contain peanuts?",
        "isme moongfali hai kya?",
        "kya isme peanuts hai?",
    ],
)
def test_allergen_question_is_answered_from_the_menu(client, message):
    t = login(client, allergens=[])
    before = add(client, t, PLAIN)
    result = turn(client, t, message)
    untouched(client, t, result, before)
    assert "Mysore Masala Dosa" in result["reply"], result["reply"]
    assert "doesn’t list peanuts" in result["reply"]
    assert "couldn’t find a match" not in result["reply"]
    # A question is not a restriction: a peanut dish can still be added.
    assert call(client, t, "add_to_cart", dish_id="D0010")["quantities"]["D0010"] == 1


def test_allergen_question_names_the_dish_that_has_it(client):
    t = login(client, allergens=[])
    before = add(client, t, PLAIN, NUTTY)
    result = turn(client, t, "does it contain nuts?")
    untouched(client, t, result, before)
    listed, _, clear = result["reply"].partition("doesn’t list")
    assert "lists tree nuts in Rava Upma" in listed
    assert "Mysore Masala Dosa" in clear


def test_open_allergen_question_lists_every_label(client):
    t = login(client, allergens=[])
    before = add(client, t, NUTTY)
    result = turn(client, t, "what allergens does it have?")
    untouched(client, t, result, before)
    assert "gluten" in result["reply"] and "tree nuts" in result["reply"]


def test_unlabelled_ingredient_is_not_guessed(client):
    t = login(client, allergens=[])
    before = add(client, t, PLAIN)
    result = turn(client, t, "does it contain sesame?")
    untouched(client, t, result, before)
    assert "can’t check" in result["reply"] and "peanut" in result["reply"]


def test_allergen_question_about_listed_options(client):
    t = login(client, allergens=[])
    options = turn(client, t, "show me rava upma")["options"]["dishes"]
    result = turn(client, t, "does it contain gluten?")
    assert not MUTATING_TOOLS & set(result["tools"])
    for option in options:
        assert dishes[option["id"]]["name"] in result["reply"]


def test_allergen_question_with_nothing_to_ask_about(client):
    t = login(client)
    result = turn(client, t, "does it contain peanuts?")
    assert result["reply"].count("?") == 1 and "dish" in result["reply"]


def test_an_allergy_inside_a_question_is_still_saved(client):
    t = login(client, allergens=[])
    add(client, t, PLAIN)
    turn(client, t, "I am allergic to peanuts, does it contain peanuts?")
    call(client, t, "add_to_cart", reject=True, dish_id="D0010")


@pytest.mark.parametrize("message", ["do you have biryani?", "do they have dosa?"])
def test_menu_questions_are_not_allergen_questions(client, message):
    t = login(client)
    add(client, t, PLAIN)
    reply = turn(client, t, message)["reply"]
    assert "can’t check" not in reply and "list" not in reply


# --- a new allergy that the cart breaks -------------------------------------


@pytest.mark.parametrize("action", ["clarify", "search", "local"])
def test_new_allergy_warns_about_the_cart(client, monkeypatch, action):
    if action != "local":
        from app.genie.planner import Intent

        async def planned(message, context):
            return Intent(action=action, allergens=["dairy"])

        monkeypatch.setattr("app.genie.intent.plan", planned)
    t = login(client, budget=1500)
    before = add(client, t, DAIRY)
    result = turn(client, t, "I am allergic to dairy")
    untouched(client, t, result, before)
    name = dishes[DAIRY]["name"]
    assert name in result["reply"] and "dairy" in result["reply"]
    assert f"remove {name.lower()}" in result["reply"].lower()
    # Checkout names the dish too, and stays blocked on the server.
    blocked = turn(client, t, "preview order")
    assert name in blocked["reply"] and "preview" not in blocked
    call(client, t, "preview_order", reject=True)
    # Typing exactly what Genie suggested fixes it.
    turn(client, t, f"remove {name.lower()}")
    assert quantities(client, t) == {} and orders(client, t) == []


def test_new_diet_warns_about_the_cart(client):
    t = login(client, diet="nonveg", allergens=[], budget=1500)
    add(client, t, "D0002")
    result = turn(client, t, "I am vegetarian")
    assert "Chettinad Chicken" in result["reply"] and "veg" in result["reply"]


def test_no_warning_when_the_cart_is_fine(client):
    t = login(client, budget=1500)
    add(client, t, PLAIN)
    assert "Mysore" not in turn(client, t, "I am allergic to dairy")["reply"]


def test_search_still_works_beside_the_warning(client):
    t = login(client, allergens=[], budget=1500)
    add(client, t, NUTTY)
    result = turn(client, t, "show me dosa without gluten")
    assert "Rava Upma" in result["reply"] and "options" in result
    assert not MUTATING_TOOLS & set(result["tools"])


# --- how long will it take --------------------------------------------------


@pytest.mark.parametrize(
    "message",
    [
        "how long will it take?",
        "How long will my order take to arrive?",
        "when will it arrive?",
        "what's the eta?",
        "kitna time lagega?",
        "kitni der lagegi",
    ],
)
def test_time_before_ordering_comes_from_the_cart(client, monkeypatch, message):
    from app.genie.planner import Intent

    async def planned(message, context):
        return Intent(action="track")

    monkeypatch.setattr("app.genie.intent.plan", planned)
    t = login(client)
    before = add(client, t, PLAIN)
    result = turn(client, t, message)
    untouched(client, t, result, before)
    assert str(before["eta_minutes"]) in result["reply"]
    assert "order in this chat" not in result["reply"]


def test_time_after_ordering_tracks_the_order(client):
    t = login(client)
    first = turn(client, t, "add D0001")["preview"]
    turn(client, t, "yes", first["preview_id"])
    result = turn(client, t, "how long will it take?")
    assert result["order"]["order"]["status"] == "PLACED"
    assert str(first["cart"]["eta_minutes"]) in result["reply"]


def test_time_with_an_empty_cart_asks_for_a_dish(client):
    t = login(client)
    result = turn(client, t, "how long will it take?")
    assert result["reply"].count("?") == 1 and "empty" in result["reply"]


# --- "pehla wala" -----------------------------------------------------------


@pytest.mark.parametrize(
    ("message", "index"),
    [
        ("pehla wala", 0),
        ("pehla wala add karo", 0),
        ("doosra wala", 1),
        ("dusra wala chahiye", 1),
        ("teesra wala de do", 2),
        ("2 number wala", 1),
        ("पहला वाला", 0),
    ],
)
def test_hinglish_option_choice(client, message, index):
    t = login(client)
    options = turn(client, t, "show me dosa")["options"]["dishes"]
    result = turn(client, t, message)
    assert result["preview"]["cart"]["quantities"] == {options[index]["id"]: 1}
    assert orders(client, t) == []


@pytest.mark.parametrize("message", ["pehla wala mat karo", "pehla wala nahi"])
def test_declined_option_is_not_added(client, message):
    t = login(client)
    turn(client, t, "show me dosa")
    result = turn(client, t, message)
    assert "add_to_cart" not in result["tools"] and quantities(client, t) == {}


def test_pehla_wala_without_options_adds_nothing(client):
    t = login(client)
    assert "add_to_cart" not in turn(client, t, "pehla wala")["tools"]
    assert normalize("pehla wala") == "first one"


# --- two dishes in one message ----------------------------------------------


def kinds(cart):
    return {base(line["name"]): line["quantity"] for line in cart["lines"]}


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("add masala dosa and rava upma", {"masala dosa": 1, "rava upma": 1}),
        (
            "order 2 masala dosas and 1 idli sambar please",
            {"masala dosa": 2, "idli sambar": 1},
        ),
        (
            "add a masala dosa, medu vada and a rava upma",
            {"masala dosa": 1, "medu vada": 1, "rava upma": 1},
        ),
        (
            "ek masala dosa aur do medu vada add karo",
            {"masala dosa": 1, "medu vada": 2},
        ),
    ],
)
def test_several_dishes_come_from_one_restaurant(client, message, expected):
    t = login(client)
    cart = turn(client, t, message)["preview"]["cart"]
    assert kinds(cart) == expected
    assert len({dishes[k]["restaurant_id"] for k in cart["quantities"]}) == 1
    assert orders(client, t) == []


def test_several_dishes_keep_the_other_limits(client):
    t = login(client, diet="nonveg", allergens=[])
    result = turn(client, t, "add masala dosa and medu vada under 600, no peanuts")
    cart = result["preview"]["cart"]
    assert kinds(cart) == {"masala dosa": 1, "medu vada": 1} and cart["total"] <= 600
    call(client, t, "add_to_cart", reject=True, dish_id="D0010")


def test_several_dishes_join_the_current_restaurant(client):
    t = login(client)
    add(client, t, PLAIN)
    cart = turn(client, t, "add rava upma and medu vada")["preview"]["cart"]
    assert cart["quantities"][PLAIN] == 1 and len(cart["lines"]) == 3
    assert cart["restaurant_id"] == dishes[PLAIN]["restaurant_id"]


@pytest.mark.parametrize(
    ("message", "words"),
    [
        ("add masala dosa and chicken biryani", "chicken biryani"),
        ("add 20 masala dosa and 20 rava upma", "₹5000"),
    ],
)
def test_several_dishes_are_all_or_nothing(client, message, words):
    t = login(client)
    result = turn(client, t, message)
    assert words in result["reply"] and result["reply"].count("?") == 1
    assert "add_to_cart" not in result["tools"] and quantities(client, t) == {}


def test_dishes_that_no_restaurant_shares_are_not_added(client):
    sold: dict[str, set[str]] = {}
    for d in dishes.values():
        r = restaurants[d["restaurant_id"]]
        if (
            r["is_open"]
            and r["city"] == PROFILE["city"]
            and allowed(Profile(**PROFILE), d)
        ):
            sold.setdefault(base(d["name"]), set()).add(r["id"])
    other = min(name for name in sold if not sold[name] & sold["masala dosa"])
    t = login(client)
    result = turn(client, t, f"add masala dosa and {other}")
    assert "one restaurant" in result["reply"] and result["reply"].count("?") == 1
    assert "add_to_cart" not in result["tools"] and quantities(client, t) == {}


def test_one_dish_with_a_condition_is_not_split(client):
    t = login(client, allergens=[])
    result = turn(client, t, "add masala dosa and no peanuts")
    assert kinds(result["preview"]["cart"]) == {"masala dosa": 1}
    call(client, t, "add_to_cart", reject=True, dish_id="D0010")


@pytest.mark.parametrize(
    "message", ["don't add masala dosa and rava upma", "show dosa and upma"]
)
def test_several_dishes_need_an_add_request(client, message):
    t = login(client)
    assert "add_to_cart" not in turn(client, t, message)["tools"]
