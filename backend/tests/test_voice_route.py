import asyncio
import io
import wave

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import JSON, MetaData, create_engine
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.pool import StaticPool
from test_auth import ACCOUNT, SIGNUP, auth

from app.database.models import Basket, Login, User
from app.main import create_app

URL = "/api/voice/transcribe"
WEBM = b"\x1a\x45\xdf\xa3"
OGG = b"OggS" + bytes(10)
WEB = {"X-Twiggy-Client": "web", "Content-Type": "audio/webm;codecs=opus"}


@pytest.fixture
def api(monkeypatch):
    # Exercise real signup, login and identity without a PostgreSQL server.
    engine = create_engine(
        "sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False}
    )
    schema = MetaData()
    for model in (User, Login, Basket):
        table = model.__table__.to_metadata(schema)
        for column in table.columns:
            if isinstance(column.type, JSONB):
                column.type = JSON()
    schema.create_all(engine)
    monkeypatch.delenv("TWIGGY_PUBLIC_ORIGIN", raising=False)
    monkeypatch.delenv("TWIGGY_VOICE_PER_USER_PER_MINUTE", raising=False)
    monkeypatch.delenv("TWIGGY_VOICE_GLOBAL_PER_MINUTE", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("SARVAM_API_KEY", "placeholder")
    calls = []

    async def post(self, url, **kwargs):
        calls.append(url)
        return httpx.Response(
            200, json={"transcript": "  dosa ", "language_code": "ta-IN"}
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    client = TestClient(create_app(engine), base_url="https://testserver")
    client.post(
        "/api/auth/signup", json=SIGNUP, headers={"X-Twiggy-Client": "web"}
    ).raise_for_status()
    yield client, calls
    client.close()
    engine.dispose()


def error(response, status, code):
    assert response.status_code == status
    detail = response.json()["detail"]
    assert detail["code"] == code and detail["message"]
    if status == 429:
        assert 1 <= int(response.headers["Retry-After"]) <= 60
    return detail["message"]


def wav(seconds):
    data = io.BytesIO()
    with wave.open(data, "wb") as writer:
        writer.setparams((1, 1, 8000, 0, "NONE", ""))
        writer.writeframes(bytes(seconds * 8000))
    return data.getvalue()


def test_validation_precedes_providers_and_limit(api, monkeypatch):
    client, calls = api
    monkeypatch.setenv("TWIGGY_VOICE_PER_USER_PER_MINUTE", "1")
    assert client.post(URL).status_code == 401  # Cookie alone is insufficient.
    assert client.post(URL, headers=auth("invalid")).status_code == 401
    oversized = {**WEB, "Content-Length": "1000001"}
    error(
        client.post(URL, headers={**oversized, "Content-Type": "text/plain"}),
        415,
        "failed",
    )
    error(client.post(URL, headers=oversized, content=b"x"), 413, "too_long")
    error(client.post(URL, headers=WEB), 422, "too_quiet")
    error(client.post(URL + "?language=xx", headers=WEB, content=WEBM), 422, "failed")
    audio = {**WEB, "Content-Type": "audio/wav"}
    error(client.post(URL, headers=audio, content=b"broken"), 502, "failed")
    error(client.post(URL, headers=audio, content=wav(31)), 413, "too_long")
    assert not calls
    result = client.post(URL + "?language=auto", headers=audio, content=wav(30))
    assert result.status_code == 200
    assert result.json() == {
        "text": "dosa",
        "language": "ta",
        "detected": True,
        "provider": "sarvam",
    }
    assert len(calls) == 1


def test_stream_stops_on_first_excess_byte(api):
    client, calls = api

    async def chunks():
        yield bytes(500_000)
        yield bytes(500_000)
        yield b"x"
        pytest.fail("read beyond the limit")

    async def send():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=client.app),
            base_url="https://testserver",
            cookies=dict(client.cookies),
        ) as sender:
            return await sender.request("POST", URL, headers=WEB, content=chunks())

    result = asyncio.run(send())
    assert "content-length" not in result.request.headers
    error(result, 413, "too_long")
    assert not calls


def test_second_login_and_global_limit(api, monkeypatch):
    client, calls = api
    assert (
        client.post(URL, headers=WEB, content=WEBM.ljust(1_000_000)).status_code == 200
    )
    monkeypatch.setenv("TWIGGY_VOICE_PER_USER_PER_MINUTE", "1")
    monkeypatch.setenv("TWIGGY_VOICE_GLOBAL_PER_MINUTE", "2")
    token = client.post("/api/auth/login", json=ACCOUNT).json()["token"]

    def send(token):
        return client.post(
            URL, headers={**auth(token), "Content-Type": "audio/ogg"}, content=OGG
        )

    error(send(token), 429, "busy")

    def another_user(name):
        body = {**SIGNUP, "email": f"{name}@example.com"}
        return client.post("/api/auth/signup", json=body).json()["token"]

    assert send(another_user("second")).status_code == 200
    error(send(another_user("third")), 429, "busy")
    assert len(calls) == 2


