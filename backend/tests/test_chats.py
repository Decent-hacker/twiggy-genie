"""Saved chats: storage, privacy, refresh and stop. Editing is in test_chat_edit.py."""

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session
from test_auth import PROFILE, auth, call

from app.api import genie
from app.database.models import Basket, ChatTurn, Purchase
from app.genie.agent import Agent
from app.services import chats
from app.services.commerce import Commerce


def login(c, **profile):
    body = {**PROFILE, "budget": 5000, "diet": "nonveg", "allergens": [], **profile}
    return c.post("/api/eval/token", json=body).json()["token"]


def new_chat(c, t):
    r = c.post("/api/chats", headers=auth(t), json={})
    assert r.status_code == 201
    return r.json()["id"]


def post(c, t, chat, msg, **body):
    body = {"message": msg, "chat_id": chat, **body}
    return c.post("/api/genie", headers=auth(t), json=body)


def read_events(r):
    assert r.status_code == 200, r.text
    assert "confirmation_id" not in r.text
    events = [json.loads(line) for line in r.iter_lines()]
    kinds = [e["type"] for e in events]
    assert kinds[0] == "turn" and kinds.count("turn") == 1, events
    return {
        **{e["type"]: e for e in events},
        "id": events[0]["turn_id"],
        "kinds": kinds,
        "reply": "".join(e["text"] for e in events if e["type"] == "text"),
        "notes": [e["text"] for e in events if e["type"] == "note"],
        "orders": [e for e in events if e["type"] == "order"],
        "tools": [e["name"] for e in events if e["type"] == "tool"],
    }


def say(c, t, chat, msg, **body):
    result = read_events(post(c, t, chat, msg, **body))
    assert "error" not in result, result["error"]
    return result


def read(c, t, chat):
    r = c.get(f"/api/chats/{chat}", headers=auth(t))
    assert r.status_code == 200, r.text
    return r.json()


def quantities(c, t):
    return call(c, t, "view_cart")["quantities"]


def test_a_refresh_brings_the_chat_back(client):
    t = login(client)
    chat = new_chat(client, t)
    assert read(client, t, chat)["title"] == "New chat"
    first = say(client, t, chat, "add D0001")
    shown = read(client, t, chat)
    assert shown["title"] == "add D0001" and shown["running"] is False
    (saved,) = shown["turns"]
    assert saved["id"] == first["id"] and saved["message"] == "add D0001"
    assert saved["status"] == "done"
    kinds = [e["type"] for e in saved["events"]]
    assert kinds.count("text") == 1 and not {"usage", "cart", "turn"} & set(kinds)
    text = next(e["text"] for e in saved["events"] if e["type"] == "text")
    assert text == first["reply"]


def test_nothing_that_could_approve_an_order_is_saved(client, engine):
    t = login(client)
    chat = new_chat(client, t)
    handle = say(client, t, chat, "add D0001")["preview"]["preview_id"]
    say(client, t, chat, "yes", preview_id=handle)
    with engine.connect() as db:
        rows = [dict(r) for r in db.execute(select(ChatTurn.__table__)).mappings()]
    assert len(rows) == 2
    text = json.dumps(rows, default=str)
    assert handle not in text and t not in text
    assert "preview_id" not in text and "confirmation_id" not in text
    assert "pending" not in rows[0]["after"]


def test_the_chat_goes_on_after_a_restart(client):
    t = login(client)
    chat = new_chat(client, t)
    shown = say(client, t, chat, "show vegetarian food under 300")["cards"]["dishes"]
    client.app.state.conversations.clear()
    picked = say(client, t, chat, "option 1")
    assert list(picked["preview"]["cart"]["quantities"]) == [shown[0]["id"]]
    # An approval is only kept in memory, so it is asked for again.
    client.app.state.conversations.clear()
    handle = picked["preview"]["preview_id"]
    assert "order" not in say(client, t, chat, "yes", preview_id=handle)
    assert quantities(client, t)


def test_other_people_cannot_see_or_use_a_chat(client):
    mine, other = login(client), login(client)
    chat = new_chat(client, mine)
    turn_id = say(client, mine, chat, "add D0001")["id"]
    missing = str(uuid4())
    for target in (chat, missing):
        path = f"/api/chats/{target}"
        answers = [
            client.get(path, headers=auth(other)),
            client.patch(path, headers=auth(other), json={"title": "mine now"}),
            client.delete(path, headers=auth(other)),
            client.post(path + "/stop", headers=auth(other)),
            post(client, other, target, "hello"),
            post(client, other, target, "hello", edit_turn_id=turn_id),
        ]
        assert [r.status_code for r in answers] == [404] * 6
        assert len({r.text for r in answers}) == 1
    # A turn of one chat cannot be edited through another chat.
    second = new_chat(client, mine)
    assert post(client, mine, second, "x", edit_turn_id=turn_id).status_code == 404
    listed = client.get("/api/chats", headers=auth(other)).json()
    assert listed == {"chats": []}
    assert client.get("/api/chats").status_code == 401
    assert read(client, mine, chat)["title"] == "add D0001"


