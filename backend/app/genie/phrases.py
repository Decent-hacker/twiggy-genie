"""Follow-ups and questions that Genie reads in code, without a model.

Pure functions. Each one accepts only a complete, known wording and otherwise
returns nothing, so an unusual message still reaches the normal parser.
"""

import re
from typing import NamedTuple

from app.genie.limits import ALLERGENS
from app.services.match import is_dish, understand

NUMBERS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "ek": 1, "do": 2, "teen": 3, "char": 4, "chaar": 4, "paanch": 5,
}  # fmt: skip
_N = r"(?:\d+|" + "|".join(NUMBERS) + r")"
LABELS = {
    "dairy": "dairy",
    "egg": "egg",
    "gluten": "gluten",
    "peanut": "peanuts",
    "shellfish": "shellfish",
    "soy": "soy",
    "tree_nut": "tree nuts",
}


def number(text: str) -> int | None:
    return int(text) if text.isdigit() else NUMBERS.get(text)


def listing(names: list[str], word: str = "and") -> str:
    return f" {word} ".join(
        filter(None, [", ".join(names[:-1]), names[-1] if names else ""])
    )


# --- one more portion -------------------------------------------------------

_ASK = (
    r"(?:(?:can|could) (?:i|we|you) (?:please )?(?:get|have|add|order)|give me|get me"
    r"|i want|i'd like|i'll have|add|get|order|have|make(?: it)?)"
)
_MORE = re.compile(
    rf"(?:{_ASK} )?(?:(?:another|an extra)(?: (?P<extra>{_N}))?"
    rf"|(?P<count>{_N}) (?:more|extra))"
    r"(?: (?:portion|plate|serving)s?)?(?: of)?(?: (?P<what>.+))?"
)
_SAME = {"it", "this", "that", "these", "those", "them", "same", "the same"}
_OTHER = re.compile(
    r"(?:dish|item|thing|option|choice|meal|order|restaurant|time|question)(?:e?s)?"
)


def one_more(text: str) -> tuple[int, str] | None:
    """(portions, dish words) for "add one more". No words means the same dish."""
    m = _MORE.fullmatch(text)
    if not m:
        return None
    what = m["what"] or ""
    if what in _SAME:
        what = ""
    if what and not is_dish(what):
        return None
    return number(m["extra"] or m["count"] or "one") or 0, what


def wants_other(text: str) -> bool:
    """ "Another dish" names no dish, so it needs a question instead of a guess."""
    m = _MORE.fullmatch(text)
    return bool(m and m["what"] and _OTHER.fullmatch(m["what"]))


# --- budget -----------------------------------------------------------------

BUDGET = re.compile(
    r"(?:(?P<verb>raise|increase|extend|change|set|update|make|lower|reduce|decrease) )?"
    r"(?:the |my )?(?:price |spending |chat )?(?:budget|limit)"
    r"(?: (?:is|to|at|of|up to|now))*"
    r"(?: ?(?:rs\.?|₹)? ?(?P<amount>[1-9][\d,]{0,9})(?: ?(?:rupees|rs))?(?: now)?)?"
)


def new_budget(text: str) -> int | None:
    """Rupees for "raise my budget to 600", 0 if no amount was given."""
    m = BUDGET.fullmatch(text)
    if not m or not (m["verb"] or m["amount"]):
        return None
    return int(m["amount"].replace(",", "")) if m["amount"] else 0


# --- delivery time ----------------------------------------------------------


def new_eta(text: str) -> int | None:
    m = re.fullmatch(
        r"(?:(?:raise my time limit to|allow) ([1-9]\d*) minutes?|([1-9]\d*) minutes? is fine)",
        text,
    )
    return int(m[1] or m[2]) if m else None


_ETA = re.compile(
    r"(?:how (?:long|soon|much time)|when (?:will|would|can|does|is)"
    r"|(?:what's |whats |what is )?(?:the |my )?(?:eta|delivery time))\b"
)
_ETA_WORDS = frozenset(
    re.findall(
        r"\S+",
        """how long soon much time when what's whats what is the my eta delivery will would
    can does it this that order food take to for until till arrive come get reach be here
    me i delivered deliver ready you now usually""",
    )
)


def asks_eta(text: str) -> bool:
    return bool(_ETA.match(text)) and set(text.split()) <= _ETA_WORDS


# --- allergens --------------------------------------------------------------


class AllergenQuestion(NamedTuple):
    subject: str  # Dish words, or "" for "it" and "my cart".
    asked: list[str]  # Allergen keys. Empty means all of them.
    checkable: bool  # False when the menu has no label for the ingredient.


