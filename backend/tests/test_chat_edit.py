"""Editing an earlier message: the cart goes back, a placed order never does."""

import pytest
from sqlalchemy import select
from starlette.concurrency import run_in_threadpool
from test_auth import SIGNUP, auth, call
from test_chats import login, new_chat, post, quantities, read, read_events, say

from app.database.models import Basket, Purchase
from app.genie.agent import Agent
from app.genie.language import CODES, REPLIES


def order(c, t, chat, dish="D0001"):
    handle = say(c, t, chat, f"add {dish}")["preview"]["preview_id"]
    placed = say(c, t, chat, "yes", preview_id=handle)
    assert placed["order"]["order"]["status"] == "PLACED"
    return placed


def limits(engine):
    with engine.connect() as db:
        return db.scalar(select(Basket.limits))


def test_an_edit_puts_the_cart_back_and_answers_again(client):
    t = login(client)
    chat = new_chat(client, t)
    say(client, t, chat, "add D0001")
    second = say(client, t, chat, "add D0003")
    say(client, t, chat, "set D0001 to 3")
    assert quantities(client, t) == {"D0001": 3, "D0003": 1}
    edited = say(client, t, chat, "set D0001 to 2", edit_turn_id=second["id"])
    assert quantities(client, t) == {"D0001": 2} and edited["notes"] == []
    turns = read(client, t, chat)["turns"]
    assert [x["message"] for x in turns] == ["add D0001", "set D0001 to 2"]
    assert turns[1]["id"] == edited["id"] != second["id"]
    # The replaced message is gone, so it cannot be edited twice.
    late = post(client, t, chat, "x", edit_turn_id=second["id"])
    assert late.status_code == 404


def test_try_again_does_not_add_twice(client):
    t = login(client)
    chat = new_chat(client, t)
    first = say(client, t, chat, "add D0001")
    for _ in range(3):
        first = say(client, t, chat, "add D0001", edit_turn_id=first["id"])
    assert quantities(client, t) == {"D0001": 1}
    assert len(read(client, t, chat)["turns"]) == 1


def test_editing_the_first_message_renames_an_unnamed_chat(client):
    t = login(client)
    chat = new_chat(client, t)
    first = say(client, t, chat, "add D0001")
    edited = say(client, t, chat, "add D0003", edit_turn_id=first["id"])
    assert read(client, t, chat)["title"] == "add D0003"
    path = f"/api/chats/{chat}"
    client.patch(path, headers=auth(t), json={"title": "Dinner"})
    say(client, t, chat, "add D0001", edit_turn_id=edited["id"])
    assert read(client, t, chat)["title"] == "Dinner"


def test_a_placed_order_is_never_touched(client, engine):
    t = login(client)
    chat = new_chat(client, t)
    first = say(client, t, chat, "add D0001")
    handle = first["preview"]["preview_id"]
    bought = say(client, t, chat, "yes", preview_id=handle)["order"]["order"]
    edited = say(client, t, chat, "add D0003", edit_turn_id=first["id"])
    (kept,) = [e for e in edited["orders"] if e.get("kept")]
    assert kept["order"]["order_id"] == bought["order_id"]
    assert f"₹{bought['total']} order stays placed" in edited["notes"][0]
    with engine.connect() as db:
        (row,) = db.execute(select(Purchase.id, Purchase.snapshot)).all()
    assert row.id == bought["order_id"] and row.snapshot["status"] == "PLACED"
    assert quantities(client, t) == {"D0003": 1}
    # A second edit still remembers it, and Genie can still track it.
    again = say(client, t, chat, "track order", edit_turn_id=edited["id"])
    assert len(again["notes"]) == 1
    ids = {e["order"]["order_id"] for e in again["orders"]}
    assert ids == {bought["order_id"]}


def test_a_cancelled_order_is_not_called_placed(client):
    t = login(client)
    chat = new_chat(client, t)
    placed = order(client, t, chat)
    say(client, t, chat, "cancel my order")
    edited = say(client, t, chat, "show cart", edit_turn_id=placed["id"])
    assert not any("stays placed" in note for note in edited["notes"])
    assert edited["orders"][0]["order"]["status"] == "CANCELLED"


