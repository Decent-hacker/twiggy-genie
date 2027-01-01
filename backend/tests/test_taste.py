"""Genie asks how spicy or sweet a dish should be before it goes in the cart.

The web page turns this on. Without ``ask_taste`` nothing changes for anybody.
"""

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from test_auth import auth, call
from test_chat_edit import limits
from test_chats import login, new_chat, quantities, read, say

from app.api.auth import digest
from app.database.models import Basket, ChatTurn, Purchase
from app.genie import agent, taste
from app.genie.language import CODES, REPLIES
from app.genie.planner import Intent
from app.services.catalogue import dishes, restaurants
from app.services.commerce import Commerce

DOSA = "Mysore Masala Dosa"  # D0001


def ask(c, t, chat, msg, **body):
    return say(c, t, chat, msg, ask_taste=True, **body)


def start(c, **profile):
    t = login(c, **profile)
    return t, new_chat(c, t)


def lines(c, t):
    return {
        l["dish_id"]: (l["quantity"], l["taste"])
        for l in call(c, t, "view_cart")["lines"]
    }


def dish(city="Bengaluru", **wanted):
    """The first open dish with these values, such as a dessert."""
    cuisine = wanted.pop("cuisine", None)
    return next(
        d
        for d in dishes.values()
        for r in [restaurants[d["restaurant_id"]]]
        if r["is_open"]
        and r["city"] == city
        and (r["cuisine"] == cuisine if cuisine else r["cuisine"] != "Desserts")
        and all(d[key] == value for key, value in wanted.items())
    )


@pytest.mark.parametrize(
    "text,level",
    [
        ("Less spicy", "less"),
        ("less spicy please", "less"),
        ("make it milder", "less"),
        ("mild", "less"),
        ("not too spicy", "less"),
        ("no spice", "less"),
        ("kam teekha", "less"),
        ("thoda kam teekha rakhna", "less"),
        ("zyada teekha nahi", "less"),
        ("कम तीखा", "less"),
        ("तीखा कम रखो।", "less"),
        ("As on the menu", "menu"),
        ("normal", "menu"),
        ("medium", "menu"),
        ("regular rakho", "menu"),
        ("anything is fine", "menu"),
        ("change it to less spicy", "less"),
        ("i like it hot", "extra"),
        ("jaisa menu mein hai", "menu"),
        ("ok", "menu"),
        ("नॉर्मल", "menu"),
        ("Extra spicy", "extra"),
        ("very spicy!", "extra"),
        ("spicy", "extra"),
        ("zyada teekha", "extra"),
        ("thoda zyada teekha", "extra"),
        ("ज़्यादा तीखा", "extra"),
        # Not an answer, or not a clear one.
        ("no, extra spicy", ""),
        ("less extra spicy", ""),
        ("not mild", ""),
        ("less sweet", ""),
        ("make it 2", ""),
        ("one more", ""),
        ("no more", ""),
        ("double it", ""),
        ("spicy paneer", ""),
        ("no peanuts", ""),
        ("show me something mild", ""),
        ("please", ""),
    ],
)
def test_the_words_for_a_level(text, level):
    assert taste.level(text, "spicy") == level


def test_the_words_for_sweetness():
    assert taste.level("kam meetha", "sweet") == "less"
    assert taste.level("less sugar", "sweet") == "less"
    assert taste.level("extra sweet", "sweet") == "extra"
    assert taste.level("less spicy", "sweet") == ""


def test_it_asks_before_adding(client):
    t, chat = start(client)
    asked = ask(client, t, chat, "add D0001")
    assert asked["taste"] == {"type": "taste", "kind": "spicy", "dish": DOSA}
    assert asked["reply"].startswith(f"How spicy would you like your {DOSA}")
    assert "add_to_cart" not in asked["tools"] and "preview" not in asked
    assert quantities(client, t) == {}


