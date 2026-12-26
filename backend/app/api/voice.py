import asyncio
import base64
import re
from collections import deque
from math import ceil
from threading import Lock
from time import monotonic
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.auth import credential, identity
from app.api.public_limits import _positive_int
from app.database.models import ChatTurn
from app.services import chats, speech, tts
from app.services.audio import seconds
from app.services.errors import Unavailable

router = APIRouter(prefix="/api/voice")
MAX_BYTES = 1_000_000
MAX_SECONDS = 30.5
MAX_TRACKED_USERS = 4096
_lock = Lock()
_transcriptions: deque[tuple[float, UUID, str]] = deque()
_replies: deque[tuple[float, UUID, str]] = deque()
_wakes: deque[tuple[float, UUID]] = deque()
_hits: dict[str, dict[UUID, deque[float]]] = {"dictation": {}, "wake": {}, "speak": {}}
_ERRORS = {
    "too_long": (413, "Try a shorter recording of up to 30 seconds and 1 MB."),
    "too_quiet": (422, "Speak a little louder and try again."),
    "busy": (429, "Voice is busy. Try again shortly or type your request."),
    "not_configured": (503, "Voice is unavailable. Please type your request."),
    "failed": (502, "Try recording again or type your request."),
}


def _error(code: str, language: str = "", retry: int = 60) -> HTTPException:
    status, message = _ERRORS[code]
    if language in ("ta", "ur") and code != "too_quiet":
        name = "Tamil" if language == "ta" else "Urdu"
        message = f"Voice for {name} is down for now. Typing still works."
    headers = {"Retry-After": str(retry)} if status == 429 else None
    return HTTPException(status, {"code": code, "message": message}, headers=headers)


def reset() -> None:
    with _lock:
        _transcriptions.clear()
        _replies.clear()
        _wakes.clear()
        for accounts in _hits.values():
            accounts.clear()
    tts.reset()


