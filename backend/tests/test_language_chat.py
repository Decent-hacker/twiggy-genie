"""One chat turn in another language. The shop and the model are stand-ins."""

import asyncio

import pytest

from app.genie import agent as module
from app.genie.agent import Agent, Conversation
from app.genie.language import CODES, REPLIES
from app.genie.limits import Limits
from app.genie.planner import Intent
from app.genie.words import WORDS
from app.mcp.contracts import Profile
from app.services.catalogue import allowed, dishes, restaurants
from app.services.checkout import Session

OTHERS = [code for code in CODES if code != "en"]
PROFILE = Profile(city="Bengaluru", diet="nonveg", budget=1500, allergens=[])
DISH = next(
    key
    for key, d in dishes.items()
    if restaurants[d["restaurant_id"]]["is_open"]
    and restaurants[d["restaurant_id"]]["city"] == PROFILE.city
    and allowed(PROFILE, d)
    and d["price"] < 400
)
# A request with no yes, no, allergy or diet in it.
HELLO = {
    "ta": "தோசை காட்டுங்கள்",
    "bn": "আমার জন্য ডোসা দেখান",
    "te": "దోశ చూపించండి",
    "ja": "ドーサを見せてください",
    "ur": "مجھے ڈوسا دکھائیں",
    "ar": "أرني دوسا من فضلك",
    "de": "Zeig mir Dosa bitte",
    "es": "Quiero dosa por favor",
}


class Shop:
    """Enough of the real shop to see which tools a turn used."""

    def __init__(self, intent=None):
        self.intent = intent
        self.state = Conversation()
        self.tools, self.events, self.saved = [], [], []
        self.cart = Session(PROFILE).cart({DISH: 1}).model_dump()
        self.heard = []

    async def call(self, name, **_):
        self.tools.append(name)
        if name == "preview_order":
            return {**self.cart, "confirmation_id": "c1", "expires_in_seconds": 300}
        if name == "place_order":
            return {**self.cart, "order_id": "o1", "status": "PLACED"}
        assert name == "view_cart", name
        return self.cart

    async def save(self, intent, text):
        limits = Limits()
        limits.tighten(text, intent.allergens, intent.diet, None, None)
        self.saved.append(limits)
        return limits, limits.apply(PROFILE), PROFILE.budget

    async def recall(self, _):
        return None

    async def parse(self, text, context):
        self.heard.append(text)
        return self.intent.model_copy(deep=True)

    def say(self, text, *, preview=True, hint=None):
        handle = self.state.pending[0] if self.state.pending and preview else None
        agent = Agent(
            self.state,
            self.call,
            lambda **event: self.events.append(event),
            self.save,
            self.recall,
        )
        return asyncio.run(agent.turn(text, handle, hint))


@pytest.fixture
def shop(monkeypatch):
    def make(**fields):
        made = Shop(Intent(**{"mode": "gemini", "action": "preview", **fields}))
        monkeypatch.setattr(module, "parse", made.parse)
        return made

    return make


@pytest.mark.parametrize("code", OTHERS)
def test_a_yes_in_the_language_of_the_chat_places_the_shown_order(shop, code):
    chat = shop()
    asked = chat.say("preview order", hint=code)
    yes = WORDS[code]["yes"][0]
    assert f"“{yes}”" in asked and str(chat.cart["total"]) in asked
    assert {"type": "language", "language": code} in chat.events
    placed = chat.say(yes, hint=code)
    assert chat.tools.count("place_order") == 1
    assert placed == REPLIES[code]["order_placed"].format(total=chat.cart["total"])


@pytest.mark.parametrize("code", OTHERS)
def test_a_yes_without_a_preview_never_orders(shop, code):
    chat = shop()
    chat.say(WORDS[code]["yes"][0], hint=code)
    chat.say("preview order", hint=code)
    chat.say(WORDS[code]["yes"][0], hint=code, preview=False)
    assert "place_order" not in chat.tools


@pytest.mark.parametrize("code", OTHERS)
def test_a_no_never_orders_and_the_old_preview_is_gone(shop, code):
    chat = shop()
    chat.say("preview order", hint=code)
    assert chat.say(WORDS[code]["no"][0], hint=code) == REPLIES[code]["not_placed"]
    chat.say(WORDS[code]["yes"][0], hint=code)
    assert "place_order" not in chat.tools


@pytest.mark.parametrize("word", ["ja", "oui", "sim", "sí", "ஆம் 2 தோசை", "はい?"])
def test_a_yes_from_another_language_or_a_longer_one_never_orders(shop, word):
    chat = shop()
    chat.say("preview order")
    chat.say(word)
    assert "place_order" not in chat.tools


