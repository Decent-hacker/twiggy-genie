"""How spicy or sweet the user wants a dish.

It is a request to the kitchen. It never decides which dish is safe or allowed.
"""

import re

from app.genie.devanagari import _key
from app.services.catalogue import restaurants


def _set(words: str) -> frozenset[str]:
    return frozenset(words.split())


_NAMES = {
    "spicy": _set("""spicy spice spices spiciness chilli chili chillies hot heat teekha
        teekhi teekhe tikha tikhi tikhe mirch mirchi"""),
    "sweet": _set("""sweet sweetness sugar sugary meetha meethi meethe mitha mithi
        cheeni chini shakkar"""),
}
_LESS = _set("""less mild milder light lighter low lower reduced minimum least kam halka
    halki halke""")
_EXTRA = _set("extra more very zyada jyada jyaada zyaada bahut full maximum max super")
_MORE = {"spicy": _set("spicier hotter tez"), "sweet": _set("sweeter")}
_MENU = _set("""menu regular normal medium usual same default standard average ok okay
    fine good theek thik sahi jaisa jaise waisa waise yes haan any anything whatever koi kuch
    kaisa""")
_SOFT = _set("little thoda thodi bit slightly")
_MUCH = _set("much too that")  # Only "not too much" says something.
_NOT = _set("not no dont without nahi nahin nhi mat bina")
_FILLER = _set("""a an the it its is as on of to in me my i id ill make keep please plz pls
    want would like prefer change set with just only for this thats dish go take have rakho rakhna rakhiye
    rakhiyega karo karna kar do dena dedo dijiye banao banana banaiye wala wali wale hai
    hona ho chahiye mein main me ka ke ki ko se level bhi hi mujhe""")
_HINDI = {
    _key(word): roman
    for word, roman in {
        "कम": "kam", "ज़्यादा": "zyada", "ज्यादा": "zyada", "बहुत": "bahut",
        "एक्स्ट्रा": "extra", "थोड़ा": "thoda", "थोड़ी": "thodi", "हल्का": "halka",
        "तीखा": "teekha", "तीखी": "teekhi", "तीखे": "teekhe", "मिर्च": "mirch",
        "स्पाइसी": "spicy", "मीठा": "meetha", "मीठी": "meethi", "मीठे": "meethe",
        "चीनी": "cheeni", "शक्कर": "shakkar", "नॉर्मल": "normal", "नार्मल": "normal",
        "मीडियम": "medium", "रेगुलर": "regular", "मेनू": "menu", "मेन्यू": "menu",
        "जैसा": "jaisa", "वैसा": "waisa", "ठीक": "theek", "नहीं": "nahi", "नही": "nahi",
        "मत": "mat", "बिना": "bina", "रखो": "rakho", "रखना": "rakhna", "करो": "karo",
        "कर": "kar", "दो": "do", "देना": "dena", "बनाओ": "banao", "बनाना": "banana",
        "चाहिए": "chahiye", "है": "hai", "हो": "ho", "में": "mein", "के": "ke",
        "का": "ka", "की": "ki", "मुझे": "mujhe", "वाला": "wala", "वाली": "wali",
    }.items()
}  # fmt: skip

# The user does not want the dish after all, or wants another one in its place.
DROP = re.compile(
    r"(?:(?:please )?(?:forget|leave|skip|drop|remove) (?:it|this|that)|never ?mind"
    r"|(?:do not|don'?t) (?:want|add) (?:it|this|that)"
    r"|rehne do|rahne do|chhodo|chhod do|mat daalo|mat dalo|nahi chahiye)(?: please)?"
)
CHANGE = re.compile(
    r"(?:change|swap|switch|replace) (?:it|this|that) (?:to|with|for|by) (.+)"
)


def kind(dish: dict) -> str:
    """What there is to ask about this dish. A plain idli has no spice to change."""
    if restaurants[dish["restaurant_id"]]["cuisine"] == "Desserts":
        return "sweet"
    return "spicy" if dish["spice_level"] else ""


def _words(text: str) -> set[str]:
    text = re.sub(r"['’]", "", text.casefold())
    return {
        _HINDI.get(_key(word), word)
        for word in re.sub(r"[.,!?।;:()\"“”-]", " ", text).split()
    }


def level(text: str, kind: str) -> str:
    """ "less", "menu" or "extra" if the whole message says so, else nothing."""
    if re.match(r"\s*(?:no|nahi|नहीं)\s*,", text.casefold()):
        return ""  # "No, extra spicy" and "no extra spicy" are not the same.
    words = _words(text)
    named = words & _NAMES[kind]
    less = words & _LESS
    more = words & (_EXTRA | _MORE[kind])
    known = _LESS | _EXTRA | _MORE[kind] | _MENU | _SOFT | _MUCH | _NOT | _FILLER
    if words - known - _NAMES[kind]:
        return ""
    if words & _NOT and "more" in words:
        return ""  # "No more" is about how many.
    if words & _NOT:
        clear = named or words & _MUCH or more
        return "less" if clear and not less and "extra" not in words else ""
    if less:
        return "" if more else "less"
    if more:
        return "extra"
    if words & _MENU:
        return "menu"
    if words & _SOFT:
        return "less"
    return "extra" if named else ""


def change(text: str, kind: str) -> str:
    """The level, if this can only be about a dish that is already in the cart.

    "Extra spicy" and "make it milder" are. "Spicy" on its own may be a search.
    """
    words = _words(text)
    named = words & (_NAMES[kind] | _MORE[kind] | {"milder"})
    how_much = words & (_LESS | _EXTRA | _MORE[kind] | _NOT | {"it", "this", "that"})
    return level(text, kind) if named and how_much else ""


def request(level: str, kind: str) -> str:
    """What the cart and the order say. Nothing means as on the menu."""
    return "" if level == "menu" else f"{level} {kind}"