def test_configuration_and_provider_errors(api, monkeypatch):
    client, calls = api
    monkeypatch.setenv("TWIGGY_VOICE_PER_USER_PER_MINUTE", "2")

    def send():
        return client.post(URL + "?language=ta", headers=WEB, content=WEBM)

    monkeypatch.delenv("SARVAM_API_KEY")
    error(send(), 503, "not_configured")
    assert not calls
    monkeypatch.setenv("SARVAM_API_KEY", "placeholder")

    async def post(self, url, **kwargs):
        return httpx.Response(status)

    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    for status, expected, code in [(402, 429, "busy"), (500, 502, "failed")]:
        message = error(send(), expected, code)
        assert "Tamil" in message and "typ" in message.lower()


def cluster(milliseconds):
    return b"\x1f\x43\xb6\x75\x01\xff\xff\xff\xff\xff\xff\xff\xe7\x83" + (
        milliseconds.to_bytes(3, "big")
    )


def mp4(seconds, *, fragment=False):
    rate = (48_000).to_bytes(4, "big")
    time = (seconds * 48_000).to_bytes(4, "big")
    head = b"\0\0\0\x18ftypisom" + b"mdhd" + bytes(12) + rate
    if fragment:
        return head + bytes(4) + b"tfdt" + bytes(4) + time
    return head + time


@pytest.mark.parametrize(
    ("mime", "clip"),
    [
        ("audio/webm", lambda s: WEBM + cluster(0) + cluster(s * 1000)),
        ("audio/ogg", lambda s: b"OggS\0\0" + (s * 48_000).to_bytes(8, "little")),
        ("audio/mp4", mp4),
        ("audio/mp4", lambda s: mp4(s, fragment=True)),
        ("audio/wav", wav),
    ],
)
def test_thirty_seconds_is_the_limit_in_every_format(api, mime, clip):
    client, calls = api
    headers = {**WEB, "Content-Type": mime}
    assert client.post(URL, headers=headers, content=clip(29)).status_code == 200
    error(client.post(URL, headers=headers, content=clip(90)), 413, "too_long")
    assert len(calls) == 1


def test_a_long_recording_cannot_pose_as_another_type(api):
    client, calls = api
    error(client.post(URL, headers=WEB, content=wav(90)), 502, "failed")
    assert not calls


def test_free_test_accounts_cannot_use_paid_speech(api):
    client, calls = api
    token = client.post("/api/eval/token", json=SIGNUP["profile"]).json()["token"]
    headers = {**auth(token), "Content-Type": "audio/webm"}
    error(client.post(URL, headers=headers, content=WEBM), 403, "failed")
    assert not calls


def test_wake_duration_and_shared_site_limit(api, monkeypatch):
    client, calls = api
    monkeypatch.setenv("TWIGGY_VOICE_GLOBAL_PER_MINUTE", "3")
    monkeypatch.setenv("TWIGGY_VOICE_PER_USER_PER_MINUTE", "1")

    def send(ms, purpose="wake"):
        clip = b"OggS\0\0" + (ms * 48).to_bytes(8, "little")
        return client.post(
            URL + "?purpose=" + purpose,
            headers={**WEB, "Content-Type": "audio/ogg"},
            content=clip,
        )

    assert send(500, "unknown").status_code == 422
    error(send(399), 422, "too_quiet")
    error(send(3501), 413, "too_long")
    assert send(400).status_code == send(3500).status_code == 200
    assert send(200, "dictation").status_code == 200
    error(send(500), 429, "busy")
    assert len(calls) == 3


def test_wake_rolling_limits(api, monkeypatch):
    from app.api import voice

    client, calls = api
    now = 0
    monkeypatch.setattr(voice, "monotonic", lambda: now)
    monkeypatch.setenv("TWIGGY_WAKE_GLOBAL_PER_DAY", "26")

    def send():
        return client.post(
            URL + "?purpose=wake", headers=WEB, content=WEBM + cluster(500)
        )

    for _ in range(12):
        assert send().status_code == 200
    error(send(), 429, "busy")
    now = 60
    assert send().status_code == 200
    response = send()  # Half of the day's checks are used.
    assert response.status_code == 429 and response.json()["detail"]["code"] == "busy"
    assert int(response.headers["Retry-After"]) == 86400 - 60
    now = 86400
    assert send().status_code == 200
    client.post(
        "/api/auth/signup",
        json={**SIGNUP, "email": "wake@example.com"},
        headers={"X-Twiggy-Client": "web"},
    ).raise_for_status()
    assert send().status_code == 200
    assert len(calls) == 15
