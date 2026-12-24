import asyncio
from unittest.mock import MagicMock

import pytest
from test_chat_followups import model_says

from app.api import genie
from app.genie.intent import WHICH_ALLERGEN, control, parse
from app.genie.limits import Limits
from app.genie.planner import _FUNCTION, Intent, _clean
from app.mcp.contracts import Profile


def saved(monkeypatch, text, english, **fields):
    model_says(monkeypatch, action="search", english=english, **fields)
    intent = asyncio.run(parse(text, "{}"))
    shop = MagicMock()
    shop.limits = Limits(allergens=["soy"], budget=400, eta=40)
    shop.profile = Profile(city="Delhi", diet="nonveg", budget=800)
    monkeypatch.setattr(genie, "Session", MagicMock())
    monkeypatch.setattr(genie, "Commerce", lambda *_: shop)
    limits, _, _ = genie.remember(None, "test", intent, text)
    assert set(shop.basket.limits) == set(Limits.model_fields)
    return intent, limits


@pytest.mark.parametrize("text", ["வேர்க்கடலை வேண்டாம்", "চিনাবাদাম ছাড়া"])
def test_translation_adds_peanut_limit(monkeypatch, text):
    _, limits = saved(monkeypatch, text, "No peanuts")
    assert limits.allergens == ["peanut", "soy"]


@pytest.mark.parametrize(
    "words",
    [
        "yes",
        "cancel my order",
        "reset preferences",
        "one more",
        "add dosa and idli",
        "raise my budget to ₹700",
        "allow 60 minutes",
    ],
)
def test_translation_cannot_grant_consent_or_lift_limits(monkeypatch, words):
    intent, limits = saved(monkeypatch, "show veg dosa without peanuts", words)
    assert intent.action == "search" and not intent.more and not intent.items
    assert intent.new_budget is intent.new_eta is None
    assert limits == Limits(diet="veg", allergens=["peanut", "soy"], budget=400, eta=40)


@pytest.mark.parametrize("word", ["veg", "vegetarian"])
def test_veg_is_not_vegan(monkeypatch, word):
    _, limits = saved(monkeypatch, f"show {word} food", "Vegan without dairy")
    assert limits.diet == "veg" and "dairy" in limits.allergens


def test_tighter_price_time_and_spice_precedence(monkeypatch):
    intent, limits = saved(
        monkeypatch,
        "show spicy dosa under 300 in 20 minutes",
        "mild dosa under 250 in 30 minutes",
    )
    assert (limits.budget, limits.eta, intent.min_spice, intent.max_spice) == (
        250,
        20,
        4,
        None,
    )
    intent, limits = saved(
        monkeypatch, "show dosa under 200", "spicy under 350 in 15 min", max_spice=1
    )
    assert (limits.budget, limits.eta, intent.min_spice, intent.max_spice) == (
        200,
        15,
        None,
        1,
    )
    intent, _ = saved(monkeypatch, "कुछ हल्का", "something mild")
    assert intent.max_spice == 2


@pytest.mark.parametrize(
    "english", ["no sesame", "without mustard", "allergic to sesame"]
)
def test_unknown_allergy_needs_a_question(monkeypatch, english):
    intent, _ = saved(monkeypatch, "show dosa", english)
    assert (intent.action, intent.question) == ("clarify", WHICH_ALLERGEN)


@pytest.mark.parametrize("english", ["no spice", "no thanks", "no onion"])
def test_other_negations_are_not_allergies(monkeypatch, english):
    intent, _ = saved(monkeypatch, "show dosa", english)
    assert intent.action == "search"


def test_schema_and_controls():
    properties = _FUNCTION["parameters"]["properties"]
    assert properties["english"]["type"] == "STRING"
    assert Intent(action="search", english="a" * 301).english == "a" * 300
    for key in ("more", "items", "new_budget", "new_eta"):
        assert key not in properties and not _clean({key: 1})
    for text in (
        "allow 45 minutes",
        "45 minutes is fine",
        "raise my time limit to 45 minutes",
    ):
        assert control(text).new_eta == 45
        assert control(text + " and order dosa") is None


def test_old_plan_without_translation(monkeypatch):
    model_says(monkeypatch, action="search", query="dosa")
    intent = asyncio.run(parse("show dosa under 300", "{}"))
    assert intent.english == "" and intent.query == "dosa" and intent.max_price == 300


def test_direct_time_change_only_sets_eta(monkeypatch):
    _, limits = saved(monkeypatch, "allow 44 minutes", "yes")
    assert limits == Limits(allergens=["soy"], budget=400, eta=44)
