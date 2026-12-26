"""Which language Genie answers in, and what counts as a yes. No database or model."""

import re

import pytest

from app.genie.intent import NO, WHICH_ALLERGEN, YES
from app.genie.language import (
    CODES,
    REPLIES,
    answer,
    current,
    protect,
    reply_in,
    say,
    say_error,
    script,
    written_in,
)
from app.genie.limits import ALLERGENS
from app.genie.planner import Intent
from app.genie.words import WORDS

OTHERS = [code for code in CODES if code != "en"]
COMMANDS = r"“((?:cancel my order|reset preferences|checkout|raise my budget|allow|remove|show)[^”]*)”"
ALLERGY = {
    "en": "I am allergic to {0}, show me something",
    "hi": "मुझे {0} से एलर्जी है, कुछ दिखाइए",
    "bn": "আমার {0} অ্যালার্জি আছে, কিছু দেখান",
    "mr": "मला {0} ची ॲलर्जी आहे, काहीतरी दाखवा",
    "te": "నాకు {0} అలెర్జీ ఉంది, ఏదైనా చూపించండి",
    "ta": "எனக்கு {0} ஒவ்வாமை, ஏதாவது காட்டுங்கள்",
    "gu": "મને {0} ની એલર્જી છે, કંઈક બતાવો",
    "ur": "مجھے {0} سے الرجی ہے، کچھ دکھائیں",
    "kn": "ನನಗೆ {0} ಅಲರ್ಜಿ ಇದೆ, ಏನಾದರೂ ತೋರಿಸಿ",
    "or": "ମୋର {0} ଆଲର୍ଜି ଅଛି, କିଛି ଦେଖାନ୍ତୁ",
    "ml": "എനിക്ക് {0} അലർജിയുണ്ട്, എന്തെങ്കിലും കാണിക്കൂ",
    "pa": "ਮੈਨੂੰ {0} ਤੋਂ ਐਲਰਜੀ ਹੈ, ਕੁਝ ਦਿਖਾਓ",
    "as": "মোৰ {0} এলাৰ্জি আছে, কিবা দেখুৱাওক",
    "ne": "मलाई {0} को एलर्जी छ, केही देखाउनुहोस्",
    "es": "Tengo alergia a {0}, muéstrame algo",
    "fr": "Je suis allergique à {0}, montrez-moi un plat",
    "ar": "لدي حساسية من {0}، أرني شيئا",
    "de": "Ich bin allergisch gegen {0}, zeig mir etwas",
    "pt": "Tenho alergia a {0}, mostre algo",
    "ja": "{0}アレルギーがあります。何か見せてください",
}


@pytest.fixture(autouse=True)
def english_after_each_test():
    yield
    current.set("en")


def test_every_language_has_every_reply_with_the_same_values():
    english = REPLIES["en"]
    for code in OTHERS:
        replies = REPLIES[code]
        assert replies.keys() == english.keys(), code
        for key, text in english.items():
            other = replies[key]
            where = f"{code} {key}"
            for pattern in (r"\{\w+\}", r"\d[\d,]*", "₹", COMMANDS):
                assert sorted(re.findall(pattern, other)) == sorted(
                    re.findall(pattern, text)
                ), where
            assert not text.endswith("?") or other.endswith(("?", "？", "؟")), where
            assert other == other.strip() != "", where


def test_a_missing_reply_is_english(monkeypatch):
    monkeypatch.delitem(REPLIES["ta"], "cart_empty")
    current.set("ta")
    assert say("cart_empty") == "Your cart is empty."


@pytest.mark.parametrize("code", OTHERS)
def test_the_preview_asks_for_a_yes_that_works(code):
    current.set(code)
    asked = say("preview_ask", cart="1 × Yes Thali · ₹100 · 20 min")
    yes, no = re.findall(r"“([^”]+)”", asked)
    assert answer(yes, code, code) == "yes"
    assert answer(no, code, code) == "no"
    assert yes in say("preview_ask_again", cart="x")


def test_no_phrase_is_yes_in_one_language_and_no_in_another():
    yes = {p for w in WORDS.values() for p in w["yes"]} | YES
    no = {p for w in WORDS.values() for p in w["no"]} | NO
    assert not {p.casefold() for p in yes} & {p.casefold() for p in no}


@pytest.mark.parametrize("code", OTHERS)
def test_only_the_whole_message_is_a_yes(code):
    for yes in WORDS[code]["yes"]:
        assert answer(yes + "!", code, code) == "yes"
        assert answer(yes + "?", code, code) == "question"
        for no in WORDS[code]["no"]:
            assert answer(f"{yes} {no}", code, code) != "yes"
        assert answer(f"{yes} 2 dosa", code, code) == ""


