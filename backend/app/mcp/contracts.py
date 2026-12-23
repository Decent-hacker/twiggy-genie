from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    city: Literal["Bengaluru", "Mumbai", "Delhi", "Hyderabad", "Chennai", "Pune"]
    allergens: list[
        Literal["egg", "peanut", "tree_nut", "dairy", "soy", "shellfish", "gluten"]
    ] = Field(default_factory=list)
    budget: int = Field(default=500, gt=0, strict=True)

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
    dishes: list[Dish]


class Cart(BaseModel):
    quantities: dict[str, int]
    total: int
    eta_minutes: int


class Preview(Cart):
    confirmation_id: str
    expires_in_seconds: int
    needs_second_confirmation: bool


class Order(Cart):
    order_id: str
    status: str