def test_list_search_rename_and_delete(client):
    t = login(client)
    a, b = new_chat(client, t), new_chat(client, t)
    say(client, t, a, "add D0001")
    say(client, t, b, "track order")

    def found(q=""):
        r = client.get("/api/chats", headers=auth(t), params={"q": q})
        return [x["id"] for x in r.json()["chats"]]

    assert found() == [b, a]
    say(client, t, a, "show cart")
    assert found() == [a, b]
    assert found("SHOW cart") == [a] and found("track") == [b]
    assert found("100%") == [] and found("_") == []
    renamed = client.patch(
        f"/api/chats/{b}", headers=auth(t), json={"title": "  Friday 100% dinner "}
    )
    assert renamed.json()["title"] == "Friday 100% dinner"
    assert found("100%") == [b]
    for bad in ("", "   ", "x" * 81):
        r = client.patch(f"/api/chats/{b}", headers=auth(t), json={"title": bad})
        assert r.status_code == 422
    # A name the user picked is not replaced by the next message.
    say(client, t, b, "hello")
    assert read(client, t, b)["title"] == "Friday 100% dinner"
    assert client.delete(f"/api/chats/{a}", headers=auth(t)).status_code == 204
    assert client.get(f"/api/chats/{a}", headers=auth(t)).status_code == 404
    assert found() == [b]
    assert quantities(client, t) == {"D0001": 1}


def test_deleting_a_chat_keeps_its_order(client, engine):
    t = login(client)
    chat = new_chat(client, t)
    handle = say(client, t, chat, "add D0001")["preview"]["preview_id"]
    say(client, t, chat, "yes", preview_id=handle)
    assert client.delete(f"/api/chats/{chat}", headers=auth(t)).status_code == 204
    with engine.connect() as db:
        assert db.scalar(select(ChatTurn.id)) is None
        assert db.scalar(select(Purchase.id))
    assert len(client.get("/api/orders", headers=auth(t)).json()) == 1


def test_a_saved_order_shows_its_status_now(client):
    t = login(client)
    chat = new_chat(client, t)
    handle = say(client, t, chat, "add D0001")["preview"]["preview_id"]
    say(client, t, chat, "yes", preview_id=handle)
    say(client, t, chat, "cancel my order")
    orders = [
        e["order"]["status"]
        for turn in read(client, t, chat)["turns"]
        for e in turn["events"]
        if e["type"] == "order"
    ]
    assert orders and set(orders) == {"CANCELLED"}


def test_dish_cards_match_the_options(client):
    t = login(client)
    chat = new_chat(client, t)
    result = say(client, t, chat, "show vegetarian food under 300")
    cards = result["cards"]
    assert cards["swap"] is False and 1 <= len(cards["dishes"]) <= 3
    assert set(cards["dishes"][0]) == {
        "id",
        "name",
        "restaurant",
        "price",
        "eta_minutes",
        "spice_level",
        "diet",
    }
    names = [d["name"] for d in cards["dishes"]]
    places = [result["reply"].find(name) for name in names]
    assert -1 not in places and places == sorted(places)
    picked = say(client, t, chat, "option 2")
    assert list(picked["preview"]["cart"]["quantities"]) == [cards["dishes"][1]["id"]]


def test_without_a_chat_nothing_changes(client, engine):
    t = login(client)
    r = client.post(
        "/api/genie", headers=auth(t), json={"message": "show veg food under 300"}
    )
    kinds = {json.loads(line)["type"] for line in r.iter_lines()}
    assert not kinds & {"turn", "note", "cards", "stopped"}
    with engine.connect() as db:
        assert db.scalar(select(ChatTurn.id)) is None
    wrong = {"message": "x", "edit_turn_id": str(uuid4())}
    assert client.post("/api/genie", headers=auth(t), json=wrong).status_code == 422