@pytest.mark.parametrize("word", ["ja", "oui", "sí", "sim", "ஆம்", "হ্যাঁ", "はい"])
def test_a_yes_counts_only_in_a_chat_in_that_language(word):
    code = written_in(word)
    assert answer(word, code, "en") == "unsure"
    assert answer(word, code, code) == "yes"


@pytest.mark.parametrize("word", ["أجّل", "اجل", "ええ"])
def test_words_close_to_postpone_or_um_are_not_a_yes(word):
    code = written_in(word)
    assert answer(word, code, code) == ""


@pytest.mark.parametrize("word", ["¿Sí", "¿Sí?", "sí?"])
def test_a_question_is_not_a_yes(word):
    assert answer(word, "es", "es") == "question"


@pytest.mark.parametrize("word", ["ja", "Oui", "não", "nein danke", "sí"])
def test_one_short_answer_does_not_change_the_language(word):
    assert reply_in(word, None, "en") == "en"
    assert reply_in(word, None, "ta") == "ta"


@pytest.mark.parametrize(
    "word", ["si", "ok", "हुन्छ", "சரி", "ঠিক আছে", "d'accord", "vale"]
)
def test_words_that_only_sometimes_agree_are_not_a_yes(word):
    for code in CODES:
        assert answer(word, code, code) != "yes"


@pytest.mark.parametrize("code", CODES)
def test_the_language_of_a_sentence(code):
    assert written_in(ALLERGY[code].format("x")) == code
    assert reply_in(ALLERGY[code].format("x"), None, "en") == code


@pytest.mark.parametrize(
    ("text", "hint", "previous", "expected"),
    [
        ("Preview order", None, "ta", "ta"),
        ("reset preferences", None, "ur", "ur"),
        ("option 1", None, "hi", "hi"),
        ("option 2", None, "ta", "ta"),
        ("option 3", None, "fr", "fr"),
        ("suggest for now", None, "bn", "bn"),
        ("2", None, "ja", "ja"),
        ("set D0001 to 2", None, "ur", "ur"),
        ("raise my budget to ₹600", None, "bn", "bn"),
        ("Show me rice", None, "ta", "ta"),
        ("remove Masala Dosa (Large)", None, "ta", "ta"),
        ("show me some dosa please", None, "ta", "en"),
        ("add paneer, tenho alergia ao leite", None, "en", "pt"),
        ("add paneer, tenho alergia ao leite", "pt", "en", "pt"),
        ("डोसा द्या", None, "en", "mr"),
        ("वडा पाव द्या", None, "hi", "mr"),
        ("bin pyaz dosa", None, "en", "en"),
        ("I want two dosas", None, "ta", "en"),
        ("I want two dosas", "ta", "en", "ta"),
        ("नमस्ते", "mr", "en", "mr"),
        ("नमस्ते", "ta", "en", "hi"),
        ("डोसा", None, "ne", "ne"),
        ("मलाई कोफ्ता", None, "en", "hi"),
        ("मुझे मलाई कोफ्ता चाहिए", None, "ne", "hi"),
        ("quiero dosa", None, "en", "es"),
        ("masala dosa picante", "es", "en", "es"),
        ("show me dosa sans onion please", None, "en", "en"),
        ("mujhe dosa chahiye", None, "en", "en"),
        ("do dosa le ja", None, "en", "en"),
        ("মোক ডোচা লাগে", None, "en", "as"),
        ("আমার ডোসা লাগবে", None, "as", "bn"),
        ("مجھے ڈوسا چاہیے", None, "en", "ur"),
    ],
)
def test_short_messages_keep_the_language_of_the_chat(text, hint, previous, expected):
    assert reply_in(text, hint, previous) == expected


@pytest.mark.parametrize("code", OTHERS)
@pytest.mark.parametrize("allergen", ALLERGENS)
def test_an_allergy_the_planner_dropped_is_still_excluded(code, allergen):
    for name in WORDS[code][allergen]:
        intent = Intent(action="search", english="show me something")
        protect(intent, ALLERGY[code].format(name.strip()), code)
        assert allergen in intent.allergens, name


@pytest.mark.parametrize("code", OTHERS)
def test_an_allergy_nobody_understood_is_asked_about(code):
    intent = Intent(action="search", english="show me something")
    protect(intent, ALLERGY[code].format("xyz"), code)
    assert intent.action == "clarify" and intent.question == WHICH_ALLERGEN


