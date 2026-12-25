import asyncio
import base64
import json
import logging
import os
from collections import Counter

import httpx

from app.services import match
from app.services.catalogue import dishes

_DEADLINE = 12.0
_SARVAM_TIMEOUT = 7.0
_SARVAM = {
    code: f"{code}-IN"
    for code in [
        "en",
        "hi",
        "bn",
        "mr",
        "te",
        "ta",
        "gu",
        "ur",
        "kn",
        "or",
        "ml",
        "pa",
        "as",
        "ne",
    ]
}
_SARVAM["or"] = "od-IN"
_GEMINI = {
    tag[:2]: tag
    for tag in [
        "en-IN",
        "hi-IN",
        "bn-IN",
        "mr-IN",
        "te-IN",
        "gu-IN",
        "kn-IN",
        "or-IN",
        "ml-IN",
        "pa-IN",
        "as-IN",
        "ne-NP",
        "es-ES",
        "fr-FR",
        "ar-EG",
        "de-DE",
        "pt-BR",
        "ja-JP",
    ]
}
LANGUAGES = {"auto", *_SARVAM, *_GEMINI}


def _vocabulary() -> list[str]:
    counts = Counter(match.base(d["name"]) for d in dishes.values())
    names = sorted(match.NAMES, key=lambda name: (-counts[name], name))
    return [name.title() for name in names[:200]]


_TERMS = _vocabulary()
_KEYTERMS = json.dumps([term for term in _TERMS if len(term) <= 64][:50])


class SpeechError(Exception):
    pass


def providers(language: str) -> dict[str, str]:
    available = {}
    for name, codes in (("sarvam", _SARVAM), ("gemini", _GEMINI)):
        if language == "auto" or language in codes:
            key = os.getenv(f"{name.upper()}_API_KEY", "").strip()
            if key:
                available[name] = key
    if not available:
        raise SpeechError("not_configured")
    return available


async def _sarvam(
    client: httpx.AsyncClient, key: str, audio: bytes, mime: str, language: str
):
    return await client.post(
        "https://api.sarvam.ai/speech-to-text",
        headers={"api-subscription-key": key},
        files={"file": (f"clip.{mime.split('/')[1]}", audio, mime)},
        data={
            "model": "saaras:v4",
            "mode": "transcribe",
            "language_code": _SARVAM.get(language, "unknown"),
            "keyterms": _KEYTERMS,
        },
    )


async def _gemini(
    client: httpx.AsyncClient, key: str, audio: bytes, mime: str, language: str
):
    config = {"custom_vocabulary": _TERMS}
    if language != "auto":
        config["language_codes"] = [_GEMINI[language]]
    return await client.post(
        "https://generativelanguage.googleapis.com/v1beta/interactions",
        headers={"x-goog-api-key": key},
        json={
            "model": "gemini-transcribe-1",
            "store": False,
            "input": [
                {
                    "type": "audio",
                    "data": base64.b64encode(audio).decode("ascii"),
                    "mime_type": "audio/m4a" if mime == "audio/mp4" else mime,
                }
            ],
            "generation_config": {"transcription_config": config},
        },
    )


def _read_gemini(body: dict) -> tuple[str, str]:
    parts = []
    lengths: Counter[str] = Counter()
    for step in body["steps"]:
        for part in step.get("content", []):
            if part.get("type") != "text":
                continue
            parts.append(part["text"].strip())
            for annotation in part.get("annotations", []):
                code = (annotation.get("language_code") or "").split("-")[0]
                if code:
                    start = annotation.get("start_index", annotation.get("start", 0))
                    end = annotation.get(
                        "end_index", annotation.get("end", len(part["text"]))
                    )
                    lengths[code] += max(0, end - start)
    code = lengths.most_common(1)[0][0] if lengths else ""
    return " ".join(parts), code if code in LANGUAGES and code != "auto" else ""


async def transcribe(
    audio: bytes,
    mime: str,
    language: str,
    available: dict[str, str],
    *,
    deadline: float | None = None,
) -> dict:
    loop = asyncio.get_running_loop()
    if deadline is None:
        deadline = loop.time() + _DEADLINE
    fallback = None
    busy = True
    blank = False
    auto = language == "auto"
    async with httpx.AsyncClient(timeout=_DEADLINE, follow_redirects=False) as client:
        for name, key in available.items():
            sarvam = name == "sarvam"
            ask = _sarvam if sarvam else _gemini
            until = deadline
            if sarvam and "gemini" in available:
                until = min(deadline, loop.time() + _SARVAM_TIMEOUT)
            try:
                async with asyncio.timeout_at(until):
                    response = await ask(client, key, audio, mime, language)
                if response.status_code != 200:
                    reason = f"http_{response.status_code}"
                else:
                    body = response.json()
                    if sarvam:
                        text = body["transcript"]
                        code = next(
                            (
                                c
                                for c, tag in _SARVAM.items()
                                if tag == body.get("language_code")
                            ),
                            "",
                        )
                    else:
                        text, code = _read_gemini(body)
                    text = text.strip()
                    if len(text) > 1000:
                        # Cutting it could remove an allergy at the end.
                        raise SpeechError("too_long")
                    if not text:
                        # Blank can also mean a language this service doesn't know.
                        if not (sarvam and auto and "gemini" in available):
                            raise SpeechError("too_quiet")
                        blank = True
                        logging.getLogger(__name__).warning("%s=blank", name)
                        continue
                    result = {
                        "text": text,
                        "language": code or ("" if auto else language),
                        "detected": auto,
                        "provider": name,
                    }
                    if (
                        not sarvam
                        or not auto
                        or (body.get("language_probability") or 0) >= 0.5
                    ):
                        return result
                    fallback = result
                    reason = "low_confidence"
            except (TimeoutError, httpx.TimeoutException):
                reason = "timeout"
            except httpx.HTTPError:
                reason = "network"
            except (ValueError, KeyError, TypeError, AttributeError):
                reason = "invalid"
            logging.getLogger(__name__).warning("%s=%s", name, reason)
            if reason != "http_429" and not (sarvam and reason == "http_402"):
                busy = False
    if fallback:
        return fallback
    if blank:
        raise SpeechError("too_quiet")
    raise SpeechError("busy" if busy else "failed")
