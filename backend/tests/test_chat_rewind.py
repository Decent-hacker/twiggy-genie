"""Rewind takes a message and everything after it out of the chat.

It follows the rules of an edit: the cart goes back, placed orders and allergies stay.
"""

import threading

import pytest
from sqlalchemy import select
from test_auth import auth
from test_chat_edit import limits
from test_chats import (  # noqa: F401
    login,
    new_chat,
    paused,
    pool,
    post,
    quantities,
    read,
    read_events,
    say,
)

from app.database.models import Basket, Purchase
from app.services import chats


def rewind(c, t, chat, turn, status=200):
    path = f"/api/chats/{chat}/rewind"
    r = c.post(path, headers=auth(t), json={"turn_id": turn["id"]})
    assert r.status_code == status, r.text
    return r.json()


def messages(chat):
    return [turn["message"] for turn in chat["turns"]]


def test_the_message_and_everything_after_it_are_gone(client):
    t = login(client)
    chat = new_chat(client, t)
    say(client, t, chat, "add D0001")
    second = say(client, t, chat, "add D0003")
    say(client, t, chat, "set D0001 to 3")
    back = rewind(client, t, chat, second)
    assert messages(back) == messages(read(client, t, chat)) == ["add D0001"]
    assert back["notes"] == [] and not back["running"]
    assert quantities(client, t) == {"D0001": 1}
    rewind(client, t, chat, second, 404)  # Only once.
    # The chat goes on from there.
    say(client, t, chat, "set D0001 to 2")
    assert quantities(client, t) == {"D0001": 2}
    assert messages(read(client, t, chat)) == ["add D0001", "set D0001 to 2"]


def test_back_to_the_start_empties_the_chat(client):
    t = login(client)
    chat = new_chat(client, t)
    first = say(client, t, chat, "add D0001")
    say(client, t, chat, "show my cart")
    back = rewind(client, t, chat, first)
    assert back["turns"] == [] and back["title"] == "New chat"
    assert quantities(client, t) == {}
    say(client, t, chat, "add D0003")
    assert read(client, t, chat)["title"] == "add D0003"


def test_a_name_the_user_gave_stays(client):
    t = login(client)
    chat = new_chat(client, t)
    first = say(client, t, chat, "add D0001")
    client.patch(f"/api/chats/{chat}", headers=auth(t), json={"title": "Dinner"})
    assert rewind(client, t, chat, first)["title"] == "Dinner"


def test_a_placed_order_stays_and_is_still_shown(client, engine):
    t = login(client)
    chat = new_chat(client, t)
    say(client, t, chat, "show my cart")
    added = say(client, t, chat, "add D0001")
    handle = added["preview"]["preview_id"]
    bought = say(client, t, chat, "yes", preview_id=handle)["order"]["order"]
    back = rewind(client, t, chat, added)
    assert back["notes"] == [f"Your ₹{bought['total']} order stays placed."]
    (kept,) = [e for e in back["turns"][-1]["events"] if e["type"] == "order"]
    assert kept["kept"] and kept["order"]["order_id"] == bought["order_id"]
    with engine.connect() as db:
        assert db.scalar(select(Purchase.snapshot))["status"] == "PLACED"
    # A second rewind still knows about it, and so does Genie.
    first = {"id": back["turns"][0]["id"]}
    assert len(rewind(client, t, chat, first)["notes"]) == 1
    tracked = say(client, t, chat, "track order")["order"]["order"]
    assert tracked["order_id"] == bought["order_id"]


@pytest.mark.parametrize("take_out", ["add", "yes"])
def test_an_old_yes_orders_nothing(client, engine, take_out):
    t = login(client)
    chat = new_chat(client, t)
    say(client, t, chat, "add D0001")
    preview = say(client, t, chat, "preview order")
    handle = preview["preview"]["preview_id"]
    turn = preview if take_out == "add" else say(client, t, chat, "show my cart")
    rewind(client, t, chat, turn)
    assert "order" not in say(client, t, chat, "yes", preview_id=handle)
    with engine.connect() as db:
        assert db.scalar(select(Purchase.id)) is None