@pytest.mark.parametrize("code", OTHERS)
def test_a_dropped_diet_is_kept_and_nonveg_is_not_veg(code):
    for word in WORDS[code]["veg"]:
        intent = Intent(action="search", english="show me food")
        protect(intent, word, code)
        assert intent.diet == "veg", word
    for word in WORDS[code]["nonveg"]:
        intent = Intent(action="search", english="show me food")
        protect(intent, word, code)
        assert not intent.diet, word


@pytest.mark.parametrize(
    ("code", "text", "wrong"),
    [
        ("ml", "എനിക്ക് മുട്ടക്കോസ് അലർജി ഉണ്ട്", "egg"),
        ("fr", "Je suis allergique à la noix de muscade", "tree_nut"),
        ("es", "Soy alérgico a la nuez moscada", "tree_nut"),
        ("ar", "لدي حساسية من جوز الهند", "tree_nut"),
        ("ja", "ココナッツミルクアレルギーです", "dairy"),
        ("hi", "मुझे नारियल के दूध से एलर्जी है", "dairy"),
    ],
)
def test_a_food_the_menu_cannot_check_is_asked_about(code, text, wrong):
    intent = Intent(action="search", english="show me something")
    protect(intent, text, code)
    assert wrong not in intent.allergens
    assert intent.question == WHICH_ALLERGEN


@pytest.mark.parametrize("code", OTHERS)
def test_an_allergen_the_model_named_in_the_users_language_is_known(code):
    for allergen in ALLERGENS:
        name = WORDS[code][allergen][0].strip()
        intent = Intent(action="search", english="show me food", allergens=[name])
        protect(intent, ALLERGY[code].format(name), code)
        assert allergen in intent.allergens
        assert set(intent.allergens) <= set(ALLERGENS)
        assert intent.question != WHICH_ALLERGEN


def test_every_allergy_in_a_sentence_is_kept():
    intent = Intent(action="search")
    protect(
        intent,
        "मुझे दूध और मूंगफली से एलर्जी है, पनीर दिखाओ",
        "hi",
        "show milk and allergic to peanut paneer",
    )
    assert "dairy" in intent.allergens


def test_a_foreign_allergy_inside_an_english_message_is_kept():
    intent = Intent(action="add", query="paneer")
    protect(intent, "add paneer, alergia leche", "en", "add paneer, alergia leche")
    assert intent.allergens == ["dairy"]


@pytest.mark.parametrize(
    ("code", "text", "english", "diet"),
    [
        ("es", "Soy vegetariano, muéstrame verduras", "show me vegetables", "veg"),
        ("mr", "मला जैन थाळी पाहिजे", "show thali", "jain"),
        ("gu", "હું જૈન છું, થાળી બતાવો", "i am veg, show thali", "jain"),
        ("hi", "वेजिटेबल पुलाव दिखाओ", "show vegetable pulao", ""),
    ],
)
def test_a_diet_the_planner_weakened_is_kept(code, text, english, diet):
    intent = Intent(action="search", english=english)
    protect(intent, text, code)
    assert intent.diet == diet


def test_a_dish_the_user_wants_is_not_read_as_an_allergy():
    text = ALLERGY["hi"].format("मूंगफली") + " दूध वाली मिठाई"
    intent = Intent(
        action="search",
        english="i am allergic to peanuts, show me milk sweets",
        allergens=["peanut"],
    )
    protect(intent, text, "hi")
    assert intent.allergens == ["peanut"]


@pytest.mark.parametrize("code", ["ur", "ar"])
def test_right_to_left_text_cannot_reorder_a_price_or_number(code):
    current.set(code)
    shown = say(
        "option", n=1, dish="Dosa", restaurant="Cafe 5", price=272, eta=17, spice=2
    )
    for value in ("1", "Dosa", "Cafe 5", "₹272", "17", "2/5"):
        assert f"\u2068{value}\u2069" in shown
    assert "\u2068₹2,000\u2069" in say("preview_ask_again", cart="x")
    assert "\u2068“remove Dosa”\u2069" in say("clash", reasons="x", dish="Dosa")


def test_shop_errors_are_translated_and_unknown_ones_are_kept():
    current.set("de")
    assert "₹500" in say_error("That exceeds your ₹500 budget.")
    assert (
        say_error("That exceeds your ₹500 budget.") != "That exceeds your ₹500 budget."
    )
    assert say_error("Something new") == "Something new"


def test_script_names():
    assert script("₹300 dosa") == "" and script("தோசை 300") == "ta"
