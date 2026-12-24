"""Hinglish wording for Genie's fixed replies. Pure text, no database or model."""

import re
from pathlib import Path

from app.genie.replies import in_hinglish

AGENT = Path(__file__).parents[1] / "app" / "genie" / "agent.py"
CART = "2 × Paneer Tikka, 1 × Butter Naan · ₹343 · 35 min"
ODD_CART = "1 × Yes, No & “Say yes” Thali · ₹1,999 · 40 min"
OPTIONS = (
    "1. Veg Biryani from Spice Hub · ₹220 · 30 min · spice 2/5\n"
    "2. Paneer Roll from Roll Point · ₹180 · 25 min · spice 3/5\n"
    "Which option would you like?"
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
    english = f"{CART}. Say yes to confirm or no to keep editing."
    hinglish = in_hinglish(english)
    assert hinglish.startswith(f"{CART}. ")
    assert_keeps_facts(english, hinglish)
    assert commands(hinglish.removeprefix(CART)) == ["yes", "no"]
    assert hinglish.endswith("bolein, ya edit karte rehne ke liye no.")


def test_high_value_preview_still_asks_for_yes_again():
    english = f"{CART}. This is above ₹2,000. Please say yes again to place it."
    hinglish = in_hinglish(english)
    assert hinglish.startswith(f"{CART}. ")
    assert_keeps_facts(english, hinglish)
    assert "₹2,000" in hinglish
    assert "dobara yes" in hinglish
    assert commands(hinglish.removeprefix(CART)) == ["yes"]


def test_cart_text_is_never_parsed_or_altered():
    for suffix, name in (
        (". Say yes to confirm or no to keep editing.", "preview"),
        (". This is above ₹2,000. Please say yes again to place it.", "high"),
    ):
        english = ODD_CART + suffix
        hinglish = in_hinglish(english)
        assert hinglish.startswith(ODD_CART + ". "), name
    # A name that merely looks like a template stays exactly as it was.
    lookalike = "1 × Order status — ready · ₹100 · 10 min"
    assert in_hinglish(lookalike) == lookalike
    assert in_hinglish(
        OPTIONS.replace("Veg Biryani", "Your cart is empty.")
    ).startswith("1. Your cart is empty. from Spice Hub")


def test_option_question_keeps_the_listed_options():
    hinglish = in_hinglish(OPTIONS)
    assert hinglish.startswith(OPTIONS.removesuffix("Which option would you like?"))
    assert hinglish.endswith("Aap kaunsa option lenge?")
    assert numbers(hinglish) == numbers(OPTIONS)
    assert in_hinglish("Which of the listed options should I add?") != (
        "Which of the listed options should I add?"
    )


def test_quantity_and_budget_refusals():
    cases = {
        "That exceeds your ₹500 budget. Would you like fewer portions?": "₹500",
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
    english = "I couldn’t find a match within ₹750 and your restrictions. Which other dish should I try?"
    hinglish = in_hinglish(english)
    assert_keeps_facts(english, hinglish)
    assert "₹750" in hinglish


def test_cart_empty():
    for english in (
        "Your cart is empty.",
        "Your cart is empty. Which dish would you like?",
    ):
        hinglish = in_hinglish(english)
        assert_keeps_facts(english, hinglish)
        assert "khaali" in hinglish
    assert in_hinglish("Your cart is empty. Which dish would you like?").endswith("?")


def test_order_placement_and_tracking():
    english = "Order placed for ₹343. Ask me to track your order."
    hinglish = in_hinglish(english)
    assert_keeps_facts(english, hinglish)
    assert "₹343" in hinglish
    assert "order place ho gaya" in hinglish

    for status in ("placed", "out for delivery", "delivered", "cancelled"):
        english = f"Order status — {status}."
        hinglish = in_hinglish(english)
        assert hinglish == f"Order ka status — {status}."

    english = "There’s no order in this chat to track or cancel."
    assert_keeps_facts(english, in_hinglish(english))


def test_unknown_replies_are_unchanged():
    for reply in (
        "",
        "hello",
        "Which dish or cuisine would you like?",
        "No order placed. Your cart is unchanged.",
        CART,
        f"{CART}.",
        ". Say yes to confirm or no to keep editing.",
        "\nWhich option would you like?",
        "Say yes to confirm or no to keep editing.",
        "Order placed for ₹343. Ask me to track your order. Extra",
        "That exceeds your ₹500 budget. Would you like fewer portions? Please.",
        "Your cart is empty. ",
        "Aapka cart khaali hai.",
    ):
        assert in_hinglish(reply) == reply


def test_translation_is_idempotent():
    english = f"{CART}. Say yes to confirm or no to keep editing."
    once = in_hinglish(english)
    assert in_hinglish(once) == once


def test_templates_still_exist_in_the_agent():
    source = AGENT.read_text(encoding="utf-8")
    for fragment in (
        "Say yes to confirm or no to keep editing.",
        "This is above ₹2,000. Please say yes again to place it.",
        "Your cart is empty. Which dish would you like?",
        "Your cart is empty.",
        "That exceeds your ₹{profile.budget} budget. Would you like fewer portions?",
        "I can’t fit {quantity} portions into your ₹{profile.budget} budget with those filters. Would you like fewer?",
        "I couldn’t find a match within ₹{profile.budget} and your restrictions. Which other dish should I try?",
        "\\nWhich option would you like?",
        "Which of the listed options should I add?",
        "How many portions would you like?",
        "How many portions should I set?",
        "Order placed for ₹{order['total']}. Ask me to track your order.",
        '"Order status — "',
        "There’s no order in this chat to track or cancel.",
    ):
        assert fragment in source, fragment