@pytest.mark.parametrize("use_old_handle", [True, False])
def test_an_old_yes_cannot_order_after_an_edit(client, engine, use_old_handle):
    t = login(client)
    chat = new_chat(client, t)
    first = say(client, t, chat, "show cart")
    handle = say(client, t, chat, "add D0001")["preview"]["preview_id"]
    say(client, t, chat, "add D0001", edit_turn_id=first["id"])
    body = {"preview_id": handle} if use_old_handle else {}
    assert "order" not in say(client, t, chat, "yes", **body)
    with engine.connect() as db:
        assert db.scalar(select(Purchase.id)) is None


def test_an_edited_yes_cannot_order(client, engine):
    """The approval must come after the preview, not out of the edit itself."""
    t = login(client)
    chat = new_chat(client, t)
    say(client, t, chat, "add D0001")
    second = say(client, t, chat, "preview order")
    body = {"edit_turn_id": second["id"], "preview_id": second["preview"]["preview_id"]}
    assert "order" not in say(client, t, chat, "yes", **body)
    with engine.connect() as db:
        assert db.scalar(select(Purchase.id)) is None
        assert db.scalar(select(Basket.preview)) is None


def test_the_second_yes_for_a_big_order_is_asked_again(client, engine):
    t = login(client)
    chat = new_chat(client, t)
    handle = say(client, t, chat, "order 6 D0001")["preview"]["preview_id"]
    first_yes = say(client, t, chat, "yes", preview_id=handle)
    assert "order" not in first_yes
    second = first_yes["preview"]["preview_id"]
    body = {"edit_turn_id": first_yes["id"], "preview_id": second}
    assert "order" not in say(client, t, chat, "yes", **body)
    assert "order" not in say(client, t, chat, "yes", preview_id=second)
    with engine.connect() as db:
        assert db.scalar(select(Purchase.id)) is None


def test_an_allergy_in_a_removed_message_still_counts(client, engine):
    t = login(client)
    chat = new_chat(client, t)
    first = say(client, t, chat, "show vegetarian food without peanuts under 300")
    edited = say(client, t, chat, "show food under 400", edit_turn_id=first["id"])
    now = limits(engine)
    assert now["allergens"] == ["peanut"] and now["diet"] == "veg"
    assert now["budget"] == 400  # A price is not a safety rule.
    assert edited["notes"] == [REPLIES["en"]["edit_rules_kept"]]
    call(client, t, "add_to_cart", reject=True, dish_id="D0002")
    # The way out that the note promises.
    say(client, t, chat, "reset preferences")
    assert limits(engine)["allergens"] == [] and limits(engine)["diet"] == "nonveg"
    last = say(client, t, chat, "show cart")
    assert limits(engine)["allergens"] == []
    again = say(client, t, chat, "show my cart", edit_turn_id=last["id"])
    assert again["notes"] == []


def test_someone_elses_change_is_not_lost(client):
    t = login(client)
    chat = new_chat(client, t)
    first = say(client, t, chat, "add D0001")
    call(client, t, "add_to_cart", dish_id="D0003")  # Not from this chat.
    edited = say(client, t, chat, "show cart", edit_turn_id=first["id"])
    assert edited["notes"] == [REPLIES["en"]["edit_cart_kept"]]
    assert quantities(client, t) == {"D0001": 1, "D0003": 1}


def test_a_change_between_two_messages_is_not_lost(client):
    t = login(client)
    chat = new_chat(client, t)
    first = say(client, t, chat, "add D0001")
    call(client, t, "add_to_cart", dish_id="D0003")
    say(client, t, chat, "set D0001 to 2")
    edited = say(client, t, chat, "show cart", edit_turn_id=first["id"])
    assert edited["notes"] == [REPLIES["en"]["edit_cart_kept"]]
    assert quantities(client, t) == {"D0001": 2, "D0003": 1}


