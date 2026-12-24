"""Weather-aware dish ranking for Indian cities.

Pure and offline: no I/O, no catalogue access, no provider calls and no
third-party imports. The caller fetches the current conditions (temperature in
degrees Celsius and a WMO weather interpretation code) and passes them in.

``classify`` maps current conditions to one of four climates:

    rain   any drizzle, rain, showers or thunderstorm code, whatever the
           temperature (WMO 51-57, 61-67, 80-82, 95-99)
    hot    otherwise, temperature >= 32.0 C
    cool   otherwise, temperature < 20.0 C (snow and fog fall back to this
           temperature rule too)
    mild   everything else; ranking is left untouched

``rank_for_weather`` only reorders, exactly like ``daypart.rank_for_meal``. It
never drops, adds, mutates or invents candidates, so whatever eligibility
filtering the caller already applied (diet, allergens, budget, ETA) and the
incoming rating order survive: inside the fitting group and inside the rest
the original order is kept.
"""

import math
import re
from collections.abc import Iterable

RAIN, HOT, COOL, MILD = "rain", "hot", "cool", "mild"
CONDITIONS = (RAIN, HOT, COOL, MILD)

HOT_FROM_C = 32.0  # inclusive
COOL_BELOW_C = 20.0  # exclusive

# WMO code ranges (inclusive) that count as wet weather.
_RAIN_CODES = ((51, 57), (61, 67), (80, 82), (95, 99))

# Typical Indian dishes per climate, matched against the dish name only (whole
# words, optional plural "s"/"es", case-insensitive, any run of whitespace
# between words). MILD has no list: it never reorders.
_KEYWORDS: dict[str, tuple[str, ...]] = {
    RAIN: (
        "pakora",
        "pakoda",
        "pakode",
        "bhajia",
        "bhajiya",
        "bhajji",
        "kanda bhaji",
        "pav bhaji",
        "samosa",
        "kachori",
        "vada pav",
        "medu vada",
        "mirchi vada",
        "tikki",
        "bhutta",
        "roasted corn",
        "chai",
        "maggi",
        "momo",
        "thukpa",
        "manchow",
        "hot and sour",
        "soup",
        "khichdi",
        "jalebi",
    ),
    HOT: (
        "lassi",
        "chaas",
        "chhaas",
        "buttermilk",
        "raita",
        "curd",
        "dahi",
        "thandai",
        "falooda",
        "kulfi",
        "ice cream",
        "icecream",
        "gola",
        "nimbu pani",
        "lemonade",
        "shikanji",
        "jaljeera",
        "sharbat",
        "aam panna",
        "kokum",
        "rooh afza",
        "sattu",
        "coconut water",
        "tender coconut",
        "watermelon",
        "salad",
        "fruit custard",
        "rasmalai",
        "lemon rice",
        "cold coffee",
        "cold drink",
        "iced",
        "shake",
        "smoothie",
    ),
    COOL: (
        "gajar halwa",
        "halwa",
        "sarson",
        "makki",
        "dal makhani",
        "rogan josh",
        "butter chicken",
        "nihari",
        "paya",
        "undhiyu",
        "khichdi",
        "paratha",
        "gulab jamun",
        "jalebi",
        "gajak",
        "pinni",
        "kadha",
        "chai",
        "filter coffee",
        "hot coffee",
        "hot chocolate",
        "soup",
        "thukpa",
        "momo",
    ),
}

_PATTERNS = {
    climate: re.compile(
        r"(?<![a-z0-9])(?:"
        + "|".join(re.escape(word).replace(r"\ ", r"\s+") for word in words)
        + r")(?:e?s)?(?![a-z0-9])"
    )
    for climate, words in _KEYWORDS.items()
}


def _is_rain(weather_code: int) -> bool:
    return any(low <= weather_code <= high for low, high in _RAIN_CODES)


def classify(temp_c: float, weather_code: int) -> str:
    """Climate for current conditions: ``rain``, ``hot``, ``cool`` or ``mild``.

    Wet weather wins over temperature. Unknown weather codes are not an error:
    only the temperature then decides. Raises ValueError for a non-numeric,
    boolean, NaN or infinite temperature, or a non-integer weather code, since
    guessing would silently rank for the wrong climate.
    """
    if isinstance(temp_c, bool) or not isinstance(temp_c, (int, float)):
        raise ValueError(f"temp_c must be a number, got {temp_c!r}")  # noqa: TRY004
    if not math.isfinite(temp_c):
        raise ValueError(f"temp_c must be finite, got {temp_c!r}")
    if isinstance(weather_code, bool) or not isinstance(weather_code, int):
        raise ValueError(f"weather_code must be an int, got {weather_code!r}")  # noqa: TRY004
    if _is_rain(weather_code):
        return RAIN
    if temp_c >= HOT_FROM_C:
        return HOT
    if temp_c < COOL_BELOW_C:
        return COOL
    return MILD


def _fits(candidate: object, condition: str) -> bool:
    try:
        dish = candidate[0]  # type: ignore[index]
        name = dish.get("name")  # type: ignore[union-attr]
    except (TypeError, KeyError, IndexError, AttributeError):
        return False
    return isinstance(name, str) and bool(_PATTERNS[condition].search(name.casefold()))


def rank_for_weather(candidates: Iterable, condition: str) -> list:
    """Return the candidates with dishes typical for ``condition`` moved first.

    ``candidates`` are ``(dish dict, restaurant name)`` pairs, already
    eligibility-filtered and sorted by rating. The sort is stable, so the
    incoming order is kept inside the fitting group and inside the rest; for
    ``mild`` or when nothing fits the input order is returned unchanged. The
    same pair objects come back in a new list; none are added, dropped or
    modified. Malformed entries count as non-fitting rather than raising.
    Raises ValueError for a condition that ``classify`` cannot return.
    """
    if condition not in CONDITIONS:
        raise ValueError(f"unknown weather condition: {condition!r}")
    if condition == MILD:
        return list(candidates)
    return sorted(candidates, key=lambda pair: not _fits(pair, condition))
