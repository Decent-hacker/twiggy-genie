"""Decide whether a food request names a dish, a cuisine or a restaurant.

Restaurant names contain food words ("Dosa Junction 7", "Biryani Hub 96"). If
any catalogue dish carries the requested words, only dish names may match.
Otherwise a request for dosa could return that restaurant's desserts.
"""

import re
from collections.abc import Callable
from functools import lru_cache

from app.services.catalogue import dishes, restaurants


def base(name: str) -> str:
    """Dish name without its size or style, e.g. "Masala Dosa (Large)"."""
    return re.sub(r"\s*\(.*", "", name).casefold()


def _words(text: str) -> list[str]:
    # Plurals only: "dosas" and "noodles" compare as "dosa" and "noodle".
    return [
        w[:-1] if len(w) > 3 and w.endswith("s") else w
        for w in re.findall(r"[^\W_]+", text.casefold())
    ]


def _has(query: list[str], name: str) -> bool:
    words = _words(name)
    return all(any(w.startswith(q) for w in words) for q in query)


NAMES = frozenset(base(d["name"]) for d in dishes.values())
PLACES = frozenset(
    text for r in restaurants.values() for text in (r["name"], r["cuisine"])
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
    return _kind(query) in {"dish", "place"}


def relevance(query: str) -> Callable[[str, str, str], int | None]:
    """Rank (dish, restaurant, cuisine): 0 exact dish, 1 match, None no match."""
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
