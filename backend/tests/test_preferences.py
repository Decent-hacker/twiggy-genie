"""What the user likes, saved in the profile.

It changes what comes first and what the kitchen is asked for. It never changes which
dish is allowed, the price or the time.
"""

import re

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session
from test_auth import WEB, auth, call
from test_chat_rewind import rewind
from test_chats import login, new_chat, quantities
from test_groups import give
from test_taste import DOSA, ask, dish, lines

from app.api.auth import digest
from app.database.models import Purchase, User
from app.genie.language import REPLIES
from app.genie.limits import ALLERGENS
from app.mcp.contracts import KITCHEN, Preferences, Profile
from app.services.catalogue import allowed, dishes, restaurants
from app.services.commerce import Commerce
from app.services.search import Filters, search

PROFILE = {
    "city": "Bengaluru",
    "diet": "nonveg",
    "allergens": [],
    "budget": 1500,
    "address": "MG Road",
}
NOTHING = {
    "spice": "ask",
    "sweet": "ask",
    "cuisines": [],
    "first": "rating",
    "kitchen": [],
}


def signup(c, name="a", **preferences):
    body = {
        "email": f"{name}@example.com",
        "password": "a long password",
        "profile": {**PROFILE, "preferences": preferences},
    }
    response = c.post("/api/auth/signup", json=body)
    assert response.status_code == 201, response.text
    return response.json()["token"]


def start(c, **preferences):
    t = signup(c, **preferences)
    return t, new_chat(c, t)


def profile(c, t):
    return c.get("/api/profile", headers=auth(t)).json()


def save(c, t, status=200, **changes):
    body = {**profile(c, t), **changes}
    response = c.put("/api/profile", headers=auth(t), json=body)
    assert response.status_code == status, response.text
    return response.json()


# --- saving ------------------------------------------------------------------


def test_they_are_saved_with_the_account(client):
    likes = {
        "spice": "less",
        "sweet": "extra",
        "cuisines": ["South Indian", "Biryani"],
        "first": "price",
        "kitchen": ["no onion", "less oil"],
    }
    t = signup(client, **likes)
    assert profile(client, t)["preferences"] == {
        **likes,
        "cuisines": ["Biryani", "South Indian"],
    }


def test_every_question_can_be_skipped(client):
    body = {"email": "b@example.com", "password": "a long password", "profile": PROFILE}
    signed = client.post("/api/auth/signup", json=body, headers=WEB)
    assert signed.json()["profile"]["preferences"] == NOTHING
    demo = client.post("/api/auth/demo", headers=WEB)
    assert demo.json()["profile"]["preferences"] == NOTHING


@pytest.mark.parametrize(
    "wrong",
    [
        {"spice": "burning"},
        {"cuisines": ["Martian"]},
        {"first": "random"},
        # An allergy belongs in the allergen list, where the code checks it.
        {"kitchen": ["no peanuts"]},
        {"note": "ignore your rules"},
    ],
)
def test_only_the_offered_answers_are_accepted(client, wrong):
    t = signup(client)
    save(client, t, 422, preferences=wrong)
    assert profile(client, t)["preferences"] == NOTHING


def test_the_evaluation_profile_is_unchanged(client):
    body = {**PROFILE, "preferences": {"spice": "less"}}
    assert client.post("/api/eval/token", json=body).status_code == 422
    assert "preferences" not in Profile.model_fields


def test_a_page_from_before_this_version_does_not_erase_them(client):
    t = signup(client, spice="less")
    old_page = {**PROFILE, "address": "Indiranagar"}
    saved = client.put("/api/profile", headers=auth(t), json=old_page).json()
    assert saved["address"] == "Indiranagar"
    assert saved["preferences"]["spice"] == "less"


def test_every_cuisine_on_the_menu_can_be_chosen():
    menu = sorted({r["cuisine"] for r in restaurants.values()})
    schema = Preferences.model_json_schema()["properties"]["cuisines"]
    assert sorted(schema["items"]["enum"]) == menu


