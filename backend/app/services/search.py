from dataclasses import replace

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.mcp.contracts import Dish, Menu, Preferences, Profile
from app.services.catalogue import menu, restaurants
from app.services.match import name_words, part_rank, understand


class Filters(BaseModel):
    model_config = ConfigDict(
        extra="forbid", str_strip_whitespace=True, allow_inf_nan=False
    )
    cuisine: str = Field(default="", max_length=100)
    veg: bool = False
    min_price: int = Field(default=0, ge=0)
    max_price: int | None = Field(default=None, ge=0)
    min_rating: float = Field(default=0, ge=0, le=5)
    max_eta_minutes: int | None = Field(default=None, ge=0)
    query: str = Field(default="", max_length=160)
    # The supplied catalogue includes level-zero dishes such as D0151.
    min_spice: int = Field(default=0, ge=0, le=5)
    max_spice: int = Field(default=5, ge=0, le=5)

    @model_validator(mode="after")
    def ordered_bounds(self):
        if self.max_price is not None and self.min_price > self.max_price:
            raise ValueError("Minimum price exceeds maximum price")
        if self.min_spice > self.max_spice:
            raise ValueError("Minimum spice exceeds maximum spice")
        return self


def search(
    profile: Profile, filters: Filters, likes: Preferences | None = None
) -> list[Menu]:
    """Return the three best matching dishes per open restaurant.

    ``likes`` decides what counts as best. It never adds or hides a restaurant.
    """
    likes = likes or Preferences()
    query = understand(filters.query)
    if filters.min_spice > 0 or filters.max_spice < 5:
        query = replace(query, min_spice=filters.min_spice, max_spice=filters.max_spice)
    if filters.veg:
        query = replace(query, veg=True, nonveg=False)
    if not query.valid:
        return []

    ranks = [part_rank(part) for part in query.parts or ("",)]
    cuisine = " ".join(name_words(filters.cuisine))
    results = []
    for key, r in restaurants.items():
        if (
            not r["is_open"]
            or r["city"] != profile.city
            or cuisine not in r["cuisine"].casefold()
            or r["rating"] < filters.min_rating
        ):
            continue
        result = menu(profile, key)
        eligible = [
            d
            for d in result.dishes
            if (not query.veg or d.veg_type == "veg")
            and (not query.nonveg or d.veg_type != "veg")
            and (not query.jain or d.jain_friendly)
            and filters.min_price <= d.price
            and (filters.max_price is None or d.price <= filters.max_price)
            and (
                filters.max_eta_minutes is None
                or d.eta_minutes <= filters.max_eta_minutes
            )
            and query.min_spice <= d.spice_level <= query.max_spice
        ]
        # Reserve one spot per requested dish before filling any spare spots.
        best: dict[str, Dish] = {}
        matches = []
        complete = True
        for rank in ranks:
            part = [
                (
                    score,
                    likes.order(result.cuisine, d.rating, d.price, d.eta_minutes),
                    d.id,
                    d,
                )
                for d in eligible
                if (score := rank(d.name, result.name, result.cuisine)) is not None
            ]
            if not part:
                complete = False
                continue
            first = min(part)[-1]
            best[first.id] = first
            matches.extend(part)
        if best:
            for *_, dish in sorted(matches):
                best[dish.id] = dish
            result.dishes = list(best.values())[:3]
            other = result.cuisine not in likes.cuisines
            results.append((not complete, other, -result.rating, key, result))
    return [row[-1] for row in sorted(results)]
