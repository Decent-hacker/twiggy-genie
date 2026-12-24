from typing import Literal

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


class Cart(BaseModel):
    quantities: dict[str, int]
    total: int
    eta_minutes: int
    # Older stored orders contain only quantities, totals and ETA.
    restaurant_id: str | None = None
    lines: list[CartLine] = Field(default_factory=list)


class Preview(Cart):
    confirmation_id: str
    expires_in_seconds: int
    needs_second_confirmation: bool


OrderStatus = Literal[
    "PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"
]


class Order(Cart):
    order_id: str
    status: OrderStatus
