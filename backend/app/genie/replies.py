"""Roman Hindi (Hinglish) wording for Genie's fixed English reply templates.

``in_hinglish`` is a pure text function. It recognises only the exact templates
produced in ``app/genie/agent.py`` and returns every other reply unchanged.

Rules every template follows:
* Numbers, amounts and other dynamic values are copied through untouched.
* The command words the user must type (``yes``, ``no``) stay in English.
* Dish and restaurant names are never parsed. Replies that start with a cart
  summary or an options list keep that part byte for byte and only the fixed
  tail of the reply is translated.
"""

import re

# Fixed tails that follow a dynamic prefix (cart summary or options list).
_PREVIEW_ASK = ". Say yes to confirm or no to keep editing."
_PREVIEW_ASK_HI = ". Confirm karne ke liye yes bolein, ya edit karte rehne ke liye no."
_HIGH_VALUE_ASK = ". This is above ₹2,000. Please say yes again to place it."
_HIGH_VALUE_ASK_HI = (
    ". Yeh ₹2,000 se upar hai. Order place karne ke liye please dobara yes bolein."
)
_OPTION_ASK = "\nWhich option would you like?"
_OPTION_ASK_HI = "\nAap kaunsa option lenge?"

# (English tail, Hinglish tail). The prefix before the tail must be non-empty.
_TAILS = (
    (_HIGH_VALUE_ASK, _HIGH_VALUE_ASK_HI),
    (_PREVIEW_ASK, _PREVIEW_ASK_HI),
    (_OPTION_ASK, _OPTION_ASK_HI),
)

# How to change a chat budget. The command to type stays in English.
_LIMIT_HINT = re.compile(
    r" You set a (₹\S+) limit in this chat\. Say “(raise my budget to ₹\d+)” to change it\."
)
_LIMIT_HINT_HI = (
    r" Is chat mein aapki limit \1 hai. Badalne ke liye “\2” likhein ya bolein."
)

# Replies with no dynamic data.
_FIXED = {
    "Your cart is empty.": "Aapka cart khaali hai.",
    "Your cart is empty. Which dish would you like?": (
        "Aapka cart khaali hai. Aap kaunsi dish lena chahenge?"
    ),
    "Your cart is empty, so there’s no delivery time yet. Which dish would you like?": (
        "Aapka cart khaali hai, isliye abhi delivery time nahi hai. Aap kaunsi dish lena chahenge?"
    ),
    "How many portions would you like?": "Aap kitne portions lena chahenge?",
    "How many portions should I set?": "Main kitne portions set karun?",
    "Which of the listed options should I add?": (
        "Listed options mein se main kaunsa add karun?"
    ),
    "There’s no order in this chat to track or cancel.": (
        "Is chat mein track ya cancel karne ke liye koi order nahi hai."
    ),
}

# Replies with dynamic values. Each group is copied through unchanged.
_AMOUNT = r"(₹\S+)"
_PATTERNS = (
    (
        re.compile(
            rf"That exceeds your {_AMOUNT} budget\. Would you like fewer portions\?"
        ),
        r"Yeh aapke \1 ke budget se zyada hai. Kya aap kam portions lena chahenge?",
    ),
    (
        re.compile(
            rf"I can’t fit (\d+) portions into your {_AMOUNT} budget with those filters\. "
            r"Would you like fewer\?"
        ),
        (
            r"Un filters ke saath \1 portions aapke \2 ke budget mein fit nahi hote. "
            r"Kya aap kam portions lena chahenge?"
        ),
    ),
    (
        re.compile(
            rf"I couldn’t find a match within {_AMOUNT} and your restrictions\. "
            r"Which other dish should I try\?"
        ),
        (
            r"Mujhe \1 ke andar aur aapki restrictions ke hisaab se koi match nahi mila. "
            r"Main kaunsi doosri dish try karun?"
        ),
    ),
    (
        re.compile(rf"Order placed for {_AMOUNT}\. Ask me to track your order\."),
        r"\1 ka order place ho gaya. Order track karne ke liye mujhse bol dijiye.",
    ),
    (
        re.compile(
            r"About (\d+) min after you order\. Say “checkout” when you’re ready\."
        ),
        r"Order karne ke baad lagbhag \1 min lagenge. Ready ho to “checkout” bolein.",
    ),
    (
        re.compile(rf"Your budget for this chat is now {_AMOUNT}\."),
        r"Is chat ke liye aapka budget ab \1 hai.",
    ),
    (
        re.compile(
            rf"Your budget for this chat is now {_AMOUNT}\. Which dish or cuisine would you like\?"
        ),
        r"Is chat ke liye aapka budget ab \1 hai. Aap kaunsi dish ya cuisine lena chahenge?",
    ),
    (
        re.compile(
            r"Order status — ([a-z ]+)\. The estimate at checkout was (\d+) min\."
        ),
        r"Order ka status — \1. Checkout par estimate \2 min tha.",
    ),
    (
        re.compile(r"Order status — (.+)\.", re.DOTALL),
        r"Order ka status — \1.",
    ),
)


def in_hinglish(reply: str) -> str:
    """Return the Roman Hindi version of a known Genie reply, else ``reply`` itself."""
    if reply in _FIXED:
        return _FIXED[reply]
    if hint := _LIMIT_HINT.search(reply):
        return in_hinglish(reply[: hint.start()]) + hint.expand(_LIMIT_HINT_HI)
    for english, hinglish in _TAILS:
        if reply.endswith(english) and len(reply) > len(english):
            return reply[: -len(english)] + hinglish
    for pattern, template in _PATTERNS:
        if pattern.fullmatch(reply):
            return pattern.sub(template, reply)
    return reply
