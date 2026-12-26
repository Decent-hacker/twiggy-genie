"""Decide whether a food request names a dish, a cuisine or a restaurant.

Restaurant names contain food words ("Dosa Junction 7", "Biryani Hub 96"). If
any catalogue dish carries the requested words, only dish names may match.
Otherwise a request for dosa could return that restaurant's desserts.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import lru_cache

from app.services.catalogue import dishes, restaurants


def base(name: str) -> str:
    """Dish name without its size or style, e.g. "Masala Dosa (Large)"."""
    return re.sub(r"\s*\(.*", "", name).casefold()


def _words(text: str) -> list[str]:
    # Plurals only: "dosas" and "noodles" compare as "dosa" and "noodle".
    return [
        w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w
        for w in re.findall(r"[^\W_]+|[,&+]", text.casefold())
    ]


def _has(query: list[str], name: str) -> bool:
    words = _words(name)
    return all(any(w.startswith(q) for w in words) for q in query)


NAMES = frozenset(base(d["name"]) for d in dishes.values())
PLACES = frozenset(
    text for r in restaurants.values() for text in (r["name"], r["cuisine"])
)
_NAMES = {tuple(_words(name)): name.casefold() for name in NAMES | PLACES}
_LENGTHS = sorted({len(words) for words in _NAMES}, reverse=True)
_FILLER = set(
    _words(
        "food meal dish dishes item lunch dinner breakfast snack cuisine light something "
        "some any please a an the good best tasty nice very really extra"
    )
)
_PHRASES = {
    ("not", "too", "spicy"): "mild",
    ("less", "spicy"): "mild",
    ("not", "spicy"): "mild",
    ("non", "spicy"): "mild",
    ("no", "spice"): "mild",
    ("no", "spicy"): "mild",
    ("pure", "veg"): "veg",
    ("non", "veg"): "nonveg",
    ("non", "vegetarian"): "nonveg",
}
# How people ask for a cuisine. Without this, "something sweet" looked for a
# restaurant with "Sweet" in its name.
_CUISINES = dict.fromkeys(("sweet", "meetha", "mithai"), "dessert")

# "no" also starts "noodles", so "no veg" would find veg noodles.
_NEGATIONS = {"no", "not", "non", "without"}


def name_words(text: str) -> list[str]:
    """Keep whole names together before removing filler or reading filters."""
    words = tuple(_words(text))
    result = []
    while words:
        for size in _LENGTHS:
            if name := _NAMES.get(words[:size]):
                result.append(name)
                words = words[size:]
                break
        else:
            if words[0] not in _FILLER:
                result.append(words[0])
            words = words[1:]
    return result


@dataclass(frozen=True)
class Query:
    parts: tuple[str, ...]
    min_spice: int
    max_spice: int
    veg: bool
    nonveg: bool
    jain: bool

    @property
    def unknown(self) -> str:
        """The first requested thing that no dish, cuisine or restaurant is called."""
        return next(
            (
                part
                for part in self.parts
                if _NEGATIONS & set(part.split()) or _kind(part) == "unknown"
            ),
            "",
        )

    @property
    def valid(self) -> bool:
        return (
            self.min_spice <= self.max_spice
            and not (self.veg and self.nonveg)
            and not self.unknown
        )


def understand(query: str) -> Query:
    words = tuple(name_words(query))
    parts: list[list[str]] = [[]]
    filters = set()
    while words:
        for size in (3, 2):
            if value := _PHRASES.get(words[:size]):
                filters.add(value)
                words = words[size:]
                break
        else:
            word, words = words[0], words[1:]
            if word in {"and", "&", "+", ","}:
                parts.append([])
            elif word in {"spicy", "mild", "veg", "vegetarian", "nonveg", "jain"}:
                filters.add(word)
            else:
                parts[-1].append(word)
    return Query(
        parts=tuple(
            _CUISINES.get(text, text) for part in parts if (text := " ".join(part))
        ),
        min_spice=4 if "spicy" in filters else 0,
        max_spice=2 if "mild" in filters else 5,
        veg=bool(filters & {"veg", "vegetarian", "jain"}),
        nonveg="nonveg" in filters,
        jain="jain" in filters,
    )


@lru_cache(maxsize=512)
def _kind(query: str) -> str:
    words = _words(query)
    if not words:
        return "any"
    if any(_has(words, name) for name in NAMES):
        return "dish"
    return "place" if any(_has(words, place) for place in PLACES) else "unknown"


def is_dish(query: str) -> bool:
    return _kind(query) == "dish"


def named(query: str, dish: str) -> bool:
    """Whether every word of the request appears in this dish name."""
    return _has(_words(query), dish)


def known(query: str) -> bool:
    parsed = understand(query)
    return bool(parsed.parts) and parsed.valid


def relevance(query: str) -> Callable[[str, str, str], int | None]:
    """Rank (dish, restaurant, cuisine): 0 exact dish, 1 match, None no match."""
    parsed = understand(query)
    if not parsed.valid:
        return lambda *_: None
    ranks = [part_rank(part) for part in parsed.parts or ("",)]

    def rank(dish: str, restaurant: str, cuisine: str) -> int | None:
        return min(
            (
                score
                for match in ranks
                if (score := match(dish, restaurant, cuisine)) is not None
            ),
            default=None,
        )

    return rank


def part_rank(query: str) -> Callable[[str, str, str], int | None]:
    kind, words = _kind(query), _words(query)

    def rank(dish: str, restaurant: str, cuisine: str) -> int | None:
        if kind == "dish":
            if not _has(words, dish):
                return None
            return 0 if sorted(_words(base(dish))) == sorted(words) else 1
        if kind == "place":
            return 1 if _has(words, restaurant) or _has(words, cuisine) else None
        return 1 if kind == "any" else None

    return rank
