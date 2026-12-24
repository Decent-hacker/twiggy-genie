from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.mcp.contracts import Menu, Profile
from app.services.catalogue import menu, restaurants
from app.services.match import relevance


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


def search(profile: Profile, filters: Filters) -> list[Menu]:
    """Return the three best matching dishes per open restaurant."""
    results = []
    rank = relevance(filters.query)
    cuisine = filters.cuisine.casefold()
    for key, r in restaurants.items():
        if (
            not r["is_open"]
            or r["city"] != profile.city
            or cuisine not in r["cuisine"].casefold()
            or r["rating"] < filters.min_rating
        ):
            continue
        result = menu(profile, key)
        matches = [
            (score, d)
            for d in result.dishes
            if (score := rank(d.name, result.name, result.cuisine)) is not None
            and (not filters.veg or d.veg_type == "veg")
            and filters.min_price <= d.price
            and (filters.max_price is None or d.price <= filters.max_price)
            and (
                filters.max_eta_minutes is None
                or d.eta_minutes <= filters.max_eta_minutes
            )
            and filters.min_spice <= d.spice_level <= filters.max_spice
        ]
        if matches:
            matches.sort(key=lambda m: (m[0], -m[1].rating, m[1].price, m[1].id))
            result.dishes = [d for _, d in matches[:3]]
            results.append(result)
    return sorted(results, key=lambda r: (-r.rating, r.restaurant_id))
