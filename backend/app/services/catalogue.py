import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from math import asin, ceil, cos, radians, sin, sqrt
from pathlib import Path

from app.mcp.contracts import Dish, Menu, Profile
from app.services.errors import Unavailable

DB = Path(__file__).resolve().parents[3] / "data/catalogue.sqlite"


def load():
    with closing(sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)) as db:
        restaurants = {
            k: json.loads(v)
            for k, v in db.execute("SELECT id,payload FROM restaurants")
        }
        dishes = {
            k: json.loads(v) for k, v in db.execute("SELECT id,payload FROM dishes")
        }
    return restaurants, dishes


restaurants, dishes = load()
menus: dict[str, list[dict]] = defaultdict(list)
for dish in dishes.values():
    menus[dish["restaurant_id"]].append(dish)


def centroid(city):
    rows = [r for r in restaurants.values() if r["city"] == city]
    return [sum(r[key] for r in rows) / len(rows) for key in ("lat", "lng")]


def travel(row, profile: Profile | None = None):
    if profile and profile.latitude is not None and profile.longitude is not None:
        lat, lng = radians(profile.latitude), radians(profile.longitude)
    else:
        lat, lng = map(radians, centroid(row["city"]))
    other, lon = map(radians, (row["lat"], row["lng"]))
    h = sin((lat - other) / 2) ** 2 + cos(lat) * cos(other) * sin((lng - lon) / 2) ** 2
    return ceil(2 * 6371 * asin(sqrt(min(h, 1))) * 60 / 25)


def allowed(profile: Profile, dish: dict) -> bool:
    diet = profile.diet
    kind = dish["veg_type"]
    return (
        (kind == "veg" or diet == "nonveg" or (diet == "eggetarian" and kind == "egg"))
        and (diet != "jain" or dish["jain_friendly"])
        and not set(profile.allergens).intersection(dish["allergens"])
    )


def menu(profile: Profile, restaurant_id: str) -> Menu:
    r = restaurants.get(restaurant_id)
    if not r or r["city"] != profile.city or not r["is_open"]:
        raise Unavailable("Restaurant unavailable")
    minutes = travel(r, profile)
    matches = [
        Dish(**d, eta_minutes=d["prep_minutes"] + minutes)
        for d in menus[restaurant_id]
        if allowed(profile, d) and d["price"] <= profile.budget
    ]
    return Menu(
        restaurant_id=restaurant_id,
        name=r["name"],
        cuisine=r["cuisine"],
        rating=r["rating"],
        travel_minutes=minutes,
        dishes=matches,
    )
