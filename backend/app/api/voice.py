import asyncio
import io
import wave
from collections import deque
from math import ceil
from threading import Lock
from time import monotonic
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.api.auth import credential, identity
from app.api.public_limits import _positive_int
from app.services import speech

router = APIRouter(prefix="/api/voice")
MAX_BYTES = 1_000_000
MAX_TRACKED_USERS = 4096
_lock = Lock()
_window: deque[tuple[float, UUID]] = deque()
_hits: dict[UUID, deque[float]] = {}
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
        _window.clear()
        _hits.clear()


def _guard(user: UUID) -> None:
    try:
        per_user = _positive_int("TWIGGY_VOICE_PER_USER_PER_MINUTE", 10) or 10
        total = _positive_int("TWIGGY_VOICE_GLOBAL_PER_MINUTE", 60) or 60
    except HTTPException:
        raise _error("not_configured") from None
    with _lock:
        now = monotonic()
        while _window and _window[0][0] <= now - 60:
            _, previous = _window.popleft()
            _hits[previous].popleft()
            if not _hits[previous]:
                del _hits[previous]
        hits = _hits.get(user)
        if len(_window) >= total or (not hits and len(_hits) >= MAX_TRACKED_USERS):
            raise _error("busy", retry=ceil(_window[0][0] + 60 - now))
        if hits and len(hits) >= per_user:
            raise _error("busy", retry=ceil(hits[0] + 60 - now))
        _hits.setdefault(user, deque()).append(now)
        _window.append((now, user))


def _authorize(engine, key: str) -> UUID:
    with Session(engine) as db:
        return identity(db, key).id


def _check_wav(audio: bytes) -> None:
    try:
        with wave.open(io.BytesIO(audio)) as clip:
            frames = clip.getnframes()
            if not clip.getframerate():
                raise _error("failed")
            if frames > 30 * clip.getframerate():
                raise _error("too_long")
            if (
                len(clip.readframes(frames))
                != frames * clip.getnchannels() * clip.getsampwidth()
            ):
                raise _error("failed")
    except (wave.Error, EOFError, RuntimeError):
        raise _error("failed") from None


async def _read(request: Request) -> tuple[bytes, str]:
    mime = request.headers.get("content-type", "").partition(";")[0].strip().lower()
    if mime not in {"audio/webm", "audio/mp4", "audio/ogg", "audio/wav"}:
        raise HTTPException(
            415, {"code": "failed", "message": "Use a WebM, MP4, Ogg or WAV recording."}
        )
    try:
        length = int(request.headers.get("content-length", "0"))
    except ValueError:
        raise _error("failed") from None
    if length > MAX_BYTES:
        raise _error("too_long")
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > MAX_BYTES:
            raise _error("too_long")
        data.extend(chunk)
    if not data:
        raise _error("too_quiet")
    audio = bytes(data)
    if mime == "audio/wav":
        _check_wav(audio)
    return audio, mime


@router.post("/transcribe")
async def transcribe(request: Request, language: str = "auto"):
    deadline = asyncio.get_running_loop().time() + speech._DEADLINE
    try:
        async with asyncio.timeout_at(deadline):
            user = await run_in_threadpool(
                _authorize, request.app.state.engine, credential(request)
            )
            audio, mime = await _read(request)
            if language not in speech.LANGUAGES:
                raise HTTPException(
                    422,
                    {
                        "code": "failed",
                        "message": "Choose a supported language or use auto.",
                    },
                )
            available = speech.providers(language)
            _guard(user)
        return await speech.transcribe(
            audio, mime, language, available, deadline=deadline
        )
    except speech.SpeechError as error:
        raise _error(str(error), language) from None
    except TimeoutError:
        raise _error("failed") from None
