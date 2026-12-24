"""Current conditions for a catalogue city from Open-Meteo (no API key).

Only the city's public restaurant centroid is sent, never a user's address,
coordinates or message. A failed lookup returns None so the caller can say so
instead of guessing the weather.
"""

import logging
import re
from time import monotonic

import httpx

from app.genie.weather_rank import classify
from app.services.catalogue import centroid, dishes
from app.services.match import known

URL = "https://api.open-meteo.com/v1/forecast"
FRESH_SECONDS = 900
RETRY_SECONDS = 60
_cache: dict[str, tuple[float, tuple[str, float] | None]] = {}

_MENTION = re.compile(r"\b(?:weather|mausam)\b")


def mentioned(text: str) -> bool:
    return bool(_MENTION.search(text))


def food_only(query: str) -> str:
    """Drop a query such as "rainy weather food" that names nothing on a menu."""
    return query if query.strip().upper() in dishes or known(query) else ""


async def _fetch(city: str) -> tuple[str, float]:
    lat, lng = centroid(city)
    async with httpx.AsyncClient(timeout=3) as client:
        response = await client.get(
            URL,
            params={
                "latitude": round(lat, 2),
                "longitude": round(lng, 2),
                "current": "temperature_2m,weather_code",
            },
        )
    response.raise_for_status()
    now = response.json()["current"]
    temperature = now["temperature_2m"]
    return classify(temperature, now["weather_code"]), float(temperature)


async def current(city: str) -> tuple[str, float] | None:
    """(condition, °C) for a catalogue city, or None when it can't be verified."""
    cached = _cache.get(city)
    if cached and monotonic() < cached[0]:
        return cached[1]
    result = None
    try:
        result = await _fetch(city)
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        logging.getLogger(__name__).warning(
            "Weather lookup failed (%s)", type(error).__name__
        )
    ttl = FRESH_SECONDS if result else RETRY_SECONDS
    _cache[city] = (monotonic() + ttl, result)
    return result