def _guard(user: UUID, purpose: str = "dictation") -> None:
    window = _replies if purpose == "speak" else _transcriptions
    per_user, total, daily = 20, 60, 0
    try:
        if purpose != "speak":
            total = _positive_int("TWIGGY_VOICE_GLOBAL_PER_MINUTE", 60) or 60
            if purpose == "wake":
                per_user = 12
                daily = _positive_int("TWIGGY_WAKE_GLOBAL_PER_DAY", 300) or 300
            else:
                per_user = _positive_int("TWIGGY_VOICE_PER_USER_PER_MINUTE", 10) or 10
    except HTTPException:
        raise _error("not_configured") from None
    with _lock:
        now = monotonic()
        while window and window[0][0] <= now - 60:
            _, previous, kind = window.popleft()
            history = _hits[kind][previous]
            history.popleft()
            if not history:
                del _hits[kind][previous]
        while _wakes and _wakes[0][0] <= now - 86400:
            _wakes.popleft()
        if daily:
            # One account cannot use up the day for everyone.
            mine = [at for at, owner in _wakes if owner == user]
            if len(_wakes) >= daily or len(mine) >= max(1, daily // 2):
                first = _wakes[0][0] if len(_wakes) >= daily else mine[0]
                raise _error("busy", retry=ceil(first + 86400 - now))
        accounts = _hits[purpose]
        hits = accounts.get(user)
        if len(window) >= total or (not hits and len(accounts) >= MAX_TRACKED_USERS):
            raise _error("busy", retry=ceil(window[0][0] + 60 - now))
        if hits and len(hits) >= per_user:
            raise _error("busy", retry=ceil(hits[0] + 60 - now))
        accounts.setdefault(user, deque()).append(now)
        window.append((now, user, purpose))
        if daily:
            _wakes.append((now, user))


def _authorize(engine, key: str) -> UUID:
    with Session(engine) as db:
        user = identity(db, key)
        if user.email is None:
            # Test tokens are free to create, which would defeat the limit per user.
            message = "Voice needs a signed-in account. Please type instead."
            raise HTTPException(403, {"code": "failed", "message": message})
        return user.id


async def _read(request: Request, wake: bool) -> tuple[bytes, str]:
    mime = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if mime not in {"audio/webm", "audio/mp4", "audio/ogg", "audio/wav"}:
        raise HTTPException(
            415, {"code": "failed", "message": "Use a WebM, MP4, Ogg or WAV recording."}
        )
    try:
        size = int(request.headers.get("content-length", "0"))
    except ValueError:
        raise _error("failed") from None
    if size > MAX_BYTES:
        raise _error("too_long")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise _error("too_long")
        data.extend(chunk)
    if not data:
        raise _error("too_quiet")
    audio = bytes(data)
    try:
        length = seconds(audio, mime)
    except ValueError:
        raise _error("failed") from None
    if wake and length < 0.4:
        raise _error("too_quiet")
    if length > (3.5 if wake else MAX_SECONDS):
        raise _error("too_long")
    return audio, mime


@router.post("/transcribe")
async def transcribe(
    request: Request,
    language: str = "auto",
    purpose: Literal["dictation", "wake"] = "dictation",
):
    deadline = asyncio.get_running_loop().time() + speech._DEADLINE
    try:
        async with asyncio.timeout_at(deadline):
            user = await run_in_threadpool(
                _authorize, request.app.state.engine, credential(request)
            )
            audio, mime = await _read(request, purpose == "wake")
            if language not in speech.LANGUAGES:
                raise HTTPException(
                    422,
                    {
                        "code": "failed",
                        "message": "Choose a supported language or use auto.",
                    },
                )
            available = speech.providers(language)
            _guard(user, purpose)
        return await speech.transcribe(
            audio, mime, language, available, deadline=deadline
        )
    except speech.SpeechError as error:
        raise _error(str(error), language) from None
    except TimeoutError:
        raise _error("failed") from None


class SpeakRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    chat_id: UUID
    turn_id: UUID


def _cut(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    ends = [
        m.end()
        for m in re.finditer(r"\n|[.!?।؟。！？](?=\s|$)", text)
        if m.end() <= limit
    ]
    if ends:
        return text[: ends[-1]].rstrip()
    for number in re.finditer(r"\d+(?:[.,:/\u066b\u066c-]\d+)*", text):
        if number.start() < limit < number.end():
            limit = number.start()
            break
    return text[:limit].rstrip()


def spoken(events: list[dict]) -> tuple[str, bool]:
    text = "".join(e["text"] for e in events if e["type"] == "text").strip()
    if any(e["type"] == "preview" for e in events):
        return _cut(text, 700), bool(text) and len(text) <= 700
    if re.search(r"(?m)^[ \t]*\d+[.)]\s", text):
        text = "\n".join(text.splitlines()[:3])
    return _cut(text, 400), False


def _saved(engine, user: UUID, body: SpeakRequest) -> list[dict]:
    with Session(engine) as db:
        chat = chats._chat(db, user, body.chat_id)
        turn = db.scalar(
            select(ChatTurn).where(
                ChatTurn.chat_id == chat.id, ChatTurn.id == body.turn_id
            )
        )
        if turn is None or turn.status == "running":
            raise Unavailable("This chat does not exist.")
        return turn.events


@router.post("/speak")
async def speak(request: Request, body: SpeakRequest):
    app = request.app.state
    key = credential(request)
    user = await run_in_threadpool(_authorize, app.engine, key)
    events = await run_in_threadpool(_saved, app.engine, user, body)
    text, complete = spoken(events)
    language = next(
        (e["language"] for e in reversed(events) if e["type"] == "language"), "en"
    )
    _guard(user, "speak")
    result = await tts.speak(text, language)
    # The preview is live only while its own turn is the newest one in the chat.
    state = app.conversations.get(f"{key} {body.chat_id}")
    if complete and state and state.pending and state.turn == body.turn_id:
        state.read_out = state.pending[0]
    return {
        "text": text,
        "language": language,
        "audio": base64.b64encode(result[0]).decode("ascii") if result else None,
        "mime": "audio/wav",
    }
