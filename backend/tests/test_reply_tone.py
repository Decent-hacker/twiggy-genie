"""Genie talks like a person, and the facts and safety words stay exact."""

import re

import pytest

from app.genie.language import REPLIES
from app.genie.replies import in_hinglish

EN, HI = REPLIES["en"], REPLIES["hi"]
FACTS = {
    "lines": "2 × Paneer Tikka, 1 × Fruit Custard (less sweet)",
    "total": 343,
    "eta": 35,
    "budget": 300,
    "need": 320,
    "quantity": 3,
    "dish": "Paneer Tikka",
    "city": "Pune",
    "restaurant": "Spice Hub 7",
    "allergens": "dairy",
    "less": "less spicy",
    "menu": "as on the menu",
    "extra": "extra spicy",
}
# Every reply that a Hinglish message can get most often.
ROMAN = [
    "cart",
    "cart_empty",
    "cart_empty_which",
    "cart_empty_eta",
    "preview_ask",
    "preview_ask_again",
    "order_placed",
    "not_placed",
    "no_changes",
    "no_order",
    "cart_eta",
    "which_dish",
    "which_listed",
    "which_option",
    "which_other",
    "which_remove",
    "which_replace",
    "how_many",
    "how_many_set",
    "time_set",
    "budget_set",
    "over_budget",
    "several_over",
    "several_missing",
    "unknown_added_nothing",
    "no_match",
    "unknown_dish",
    "lists_allergen",
    "not_sold",
    "not_on_menu",
    "not_on_cart_menu",
    "diet_conflict",
    "unsafe",
    "not_spicy",
    "not_mild",
    "too_slow",
    "too_costly",
    "too_costly_total",
    "too_costly_profile",
    "too_costly_profile_total",
    "too_many_portions",
    "nothing_fits",
    "taste_ask_spicy",
    "taste_ask_sweet",
    "taste_dropped",
    "taste_left",
    "no_usual",
]


def reply(key, replies=EN, **more):
    facts = FACTS | more
    facts.setdefault("cart", replies["cart"].format(**facts))
    return replies[key].format(**facts)


def facts_in(text):
    return sorted(re.findall(r"₹?\d+(?:,\d+)*|“[^”]+”", text))


@pytest.mark.parametrize("replies", [EN, HI], ids=["en", "hi"])
def test_no_reply_sounds_like_a_form(replies):
    stiff = (
        "restrictions",
        "exceeds",
        "Order status —",
        "Your cart is unchanged",
        "Which option would you like",
        "ऑर्डर की स्थिति —",
        "विकल्प चाहेंगे",
    )
    # The shop's own errors are matched word for word, so they are left alone.
    spoken = {k: v for k, v in replies.items() if not k.startswith("error_")}
    for key, text in spoken.items():
        assert not [s for s in stiff if s in text], key


@pytest.mark.parametrize("replies", [EN, HI], ids=["en", "hi"])
def test_a_reply_asks_one_thing_at_a_time(replies):
    for key, text in replies.items():
        assert text.count("?") <= 1, key


def test_the_cart_is_read_out_as_a_sentence():
    assert reply("cart") == (
        "2 × Paneer Tikka, 1 × Fruit Custard (less sweet). That’s ₹343 in all, "
        "and it takes about 35 minutes to reach you."
    )


def test_the_preview_still_needs_a_clear_yes():
    asked = reply("preview_ask")
    assert asked.startswith(FACTS["lines"]) and "₹343" in asked
    assert asked.endswith("Say yes to confirm or no to keep editing.")
    again = reply("preview_ask_again")
    assert "above ₹2,000" in again and "say yes again" in again
    for key in ("preview_ask", "preview_ask_again"):
        text = in_hinglish(reply(key))
        assert text.startswith(FACTS["lines"] + ". ")
        assert re.search(r"\byes\b", text) and "₹343" in text


def test_an_order_is_called_placed_only_when_it_is():
    claim = re.compile(
        r"(?<!No )\border (?:is |has been |was )?(?:placed|confirmed)",
        re.IGNORECASE,
    )
    said = {key for key, text in EN.items() if claim.search(text)}
    assert said <= {"order_placed"}


@pytest.mark.parametrize(
    "status",
    ["placed", "accepted", "preparing", "out_for_delivery", "delivered", "cancelled"],
)
def test_the_order_status_is_a_sentence(status):
    words = EN["status_" + status]
    told = EN["order_status"].format(status=words)
    timed = EN["order_status_eta"].format(status=words, eta=35)
    assert told == f"Your order is {words}."
    assert timed.startswith(told) and "35 min" in timed
    for text in (told, timed):
        roman = in_hinglish(text)
        assert roman.startswith("Aapka order ")
        assert facts_in(roman) == facts_in(text)
        assert "cancel" not in roman or status == "cancelled"


@pytest.mark.parametrize("key", ROMAN)
def test_hinglish_follows_every_common_reply(key):
    english = reply(key)
    roman = in_hinglish(english)
    assert roman != english, english
    assert facts_in(roman) == facts_in(english)
    assert roman.count("?") == english.count("?")
    for name in ("Paneer Tikka", "Spice Hub 7", "Fruit Custard"):
        assert (name in roman) == (name in english)


def test_a_dish_name_is_never_translated():
    for name in ("Your cart is empty.", "That’s ₹5 in all", "Say “yes” Thali"):
        line = f"1 × {name}"
        text = in_hinglish(
            reply("preview_ask", cart=EN["cart"].format(lines=line, total=90, eta=9))
        )
        assert text.startswith(line + ". ") and "₹90" in text
