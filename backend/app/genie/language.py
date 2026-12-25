"""Which language to answer in, and Genie's fixed replies in that language.

Only fixed wording is translated. Names, prices and numbers are values that go
in unchanged. Nothing here can approve an order except a listed yes.
"""

import re
import unicodedata
from contextvars import ContextVar
from importlib import import_module

from app.genie.intent import WHICH_ALLERGEN
from app.genie.limits import ALLERGENS, Limits
from app.genie.planner import Intent
from app.genie.words import WORDS
from app.services.errors import CommerceError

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
        "mr": r"आहेत?|मला|माझ.*|नको|पाहिजे|हवे|हवी|आणि|नाही|दाखव.*|काही.*|होय|मध्ये|.*[ळॲ].*",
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
    "fr": """je veux voudrais bonjour merci allergique allergie montre montrez moins
        épicé sans avec poulet riz arachides suis plaît""",
    "de": """ich möchte hallo danke allergisch allergie zeig zeige unter scharf
        ohne mit bitte erdnüsse hähnchen reis bin habe etwas""",
    # Wins a tie, so "dosa sans onion please" stays English.
    "en": """show i want need the add please my and under something some order give
        with without for is what which have make change""",
}
_LATIN = {code: frozenset(words.split()) for code, words in LATIN.items()}
# English that the buttons send, or that a translated reply asks the user to type.
_NEUTRAL = re.compile(
    r"[\d\s.]*|yes|no|ok|okay|(?:the )?(?:first|second|third|[123])(?: one)?|checkout"
    r"|(?:preview|track) order|(?:show )?my (?:cart|usual)|cancel my order"
    r"|(?:set|remove|show|add) .+|suggest for (?:now|the weather)"
    r"|raise my budget to ₹?\s*\d+|allow \d+ minutes"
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


def _plain(text: str) -> str:
    return re.sub(r"[\s,،、]+", " ", fold(text).strip(_END + "¡¿"))


def _answers_in(text: str) -> list[str]:
    """The Latin-script languages in which this whole message is a yes or a no."""
    return [
        code
        for code in _LATIN
        if _plain(text) in map(fold, WORDS[code]["yes"] + WORDS[code]["no"])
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
    if _NEUTRAL.fullmatch(text.strip(_END)):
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


def answer(text: str, language: str, previous: str, hint: str | None) -> str:
    """``yes`` or ``no`` if the whole message is a listed answer, else ``""``."""
    plain = _plain(text)
    if language not in WORDS or not plain:
        return ""
    if plain in {fold(phrase) for phrase in WORDS[language]["no"]}:
        return "no"
    if plain not in {fold(phrase) for phrase in WORDS[language]["yes"]}:
        return ""
    # Trust "ja" only in a chat that is already in German.
    if language in _LATIN and language not in (previous, hint):
        return ""
    return "question" if re.search(r"[?？؟]", text) else "yes"


# --- replies ----------------------------------------------------------------


def _load(code: str) -> dict[str, str]:
    try:
        return import_module(f"app.genie.locales.{code}").REPLIES
    except ModuleNotFoundError:
        return {}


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


def protect(intent: Intent, text: str, language: str, local: str = "") -> None:
    """Keep an allergy or diet the planner dropped, or ask about it.

    Reads the user's own words. It can only add a restriction. ``local`` is what
    the rules in this code already made of a Hindi message.
    """
    words = WORDS.get(language, {})
    text, english = fold(text), f"{intent.english} {local}".casefold()
    family = script(text)
    kin = SHARED.get(family, {family: ""}) if family else [language]
    warned = any(fold(stem) in text for code in kin for stem in WORDS[code]["allergy"])
    if warned:
        for allergen, pattern in ALLERGENS.items():
            # If the translation mentions it, the planner has already judged it.
            if _names(text, words.get(allergen, []), language) and not re.search(
                pattern, english
            ):
                intent.allergens.append(allergen)
        probe = Limits()
        try:
            probe.tighten(english, intent.allergens, "", None, None)
        except CommerceError:
            return  # Saving the limits raises this again and asks the user.
        if not probe.allergens:
            intent.action, intent.question = "clarify", WHICH_ALLERGEN
    if not intent.diet and not re.search(r"veg|meat|jain", english):
        for phrase in words.get("nonveg", []):
            text = text.replace(fold(phrase), " ")
        if _names(text, words.get("veg", []), language):
            intent.diet = "veg"
