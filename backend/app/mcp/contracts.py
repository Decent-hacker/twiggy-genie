from typing import Literal, get_args

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    city: Literal["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]
    allergens: list[
        Literal["egg", "peanut", "tree_nut", "dairy", "soy", "shellfish", "gluten"]
    ] = Field(default_factory=list)
    budget: int = Field(default=500, gt=0, le=2147483647, strict=True)
    address: str = Field(default="", max_length=250)
    latitude: float | None = Field(default=None, ge=-90, le=90)
    longitude: float | None = Field(default=None, ge=-180, le=180)

    @model_validator(mode="after")
    def coordinates(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError("Supply latitude and longitude together")
        return self

    @field_validator("allergens", mode="before")
    @classmethod
    def normalize(cls, values):
        aliases = {
            "peanuts": "peanut",
            "eggs": "egg",
            "tree_nuts": "tree_nut",
            "milk": "dairy",
        }
        if isinstance(values, list):
            values = [
                v.strip().lower().replace(" ", "_").replace("-", "_")
                if isinstance(v, str)
                else ""
                for v in values
            ]
            return [aliases.get(v, v) for v in values]
        return values


Level = Literal["ask", "less", "menu", "extra"]  # "ask" is a question for each dish.
Cuisine = Literal[
    "Biryani",
    "Chinese",
    "Desserts",
    "Healthy",
    "North Indian",
    "Seafood",
    "South Indian",
    "Street Food",
]
Request = Literal["no onion", "no garlic", "no coriander", "less oil", "less salt"]
KITCHEN: tuple[str, ...] = get_args(Request)


class Preferences(BaseModel):
    """What the user likes. Every answer is optional.

    It changes what comes first and what the kitchen is asked for. It never decides
    which dish is safe or allowed: that is the diet and the allergens in ``Profile``.
    """

    model_config = ConfigDict(extra="forbid")
    spice: Level = "ask"
    sweet: Level = "ask"
    cuisines: list[Cuisine] = Field(default_factory=list)
    first: Literal["rating", "time", "price"] = "rating"
    kitchen: list[Request] = Field(default_factory=list)

    @field_validator("cuisines")
    @classmethod
    def in_one_order(cls, values):
        return sorted(set(values))

    @field_validator("kitchen")
    @classmethod
    def as_offered(cls, values):
        return [text for text in KITCHEN if text in values]

    def level(self, kind: str) -> Level:
        """The saved answer for a "spicy" or a "sweet" dish."""
        return self.sweet if kind == "sweet" else self.spice

    def order(self, cuisine: str, rating: float, price: int, eta: int) -> tuple:
        """Sort key: favourite food first, then what matters most to the user."""
        by = {
            "rating": (-rating, price),
            "time": (eta, -rating, price),
            "price": (price, -rating),
        }
        return (cuisine not in self.cuisines, *by[self.first])


class Account(Profile):
    """The saved profile, as its owner sees it."""

    preferences: Preferences


class Dish(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    price: int
    prep_minutes: int
    rating: float
    eta_minutes: int


class Menu(BaseModel):
    restaurant_id: str
    name: str
    cuisine: str
    rating: float
    travel_minutes: int
    dishes: list[Dish]


class CartLine(BaseModel):
    dish_id: str
    name: str
    quantity: int
    unit_price: int
    subtotal: int
    # What the user asked the kitchen for. Empty means as on the menu.
    taste: Literal["", "less spicy", "extra spicy", "less sweet", "extra sweet"] = ""


class Cart(BaseModel):
    quantities: dict[str, int]
    total: int
    eta_minutes: int
    # Older stored orders contain only quantities, totals and ETA.
    restaurant_id: str | None = None
    lines: list[CartLine] = Field(default_factory=list)
    # Requests for the whole order, from the user's profile.
    kitchen: list[str] = Field(default_factory=list)


SECOND_YES = (
    "Stop. Nothing is ordered yet. The total is above 2,000 INR, so the user has to"
    " confirm twice and their earlier yes does not cover this. Do not call place_order"
    " now. Tell them the total again, ask if they are sure, and wait for a second yes"
    " in a new message."
)


class Preview(Cart):
    confirmation_id: str
    expires_in_seconds: int
    needs_second_confirmation: bool
    # An AI that uses these tools reads this just before it decides what to do.
    next_step: str = (
        "Nothing is ordered yet. Show the items and the total to the user, ask if they"
        " want to order, and wait for their yes in a new message before place_order."
    )


OrderStatus = Literal[
    "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
]


class Order(Cart):
    order_id: str
    status: OrderStatus
