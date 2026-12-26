import asyncio
import base64
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy.orm import Session
from test_auth import SIGNUP, auth
from test_chats import new_chat, say
from test_voice_route import error, wav

from app.api import voice
from app.api.auth import digest
from app.database.models import ChatTurn
from app.genie.agent import Conversation
from app.services import tts

URL = "/api/voice/speak"
WAV = wav(1)
DATA = base64.b64encode(WAV).decode()
PREVIEW = {"type": "preview", "cart": {}}  # The id is never saved.


def message(text):
    return {"type": "text", "text": text}


@pytest.fixture
def calls(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "first")
    monkeypatch.setenv("GEMINI_API_KEY", "second")
    sent = []

    async def post(self, url, **kwargs):
        assert not self.follow_redirects
        sent.append((url, kwargs))
        if "sarvam" in url:
            return httpx.Response(200, json={"audios": [DATA]})
        return httpx.Response(
            200,
            json={
                "steps": [
                    {
                        "type": "model_output",
                        "content": [{"type": "audio", "data": DATA}],
                    }
                ]
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    return sent


def test_providers_and_cache(calls):
    for lang in ["or", "or", "fr"]:
        assert asyncio.run(tts.speak("reply", lang)) == (WAV, "audio/wav")
    first, second = calls
    assert first[1]["json"] == {
        "text": "reply",
        "language_code": "od-IN",
        "model": "bulbul:v3",
        "speaker": "shubh",
    }
    assert first[1]["headers"] == {"api-subscription-key": "first"}
    assert second[1]["headers"] == {"x-goog-api-key": "second"}
    assert second[1]["json"]["store"] is False


def test_bad_audio_fallback(monkeypatch, calls, caplog):
    original = httpx.AsyncClient.post

    async def post(self, url, **kwargs):
        if "sarvam" in url:
            return httpx.Response(200, json={"audios": ["bad!"]})
        return await original(self, url, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    assert asyncio.run(tts.speak("private", "en")) == (WAV, "audio/wav")
    assert len(calls) == 1 and "googleapis" in calls[0][0]
    assert "private" not in caplog.text and "bad!" not in caplog.text


@pytest.mark.parametrize(
    "bad", [b"RIFF1234junk", b"junk1234WAVE", WAV + bytes(3_000_000)]
)
def test_invalid_wav(monkeypatch, calls, bad):
    async def post(self, url, **kwargs):
        return httpx.Response(200, json={"audios": [base64.b64encode(bad).decode()]})

    monkeypatch.delenv("GEMINI_API_KEY")
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    assert asyncio.run(tts.speak("reply", "en")) is None


def test_spoken():
    lines = [f"{n}. dish · ₹250 · 20 min" for n in range(1, 6)]
    assert voice.spoken([message("\n".join(lines))]) == ("\n".join(lines[:3]), False)
    assert voice.spoken([message("First. " + "a" * 390 + " 12.50 more")]) == (
        "First.",
        False,
    )
    assert voice.spoken([message("a" * 398 + " 12345")]) == ("a" * 398, False)
    assert voice.spoken([message("a" * 700), PREVIEW]) == ("a" * 700, True)
    assert voice.spoken([PREVIEW]) == ("", False)


def save(engine, chat, events, status="done", position=1):
    with Session(engine) as db, db.begin():
        turn = ChatTurn(
            chat_id=UUID(chat),
            position=position,
            message="secret",
            events=events,
            before={},
            orders=[],
            status=status,
            created_at=1,
        )
        db.add(turn)
        db.flush()
        return {"chat_id": chat, "turn_id": str(turn.id)}


@pytest.fixture
def account(client):
    token = client.post("/api/auth/signup", json=SIGNUP).json()["token"]
    return token, new_chat(client, token)


def test_access(client, engine, account, calls):
    token, chat = account
    body = save(engine, chat, [message("reply")])
    headers = auth(token)
    assert client.post(URL, json=body).status_code == 401
    assert (
        client.post(URL, json={**body, "text": "input"}, headers=headers).status_code
        == 422
    )
    free = client.post("/api/eval/token", json=SIGNUP["profile"]).json()["token"]
    assert client.post(URL, json=body, headers=auth(free)).status_code == 403
    other = client.post(
        "/api/auth/signup", json={**SIGNUP, "email": "other@example.com"}
    ).json()["token"]
    running = save(engine, chat, [], "running", 2)
    missing = client.post(URL, json={**body, "chat_id": str(uuid4())}, headers=headers)
    assert missing.status_code == 404
    for data, user in [
        (body, other),
        (running, token),
        ({**body, "chat_id": new_chat(client, token)}, token),
    ]:
        response = client.post(URL, json=data, headers=auth(user))
        assert response.status_code == 404 and response.json() == missing.json()
    assert not calls


@pytest.mark.parametrize("case", ["match", "old", "none", "long", "no preview"])
def test_read_out(client, engine, account, calls, case):
    token, chat = account
    text = "total " if case != "long" else "x" * 701
    events = [
        {"type": "language", "language": "en"},
        message(text),
        PREVIEW,
        message("250"),
        {"type": "language", "language": "hi"},
    ]
    if case == "no preview":
        events.remove(PREVIEW)
    body = save(engine, chat, events)
    state = Conversation(read_out="before", pending=("latest", "id", 1))
    state.turn = uuid4() if case == "old" else UUID(body["turn_id"])
    if case == "none":
        state.pending = None
    client.app.state.conversations[f"{digest(token)} {chat}"] = state
    result = client.post(URL, json=body, headers=auth(token))
    assert result.status_code == 200
    assert state.read_out == ("latest" if case == "match" else "before")
    if case == "long":
        assert len(result.json()["text"]) <= 700
    else:
        assert result.json() == {
            "text": "total 250",
            "language": "hi",
            "audio": DATA,
            "mime": "audio/wav",
        }


def test_browser_and_limits(client, engine, account, monkeypatch):
    monkeypatch.delenv("SARVAM_API_KEY", raising=False)
    token, chat = account
    body = save(engine, chat, [message("reply")])

    def send():
        return client.post(URL, json=body, headers=auth(token))

    for _ in range(20):
        assert send().json() == {
            "text": "reply",
            "language": "en",
            "audio": None,
            "mime": "audio/wav",
        }
    error(send(), 429, "busy")
    assert not client.app.state.conversations
    for _ in range(2):
        user = uuid4()
        for _ in range(20):
            voice._guard(user, "speak")
    with pytest.raises(voice.HTTPException) as exc:
        voice._guard(uuid4(), "speak")
    assert exc.value.status_code == 429


@pytest.mark.parametrize("bound", ["_MAX_ENTRIES", "_MAX_CACHE_BYTES"])
def test_cache_evicts_least_recently_used(bound, calls, monkeypatch):
    monkeypatch.setattr(tts, bound, 2 if bound == "_MAX_ENTRIES" else 2 * len(WAV))
    for text in ["a", "b", "a", "c", "a", "b"]:
        assert asyncio.run(tts.speak(text, "en")) == (WAV, "audio/wav")
    assert [kwargs["json"]["text"] for _, kwargs in calls] == ["a", "b", "c", "b"]


@pytest.mark.parametrize("offset", range(1, 8))
def test_cut_preserves_whole_numbers(offset):
    prefix = "x" * (399 - offset)
    assert voice.spoken([message(prefix + " 1,250.75 more")]) == (prefix, False)


def test_one_account_gets_half_of_the_daily_wake_checks(monkeypatch):
    monkeypatch.setenv("TWIGGY_WAKE_GLOBAL_PER_DAY", "4")
    voice.reset()
    greedy, other = uuid4(), uuid4()
    for _ in range(2):
        voice._guard(greedy, "wake")
    with pytest.raises(HTTPException) as refused:
        voice._guard(greedy, "wake")
    assert int(refused.value.headers["Retry-After"]) > 86000
    for _ in range(2):
        voice._guard(other, "wake")
    with pytest.raises(HTTPException):
        voice._guard(uuid4(), "wake")
    voice.reset()


def test_an_order_by_voice_from_start_to_end(client, account, calls):
    token, chat = account

    def hear(text, **body):
        return say(client, token, chat, text, input="voice", **body)

    shown = hear("add D0001")
    body = {"chat_id": chat, "turn_id": shown["id"]}
    read = client.post(URL, json=body, headers=auth(token)).json()
    assert str(shown["preview"]["cart"]["total"]) in read["text"]
    assert read["text"].endswith("Say yes to confirm or no to keep editing.")
    handle = shown["preview"]["preview_id"]
    assert "order" in hear("Yes.", preview_id=handle, read_turn_id=shown["id"])
    assert len(client.get("/api/orders", headers=auth(token)).json()) == 1
