import asyncio
import re

import pytest

from app.genie import intent
from app.genie.hinglish import CLARIFY, normalize
from app.genie.intent import NO, YES

CASES = [
    # budget, ETA, diet, spice
    ("300 ke andar", "under 300"),
    ("₹300 ke andar", "under 300"),
    ("300 rupaye tak", "under 300"),
    ("300 rs ke andar jain khana", "under 300 jain food"),
    ("rs. 1,000 tak", "under 1000"),
    ("300 ka budget", "under 300"),
    ("₹300 se zyada nahi", "under 300"),
    ("paneer biryani chahiye 300 ke andar", "i want paneer biryani under 300"),
    ("veg khana 30 min mein chahiye", "i want vegetarian food within 30 min"),
    ("300 ke andar 30 min mein veg", "under 300 within 30 min vegetarian"),
    ("dedh ghante mein", "within 90 min"),
    ("kam teekha veg chahiye 250 rupaye tak", "i want less spicy vegetarian under 250"),
    ("kuch teekha chahiye", "i want something spicy"),
    ("teekha nahi chahiye", "not spicy"),
    ("non veg chahiye", "i want non-veg"),
    ("veg biryani batao", "show vegetarian biryani"),
    ("2 logon ke liye paneer chahiye", "i want paneer for 2"),
    # allergens keep their negation as an explicit restriction
    ("moongfali nahi", "no peanut"),
    ("paneer biryani chahiye moongfali nahi", "i want paneer biryani no peanut"),
    ("bina moongfali ke", "without peanut"),
    ("moongfali se allergy hai", "allergic to peanut"),
    ("pyaz lehsun nahi", "jain"),
    # quantity edits
    ("do kar do", "make it 2"),
    ("paneer ko 3 kar do", "make paneer 3"),
    ("paneer biryani ki quantity teen kar do", "make paneer biryani 3"),
    ("isko do kar do", "make it 2"),
    ("do paneer biryani chahiye", "order 2 paneer biryani"),
    # dish codes
    ("d0001 add karo", "add d0001"),
    ("d0001 do add karo", "add 2 d0001"),
    ("2 d0001 order karo", "add 2 d0001"),
    # controls
    ("cart dikhao", "show my cart"),
    ("mera cart dikhao", "show my cart"),
    ("cart mein kya hai", "show my cart"),
    ("order kahan hai", "where is my order"),
    ("mera order kab aayega", "where is my order"),
    ("order track karo", "track order"),
    ("order kar do", "place order"),
    ("checkout karo", "checkout"),
    ("preview dikhao", "preview order"),
    ("mera usual order karo", "order my usual"),
    ("usual dikhao", "what's my usual"),
    ("kuch bhi", CLARIFY),
    ("bhook lagi hai", CLARIFY),
    # edits
    ("paneer hata do", "remove paneer"),
    ("isko hata do", "remove it"),
    ("cart se paneer hata do", "remove paneer"),
    ("paneer ko milder se swap karo", "swap paneer for milder"),
    ("paneer ki jagah kuch kam teekha do", "swap paneer for milder"),
    # declines, cancellations, confirmations, negations => safe clarify
    ("nahi chahiye", CLARIFY),
    ("rehne do", CLARIFY),
    ("abhi nahi", CLARIFY),
    ("paneer nahi chahiye", CLARIFY),
    ("veg nahi chahiye", CLARIFY),
    ("paneer add mat karo", CLARIFY),
    ("pura order hata do", CLARIFY),
    ("order cancel karo", CLARIFY),
    ("cancel kar do", CLARIFY),
    ("haan ji", CLARIFY),
    ("theek hai", CLARIFY),
    ("confirm karo", CLARIFY),
    ("kar do", CLARIFY),
]

ENGLISH = [
    "hi",
    "show my cart",
    "show me paneer under 300",
    "swap paneer for milder",
    "make it 2",
    "add d0001",
    "get me paneer",
    "i want 2 dosa",
    "no peanuts under 300 within 30 min",
    "cancel my order",
    "where is my order",
    "do you have pizza",
    "i don't want to add that",
]


@pytest.mark.parametrize(("text", "expected"), CASES)
def test_mapping(text, expected):
    assert normalize(text) == expected


@pytest.mark.parametrize("text", ENGLISH)
def test_english_untouched(text):
    assert normalize(text) == text


@pytest.mark.parametrize("text", [case[0] for case in CASES])
def test_idempotent_and_never_affirms_or_cancels(text):
    out = normalize(text)
    assert normalize(out) == out
    assert out not in YES | NO
    assert not re.search(r"\b(yes|haan|confirm|cancel|stop)\b", out)


@pytest.mark.parametrize(
    "text", [case[0] for case in CASES if re.search(r"\b(nahi|nhi|mat)\b", case[0])]
)
def test_negation_is_preserved_or_safe(text):
    out = normalize(text)
    assert out == CLARIFY or re.search(r"\b(no|not|without|jain|under)\b", out)


@pytest.mark.parametrize(
    "text", ["veg nahi chahiye", "non veg nahi chahiye", "paneer nahi"]
)
def test_negated_diet_never_becomes_positive(text):
    assert normalize(text) == CLARIFY


def test_mixed_negations_are_clarified():
    assert normalize("paneer nahi, chicken chahiye") == CLARIFY


def test_empty_and_whitespace():
    assert normalize("") == ""
    assert normalize("  ") == "  "


def test_output_feeds_real_parser(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    parsed = asyncio.run(
        intent.parse(normalize("300 ke andar 30 min mein veg chahiye"), "{}")
    )
    assert parsed.max_price == 300 and parsed.max_eta_minutes == 30
    eta = asyncio.run(intent.parse(normalize("30 min ke andar"), "{}"))
    assert eta.max_price is None and eta.max_eta_minutes == 30


def test_output_matches_control_contract():
    for text, action in [
        ("cart dikhao", "cart"),
        ("order kahan hai", "track"),
        ("order track karo", "track"),
        ("checkout karo", "preview"),
        ("order kar do", "preview"),
        ("mera usual order karo", "usual"),
        ("kuch bhi", "clarify"),
        ("do kar do", "set"),
        ("paneer ko 3 kar do", "set"),
        ("paneer hata do", "remove"),
        ("paneer ko milder se swap karo", "swap"),
        ("d0001 do add karo", "add"),
        ("order cancel karo", "clarify"),
        ("haan ji", "clarify"),
        ("nahi chahiye", "clarify"),
    ]:
        got = intent.control(normalize(text))
        assert got is not None and got.action == action, text
    assert intent.control(normalize("d0001 do add karo")).quantity == 2
    assert intent.control(normalize("paneer ko 3 kar do")).quantity == 3
    assert intent.control(normalize("do kar do")).target == ""
