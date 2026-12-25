import asyncio
import base64
import json
from collections import Counter
from email.parser import BytesParser
from email.policy import default

import httpx
import pytest

from app.services import match, speech
from app.services.catalogue import dishes

SARVAM = "https://api.sarvam.ai/speech-to-text"
GEMINI = "https://generativelanguage.googleapis.com/v1beta/interactions"
CLIP = b"private recording"
WORDS = "private transcript"


def first(code="hi-IN", probability=0.9, text=WORDS):
    return {
        "transcript": text,
        "language_code": code,
        "language_probability": probability,
    }


def second(code="en", text="dosa"):
    part = {
        "type": "text",
        "text": text,
        "annotations": [
            {"language_code": code, "start_index": 0, "end_index": len(text)}
        ],
    }
    return {"steps": [{"content": [part]}]}


@pytest.fixture
def run(monkeypatch):
    monkeypatch.setenv("SARVAM_API_KEY", "placeholder-one")
    monkeypatch.setenv("GEMINI_API_KEY", "placeholder-two")
    sent = []
    client = httpx.AsyncClient

    def send(*responses, language="auto", mime="audio/webm"):
        replies = iter(responses)

        async def reply(request):
            sent.append(request)
            response = next(replies)
            if isinstance(response, Exception):
                raise response
            if response == "hang":
                await asyncio.sleep(60)
            if isinstance(response, int):
                return httpx.Response(response, text=WORDS)
            return httpx.Response(200, json=response)

        def create(**kwargs):
            assert not kwargs.get("follow_redirects")
            return client(transport=httpx.MockTransport(reply), **kwargs)

        monkeypatch.setattr(httpx, "AsyncClient", create)
        return asyncio.run(
            speech.transcribe(CLIP, mime, language, speech.providers(language))
        )

    send.sent = sent
    return send


def vocabulary():
    counts = Counter(match.base(d["name"]) for d in dishes.values())
    return [name.title() for name in sorted(match.NAMES, key=lambda n: (-counts[n], n))]


@pytest.mark.parametrize(
    ("language", "code"), [("or", "od-IN"), ("ne", "ne-IN"), ("auto", "unknown")]
)
def test_sarvam_form(run, language, code):
    result = run(
        first("od-IN" if language == "auto" else code, text="  " + "x" * 1000),
        language=language,
    )
    assert result == {
        "text": "x" * 1000,
        "language": "ne" if language == "ne" else "or",
        "detected": language == "auto",
        "provider": "sarvam",
    }
    (request,) = run.sent
    assert request.method == "POST" and str(request.url) == SARVAM
    assert request.headers["api-subscription-key"] == "placeholder-one"
    body = (
        b"Content-Type: "
        + request.headers["content-type"].encode()
        + b"\r\n\r\n"
        + request.content
    )
    parts = list(BytesParser(policy=default).parsebytes(body).iter_parts())
    fields = {p.get_param("name", header="content-disposition"): p for p in parts}
    assert len(parts) == len(fields) == 5
    file = fields.pop("file")
    assert (
        file.get_filename() == "clip.webm" and file.get_content_type() == "audio/webm"
    )
    assert file.get_payload(decode=True) == CLIP
    data = {key: p.get_content() for key, p in fields.items()}
    assert json.loads(data.pop("keyterms")) == vocabulary()[:50]
    assert data == {"mode": "transcribe", "model": "saaras:v4", "language_code": code}