@pytest.mark.parametrize(
    ("word", "code"), [("أجّل", "ar"), ("¿Sí", "es"), ("ええ", "ja")]
)
def test_postpone_a_question_and_um_never_order(shop, word, code):
    chat = shop()
    chat.say("preview order", hint=code)
    chat.say(word, hint=code)
    assert "place_order" not in chat.tools


@pytest.mark.parametrize(("word", "code"), [("ja", "de"), ("ஆம்", "ta")])
def test_a_yes_in_a_new_language_shows_the_order_again_first(shop, word, code):
    chat = shop()
    chat.say("preview order")
    again = chat.say(word, hint=code)
    assert "place_order" not in chat.tools
    assert f"“{WORDS[code]['yes'][0]}”" in again
    chat.say(word, hint=code)
    assert chat.tools.count("place_order") == 1


def test_an_allergy_beside_a_question_is_saved_before_the_answer(shop):
    chat = shop(action="track", english="how long will it take")
    reply = chat.say("Tengo alergia al maní, ¿cuánto tarda?")
    assert "peanut" in chat.saved[0].allergens
    assert str(chat.cart["eta_minutes"]) in reply


def test_a_yes_that_only_the_translation_contains_never_orders(shop):
    chat = shop(action="preview", english="yes")
    chat.say("preview order")
    chat.say("சரி போடு")
    assert "place_order" not in chat.tools


@pytest.mark.parametrize("code", HELLO)
@pytest.mark.parametrize("mode", ["local", "fallback"])
def test_genie_does_not_guess_when_the_planner_is_down(shop, code, mode):
    chat = shop(mode=mode, action="search", query="dosa")
    assert chat.say(HELLO[code]) == REPLIES[code]["try_again"]
    assert chat.tools == ["view_cart"] and not chat.saved


@pytest.mark.parametrize("code", OTHERS)
def test_an_allergy_is_kept_when_the_planner_is_down(shop, code):
    words = WORDS[code]
    if code == "hi":  # The local rules read Hindi, so this is a normal turn.
        chat = shop(mode="fallback", action="clarify")
        chat.say("मुझे मूंगफली से एलर्जी है")
        assert "peanut" in chat.saved[0].allergens
        return
    allergy = words["allergy"][0]
    chat = shop(mode="fallback", action="clarify")
    reply = chat.say(f"{words['peanut'][0].strip()} {allergy}", hint=code)
    assert "peanut" in chat.saved[0].allergens
    assert REPLIES[code]["try_again"] in reply
    assert REPLIES[code]["edit_rules_kept"] in reply
    assert chat.tools == ["view_cart"]
    chat = shop(mode="fallback", action="clarify")
    assert chat.say(allergy, hint=code) == REPLIES[code]["which_allergen"]


def test_a_cart_that_breaks_a_new_allergy_is_named_when_the_planner_is_down(shop):
    chat = shop(mode="fallback", action="clarify")
    peanut = next(
        key
        for key, d in dishes.items()
        if restaurants[d["restaurant_id"]]["is_open"]
        and restaurants[d["restaurant_id"]]["city"] == PROFILE.city
        and allowed(PROFILE, d)
        and "peanut" in d["allergens"]
        and d["price"] < 400
    )
    chat.cart = Session(PROFILE).cart({peanut: 1}).model_dump()
    assert dishes[peanut]["name"] in chat.say("Tengo alergia al maní")


def test_a_translated_cancel_is_never_enough(shop):
    chat = shop(action="cancel", english="cancel my order")
    chat.state.order_id = "o1"
    reply = chat.say("என் ஆர்டரை ரத்து செய்யுங்கள்")
    assert "“cancel my order”" in reply and chat.tools == ["view_cart"]


@pytest.mark.parametrize("code", OTHERS)
def test_an_allergy_the_model_ignored_is_saved_or_asked_about(shop, code):
    allergy = WORDS[code]["allergy"][0]
    chat = shop(action="cart", english="show my cart")
    chat.say(f"{WORDS[code]['peanut'][0].strip()} {allergy}", hint=code)
    assert "peanut" in chat.saved[0].allergens
    chat = shop(action="cart", english="show my cart")
    assert chat.say(allergy, hint=code) == REPLIES[code]["which_allergen"]


def test_the_model_cannot_drop_an_allergy_in_a_hindi_message(shop):
    chat = shop(action="cart", english="show my cart")
    chat.say("मुझे मूंगफली से एलर्जी है")
    assert "peanut" in chat.saved[0].allergens


def test_a_command_copied_from_a_right_to_left_reply_still_works(shop):
    chat = shop(action="cancel")
    chat.state.order_id = "o1"
    chat.say("\u2068show my cart\u2069")
    assert chat.heard == ["show my cart"]


def test_english_and_hinglish_send_no_language_event(shop):
    chat = shop(action="cart")
    chat.say("show my cart")
    chat.say("mera cart dikhao")
    assert not [e for e in chat.events if e["type"] == "language"]
