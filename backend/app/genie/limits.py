import re

from pydantic import BaseModel, Field

from app.mcp.contracts import Profile
from app.services.catalogue import allowed, dishes
from app.services.errors import CommerceError

DIETS = ["nonveg", "eggetarian", "veg", "jain"]
ALLERGENS = {
    "peanut": r"peanuts?|groundnuts?|moongphali",
    "tree_nut": r"tree[ _-]?nuts?|cashews?|almonds?|walnuts?",
    "dairy": r"dairy|milk|lactose",
    "shellfish": r"shellfish|prawns?|shrimp|crab",
    "egg": r"eggs?",
    "gluten": r"gluten|wheat",
    "soy": r"soy(?:a)?",
}


class Limits(BaseModel):
    budget: int | None = None
    eta: int | None = None
    allergens: list[str] = Field(default_factory=list)
    diet: str = "nonveg"
    # Dish id to "less spicy" and so on. A request to the kitchen, not a limit, but
    # it lives and ends with the same cart.
    tastes: dict[str, str] = Field(default_factory=dict)

    def apply(self, profile: Profile) -> Profile:
        diet = max((self.diet, profile.diet), key=DIETS.index)
        return profile.model_copy(
            update={
                "diet": diet,
                "budget": min(
                    profile.budget,
                    self.budget if self.budget is not None else profile.budget,
                ),
                "allergens": sorted(set(profile.allergens + self.allergens)),
            }
        )

    def validate_items(
        self, profile: Profile, items: dict[str, int], total: int, eta: int
    ):
        active = self.apply(profile)
        if any(not allowed(active, dishes[key]) for key in items):
            raise CommerceError(
                "This cart conflicts with your dietary restrictions. Remove the conflicting dish first."
            )
        if total > active.budget:
            raise CommerceError(f"That exceeds your ₹{active.budget} budget.")
        if self.eta is not None and eta > self.eta:
            raise CommerceError(f"That would take longer than {self.eta} minutes.")

    def tighten(
        self,
        text: str,
        allergens: list[str],
        diet: str,
        budget: int | None,
        eta: int | None,
    ):
        restrictions = set(self.allergens)
        for item in allergens:
            name = re.sub(r"[ _-]+free$", "", item.strip().lower())
            if name in ("nut", "nuts"):
                restrictions.update(("tree_nut", "peanut"))
                continue
            match = next(
                (k for k, v in ALLERGENS.items() if re.fullmatch(v, name)), None
            )
            if not match:
                raise CommerceError(
                    "I can’t verify that allergy from the menu. Which listed allergen should I exclude?"
                )
            restrictions.add(match)
        for name, pattern in {**ALLERGENS, "nuts": "nuts?"}.items():
            if re.search(
                rf"\b(?:no|without|avoid|exclude|allergic to|allergy to|bina)\b[^.,;]{{0,36}}?\b(?:{pattern})\b|\b(?:{pattern})[ -]?(?:free|allergy|nahi)\b",
                text,
            ):
                restrictions.update(
                    ("tree_nut", "peanut") if name == "nuts" else (name,)
                )
        self.allergens = sorted(restrictions)
        # An explicit vegetarian request with a dairy exclusion can be misclassified.
        if (
            diet.lower() == "vegan"
            and re.search(r"\bveg(?:etarian)?\b", text)
            and "dairy" in restrictions
        ):
            diet = "veg"
        for value in (text, diet.lower()):
            if "vegan" in value:
                raise CommerceError(
                    "This menu has no verified vegan label. I can’t guarantee a vegan meal."
                )
            if "jain" in value:
                self.diet = "jain"
            elif re.search(
                r"\bveg(?:etarian)?\b", re.sub(r"non[ -]?veg(?:etarian)?", "", value)
            ):
                self.diet = max(self.diet, "veg", key=DIETS.index)
            elif "eggetarian" in value:
                self.diet = max(self.diet, "eggetarian", key=DIETS.index)
        for field, number in [("budget", budget), ("eta", eta)]:
            if number is not None:
                old = getattr(self, field)
                setattr(self, field, min(old, number) if old is not None else number)