@pytest.mark.parametrize(
    ("language", "code"),
    [("ne", "ne-NP"), ("or", "or-IN"), ("es", "es-ES"), ("auto", "hi-IN")],
)
def test_gemini_json_and_language_by_length(run, monkeypatch, language, code):
    if language != "es":
        monkeypatch.delenv("SARVAM_API_KEY")
    reply = second(code, "masala")
    reply["steps"].extend(
        [
            {
                "content": [
                    {"type": "thought", "text": "ignore"},
                    *second("en", "a")["steps"][0]["content"],
                ]
            },
            *second("en", "b")["steps"],
        ]
    )
    result = run(reply, language=language, mime="audio/mp4")
    assert result == {
        "text": "masala a b",
        "language": "hi" if language == "auto" else language,
        "detected": language == "auto",
        "provider": "gemini",
    }
    (request,) = run.sent
    assert request.method == "POST" and str(request.url) == GEMINI
    assert request.headers["x-goog-api-key"] == "placeholder-two"
    config = {"custom_vocabulary": vocabulary()[:200]}
    if language != "auto":
        config["language_codes"] = [code]
    assert json.loads(request.content) == {
        "model": "gemini-transcribe-1",
        "store": False,
        "input": [
            {
                "type": "audio",
                "mime_type": "audio/m4a",
                "data": base64.b64encode(CLIP).decode(),
            }
        ],
        "generation_config": {"transcription_config": config},
    }


@pytest.mark.parametrize(
    "response",
    [
        500,
        429,
        402,
        httpx.ReadTimeout(WORDS),
        first(probability=0.49),
        {"transcript": WORDS},
        {},
    ],
)
def test_fallback(run, response):
    assert run(response, second())["provider"] == "gemini"
    assert [str(r.url) for r in run.sent] == [SARVAM, GEMINI]


@pytest.mark.parametrize("code", ["kok-IN", None])
def test_unknown_sarvam_language_and_threshold(run, code):
    assert run(first(code, 0.5))["language"] == ""
    assert len(run.sent) == 1


def test_low_confidence_text_survives_deadline(run, monkeypatch):
    monkeypatch.setattr(speech, "_DEADLINE", 0.1)
    assert run(first(probability=0.1), "hang")["text"] == WORDS
    assert len(run.sent) == 2


def test_stalled_sarvam_leaves_time_for_gemini(run, monkeypatch):
    monkeypatch.setattr(speech, "_SARVAM_TIMEOUT", 0.1)
    assert run("hang", second())["provider"] == "gemini"


def test_a_picked_language_is_named_when_the_service_does_not(run):
    assert run(500, second(""), language="bn")["language"] == "bn"
    assert run(500, second(""))["language"] == ""


def test_a_transcript_is_never_cut_short(run):
    # The end of a long message may hold the allergy.
    with pytest.raises(speech.SpeechError, match="too_long"):
        run(first(text="show dosa " * 100 + "I am allergic to peanuts"))


def test_blank_on_auto_may_be_a_language_sarvam_does_not_know(run):
    heard = run(first(text=""), second("es", "quiero dosa"))
    assert (heard["text"], heard["language"]) == ("quiero dosa", "es")
    with pytest.raises(speech.SpeechError, match="too_quiet"):
        run(first(text=""), language="hi")


@pytest.mark.parametrize("language", ["ta", "ur"])
def test_sarvam_only(run, language, monkeypatch):
    with pytest.raises(speech.SpeechError, match="failed"):
        run(500, language=language)
    assert [str(r.url) for r in run.sent] == [SARVAM]
    monkeypatch.delenv("SARVAM_API_KEY")
    with pytest.raises(speech.SpeechError, match="not_configured"):
        run(language=language)


@pytest.mark.parametrize(
    ("responses", "error"),
    [
        ([429, 429], "busy"),
        ([402, 429], "busy"),
        ([500, 429], "failed"),
        ([429, 402], "failed"),
        ([first(text="  "), second(text="")], "too_quiet"),
        ([first(text="  "), 500], "too_quiet"),
        ([500, second(text=" ")], "too_quiet"),
        ([500, {}], "failed"),
        ([500, {"steps": []}], "too_quiet"),
    ],
)
def test_errors_and_private_logs(run, caplog, responses, error):
    with pytest.raises(speech.SpeechError, match=error):
        run(*responses)
    assert len(run.sent) == len(responses)
    if isinstance(responses[0], int):
        assert f"sarvam=http_{responses[0]}" in caplog.text
    for private in (
        WORDS,
        CLIP.decode(),
        base64.b64encode(CLIP).decode(),
        "placeholder-one",
        "placeholder-two",
    ):
        assert private not in caplog.text
