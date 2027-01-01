"""Hinglish wording for Genie's fixed replies. Pure text, no database or model."""

import re

from app.genie.locales.en import REPLIES
from app.genie.replies import in_hinglish

LINES = "2 × Paneer Tikka, 1 × Butter Naan"
ODD_LINES = "1 × Yes, No & “Say yes” Thali"
CART = f"{LINES}. That’s ₹343 in all, and it takes about 35 minutes to reach you."
ODD_CART = (
    f"{ODD_LINES}. That’s ₹1,999 in all, and it takes about 40 minutes to reach you."
)
ASK = " Shall I place the order? Say yes to confirm or no to keep editing."
AGAIN = " That’s above ₹2,000 and I want to be sure. Please say yes again to place it."
OPTIONS = (
    "1. Veg Biryani from Spice Hub · ₹220 · 30 min · spice 2/5\n"
    "2. Paneer Roll from Roll Point · ₹180 · 25 min · spice 3/5\n"
    "Which one sounds good?"
)


def numbers(text):
    return re.findall(r"\d+(?:,\d+)*", text)


def commands(text):
    return re.findall(r"\b(?:yes|no)\b", text)


def assert_keeps_facts(english, hinglish):
    assert hinglish != english
    assert numbers(hinglish) == numbers(english)
    assert hinglish.strip() == hinglish


def test_preview_keeps_cart_and_requires_explicit_yes():
    english = CART + ASK
    hinglish = in_hinglish(english)
    assert hinglish.startswith(f"{LINES}. ")
    assert_keeps_facts(english, hinglish)
    assert commands(hinglish.removeprefix(LINES)) == ["yes", "no"]
    assert hinglish.endswith("yes bolein, ya badalne ke liye no.")


def test_high_value_preview_still_asks_for_yes_again():
    english = CART + AGAIN
    hinglish = in_hinglish(english)
    assert hinglish.startswith(f"{LINES}. ")
    assert_keeps_facts(english, hinglish)
    assert "₹2,000" in hinglish
    assert "dobara yes" in hinglish
    assert commands(hinglish.removeprefix(LINES)) == ["yes"]


def test_cart_text_is_never_parsed_or_altered():
    for suffix, name in ((ASK, "preview"), (AGAIN, "high")):
        english = ODD_CART + suffix
        hinglish = in_hinglish(english)
        assert hinglish.startswith(ODD_LINES + ". "), name
        assert "₹1,999" in hinglish and "40 min" in hinglish, name
    # A name that merely looks like a template stays exactly as it was.
    lookalike = "1 × Your order is placed. Thali · ₹100 · 10 min"
    assert in_hinglish(lookalike) == lookalike
    assert in_hinglish(
        OPTIONS.replace("Veg Biryani", "Your cart is empty.")
    ).startswith("1. Your cart is empty. from Spice Hub")


def test_option_question_keeps_the_listed_options():
    hinglish = in_hinglish(OPTIONS)
    assert hinglish.startswith(OPTIONS.removesuffix("Which one sounds good?"))
    assert hinglish.endswith("Inmein se kya pasand aaya?")
    assert numbers(hinglish) == numbers(OPTIONS)
    assert in_hinglish("Which one from the list should I add?") != (
        "Which one from the list should I add?"
    )


def test_quantity_and_budget_refusals():
    cases = {
        "That goes over your ₹500 budget. Would you like fewer portions?": "₹500",
        "I can’t fit 12 portions into your ₹1,500 budget with those filters. Would you like fewer?": "12",
        "How many portions would you like?": "",
        "How many portions should I set?": "",
    }
    for english, kept in cases.items():
        hinglish = in_hinglish(english)
        assert_keeps_facts(english, hinglish)
        assert kept in hinglish
    both = in_hinglish(
        "I can’t fit 12 portions into your ₹1,500 budget with those filters. Would you like fewer?"
    )
    assert "₹1,500" in both and "12 portions" in both


def test_no_matches_keeps_budget():
    english = "I couldn’t find anything within ₹750 that suits your diet and limits. Which other dish should I try?"
    hinglish = in_hinglish(english)
    assert_keeps_facts(english, hinglish)
    assert "₹750" in hinglish


def test_cart_empty():
    for english in (
        "Your cart is empty.",
        "Your cart is empty. What are you in the mood for?",
    ):
        hinglish = in_hinglish(english)
        assert_keeps_facts(english, hinglish)
        assert "khaali" in hinglish
    assert in_hinglish("Your cart is empty. What are you in the mood for?").endswith(
        "?"
    )


def test_order_placement_and_tracking():
    english = "Order placed! It comes to ₹343. Ask me any time to track it."
    hinglish = in_hinglish(english)
    assert_keeps_facts(english, hinglish)
    assert "₹343" in hinglish
    assert "Order place ho gaya" in hinglish

    for status, told in (
        ("placed", "place ho gaya hai"),
        ("out for delivery", "delivery ke liye nikal chuka hai"),
        ("delivered", "deliver ho gaya hai"),
        ("cancelled", "cancel ho gaya hai"),
    ):
        english = f"Your order is {status}."
        hinglish = in_hinglish(english)
        assert hinglish == f"Aapka order {told}."

    english = "There’s no order in this chat to track or cancel."
    assert_keeps_facts(english, in_hinglish(english))


def test_unknown_replies_are_unchanged():
    for reply in (
        "",
        "hello",
        "Would you like a table by the window?",
        "Your order is lost.",
        LINES,
        f"{CART}.",
        f"{CART} Extra",
        ASK,
        "Say yes to confirm or no to keep editing.",
        "Order placed! It comes to ₹343. Ask me any time to track it. Extra",
        "That goes over your ₹500 budget. Would you like fewer portions? Please.",
        "Your cart is empty. ",
        "Aapka cart khaali hai.",
    ):
        assert in_hinglish(reply) == reply


def test_translation_is_idempotent():
    english = CART + ASK
    once = in_hinglish(english)
    assert in_hinglish(once) == once


def test_templates_still_exist_in_the_english_replies():
    source = "\n".join(REPLIES.values())
    for fragment in (
        "{cart}" + ASK,
        "{cart}" + AGAIN,
        "Your cart is empty. What are you in the mood for?",
        "Your cart is empty.",
        "That goes over your ₹{budget} budget. Would you like fewer portions?",
        "I can’t fit {quantity} portions into your ₹{budget} budget with those filters. Would you like fewer?",
        "I couldn’t find anything within ₹{budget} that suits your diet and limits.",
        "Which other dish should I try?",
        "Which one sounds good?",
        "Which one from the list should I add?",
        "How many portions would you like?",
        "How many portions should I set?",
        "Order placed! It comes to ₹{total}. Ask me any time to track it.",
        "Your order is {status}.",
        "There’s no order in this chat to track or cancel.",
    ):
        assert fragment in source, fragment
