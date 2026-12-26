import asyncio
import base64
import logging
import os
from collections import OrderedDict
from hashlib import sha256
from threading import Lock

import httpx

_SARVAM = {"bn", "en", "gu", "hi", "kn", "ml", "mr", "or", "pa", "ta", "te"}
_MAX_AUDIO = 3_000_000
_MAX_ENTRIES = 32
_MAX_CACHE_BYTES = 12_000_000
_cache: OrderedDict[bytes, bytes] = OrderedDict()
_lock = Lock()


def reset() -> None:
    with _lock:
        _cache.clear()


async def _sarvam(client: httpx.AsyncClient, key: str, text: str, language: str):
    return await client.post(
        "https://api.sarvam.ai/text-to-speech",
        headers={"api-subscription-key": key},
        json={
            "text": text,
            "language_code": "od-IN" if language == "or" else f"{language}-IN",
            "model": "bulbul:v3",
            "speaker": "shubh",
        },
    )


async def _gemini(client: httpx.AsyncClient, key: str, text: str, language: str):
    return await client.post(
        "https://generativelanguage.googleapis.com/v1beta/interactions",
        headers={"x-goog-api-key": key},
        json={
            "model": "gemini-3.8-flash-lite-tts",
            "store": False,
            "input": [
                {"type": "user_input", "content": [{"type": "text", "text": text}]}
            ],
            "response_format": {"type": "audio"},
            "generation_config": {"speech_config": [{"voice": "Kore"}]},
        },
    )


def _audio(body: dict, service: str) -> bytes:
    if service == "sarvam":
        data = body["audios"][0]
    else:
        data = next(
            (
                part["data"]
                for step in body["steps"]
                if step.get("type") == "model_output"
                for part in step["content"]
                if part.get("type") == "audio"
            ),
            None,
        )
    if not isinstance(data, str) or len(data) > 4_000_000:
        raise ValueError
    audio = base64.b64decode(data, validate=True)
    if (
        len(audio) > _MAX_AUDIO
        or not audio.startswith(b"RIFF")
        or audio[8:12] != b"WAVE"
    ):
        raise ValueError
    return audio


async def speak(
    text: str, language: str, *, deadline: float | None = None
) -> tuple[bytes, str] | None:
    if not text.strip():
        return None
    digest = sha256(f"{language}\0{text}".encode()).digest()
    with _lock:
        if digest in _cache:
            _cache.move_to_end(digest)
            return _cache[digest], "audio/wav"

    sarvam = os.getenv("SARVAM_API_KEY", "").strip() if language in _SARVAM else ""
    gemini = os.getenv("GEMINI_API_KEY", "").strip()
    if not sarvam and not gemini:
        return None
    loop = asyncio.get_running_loop()
    start = loop.time()
    end = min(start + 8, deadline) if deadline is not None else start + 8
    async with httpx.AsyncClient(timeout=8, follow_redirects=False) as client:
        for name, key, ask in (
            ("sarvam", sarvam, _sarvam),
            ("gemini", gemini, _gemini),
        ):
            if not key or loop.time() >= end:
                continue
            until = min(end, start + 5) if name == "sarvam" and gemini else end
            try:
                async with asyncio.timeout_at(until):
                    response = await ask(client, key, text, language)
                    if response.status_code == 200:
                        audio = _audio(response.json(), name)
                        with _lock:
                            _cache[digest] = audio
                            _cache.move_to_end(digest)
                            while (
                                len(_cache) > _MAX_ENTRIES
                                or sum(map(len, _cache.values())) > _MAX_CACHE_BYTES
                            ):
                                _cache.popitem(last=False)
                        return audio, "audio/wav"
                    reason = f"http_{response.status_code}"
            except (TimeoutError, httpx.TimeoutException):
                reason = "timeout"
            except httpx.HTTPError:
                reason = "network"
            except (ValueError, KeyError, TypeError, AttributeError, IndexError):
                reason = "invalid"
            logging.getLogger(__name__).warning("tts %s=%s", name, reason)
    return None