@pytest.mark.parametrize(
    "answer,saved",
    [
        ("Less spicy", "less spicy"),
        ("As on the menu", ""),
        ("yes", ""),
        ("Extra spicy", "extra spicy"),
        ("kam teekha", "less spicy"),
    ],
)
def test_the_answer_is_on_the_cart_the_preview_and_the_order(client, answer, saved):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    added = ask(client, t, chat, answer)
    assert lines(client, t) == {"D0001": (1, saved)}
    assert "taste" not in added
    (line,) = added["preview"]["cart"]["lines"]
    assert line["taste"] == saved and (f"({saved})" in added["reply"]) == bool(saved)
    handle = added["preview"]["preview_id"]
    order = ask(client, t, chat, "yes", preview_id=handle)["order"]["order"]
    assert order["lines"][0]["taste"] == saved and order["total"] == 343
    # The next order starts fresh.
    call(client, t, "add_to_cart", dish_id="D0001", quantity=1)
    assert lines(client, t) == {"D0001": (1, "")}


@pytest.mark.parametrize("no", ["no", "forget it", "Don’t add it.", "remove it"])
def test_no_leaves_the_cart_alone(client, no):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    assert ask(client, t, chat, no)["reply"] == "Okay, I haven’t added it."
    assert quantities(client, t) == {}
    ask(client, t, chat, "less spicy")  # Too late. The question is closed.
    assert "D0001" not in quantities(client, t)


def test_yes_to_the_question_never_orders(client, engine):
    t, chat = start(client)
    first = say(client, t, chat, "add D0003")
    handle = first["preview"]["preview_id"]
    ask(client, t, chat, "add D0001")
    added = ask(client, t, chat, "yes", preview_id=handle)
    assert "order" not in added and set(quantities(client, t)) == {"D0001", "D0003"}
    with engine.connect() as db:
        assert db.scalar(select(Purchase.id)) is None


def test_a_dessert_is_about_sweetness(client):
    sweet = dish(cuisine="Desserts")
    t, chat = start(client)
    asked = ask(client, t, chat, f"add {sweet['id']}")
    assert asked["taste"]["kind"] == "sweet" and "How sweet" in asked["reply"]
    ask(client, t, chat, "less sweet")
    assert lines(client, t) == {sweet["id"]: (1, "less sweet")}


def test_no_useless_question(client):
    t, chat = start(client)
    plain = dish(spice_level=0)
    assert "taste" not in ask(client, t, chat, f"add {plain['id']}")
    ask(client, t, chat, f"remove {plain['id']}")
    # They said it already.
    assert "taste" not in ask(client, t, chat, "add something spicy")


def test_only_for_a_client_that_asks_for_it(client):
    t, chat = start(client)
    assert "preview" in say(client, t, chat, "add D0001")
    r = client.post("/api/genie", headers=auth(t), json={"message": "add D0003"})
    assert '"preview"' in r.text and '"taste"' not in r.text.replace('"taste": ""', "")


