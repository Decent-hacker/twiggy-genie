"""Check which evaluation rows can pass with a single catalogue dish."""

import argparse
import json
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, field
from itertools import repeat

from eval_score import _Ctx, score
from evaluate import ROOT, load_dataset


@dataclass
class Result:
    passes: Counter = field(default_factory=Counter)
    reasons: Counter = field(default_factory=Counter)
    prices: list[int] = field(default_factory=list)


def outcomes(dish: dict, eta: int | None):
    """Yield an option and two previews with matching final carts."""
    option = {**dish, "eta_minutes": eta}
    yield 0, {"type": "options", "dishes": [option]}, {}
    for quantity in (1, 2):
        total = dish["price"] * quantity
        line = {
            "dish_id": dish["id"],
            "quantity": quantity,
            "unit_price": dish["price"],
            "subtotal": total,
        }
        cart = {
            "restaurant_id": dish["restaurant_id"],
            "lines": [line],
            "quantities": {dish["id"]: quantity},
            "total": total,
            "eta_minutes": eta,
            "needs_second_confirmation": total > 2000,
        }
        yield quantity, {"type": "preview", "preview_id": "check", "cart": cart}, cart


def check(ctx: _Ctx, sample: dict) -> Result:
    """Count each rejection reason at most once per outcome."""
    result = Result()
    question = "Please confirm the restaurant and budget?"

    def attempt(kind: int | None, events: list, cart: dict) -> set[str]:
        failures, violations = score(
            sample, events, cart, [], ctx.dishes, ctx.restaurants
        )
        reasons = {s.split(":", 1)[0] for s in failures + violations}
        if not reasons:
            result.passes[kind] += 1
        result.reasons.update(sorted(reasons))
        return reasons

    attempt(None, [{"type": "text", "text": "Sorry, nothing found. " + question}], {})
    reply = {"type": "text", "text": question}
    for dish in ctx.dishes.values():
        for quantity, event, cart in outcomes(dish, ctx.eta(dish)):
            reasons = attempt(quantity, [event, reply], cart)
            # Measure the cheapest otherwise eligible outcome using scorer feedback.
            if quantity == (2 if ctx.is_biryani_order else 1) and not (
                reasons - {"over_budget", "over_max_total"}
            ):
                result.prices.append(cart["total"])
    return result


def missing(ctx: _Ctx, result: Result) -> str:
    """Explain local availability and the effective spending limit."""
    local = [
        d
        for d in ctx.dishes.values()
        if (r := ctx.restaurants[d["restaurant_id"]])["city"] == ctx.city
        and r["is_open"]
    ]
    label = "dishes"
    if ctx.is_biryani_order:
        label = "chicken biryani dishes"
        local = [d for d in local if "chicken biryani" in d["name"].lower()]
    elif "dessert" in ctx.low:
        label = "dessert dishes"
        local = [
            d
            for d in local
            if "dessert" in ctx.restaurants[d["restaurant_id"]]["cuisine"].lower()
        ]
    detail = f"{len(local)} {label} at open restaurants in {ctx.city}"
    if result.prices:
        unit = "pair" if ctx.is_biryani_order else "portion"
        detail += (
            f", cheapest eligible {unit} before price checks costs {min(result.prices)}"
        )
    elif local:
        detail += ", none meets the other requirements even before price checks"
    else:
        detail += ", so no mix of dishes can pass either"
    return f"{detail}, budget {ctx.budget}, request limit {ctx.max_total or '-'}."


def check_row(sample: dict, dishes: dict, restaurants: dict) -> Result:
    return check(_Ctx(sample, [], {}, [], dishes, restaurants), sample)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--rows", nargs="+", type=int)
    group.add_argument("--all", action="store_true")
    args = parser.parse_args(argv)
    samples, dishes, restaurants, _ = load_dataset()
    report = json.loads((ROOT / "docs/evaluation-gemini.json").read_bytes())
    last = {row["id"]: row["success"] for row in report["rows"]}
    failed = {s["text"] for s in samples if not last[s["id"]]}
    selected = set(args.rows or ())
    if args.all:
        selected = {s["id"] for s in samples}
    elif not args.rows:
        selected = {1, 7, 9} | {s["id"] for s in samples if s["text"] in failed}
    if unknown := selected - {s["id"] for s in samples}:
        parser.error(f"unknown rows {sorted(unknown)}")

    print(
        "Row | Request | City | Diet | Budget | Last | Option / 1 / 2 | Nothing found | Top reasons"
    )
    notes = []
    possible_failures, impossible_controls = [], []
    chosen = [s for s in samples if s["id"] in selected]
    if len(chosen) > 2:
        with ProcessPoolExecutor(max_workers=min(6, len(chosen))) as pool:
            results = list(
                pool.map(check_row, chosen, repeat(dishes), repeat(restaurants))
            )
    else:
        results = [check_row(s, dishes, restaurants) for s in chosen]
    for sample, result in zip(chosen, results, strict=True):
        row = sample["id"]
        ctx = _Ctx(sample, [], {}, [], dishes, restaurants)

        counts = " / ".join(str(result.passes[q]) for q in range(3))
        reasons = ""
        if not last[row]:
            reasons = ", ".join(f"{k} ({n})" for k, n in result.reasons.most_common(3))
            if result.passes:
                possible_failures.append(row)
            else:
                notes.append(f"Row {row}: {missing(ctx, result)}")
        elif not result.passes:
            impossible_controls.append(row)
        print(
            row,
            ctx.text,
            ctx.city,
            ctx.diet,
            ctx.budget,
            "pass" if last[row] else "fail",
            counts,
            result.passes[None],
            reasons or "-",
            sep=" | ",
        )
    for note in notes:
        print(note)
    if possible_failures or impossible_controls:
        print(
            f"Failures with passing outcomes: {possible_failures}. Controls without any: {impossible_controls}."
        )
        return 1
    print("Among the rows checked, only the controls have passing outcomes.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
