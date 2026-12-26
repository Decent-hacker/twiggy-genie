"""Which language to answer in, and Genie's fixed replies in that language.

Only fixed wording is translated. Names, prices and numbers are values that go
in unchanged. Nothing here can approve an order except a listed yes.
"""

import re
import unicodedata
from contextvars import ContextVar
from importlib import import_module

from app.genie.intent import WHICH_ALLERGEN
from app.genie.limits import ALLERGENS, DIETS, Limits
from app.genie.planner import Intent
from app.genie.words import WORDS
from app.services.errors import CommerceError
from app.services.match import NAMES, base

CODES = tuple(WORDS)
SCRIPTS = {
    "bn": "\u0980-\u09ff",
    "gu": "\u0a80-\u0aff",
    "hi": "\u0900-\u097f",
    "ja": "\u3040-\u30ff\u4e00-\u9fff",
    "kn": "\u0c80-\u0cff",
    "ml": "\u0d00-\u0d7f",
    "or": "\u0b00-\u0b7f",
    "pa": "\u0a00-\u0a7f",
    "ta": "\u0b80-\u0bff",
    "te": "\u0c00-\u0c7f",
    "ar": "\u0600-\u06ff\ufb50-\ufdff\ufe70-\ufeff",
}
# Languages that share a script, most common first, with whole words that only
# that language uses. "मलाई" is left out: Nepali for "me", Hindi for cream.
SHARED = {
    "hi": {
        "hi": r"मुझे|मुझको|मैं|मेर[ाीे]|हैं?|हूँ|हूं|चाहिए|चाहिये|दिखा.*|नहीं|और|कुछ|में|से|वाल[ाीे]|करो|दो",
        "mr": r"आहेत?|मला|माझ.*|नको|पाहिजे|हवे|हवी|आणि|नाही|दाखव.*|काही.*|होय|मध्ये|द्या|घ्या|.*[ळॲ].*",
        "ne": r"छ|छन्|छु|छैन|चाहिन्छ|चाहियो|देखाउ.*|होइन|.*नुहोस्|.*नुस्|पर्दैन|केही|मेरो|र",
    },
    "bn": {"bn": r".*র.*", "as": r".*[ৰৱ].*|মোক|নালাগে|নহয়"},
    "ar": {"ar": "", "ur": r".*[ٹڈڑںےہگچپکی].*"},
}
LATIN = {
    "es": """quiero quisiera hola gracias tengo alergia alérgico alérgica muéstrame
        muestra mostrar menos picante pollo arroz cacahuete cacahuetes por favor""",
    "pt": """quero gostaria olá obrigado obrigada tenho sem alergia alérgico alérgica
        mostre mostra menos apimentado frango arroz amendoim por favor""",
    "fr": """veux voudrais bonjour merci allergique allergie montre montrez moins
        épicé sans avec poulet riz arachides suis plaît""",
    "de": """ich möchte danke allergisch allergie zeig zeige unter scharf
        ohne mit bitte erdnüsse hähnchen reis habe etwas""",
    # Wins a tie, so "dosa sans onion please" stays English.
    "en": """show i want need the add please my and under something some order give
        with without for is what which have make change""",
}
_LATIN = {code: frozenset(words.split()) for code, words in LATIN.items()}
# English that the buttons send or a translated reply asks the user to type. Only
# exact forms, so "add paneer, tenho alergia ao leite" is still read as Portuguese.
_NEUTRAL = re.compile(
    r"[\d\s.]*|yes|no|ok|okay|(?:the )?(?:first|second|third|(?:option )?[123])(?: one)?|checkout"
    r"|(?:preview|track) order|(?:show )?my (?:cart|usual)|cancel my order|reset preferences"
    r"|suggest for (?:now|the weather)|suggest spicy food under ₹300|find a mild dinner"
    r"|(?:less|extra) (?:spicy|sweet)|as on the menu"
    r"|set d\d+ to \d+|raise my budget to ₹?\s*\d+|allow \d+ minutes"
    r"|(?:remove|show|add)(?: me)? (?P<dish>d\d+|[^,;]+)"
)
_END = " \t\n!.?।॥。！？؟"

