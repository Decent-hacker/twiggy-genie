"""A spoken yes is held to more than a typed or tapped one."""

import json
from uuid import uuid4

import pytest
from test_auth import auth
from test_chats import login, new_chat, post, say

from app.genie.language import CODES, REPLIES


def orders(client, t):
    return client.get("/api/orders", headers=auth(t)).json()


def hear(client, t, chat, message, preview=None, read="last", **body):
    """``read`` is the turn that the browser says it read aloud to its end."""
    handle = preview["preview_id"] if preview else None
    if read == "last":
        states = list(client.app.state.conversations.values())
        read = str(states[0].turn) if states else None
    body |= {"input": "voice", "read_turn_id": read}
    return say(client, t, chat, message, preview_id=handle, **body)


def read_out(client, preview):
    """What POST /api/voice/speak does once it has sent the whole preview."""
    (state,) = client.app.state.conversations.values()
    assert state.pending[0] == preview["preview_id"]
    state.read_out = preview["preview_id"]


def test_a_spoken_yes_needs_a_preview_that_was_read_out(client):
    t = login(client)
    chat = new_chat(client, t)
    first = hear(client, t, chat, "add D0001")["preview"]
    again = hear(client, t, chat, "yes", first)
    assert "order" not in again and orders(client, t) == []
    # Genie shows it once more, so that it can be read out this time.
    assert again["preview"]["preview_id"] != first["preview_id"]
    read_out(client, again["preview"])
    assert "order" in hear(client, t, chat, "yes", again["preview"])
    assert len(orders(client, t)) == 1


@pytest.mark.parametrize("read", [None, "older", str(uuid4())])
def test_a_reading_that_was_skipped_or_old_does_not_count(client, read):
    t = login(client)
    chat = new_chat(client, t)
    older = hear(client, t, chat, "add D0001")
    shown = hear(client, t, chat, "make it two")
    read_out(client, shown["preview"])
    read = older["id"] if read == "older" else read
    again = hear(client, t, chat, "yes", shown["preview"], read=read)
    assert again["preview"] and not orders(client, t)
    read_out(client, again["preview"])
    hear(client, t, chat, "yes", again["preview"])
    assert len(orders(client, t)) == 1


def test_the_short_commands_people_say(client):
    t = login(client)
    chat = new_chat(client, t)

    def cart():
        return client.get("/api/cart", headers=auth(t)).json()["quantities"]

    hear(client, t, chat, "find me something veg under 200")
    hear(client, t, chat, "The first one.")
    assert list(cart().values()) == [1]
    hear(client, t, chat, "Make it two.")
    assert list(cart().values()) == [2]
    before = cart()
    assert hear(client, t, chat, "Show cart.")["text"] and cart() == before
    hear(client, t, chat, "Cancel.")
    assert not orders(client, t)
    hear(client, t, chat, "Track order.")
    assert cart() == before and not orders(client, t)


def test_reading_out_an_old_preview_does_not_approve_a_new_one(client):
    t = login(client)
    chat = new_chat(client, t)
    first = hear(client, t, chat, "add D0001")["preview"]
    read_out(client, first)
    second = hear(client, t, chat, "set D0001 to 2")["preview"]
    assert "order" not in hear(client, t, chat, "yes", second)
    assert orders(client, t) == []


def test_above_2000_a_spoken_yes_asks_for_a_tap(client):
    t = login(client, budget=5000)
    chat = new_chat(client, t)
    hear(client, t, chat, "add D0001")
    big = hear(client, t, chat, "set D0001 to 6")["preview"]
    assert big["cart"]["total"] > 2000
    read_out(client, big)
    asked = hear(client, t, chat, "yes", big)
    assert orders(client, t) == []
    assert asked["reply"] == REPLIES["en"]["voice_tap"].format(total="2,058")
    # The tap works, and the second approval has to be a tap as well.
    second = say(client, t, chat, "yes", preview_id=asked["preview"]["preview_id"])
    assert "order" not in second
    read_out(client, second["preview"])
    third = hear(client, t, chat, "yes", second["preview"])
    assert orders(client, t) == []
    shown = third
    for _ in range(2):
        handle = shown["preview"]["preview_id"]
        shown = say(client, t, chat, "yes", preview_id=handle)
    assert "order" in shown and len(orders(client, t)) == 1


@pytest.mark.parametrize(
    "words",
    ["yes add one more", "yes no", "yeah I guess the first", "yes?", "yesterday"],
)
def test_only_a_whole_yes_counts(client, words):
    t = login(client)
    chat = new_chat(client, t)
    preview = hear(client, t, chat, "add D0001")["preview"]
    read_out(client, preview)
    hear(client, t, chat, words, preview)
    assert orders(client, t) == []


def test_a_typed_yes_is_unchanged(client):
    t = login(client)
    chat = new_chat(client, t)
    preview = say(client, t, chat, "add D0001")["preview"]
    assert "order" in say(client, t, chat, "yes", preview_id=preview["preview_id"])


def test_a_spoken_yes_outside_a_saved_chat_only_shows_the_preview(client):
    t = login(client)
    lines = post(client, t, None, "add D0001").iter_lines()
    (handle,) = [e["preview_id"] for e in map(json.loads, lines) if "preview_id" in e]
    reply = post(client, t, None, "yes", preview_id=handle, input="voice")
    assert '"type": "order"' not in reply.text and orders(client, t) == []


def test_unknown_input_is_refused(client):
    t = login(client)
    assert post(client, t, new_chat(client, t), "yes", input="tap").status_code == 422


@pytest.mark.parametrize("code", CODES)
def test_every_language_can_ask_for_a_tap(code):
    text = REPLIES[code]["voice_tap"]
    assert "{total}" in text and "2,000" in text and "Yes" in text