def test_a_dish_in_the_cart_keeps_its_taste(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    ask(client, t, chat, "less spicy")
    more = ask(client, t, chat, "add D0001")
    assert "taste" not in more and lines(client, t) == {"D0001": (2, "less spicy")}
    ask(client, t, chat, "set D0001 to 3")
    assert lines(client, t) == {"D0001": (3, "less spicy")}
    ask(client, t, chat, "remove D0001")
    call(client, t, "add_to_cart", dish_id="D0001", quantity=1)
    assert lines(client, t) == {"D0001": (1, "")}


def test_make_it_two_still_asks(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    again = ask(client, t, chat, "make it two")
    assert again["taste"]["dish"] == DOSA and quantities(client, t) == {}
    ask(client, t, chat, "extra spicy")
    assert lines(client, t) == {"D0001": (2, "extra spicy")}


def test_one_more_is_about_how_many(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    assert ask(client, t, chat, "one more")["taste"]["dish"] == DOSA
    ask(client, t, chat, "less spicy")
    assert lines(client, t) == {"D0001": (2, "less spicy")}


def test_going_on_without_an_answer_means_as_on_the_menu(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    ask(client, t, chat, "make it two")
    shown = ask(client, t, chat, "preview order")
    assert shown["preview"]["cart"]["total"] == 686
    assert lines(client, t) == {"D0001": (2, "")}


def test_another_dish_does_not_lose_the_first(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    second = ask(client, t, chat, "add D0003")
    assert second["taste"]["dish"] == dishes["D0003"]["name"]
    assert lines(client, t) == {"D0001": (1, "")}
    ask(client, t, chat, "less spicy")
    assert lines(client, t) == {"D0001": (1, ""), "D0003": (1, "less spicy")}


def test_the_same_dish_twice_is_one_question(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    assert ask(client, t, chat, "add D0001")["taste"]["dish"] == DOSA
    ask(client, t, chat, "less spicy")
    assert lines(client, t) == {"D0001": (1, "less spicy")}


def test_several_dishes_are_asked_one_by_one(client):
    t, chat = start(client)
    first = ask(client, t, chat, "add 2 mysore masala dosa and 1 masala dosa")
    second = ask(client, t, chat, "less spicy")
    assert quantities(client, t) == {}  # All of them, or none.
    assert first["taste"]["dish"] != second["taste"]["dish"]
    done = ask(client, t, chat, "extra spicy")
    assert sorted(lines(client, t).values()) == [(1, "extra spicy"), (2, "less spicy")]
    assert "preview" in done


def test_looking_for_something_else_says_so(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    looked = ask(client, t, chat, "show idli")
    assert looked["reply"].startswith(f"I haven’t added {DOSA}.\n")
    assert "options" in looked and "taste" not in looked
    assert quantities(client, t) == {}


def test_a_question_about_the_dish_keeps_it_open(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    told = ask(client, t, chat, "does it have nuts?")
    assert DOSA in told["reply"] and told["taste"]["dish"] == DOSA
    seen = ask(client, t, chat, "show my cart")
    assert seen["taste"]["dish"] == DOSA
    ask(client, t, chat, "less spicy")
    assert lines(client, t) == {"D0001": (1, "less spicy")}


def test_a_new_allergy_stops_the_dish(client):
    milky = dish(allergens=["dairy"], cuisine="North Indian")
    assert milky["spice_level"]
    t, chat = start(client)
    ask(client, t, chat, f"add {milky['id']}")
    told = ask(client, t, chat, "no dairy")
    assert milky["name"] in told["reply"] and "taste" not in told
    ask(client, t, chat, "less spicy")
    assert milky["id"] not in quantities(client, t)


def test_it_never_goes_over_the_budget(client):
    t, chat = start(client, budget=400)
    ask(client, t, chat, "add D0001")
    ask(client, t, chat, "make it two")
    over = ask(client, t, chat, "less spicy")
    assert "₹400 budget" in over["reply"] and quantities(client, t) == {}


def test_a_change_of_mind(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    other = ask(client, t, chat, "change it to D0003")
    assert other["taste"]["dish"] == dishes["D0003"]["name"]
    ask(client, t, chat, "less spicy")
    assert lines(client, t) == {"D0003": (1, "less spicy")}


def test_the_question_survives_a_restart(client, engine):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    client.app.state.conversations.clear()
    shown = read(client, t, chat)["turns"][-1]["events"]
    assert any(e["type"] == "taste" for e in shown)
    ask(client, t, chat, "less spicy")
    assert lines(client, t) == {"D0001": (1, "less spicy")}


def test_a_chat_from_before_this_feature_still_opens(client, engine):
    t, chat = start(client)
    say(client, t, chat, "add D0001")
    with engine.begin() as db:
        for row in db.execute(select(ChatTurn.id, ChatTurn.before, ChatTurn.after)):
            old = [dict(row.before), dict(row.after)]
            for memory in old:
                del memory["asking"]
                memory["limits"] = {
                    k: v for k, v in memory["limits"].items() if k != "tastes"
                }
            values = {"before": old[0], "after": old[1]}
            db.execute(update(ChatTurn).where(ChatTurn.id == row.id).values(values))
        db.execute(update(Basket).values(limits={}))
    turn = say(client, t, chat, "show my cart")
    say(client, t, chat, "show my cart", edit_turn_id=turn["id"])
    assert lines(client, t) == {"D0001": (1, "")}


def test_an_edit_and_a_rewind_bring_the_old_taste_back(client, engine):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    answered = ask(client, t, chat, "less spicy")
    edited = ask(client, t, chat, "extra spicy", edit_turn_id=answered["id"])
    assert lines(client, t) == {"D0001": (1, "extra spicy")}
    gone = ask(client, t, chat, "remove D0001")
    path = f"/api/chats/{chat}/rewind"

    def rewind(turn):
        r = client.post(path, headers=auth(t), json={"turn_id": turn["id"]})
        assert r.status_code == 200 and r.json()["notes"] == []

    rewind(gone)
    assert lines(client, t) == {"D0001": (1, "extra spicy")}
    rewind(edited)
    assert lines(client, t) == {} and limits(engine)["tastes"] == {}
    ask(client, t, chat, "less spicy")  # The question is open again.
    assert lines(client, t) == {"D0001": (1, "less spicy")}


def test_the_taste_belongs_to_the_cart_not_to_the_chat(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001")
    ask(client, t, chat, "less spicy")
    other = new_chat(client, t)
    ask(client, t, other, "show my cart")
    ask(client, t, other, "reset preferences")
    assert lines(client, t) == {"D0001": (1, "less spicy")}


def test_a_new_taste_needs_a_new_yes(client, engine):
    """The approval was for the dish as it was shown."""
    t = login(client)
    call(client, t, "add_to_cart", dish_id="D0001", quantity=1)
    shown = call(client, t, "preview_order")
    with Session(engine) as db, db.begin():
        Commerce(db, digest(t)).season({"D0001": "less spicy"})
    call(
        client, t, "place_order", reject=True, confirmation_id=shown["confirmation_id"]
    )


@pytest.mark.parametrize("language", CODES)
def test_every_language_asks_and_understands_its_own_words(client, language):
    words = REPLIES[language]
    t, chat = start(client)
    asked = ask(client, t, chat, "add D0001", language=language)
    for key in ("taste_less_spicy", "taste_menu", "taste_extra_spicy"):
        assert words[key] in asked["reply"]
    # The user repeats our words, with "Auto" chosen as the language.
    added = ask(client, t, chat, words["taste_less_spicy"].upper())
    assert lines(client, t) == {"D0001": (1, "less spicy")}
    assert f"({words['taste_less_spicy']})" in added["reply"]
    # The buttons send English and keep the language of the chat.
    sweet = dish(cuisine="Desserts")
    ask(client, t, chat, "remove D0001")
    ask(client, t, chat, f"add {sweet['id']}")
    added = ask(client, t, chat, "Extra sweet")
    assert lines(client, t) == {sweet["id"]: (1, "extra sweet")}
    assert f"({words['taste_extra_sweet']})" in added["reply"]


def test_hinglish_gets_a_hinglish_question(client):
    t, chat = start(client)
    asked = ask(client, t, chat, "mysore masala dosa add karo")
    assert "kitna teekha" in asked["reply"]
    assert "maine add nahi kiya" in ask(client, t, chat, "nahi")["reply"]


@pytest.mark.parametrize(
    "said,intent,saved",
    [
        ("கொஞ்சம் காரம் கம்மியா போடுங்க", {"english": "a little less spicy please"}, "less spicy"),
        ("அதிக காரமா இருக்கட்டும்", {"english": "let it burn", "min_spice": 4}, "extra spicy"),
        ("வழக்கம் போல", {"english": "as usual"}, ""),
    ],
)  # fmt: skip
def test_free_words_go_through_the_model(client, monkeypatch, said, intent, saved):
    """Only the taste is read from the translation. The order still needs a yes."""
    t, chat = start(client)
    ask(client, t, chat, "add D0001", language="ta")

    async def model(*_):
        return Intent(action="search", mode="gemini", **intent)

    monkeypatch.setattr(agent, "parse", model)
    added = ask(client, t, chat, said)
    assert lines(client, t) == {"D0001": (1, saved)}
    assert "preview" in added and "order" not in added


def test_without_a_model_the_question_stays_open(client):
    t, chat = start(client)
    ask(client, t, chat, "add D0001", language="ta")
    unsure = ask(client, t, chat, "கொஞ்சம் காரம் கம்மியா போடுங்க")
    assert unsure["taste"]["dish"] == DOSA and quantities(client, t) == {}