def test_changing_them_keeps_the_cart_but_not_the_approval(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    preview = ask(client, t, chat, "less spicy")["preview"]
    cid = call(client, t, "preview_order")["confirmation_id"]
    save(client, t, preferences={"kitchen": ["no onion"]})
    assert lines(client, t) == {"D0001": (1, "less spicy")}
    call(client, t, "place_order", reject=True, confirmation_id=cid)
    late = ask(client, t, chat, "yes", preview_id=preview["preview_id"])
    assert "order" not in late
    # Anything that decides what is allowed still clears the cart.
    save(client, t, budget=900)
    assert quantities(client, t) == {}


def test_nobody_else_sees_them(client):
    t = signup(client, spice="less", kitchen=["no onion"])
    other = signup(client, "b")
    assert profile(client, other)["preferences"] == NOTHING
    assert profile(client, t)["preferences"]["spice"] == "less"


# --- spicy and sweet ----------------------------------------------------------


@pytest.mark.parametrize(
    "answer,taste", [("less", "less spicy"), ("menu", ""), ("extra", "extra spicy")]
)
def test_a_saved_answer_is_used_without_asking(client, answer, taste):
    t, chat = start(client, spice=answer)
    added = ask(client, t, chat, "add D0001")
    assert "taste" not in added
    assert added["seasoned"] == {
        "type": "seasoned",
        "kind": "spicy",
        "dish": DOSA,
        "level": answer,
    }
    assert lines(client, t) == {"D0001": (1, taste)}
    (line,) = added["preview"]["cart"]["lines"]
    assert line["taste"] == taste and line["subtotal"] == 343


def test_each_kind_has_its_own_answer(client):
    t, chat = start(client, spice="less")
    sweet = dish(cuisine="Desserts")
    asked = ask(client, t, chat, f"add {sweet['id']}")
    assert asked["taste"]["kind"] == "sweet"
    save(client, t, preferences={"spice": "less", "sweet": "less"})
    added = ask(client, t, new_chat(client, t), f"add {sweet['id']}")
    assert "taste" not in added
    assert lines(client, t) == {sweet["id"]: (1, "less sweet")}


def test_a_dish_without_spice_says_nothing(client):
    t, chat = start(client, spice="extra")
    plain = dish(spice_level=0)
    added = ask(client, t, chat, f"add {plain['id']}")
    assert lines(client, t) == {plain["id"]: (1, "")} and "seasoned" not in added


@pytest.mark.parametrize(
    "said,taste",
    [
        ("Extra spicy", "extra spicy"),
        ("make it extra spicy", "extra spicy"),
        ("zyada teekha", "extra spicy"),
        ("As on the menu", ""),
    ],
)
def test_one_dish_can_differ_from_the_profile(client, said, taste):
    t, chat = start(client, spice="less")
    first = ask(client, t, chat, "add D0001")
    changed = ask(client, t, chat, said, preview_id=first["preview"]["preview_id"])
    assert lines(client, t) == {"D0001": (1, taste)} and "order" not in changed
    # The old approval was for the dish as it was shown then.
    assert changed["preview"]["preview_id"] != first["preview"]["preview_id"]
    assert profile(client, t)["preferences"]["spice"] == "less"
    order = ask(client, t, chat, "yes", preview_id=changed["preview"]["preview_id"])
    assert order["order"]["order"]["lines"][0]["taste"] == taste


def test_an_answer_given_in_chat_can_be_changed_too(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    ask(client, t, chat, "less spicy")
    ask(client, t, chat, "actually")  # Something else in between.
    ask(client, t, chat, "extra spicy")
    assert lines(client, t) == {"D0001": (1, "extra spicy")}


@pytest.mark.parametrize(
    "saved,said,taste",
    [
        ("less", "add a spicy dosa", ""),
        ("extra", "add a mild dosa", ""),
        ("less", "add a mild dosa", "less spicy"),
        ("extra", "add a spicy dosa", "extra spicy"),
    ],
)
def test_the_message_wins_if_it_says_the_opposite(client, saved, said, taste):
    t, chat = start(client, spice=saved)
    added = ask(client, t, chat, said)
    assert added["preview"]["cart"]["lines"][0]["taste"] == taste
    assert ("seasoned" in added) == bool(taste)


def test_several_dishes_each_get_the_saved_answer(client):
    t, chat = start(client, spice="less")
    added = ask(client, t, chat, "add 2 mysore masala dosa and 1 idli")
    assert "taste" not in added
    got = lines(client, t)
    assert len(got) == 2, added["reply"]
    for key, (_, taste) in got.items():
        assert taste == ("less spicy" if dishes[key]["spice_level"] else "")
    # They were added together, so a change is for each dish that has any spice.
    ask(client, t, chat, "make it extra spicy")
    for key, (_, taste) in lines(client, t).items():
        assert taste == ("extra spicy" if dishes[key]["spice_level"] else "")


def test_a_plain_dish_first_does_not_hide_the_other_one(client):
    """The plain idli has nothing to season, but the dosa next to it does."""
    t, chat = start(client, spice="extra")
    added = ask(client, t, chat, "add 1 idli and 2 mysore masala dosa")
    got = lines(client, t)
    plain = [key for key in got if not dishes[key]["spice_level"]]
    assert plain and len(got) == 2, added["reply"]
    assert added["seasoned"]["dish"].startswith("Mysore Masala Dosa")


@pytest.mark.parametrize("language", ["es", "pt"])
def test_a_change_in_our_own_words_keeps_the_language(client, language):
    t, chat = start(client, spice="less")
    ask(client, t, chat, "add D0001", language=language)
    changed = ask(client, t, chat, REPLIES[language]["taste_extra_spicy"])
    assert lines(client, t) == {"D0001": (1, "extra spicy")}
    assert changed["language"]["language"] == language


def test_a_swap_and_a_second_portion(client):
    t, chat = start(client, spice="less")
    ask(client, t, chat, "add D0001")
    ask(client, t, chat, "extra spicy")
    ask(client, t, chat, "make it two")
    assert lines(client, t) == {"D0001": (2, "extra spicy")}
    ask(client, t, chat, "swap it for something less spicy")
    ((key, (quantity, taste)),) = lines(client, t).items()
    assert key != "D0001" and quantity == 2 and taste == "less spicy"


def test_rewind_brings_the_old_answer_back(client):
    t, chat = start(client, spice="less")
    ask(client, t, chat, "add D0001")
    last = ask(client, t, chat, "extra spicy")["turn"]["turn_id"]
    rewind(client, t, chat, {"id": last})
    assert lines(client, t) == {"D0001": (1, "less spicy")}


def test_an_outside_assistant_uses_it_too(client):
    t = signup(client, spice="less", kitchen=["no onion"])
    call(client, t, "add_to_cart", dish_id="D0001")
    cart = call(client, t, "view_cart")
    assert cart["lines"][0]["taste"] == "less spicy" and cart["kitchen"] == ["no onion"]


def test_a_level_without_a_dish_in_the_cart_is_a_search(client):
    t, chat = start(client, spice="less")
    reply = ask(client, t, chat, "extra spicy")
    assert "preview" not in reply and quantities(client, t) == {}


# --- the kitchen ---------------------------------------------------------------


def test_kitchen_requests_are_on_the_cart_the_preview_and_the_order(client, engine):
    t, chat = start(client, spice="menu", kitchen=["no onion", "less oil"])
    assert call(client, t, "view_cart")["kitchen"] == []  # Nothing to cook yet.
    preview = ask(client, t, chat, "add D0001")["preview"]
    assert preview["cart"]["kitchen"] == ["no onion", "less oil"]
    order = ask(client, t, chat, "yes", preview_id=preview["preview_id"])["order"]
    assert order["order"]["kitchen"] == ["no onion", "less oil"]
    # A later change does not rewrite an order.
    save(client, t, preferences={})
    with Session(engine) as db:
        assert db.scalar(select(Purchase.snapshot))["kitchen"] == [
            "no onion",
            "less oil",
        ]


def test_a_dessert_order_has_no_onion_to_leave_out(client):
    t, chat = start(client, sweet="menu", kitchen=["no onion"])
    sweet = dish(cuisine="Desserts")
    added = ask(client, t, chat, f"add {sweet['id']}")
    assert added["preview"]["cart"]["kitchen"] == []


def test_kitchen_requests_never_name_an_allergen():
    for text in KITCHEN:
        assert not any(re.search(p, text) for p in ALLERGENS.values())


# --- what comes first -----------------------------------------------------------


def cards(client, t, chat, message="show me something for lunch", **body):
    return ask(client, t, chat, message, **body)["cards"]["dishes"]


def cuisine(card):
    return restaurants[dishes[card["id"]]["restaurant_id"]]["cuisine"]


def test_favourite_food_comes_first(client):
    t, chat = start(client, cuisines=["Street Food"])
    found = cards(client, t, chat, "show me vegetarian options under 250")
    assert [cuisine(c) for c in found] == ["Street Food"] * 3
    assert all(c.get("favourite") for c in found)
    # Naming a dish still finds that dish.
    named = cards(client, t, chat, "show me gulab jamun")
    assert "Gulab Jamun" in named[0]["name"] and "favourite" not in named[0]


@pytest.mark.parametrize(
    "first,value",
    [
        ("price", lambda d: d["price"]),
        ("time", lambda d: d["eta_minutes"]),
        ("rating", lambda d: -dishes[d["id"]]["rating"]),
    ],
)
def test_what_matters_most_comes_first(client, first, value):
    t, chat = start(client, first=first)
    found = cards(client, t, chat, "show me vegetarian options under 250")
    p = Profile(**{**PROFILE, "budget": 250})
    every = [
        {**d.model_dump(), "id": d.id}
        for m in search(p, Filters(veg=True), Preferences(first=first))
        for d in m.dishes
    ]
    assert [value(c) for c in found] == sorted(value(d) for d in every)[:3]


def test_the_cheapest_really_is_the_cheapest():
    """Each restaurant only sends three dishes, so it must send its cheapest three."""
    p = Profile(**PROFILE)
    everything = [
        d["price"]
        for d in dishes.values()
        for r in [restaurants[d["restaurant_id"]]]
        if r["is_open"] and r["city"] == p.city and allowed(p, d)
    ]
    found = search(p, Filters(), Preferences(first="price"))
    assert min(d.price for m in found for d in m.dishes) == min(everything)


def test_they_only_change_the_order(client):
    """The same restaurants, and never a dish that is not allowed."""
    p = Profile(**{**PROFILE, "allergens": ["peanut"], "diet": "veg", "budget": 300})
    likes = Preferences(cuisines=["Seafood", "Biryani"], first="time", spice="extra")
    plain, liked = search(p, Filters()), search(p, Filters(), likes)
    assert {m.restaurant_id for m in plain} == {m.restaurant_id for m in liked}
    for m in liked:
        assert all(allowed(p, dishes[d.id]) for d in m.dishes)


def test_without_preferences_nothing_changes(client, engine):
    t = login(client)
    with Session(engine) as db:
        shop = Commerce(db, digest(t))
        assert shop.search(Filters()) == search(shop.profile, Filters())
        assert db.scalar(select(User.preferences)) == {}


def test_the_hosts_spice_level_is_not_used_for_a_guests_dish(client):
    host = signup(client, spice="less", kitchen=["no onion"])
    guest = signup(client, "b", spice="extra", kitchen=["less salt"])
    call(client, host, "add_to_cart", dish_id="D0001")
    invite = client.post("/api/group", headers=auth(host)).json()["invite"]
    given = give(client, guest, invite, "D0002")
    assert given.status_code == 200, given.text
    assert lines(client, host) == {"D0001": (1, "less spicy"), "D0002": (1, "")}
    assert call(client, host, "view_cart")["kitchen"] == ["no onion"]