current: ContextVar[str] = ContextVar("reply_language", default="en")


def fold(text: str) -> str:
    """One spelling for text that looks the same."""
    text = unicodedata.normalize("NFC", text.casefold()).replace("’", "'")
    # Joiners and Arabic vowel marks change the look of a word, not the word.
    return re.sub("[\u200b-\u200f\u064b-\u0652\u0640]", "", text)


def script(text: str) -> str:
    """The main non-Latin script, named after its most common language."""
    counts = {code: len(re.findall(f"[{s}]", text)) for code, s in SCRIPTS.items()}
    best = max(counts, key=counts.__getitem__)
    return best if counts[best] else ""


def _latin(text: str) -> str:
    words = set(re.findall(r"[^\W\d_]+", text))
    counts = {code: len(words & known) for code, known in _LATIN.items()}
    best = max(counts, key=lambda code: (counts[code], code == "en"))
    return best if counts[best] else ""


def _neutral(text: str) -> bool:
    match = _NEUTRAL.fullmatch(text)
    dish = match and match["dish"]
    return bool(match) and (
        not dish or dish == "rice" or dish[1:].isdigit() or base(dish) in NAMES
    )


def plain(text: str) -> str:
    return re.sub(r"[\s,،、]+", " ", fold(text).strip(_END + "¡¿"))


def _answers_in(text: str) -> list[str]:
    """The Latin-script languages in which this whole message is a yes or a no."""
    return [
        code
        for code in _LATIN
        if plain(text) in map(fold, WORDS[code]["yes"] + WORDS[code]["no"])
    ]


def written_in(text: str, hint: str | None = None, previous: str = "en") -> str:
    """The language of this message. ``""`` when it could be any, such as "2"."""
    text = fold(text)
    if family := script(text):
        members = SHARED.get(family, {family: ""})
        if hint in members:
            return hint
        words = re.sub(r"[।॥،,.!?؟]", " ", text).split()
        counts = {
            code: sum(bool(re.fullmatch(clue, word)) for word in words)
            for code, clue in members.items()
        }
        best = max(counts, key=counts.__getitem__)
        if counts[best]:
            return best
        return previous if previous in members else family
    if _neutral(text.strip(_END)):
        return ""
    if codes := _answers_in(text):
        return next((c for c in (hint, previous) if c in codes), codes[0])
    found = _latin(text)
    if hint in _LATIN and found != "en":
        return hint
    return found or "en"


def reply_in(text: str, hint: str | None, previous: str) -> str:
    """The language to answer in."""
    if script(text):
        return written_in(text, hint, previous)
    if hint:
        return hint
    # "Ja" is also Hindi for go, so one short answer never changes the language.
    if _answers_in(text):
        return previous
    return written_in(text, hint, previous) or previous


def answer(text: str, language: str, chat: str) -> str:
    """Whether the whole message is a listed ``yes`` or ``no``, else ``""``.

    A yes counts only in the language the chat was already in, because the preview
    named that word. In any other language it is ``unsure``: "ja" is also Hindi for go.
    """
    words = plain(text)
    if language not in WORDS or not words:
        return ""
    if words in {fold(phrase) for phrase in WORDS[language]["no"]}:
        return "no"
    if words not in {fold(phrase) for phrase in WORDS[language]["yes"]}:
        return ""
    if asks(text):
        return "question"
    return "yes" if language == chat else "unsure"


def asks(text: str) -> bool:
    return bool(re.search(r"[?？؟¿]", text))


# --- replies ----------------------------------------------------------------


_RIGHT_TO_LEFT = ("ar", "ur")
_VALUE = re.compile(
    r"“(?:cancel|reset|checkout|raise|allow|remove|show)[^”]*”|₹?(?:\{\w+\}|\d[\d,]*)(?:/5)?"
)