_IT = re.compile(
    r"(?:any of )?(?:it|this|that|these|those|them|everything)"
    r"|(?:this|the|my) (?:dish|food|meal|cart|order)"
)
_ALLERGEN = "(?:" + "|".join([*ALLERGENS.values(), "nuts?"]) + ")"
_QUESTIONS = [
    re.compile(
        r"(?:does|do|will|would) (?P<what>.+?) (?P<verb>have|contain|include|use)"
        r" (?P<thing>.+?)(?: in (?:it|them|this|that))?"
    ),
    re.compile(r"(?:is|are) there (?P<thing>.+?) in (?P<what>.+)"),
    re.compile(rf"(?:is|are) (?P<what>.+?) (?P<thing>{_ALLERGEN})[ -]free"),
    re.compile(rf"(?P<thing>(?:any )?{_ALLERGEN}) in (?P<what>.+)"),
    re.compile(
        r"(?P<thing>(?:what|which|any)(?: are)?(?: the| listed)? allergens?)"
        r"(?: (?:does|do|are|is) (?:it|this|that|they|there)(?: have| contain)?"
        r"| (?:are )?in (?P<what>.+))?"
    ),
]


def allergen_question(text: str) -> AllergenQuestion | None:
    if re.search(r"\ballerg(?:y|ic|ies)\b", text):
        return None  # A stated allergy must be saved, not just answered.
    for pattern in _QUESTIONS:
        m = pattern.fullmatch(text)
        if not m:
            continue
        subject = re.sub(r"^(?:the|my) ", "", m["what"] or "")
        if not m["what"] or _IT.fullmatch(m["what"]):
            subject = ""
        elif not is_dish(subject):
            continue
        if "allergen" in m["thing"]:
            return AllergenQuestion(subject, [], True)
        asked = [
            key
            for key, words in ALLERGENS.items()
            if re.search(rf"\b(?:{words})\b", m["thing"])
        ]
        if not asked and re.search(r"\bnuts?\b", m["thing"]):
            asked = ["peanut", "tree_nut"]
        # "Does it have extra chutney?" may not be about ingredients at all.
        if asked or m.groupdict().get("verb") != "have":
            return AllergenQuestion(subject, asked, bool(asked))
    return None


# --- several dishes ---------------------------------------------------------

_ADD = re.compile(rf"{_ASK}(?: me)? (?P<rest>.+)")
# Limits are read from the whole message, so only the dish list matters here.
_REST = re.compile(
    r",? (?:(?:and |but |with )?(?:no|without)|under|below|within|less than|up to|max"
    r"|from|that|in \d+|to (?:my|the) cart)\b.*$"
)
_SPLIT = re.compile(r"\s*(?:,\s*and\b|,|&|\band\b|\bplus\b)\s*")
_ITEM = re.compile(
    rf"(?:(?P<count>{_N}) )?(?:(?:portion|plate)s? of )?(?:the )?(?P<name>.+)"
)


def several(text: str) -> list[tuple[int, str]]:
    """[(portions, dish), ...] when every part of an add request names a dish."""
    m = _ADD.fullmatch(text)
    if not m:
        return []
    rest = _REST.sub("", m["rest"])
    everyone = re.search(rf" for ({_N})(?: people)?$", rest)
    if everyone:
        rest = rest[: everyone.start()]
    parts = _SPLIT.split(rest)
    if not 2 <= len(parts) <= 5:
        return []
    items = []
    for part in parts:
        item = _ITEM.fullmatch(part)
        if not item or len(item["name"]) < 3:
            return []
        query = understand(item["name"])
        if not query.valid or len(query.parts) != 1 or not is_dish(query.parts[0]):
            return []
        count = item["count"] or (everyone[1] if everyone else "one")
        items.append((number(count) or 0, item["name"]))
    return items if all(count > 0 for count, _ in items) else []


_PLAIN = re.compile(r"[a-z]+(?: [a-z]+){0,2}")
_NOT_FOOD = frozenset(
    [
        "i",
        "me",
        "my",
        "it",
        "its",
        "this",
        "that",
        "them",
        "make",
        "made",
        "keep",
        "give",
        "get",
        "show",
        "find",
        "track",
        "cancel",
        "remove",
        "delete",
        "swap",
        "replace",
        "change",
        "set",
        "order",
        "place",
        "pay",
        "checkout",
        "confirm",
        "deliver",
        "send",
        "bring",
        "call",
        "tell",
        "ask",
        "one",
        "more",
        "another",
        "extra",
        "less",
        "with",
        "for",
        "to",
        "in",
        "on",
        "at",
        "of",
        "is",
        "are",
        "be",
        "please",
        "then",
        "also",
        "quickly",
        "fast",
        "quick",
        "now",
        "today",
        "cheap",
        "cheapest",
        "best",
        "hot",
        "cold",
        "fresh",
        "sweet",
        "healthy",
        "large",
        "small",
        "regular",
        "combo",
        "family",
        "drink",
        "drinks",
        "side",
        "sides",
    ]
)


def missing_dish(text: str) -> str:
    """ "Sushi" for "add dosa and sushi", so the dosa is not added on its own."""
    m = _ADD.fullmatch(text)
    parts = _SPLIT.split(_REST.sub("", m["rest"])) if m else []
    if not 2 <= len(parts) <= 5:
        return ""
    names = [item["name"] for part in parts if (item := _ITEM.fullmatch(part))]
    if len(names) < len(parts) or not any(map(is_dish, names)):
        return ""
    # "Add dosa and make it spicy" is an instruction, not a second dish.
    return next(
        (
            name
            for name in names
            if _PLAIN.fullmatch(name)
            and not _NOT_FOOD & set(name.split())
            and not understand(name).valid
        ),
        "",
    )