def test_the_approval_is_gone_at_once(client, engine):
    """Not only for the next message here. Another client could use the ID."""
    t = login(client)
    chat = new_chat(client, t)
    say(client, t, chat, "add D0001")
    last = say(client, t, chat, "preview order")
    with engine.connect() as db:
        assert db.scalar(select(Basket.preview)) is not None
    rewind(client, t, chat, last)
    with engine.connect() as db:
        assert db.scalar(select(Basket.preview)) is None


def test_an_allergy_in_a_removed_message_still_counts(client, engine):
    t = login(client)
    chat = new_chat(client, t)
    say(client, t, chat, "add D0001")
    allergy = say(client, t, chat, "no peanuts")
    back = rewind(client, t, chat, allergy)
    assert limits(engine)["allergens"] == ["peanut"]
    assert any("still apply" in note for note in back["notes"])
    say(client, t, chat, "show my cart")
    assert limits(engine)["allergens"] == ["peanut"]


def test_a_budget_in_a_removed_message_does_not(client, engine):
    t = login(client)
    chat = new_chat(client, t)
    say(client, t, chat, "show my cart")
    budget = say(client, t, chat, "show dosa under 400")
    assert limits(engine)["budget"] == 400
    rewind(client, t, chat, budget)
    assert limits(engine)["budget"] is None


def test_someone_elses_change_is_not_lost(client):
    t = login(client)
    chat = new_chat(client, t)
    say(client, t, chat, "show my cart")
    added = say(client, t, chat, "add D0001")
    body = {"dish_id": "D0003", "quantity": 1}
    client.post("/api/cart/items", headers=auth(t), json=body)
    back = rewind(client, t, chat, added)
    assert "outside this chat" in back["notes"][0]
    assert quantities(client, t) == {"D0001": 1, "D0003": 1}


def test_it_stops_a_running_reply_first(client, pool, paused):  # noqa: F811
    t = login(client)
    chat = new_chat(client, t)
    running = pool.submit(post, client, t, chat, "add D0001")
    assert paused.wait(15)
    assert quantities(client, t) == {"D0001": 1}
    turn = read(client, t, chat)["turns"][0]
    back = rewind(client, t, chat, turn)
    assert back["turns"] == [] and not back["running"]
    assert read_events(running.result(15))["kinds"][-1] == "stopped"
    assert quantities(client, t) == {}
    assert client.app.state.replies == {}


def test_a_reply_cannot_start_during_a_rewind(client, pool, monkeypatch):  # noqa: F811
    t = login(client)
    chat = new_chat(client, t)
    turn = say(client, t, chat, "add D0001")
    reached, release = threading.Event(), threading.Event()
    original = chats.rewind

    def slow(*args):
        reached.set()
        assert release.wait(15)
        return original(*args)

    monkeypatch.setattr(chats, "rewind", slow)
    running = pool.submit(rewind, client, t, chat, turn)
    assert reached.wait(15)
    assert post(client, t, chat, "add D0003").status_code == 409
    rewind(client, t, chat, turn, 409)
    release.set()
    assert running.result(15)["turns"] == []
    assert quantities(client, t) == {}


def test_only_the_owner_can_rewind(client):
    mine, other = login(client), login(client)
    chat = new_chat(client, mine)
    turn = say(client, mine, chat, "add D0001")
    rewind(client, other, chat, turn, 404)
    second = new_chat(client, mine)
    rewind(client, mine, second, turn, 404)  # That message is in another chat.
    r = client.post(f"/api/chats/{chat}/rewind", json={"turn_id": turn["id"]})
    assert r.status_code == 401
    assert messages(read(client, mine, chat)) == ["add D0001"]
