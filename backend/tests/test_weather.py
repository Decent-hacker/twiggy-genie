import asyncio

import httpx
import pytest
from test_auth import call
from test_genie import login, turn

from app.genie import weather
from app.genie.language import REPLIES
from app.genie.weather_rank import CONDITIONS, HOT, MILD, RAIN, rank_for_weather
from app.services.catalogue import dishes


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    weather._cache.clear()
    yield
    weather._cache.clear()


def fake(monkeypatch, result):
    seen = []

    async def current(city):
        seen.append(city)
        return result

    monkeypatch.setattr(weather, "current", current)
    return seen


def serve(monkeypatch, handler):
    client = httpx.AsyncClient

    def build(**kwargs):
        return client(transport=httpx.MockTransport(handler), **kwargs)

    monkeypatch.setattr(weather.httpx, "AsyncClient", build)


def test_every_ranked_condition_matches_real_dishes():
    pairs = [(d, "") for d in dishes.values()]
    for condition in set(CONDITIONS) - {MILD}:
        assert rank_for_weather(pairs, condition) != pairs, condition


def test_lookup_sends_only_city_position_and_caches(monkeypatch):
    urls = []

    def handler(request):
        urls.append(request.url)
        now = {"temperature_2m": 27.4, "weather_code": 61}
        return httpx.Response(200, json={"current": now})

    serve(monkeypatch, handler)
    for _ in range(2):
        assert asyncio.run(weather.current("Mumbai")) == (RAIN, 27.4)
    assert len(urls) == 1
    assert set(urls[0].params) == {"latitude", "longitude", "current"}
    assert urls[0].params["latitude"] == "19.06"


@pytest.mark.parametrize(
    "reply",
    [
        httpx.Response(500),
        httpx.Response(200, text="not json"),
        httpx.Response(200, json=[]),
        httpx.Response(200, json={"current": {}}),
        httpx.Response(
            200, json={"current": {"temperature_2m": None, "weather_code": 1}}
        ),
        None,
    ],
)
def test_lookup_failure_is_unknown(monkeypatch, reply):
    def handler(request):
        if reply is None:
            raise httpx.ConnectError("offline")
        return reply

    serve(monkeypatch, handler)
    assert asyncio.run(weather.current("Pune")) is None


def test_suggestion_ranks_without_touching_cart(client, monkeypatch):
    seen = fake(monkeypatch, (RAIN, 24.6))
    t = login(client)
    r = turn(client, t, "suggest for the weather")
    assert seen == ["Bengaluru"]
    assert "Bengaluru is 25°C and raining" in r["reply"]
    assert "Open-Meteo" in r["reply"]
    assert "add_to_cart" not in r["tools"] and "preview" not in r
    first = dishes[r["options"]["dishes"][0]["id"]]
    assert rank_for_weather([(first, "")], RAIN)
    assert any(w in first["name"] for w in ("Vada", "Bhaji", "Khichdi", "Paratha"))
    assert call(client, t, "view_cart")["quantities"] == {}
    # The chosen option is the dish that was shown.
    picked = turn(client, t, "1")
    assert list(picked["cart"]["cart"]["quantities"]) == [first["id"]]


@pytest.mark.parametrize(
    ("message", "language"),
    [
        ("suggest something for this weather under 250, no peanuts", "en"),
        ("mausam ke hisaab se kuch dikhao 250 ke andar, moongfali nahi", "en"),
        ("मौसम के हिसाब से कुछ दिखाओ 250 के अंदर, मूंगफली नहीं", "hi"),
    ],
)
def test_filters_still_apply(client, monkeypatch, message, language):
    fake(monkeypatch, (HOT, 36.0))
    r = turn(client, login(client, allergens=[]), message)
    shown = REPLIES[language]["weather_hot"].format(city="Bengaluru", degrees="36")
    assert "36°C" in shown and shown in r["reply"], r["reply"]
    assert r["options"]["dishes"]
    for option in r["options"]["dishes"]:
        dish = dishes[option["id"]]
        assert dish["price"] <= 250 and "peanut" not in dish["allergens"]


def test_failure_is_disclosed(client, monkeypatch):
    fake(monkeypatch, None)
    r = turn(client, login(client), "suggest for the weather")
    assert r["reply"].startswith("I couldn’t check the weather")
    assert "°C" not in r["reply"] and r["options"]["dishes"]


def test_other_messages_never_look_up_weather(client, monkeypatch):
    seen = fake(monkeypatch, (RAIN, 20.0))
    t = login(client)
    turn(client, t, "show me biryani")
    turn(client, t, "suggest for now")
    assert seen == []


def test_unknown_allergy_is_still_asked(client, monkeypatch):
    fake(monkeypatch, (RAIN, 20.0))
    r = turn(client, login(client), "suggest for the weather, allergic to mustard")
    assert r["reply"] == "Which listed allergen should I exclude?"


def test_food_only():
    assert weather.food_only("samosa weather") == ""
    assert weather.food_only("rainy weather food") == ""
    assert weather.food_only("Pav Bhaji") == "Pav Bhaji"
    assert weather.food_only("D0001") == "D0001"
    assert weather.food_only("") == ""