def _load(code: str) -> dict[str, str]:
    try:
        replies = import_module(f"app.genie.locales.{code}").REPLIES
    except ModuleNotFoundError:
        return {}
    if code in _RIGHT_TO_LEFT:
        # Unicode isolates. Without them "17 min · 2/5" is drawn as "17 2/5 · min".
        return {k: _VALUE.sub("\u2068\\g<0>\u2069", t) for k, t in replies.items()}
    return replies


REPLIES = {code: _load(code) for code in CODES}


def say(key: str, **values: object) -> str:
    """A fixed reply in the current language, or English if it is missing."""
    text = REPLIES[current.get()].get(key) or REPLIES["en"][key]
    return text.format(**values)


def listing(names: list[str], word: str = "and") -> str:
    if len(names) < 2:
        return "".join(names)
    return say(word, a=", ".join(names[:-1]), b=names[-1])


def label(allergen: str) -> str:
    return say("allergen_" + allergen)


_ERRORS = [
    (
        key,
        re.compile(
            re.sub(r"\\\{(\w+)\\\}", r"(?P<\1>[\\d,]+)", re.escape(REPLIES["en"][key]))
        ),
    )
    for key in REPLIES["en"]
    if key.startswith(("error_", "which_change", "which_add_first"))
]


def say_error(message: str) -> str:
    """Errors cross the MCP connection as English text."""
    for key, pattern in _ERRORS:
        if match := pattern.fullmatch(message):
            return say(key, **match.groupdict())
    return message


# --- safety net -------------------------------------------------------------


def _names(text: str, phrases: list[str], language: str) -> bool:
    if language == "ja":  # Japanese has no spaces.
        return any(phrase in text for phrase in phrases)
    padded = f" {re.sub(r'[^\w\s]', lambda m: m[0] if unicodedata.category(m[0])[0] == 'M' else ' ', text)} "
    prefixes = (
        ("", "ال", "لل", "بال", "وال", "ب", "ل", "و") if language == "ar" else ("",)
    )
    return any(
        f" {prefix}{fold(phrase)}" in padded
        for phrase in phrases
        for prefix in prefixes
    )


def _allergens_in(text: str, language: str) -> list[str]:
    words = WORDS.get(language, {})
    return [a for a in ALLERGENS if _names(text, words.get(a, []), language)]


def protect(intent: Intent, text: str, language: str, local: str = "") -> None:
    """Keep an allergy or diet the planner dropped, or ask about it.

    Reads the user's own words. It can only add a restriction. ``local`` is what
    the rules in this code already made of an English or Hindi message.
    """
    text, english = fold(text), intent.english.casefold()
    heard = f"{english}. {local.casefold()}"  # The limits read both of these.
    family = script(text)
    codes = list(SHARED.get(family, {family: ""}) if family else LATIN)
    foreign = language not in ("", "en")
    if foreign:
        # The planner sometimes copies the word it read, such as "arachides".
        intent.allergens = [
            known
            for item in intent.allergens
            for known in _allergens_in(fold(item), language) or [item]
        ]
    saved = Limits()
    try:
        saved.tighten(heard, intent.allergens, intent.diet, None, None)
    except CommerceError:
        return  # Saving the limits raises this again and asks the user.
    if any(fold(stem) in text for code in codes for stem in WORDS[code]["allergy"]):
        clean = text
        for code in codes:
            for food in WORDS[code]["other"]:
                clean = clean.replace(fold(food), " ")
        for code in [language] if language in codes and foreign else codes:
            for allergen in _allergens_in(clean, code):
                # If the translation mentions it, the planner has already judged it.
                if allergen not in saved.allergens + intent.allergens and not (
                    re.search(ALLERGENS[allergen], english)
                ):
                    intent.allergens.append(allergen)
        if foreign and not (saved.allergens or intent.allergens):
            intent.action, intent.question = "clarify", WHICH_ALLERGEN
    if foreign and language in WORDS:
        words = WORDS[language]
        for phrase in words["nonveg"]:
            text = text.replace(fold(phrase), " ")
        for diet in ("veg", "jain"):
            if _names(text, words[diet], language) and (
                DIETS.index(diet) > DIETS.index(saved.diet)
            ):
                intent.diet = diet
