import json
from collections import Counter

from download_dataset import DATA


def validate():
    restaurants, dishes, intents = [
        json.loads((DATA / f"{name}.json").read_text(encoding="utf-8"))
        for name in ("restaurants", "dishes", "intents")
    ]
    for rows, prefix, width, size in [
        (restaurants, "R", 3, 120),
        (dishes, "D", 4, 3000),
    ]:
        if sorted(x["id"] for x in rows) != [
            f"{prefix}{n:0{width}}" for n in range(1, size + 1)
        ]:
            raise ValueError(f"Invalid {prefix} IDs")
    if Counter(x["restaurant_id"] for x in dishes) != {
        r["id"]: 25 for r in restaurants
    }:
        raise ValueError("Broken menu links")
    if len({r["city"] for r in restaurants}) != 6 or any(
        type(r["is_open"]) is not bool for r in restaurants
    ):
        raise ValueError("Invalid restaurant data")
    if any(
        d["veg_type"] not in ("veg", "egg", "nonveg")
        or not isinstance(d["allergens"], list)
        or type(d["jain_friendly"]) is not bool
        or d["price"] <= 0
        or d["prep_minutes"] <= 0
        for d in dishes
    ):
        raise ValueError("Invalid dish data")
    if sorted(i["id"] for i in intents) != list(range(1, 41)) or not all(
        i["text"] and i["profile"] and i["expect"] for i in intents
    ):
        raise ValueError("Invalid intents")
    print("120 restaurants, 3000 dishes, 40 intents validated")
    return restaurants, dishes


if __name__ == "__main__":
    validate()