def test_limits_on_chats_and_messages(client, monkeypatch):
    t = login(client)
    monkeypatch.setattr(chats, "MAX_CHATS", 1)
    monkeypatch.setattr(chats, "MAX_TURNS", 1)
    chat = new_chat(client, t)
    full = client.post("/api/chats", headers=auth(t), json={})
    assert full.status_code == 409
    first = say(client, t, chat, "hello")
    r = post(client, t, chat, "again")
    assert [json.loads(x)["type"] for x in r.iter_lines()] == ["error"]
    # The last message can still be changed.
    say(client, t, chat, "hello again", edit_turn_id=first["id"])
    assert len(read(client, t, chat)["turns"]) == 1


def test_a_price_limit_stays_in_its_own_chat_but_an_allergy_does_not(client, engine):
    t = login(client)
    a, b = new_chat(client, t), new_chat(client, t)
    say(client, t, a, "show food under 200 without peanuts")

    def limits():
        with engine.connect() as db:
            return db.scalar(select(Basket.limits))

    assert limits()["budget"] == 200
    say(client, t, b, "add D0001")
    assert limits()["budget"] is None and limits()["allergens"] == ["peanut"]
    say(client, t, a, "show cart")
    assert limits()["budget"] == 200 and limits()["allergens"] == ["peanut"]


def test_a_yes_in_one_chat_cannot_order_from_another(client):
    t = login(client)
    a, b = new_chat(client, t), new_chat(client, t)
    handle = say(client, t, a, "add D0001")["preview"]["preview_id"]
    assert "order" not in say(client, t, b, "yes", preview_id=handle)
    assert "order" not in say(client, t, b, "yes")


@pytest.fixture
def pool():
    with ThreadPoolExecutor(2) as p:
        yield p


@pytest.fixture
def paused(monkeypatch):
    """Make the reply wait after its tools have run, like a slow model."""
    reached = threading.Event()
    original = Agent.turn

    async def slow(self, *args):
        text = await original(self, *args)
        reached.set()
        await genie.asyncio.sleep(20)
        return text

    monkeypatch.setattr(Agent, "turn", slow)
    return reached


def stop(c, t, chat):
    return c.post(f"/api/chats/{chat}/stop", headers=auth(t)).status_code


def test_stop_ends_the_reply_and_keeps_what_was_done(client, pool, paused, monkeypatch):
    t = login(client)
    chat = new_chat(client, t)
    assert stop(client, t, chat) == 204  # Nothing is running.
    running = pool.submit(post, client, t, chat, "add D0001")
    assert paused.wait(15)
    assert read(client, t, chat)["running"] is True
    assert read(client, t, chat)["turns"][0]["status"] == "running"
    assert post(client, t, chat, "hello").status_code == 409
    assert client.delete(f"/api/chats/{chat}", headers=auth(t)).status_code == 409
    assert stop(client, t, chat) == 204
    result = read_events(running.result(15))
    assert result["kinds"][-1] == "stopped" and not result["reply"]
    saved = read(client, t, chat)
    assert saved["running"] is False and saved["turns"][0]["status"] == "stopped"
    assert quantities(client, t) == {"D0001": 1}
    monkeypatch.undo()
    handle = result["preview"]["preview_id"]
    # A stopped reply takes its approval with it.
    assert "order" not in say(client, t, chat, "yes", preview_id=handle)


@pytest.mark.parametrize("step", ["add", "place"])
def test_stop_never_cuts_a_change_in_half(client, pool, monkeypatch, engine, step):
    t = login(client)
    chat = new_chat(client, t)
    message, body = "add D0001", {}
    if step == "place":
        body = {"preview_id": say(client, t, chat, message)["preview"]["preview_id"]}
        message = "yes"
    reached, release = threading.Event(), threading.Event()
    original = getattr(Commerce, step)

    def slow(self, *args, **kwargs):
        reached.set()
        assert release.wait(15)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(Commerce, step, slow)
    running = pool.submit(post, client, t, chat, message, **body)
    assert reached.wait(15)
    assert stop(client, t, chat) == 204
    release.set()
    result = read_events(running.result(15))
    assert result["kinds"][-1] == "stopped"
    with Session(engine) as db:
        last = db.scalars(select(ChatTurn).order_by(ChatTurn.position.desc())).first()
        assert last.status == "stopped"
        if step == "add":
            assert last.after["items"] == {"D0001": 1}
        else:
            (bought,) = db.scalars(select(Purchase)).all()
            assert last.orders == [bought.id] and last.after["items"] == {}
            assert result["orders"][-1]["order"]["order_id"] == bought.id


def test_a_closed_page_does_not_stop_the_reply(client, pool, paused):
    """The reply belongs to the server. A new page can still find it and stop it."""
    t = login(client)
    chat = new_chat(client, t)
    running = pool.submit(post, client, t, chat, "add D0001")
    assert paused.wait(15)
    (reply,) = client.app.state.replies.values()
    assert not reply.task.done()
    assert stop(client, t, chat) == 204
    running.result(15)
    assert client.app.state.replies == {}


