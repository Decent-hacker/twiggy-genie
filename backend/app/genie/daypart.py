"""Time-aware meal recommendations in Indian Standard Time.

Pure and offline: no I/O, no catalogue access and no third-party imports. The
zone is a fixed UTC+05:30 offset (India has no daylight saving), so no tz
database is needed on any platform.

Windows (IST, start inclusive, end exclusive):
    breakfast   05:00-11:00
    lunch       11:00-15:00
    snack       15:00-19:00
    dinner      19:00-23:00
    late night  23:00-05:00 (wraps midnight)

``rank_for_meal`` only reorders. It never drops, adds, mutates or invents
candidates, so whatever eligibility filtering the caller already applied
(diet, allergens, budget, ETA) is preserved exactly.
"""

import re
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30), "IST")

BREAKFAST, LUNCH, SNACK, DINNER, LATE_NIGHT = (
    "breakfast",
    "lunch",
    "snack",
    "dinner",
    "late night",
)
MEALS = (BREAKFAST, LUNCH, SNACK, DINNER, LATE_NIGHT)

# (first hour inclusive, meal); anything before 05:00 or from 23:00 is late night.
_WINDOWS = ((5, BREAKFAST), (11, LUNCH), (15, SNACK), (19, DINNER), (23, LATE_NIGHT))

# Recognizable Indian dish words per daypart, matched against the dish name
# only (whole words, optional plural "s"/"es", case-insensitive).
_KEYWORDS: dict[str, tuple[str, ...]] = {
    BREAKFAST: (
        "idli",
        "dosa",
        "uttapam",
        "vada",
        "upma",
        "poha",
        "paratha",
        "poori",
        "puri bhaji",
        "luchi",
        "misal",
        "bhurji",
        "thepla",
        "dhokla",
        "khaman",
        "appam",
        "pongal",
        "sheera",
        "omelette",
        "omelet",
        "jalebi",
        "chai",
        "chole bhature",
    ),
    LUNCH: (
        "thali",
        "biryani",
        "pulao",
        "rice",
        "chawal",
        "dal",
        "daal",
        "rajma",
        "chole",
        "kadhi",
        "sambar",
        "khichdi",
        "sabzi",
        "curry",
        "roti",
        "paneer",
    ),
    SNACK: (
        "samosa",
        "pakora",
        "pakoda",
        "bhajia",
        "kachori",
        "chaat",
        "pani puri",
        "golgappa",
        "bhel",
        "sev puri",
        "vada pav",
        "pav bhaji",
        "dabeli",
        "tikki",
        "cutlet",
        "sandwich",
        "momo",
        "maggi",
        "roll",
        "chai",
    ),
    DINNER: (
        "dal makhani",
        "butter chicken",
        "paneer butter masala",
        "tikka masala",
        "palak paneer",
        "malai kofta",
        "rogan josh",
        "kadai",
        "korma",
        "tandoori",
        "naan",
        "roti",
        "biryani",
        "pulao",
        "khichdi",
        "dal",
        "daal",
        "curry",
        "paneer",
        "thali",
    ),
    LATE_NIGHT: (
        "biryani",
        "kathi roll",
        "roll",
        "paratha",
        "pav bhaji",
        "kebab",
        "kabab",
        "tikka",
        "khichdi",
        "maggi",
        "momo",
        "bhurji",
        "samosa",
        "chai",
        "gulab jamun",
        "rasmalai",
        "kulfi",
        "jalebi",
    ),
}

_PATTERNS = {
    meal: re.compile(
        r"(?<![a-z0-9])(?:"
        + "|".join(re.escape(word).replace(r"\ ", r"\s+") for word in words)
        + r")(?:e?s)?(?![a-z0-9])"
    )
    for meal, words in _KEYWORDS.items()
}


def _now() -> datetime:
    return datetime.now(IST)


def meal_at(moment: datetime) -> str:
    """Meal for an aware datetime, converted to IST first.

    Raises ValueError for a naive datetime: guessing its zone would silently
    shift the answer by hours.
    """
    if not isinstance(moment, datetime) or moment.utcoffset() is None:
        raise ValueError("meal_at needs a timezone-aware datetime")
    hour = moment.astimezone(IST).hour
    meal = LATE_NIGHT
    for start, name in _WINDOWS:
        if hour >= start:
            meal = name
    return meal


def meal_now() -> str:
    """Meal for the current moment in IST."""
    return meal_at(_now())


def _fits(candidate: object, meal: str) -> bool:
    try:
        dish = candidate[0]  # type: ignore[index]
        name = dish.get("name")  # type: ignore[union-attr]
    except (TypeError, KeyError, IndexError, AttributeError):
        return False
    return isinstance(name, str) and bool(_PATTERNS[meal].search(name.casefold()))


def rank_for_meal(candidates: Iterable, meal: str) -> list:
    """Return the candidates with dishes typical for ``meal`` moved first.

    ``candidates`` are ``(dish dict, restaurant name)`` pairs, already
    eligibility-filtered and sorted by rating. The sort is stable, so inside
    the fitting group and inside the rest the incoming order (rating) is kept;
    with no fitting dish the input order is returned unchanged. The same pair
    objects come back in a new list; none are added, dropped or modified.
    Malformed entries count as non-fitting rather than raising.
    """
    if meal not in _PATTERNS:
        raise ValueError(f"unknown meal: {meal!r}")
    return sorted(candidates, key=lambda pair: not _fits(pair, meal))