def test_an_old_cart_must_still_fit_the_profile(client):
    t = client.post("/api/auth/signup", json=SIGNUP).json()["token"]
    chat = new_chat(client, t)
    say(client, t, chat, "set D0001 to 1")
    say(client, t, chat, "add D0001")
    second = say(client, t, chat, "set D0001 to 0")
    assert quantities(client, t) == {}
    profile = client.get("/api/profile", headers=auth(t)).json()
    client.put(
        "/api/profile", headers=auth(t), json={**profile, "budget": 100}
    ).raise_for_status()
    edited = say(client, t, chat, "hello", edit_turn_id=second["id"])
    assert REPLIES["en"]["edit_cart_blocked"] in edited["notes"]
    assert quantities(client, t) == {}


def test_an_edit_can_go_back_to_the_options(client):
    t = login(client)
    chat = new_chat(client, t)
    shown = say(client, t, chat, "show vegetarian food under 300")["cards"]["dishes"]
    picked = say(client, t, chat, "option 1")
    assert quantities(client, t) == {shown[0]["id"]: 1}
    say(client, t, chat, "option 2", edit_turn_id=picked["id"])
    assert quantities(client, t) == {shown[1]["id"]: 1}


def test_two_requests_at_once(client):
    """Whoever comes second is told so, and the message is changed only once."""
    from concurrent.futures import ThreadPoolExecutor

    t = login(client)
    chat = new_chat(client, t)
    first = say(client, t, chat, "add D0001")
    with ThreadPoolExecutor(4) as pool:
        jobs = [
            pool.submit(post, client, t, chat, "add D0001", edit_turn_id=first["id"])
            for _ in range(4)
        ]
        done = [job.result(30) for job in jobs]
    codes = sorted(r.status_code for r in done)
    assert codes[0] == 200 and set(codes) <= {200, 404, 409}
    good = [r for r in done if r.status_code == 200 and '"turn"' in r.text]
    assert len(good) == 1
    assert len(read(client, t, chat)["turns"]) == 1
    assert quantities(client, t) == {"D0001": 1}


@pytest.mark.parametrize("code", [c for c in CODES if c != "en"])
def test_the_kept_order_is_explained_in_the_users_language(client, code):
    t = login(client)
    chat = new_chat(client, t)
    placed = order(client, t, chat)
    total = placed["order"]["order"]["total"]
    r = post(client, t, chat, "show cart", edit_turn_id=placed["id"], language=code)
    edited = read_events(r)
    assert edited["notes"][0] == REPLIES[code]["edit_order_kept"].format(total=total)


@pytest.mark.parametrize("message", ["show cart", "add D0001", "set D0001 to 3"])
def test_a_dish_added_while_the_reply_starts_is_not_lost(client, monkeypatch, message):
    """A friend can add a dish between saving the message and reading the cart."""
    t = login(client)
    chat = new_chat(client, t)
    say(client, t, chat, "add D0001")
    original = Agent.turn

    async def friend_first(self, *args):
        await run_in_threadpool(call, client, t, "add_to_cart", dish_id="D0003")
        return await original(self, *args)

    with monkeypatch.context() as patch:
        patch.setattr(Agent, "turn", friend_first)
        second = say(client, t, chat, message)
    assert quantities(client, t)["D0003"] == 1
    edited = say(client, t, chat, "show my cart", edit_turn_id=second["id"])
    assert quantities(client, t)["D0003"] == 1
    assert edited["notes"] == [REPLIES["en"]["edit_cart_kept"]]


def test_the_steps_of_a_reply_are_not_taken_for_someone_elses(client):
    """Adding, changing, swapping and removing are this chat's own changes."""
    t = login(client)
    chat = new_chat(client, t)
    say(client, t, chat, "show vegetarian food under 300")
    first = say(client, t, chat, "option 1")
    for message in ("make it two", "swap it for something less spicy", "option 1"):
        say(client, t, chat, message)
    (dish,) = quantities(client, t)
    say(client, t, chat, f"remove {dish}")
    edited = say(client, t, chat, "show cart", edit_turn_id=first["id"])
    assert edited["notes"] == [] and quantities(client, t) == {}


def test_a_rule_the_user_cleared_does_not_come_back(client, engine):
    t = login(client)
    chat = new_chat(client, t)
    first = say(client, t, chat, "show food without peanuts")
    say(client, t, chat, "reset preferences")
    say(client, t, chat, "show cart")
    edited = say(client, t, chat, "show my cart", edit_turn_id=first["id"])
    assert limits(engine)["allergens"] == [] and edited["notes"] == []