def test_a_reply_cut_by_a_restart_shows_as_stopped(client, engine):
    t = login(client)
    chat = new_chat(client, t)
    turn_id = say(client, t, chat, "add D0001")["id"]
    with engine.begin() as db:
        db.execute(update(ChatTurn).values(status="running", after=None))
    shown = read(client, t, chat)
    assert shown["running"] is False and shown["turns"][0]["status"] == "stopped"
    edited = say(client, t, chat, "hello", edit_turn_id=turn_id)
    # Nobody knows what the lost reply did, so the cart is left alone.
    assert edited["notes"] and quantities(client, t) == {"D0001": 1}


def test_an_error_is_saved_and_the_chat_stays_open(client, monkeypatch):
    t = login(client)
    chat = new_chat(client, t)

    async def broken(self, *_):
        raise RuntimeError("secret detail")

    with monkeypatch.context() as patch:
        patch.setattr(Agent, "turn", broken)
        r = post(client, t, chat, "add D0001")
    assert "secret detail" not in r.text and '"error"' in r.text
    events = read(client, t, chat)["turns"][0]["events"]
    assert events[-1]["type"] == "error"
    assert "preview" in say(client, t, chat, "add D0001")


def test_a_stuck_step_does_not_lock_the_chat(client, monkeypatch):
    t = login(client)
    chat = new_chat(client, t)
    release = threading.Event()
    original = Commerce.add

    def stuck(self, *args, **kwargs):
        assert release.wait(20)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(genie, "PATIENCE", 1)
    with monkeypatch.context() as patch:
        patch.setattr(Commerce, "add", stuck)
        result = read_events(post(client, t, chat, "add D0001"))
    assert "Check your cart and orders" in result["error"]["text"]
    assert read(client, t, chat)["running"] is False
    # The stuck step still holds the old memory, so it must not be used again.
    assert client.app.state.conversations == {}
    release.set()
    # The late change is not this chat's, so an edit leaves the cart alone.
    assert "error" not in say(client, t, chat, "show cart", edit_turn_id=result["id"])


def test_old_conversations_are_forgotten(client):
    t = login(client)
    first, second = new_chat(client, t), new_chat(client, t)
    say(client, t, first, "show cart")
    kept = client.app.state.conversations
    (name,) = kept
    assert first in name
    kept[name].touched -= 3601
    say(client, t, second, "show cart")
    assert len(kept) == 1 and first not in next(iter(kept))


def test_an_order_does_not_forget_an_allergy_in_the_chat(client, engine):
    t = login(client)
    chat = new_chat(client, t)
    say(client, t, chat, "show vegetarian food without peanuts under 300")
    handle = say(client, t, chat, "option 1")["preview"]["preview_id"]
    assert "order" in say(client, t, chat, "yes", preview_id=handle)
    say(client, t, chat, "show cart")
    with engine.connect() as db:
        now = db.scalar(select(Basket.limits))
    assert now["allergens"] == ["peanut"] and now["diet"] == "veg"
    assert now["budget"] is None  # The price limit was for that order.
    # Another chat starts without them, as before.
    say(client, t, chat, "reset preferences")
    say(client, t, new_chat(client, t), "show cart")
    with engine.connect() as db:
        assert db.scalar(select(Basket.limits))["allergens"] == []


def test_an_error_after_the_preview_cancels_the_approval(client, monkeypatch):
    t = login(client)
    chat = new_chat(client, t)
    original = Agent.turn

    async def fails_late(self, *args):
        await original(self, *args)
        raise RuntimeError

    with monkeypatch.context() as patch:
        patch.setattr(Agent, "turn", fails_late)
        result = read_events(post(client, t, chat, "add D0001"))
    assert "error" in result
    handle = result["preview"]["preview_id"]
    assert "order" not in say(client, t, chat, "yes", preview_id=handle)


def test_a_reply_cannot_start_while_its_chat_is_deleted(client, pool, monkeypatch):
    t = login(client)
    chat = new_chat(client, t)
    reached, release = threading.Event(), threading.Event()
    original = chats.delete

    def slow(*args):
        reached.set()
        assert release.wait(15)
        original(*args)

    monkeypatch.setattr(chats, "delete", slow)
    path = f"/api/chats/{chat}"
    deleting = pool.submit(client.delete, path, headers=auth(t))
    assert reached.wait(15)
    assert post(client, t, chat, "add D0001").status_code == 409
    release.set()
    assert deleting.result(15).status_code == 204
    assert quantities(client, t) == {}
