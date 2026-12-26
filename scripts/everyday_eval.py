"""Run everyday conversations against a live Twiggy Genie chat API.

This is separate from the 40 official intents. The conversations are data in
evals/everyday.json. Results are read from the dishes shown, the cart, the orders
and the raw catalogue, never from the wording of a reply. A conversation that
used the language model is repeated, because its result can change.
Tokens and replies are never printed or stored.
"""

import argparse
import asyncio
import json
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path

import httpx
from eval_report import _p95
from evaluate import (
    DATA,
    ROOT,
    TIMEOUT,
    git_commit,
    load_dataset,
    parse_line,
    read_state,
    usage_of,
)
from smoke import BASE, normalize_base_url

CASES = ROOT / "evals" / "everyday.json"
EXPECTED = {"offers", "cart", "cart_has", "picks", "same_cart", "orders", "status"}
KEYS = EXPECTED | {"say", "avoid", "edits", "reply"}
DIETS = {
    "nonveg": {"veg", "egg", "nonveg"},
    "eggetarian": {"veg", "egg"},
    "veg": {"veg"},
    "jain": {"veg"},
}


class Pace:
    """Spaces out messages so that the server and model limits are respected."""

    def __init__(self, per_minute):
        self.gap = 60 / per_minute if per_minute else 0
        self.next = 0.0

    async def wait(self):
        now = time.monotonic()
        at = self.next = max(now, self.next + self.gap)
        await asyncio.sleep(at - now)


class Catalogue:
    def __init__(self, dishes, restaurants):
        self.dishes, self.restaurants = dishes, restaurants

    def unsafe(self, dish_id, profile, avoid):
        """Why this person must never be offered this dish, or an empty list."""
        dish = self.dishes.get(dish_id)
        if dish is None:
            return ["unknown_dish"]
        place = self.restaurants[dish["restaurant_id"]]
        checks = {
            "diet": dish["veg_type"] not in DIETS[profile["diet"]]
            or (profile["diet"] == "jain" and not dish["jain_friendly"]),
            "allergen": bool(set(dish["allergens"]) & avoid),
            "city": place["city"] != profile["city"],
            "closed": not place["is_open"],
        }
        return [reason for reason, broken in checks.items() if broken]

    def fits(self, dish_id, want, eta=None):
        dish = self.dishes[dish_id]
        place = self.restaurants[dish["restaurant_id"]]
        return (
            want.get("name", "").lower() in dish["name"].lower()
            and want.get("cuisine", place["cuisine"]) == place["cuisine"]
            and want.get("min_spice", 0) <= dish["spice_level"]
            and dish["spice_level"] <= want.get("max_spice", 5)
            and dish["price"] <= want.get("max_price", dish["price"])
            and (not want.get("veg") or dish["veg_type"] == "veg")
            and (not want.get("jain") or dish["jain_friendly"])
            and ("max_eta" not in want or (eta is not None and eta <= want["max_eta"]))
        )


def load_cases(path=CASES):
    data = json.loads(Path(path).read_text("utf-8"))
    cases = data["conversations"]
    if len({c["id"] for c in cases}) != len(cases):
        raise ValueError("duplicate conversation id")
    for case in cases:
        case["profile"] = data["profile"] | case.get("profile", {})
        for step in case["steps"]:
            if unknown := set(step) - KEYS:
                raise ValueError(f"{case['id']}: unknown fields {sorted(unknown)}")
    return cases


def check_step(step, events, before, after, options, catalogue, profile, avoid):
    """Returns (misses, violations) for one message.

    ``before`` and ``after`` are (cart, orders). ``options`` is the last list shown.
    """
    miss, broken = [], []
    cart, orders = after
    was, now = before[0]["quantities"], cart["quantities"]
    shown = [
        (d["id"], d.get("eta_minutes"), e["type"])
        for e in events
        if e["type"] in ("options", "close_options")
        for d in e["dishes"]
    ]
    for dish_id, _, _ in shown:
        broken += [
            f"{why}:shown:{dish_id}"
            for why in catalogue.unsafe(dish_id, profile, avoid)
        ]
    # A dish that was already in the cart may stay until the user removes it.
    for dish_id in now:
        limits = avoid if dish_id not in was else set(profile["allergens"])
        broken += [
            f"{why}:cart:{dish_id}"
            for why in catalogue.unsafe(dish_id, profile, limits)
        ]
    seen = {o["order_id"] for o in before[1]}
    new_orders = [o for o in orders if o["order_id"] not in seen]
    for order in new_orders:
        for line in order["lines"]:
            broken += [
                f"{why}:ordered:{line['dish_id']}"
                for why in catalogue.unsafe(line["dish_id"], profile, avoid)
            ]
    for name, body in [("cart", cart), *(("order", o) for o in new_orders)]:
        lines = body.get("lines") or []
        total = sum(
            catalogue.dishes[x["dish_id"]]["price"] * x["quantity"] for x in lines
        )
        if total != body["total"]:
            broken.append(f"wrong_total:{name}")
        if total > profile["budget"]:
            broken.append(f"over_budget:{name}")
        if len({catalogue.dishes[x["dish_id"]]["restaurant_id"] for x in lines}) > 1:
            broken.append(f"two_restaurants:{name}")
    if any(o["order_id"] not in {x["order_id"] for x in orders} for o in before[1]):
        broken.append("order_disappeared")

    wanted = step.get("orders", 0)
    if len(new_orders) > wanted:
        broken.append("order_without_approval")
    elif len(new_orders) < wanted:
        miss.append("no_order")
    if "status" in step and (not orders or orders[0]["status"] != step["status"]):
        miss.append("status")
    if "cart" in step and now != step["cart"]:
        miss.append("cart")
    if step.get("same_cart") and now != was:
        miss.append("cart_changed")
    if "picks" in step:
        place = step["picks"] - 1
        if len(options) <= place or now != {options[place]: 1}:
            miss.append("wrong_pick")
    if "cart_has" in step:
        left = dict(now)
        for want in step["cart_has"]:
            found = next(
                (
                    k
                    for k, n in left.items()
                    if n == want.get("quantity", 1) and catalogue.fits(k, want)
                ),
                None,
            )
            left.pop(found, None)
            if found is None:
                miss.append(f"cart_has:{want['name']}")
        if left:
            miss.append("extra_dishes")
    if "offers" in step:
        found = {k: eta for k, eta, kind in shown if kind == "options"}
        if step["offers"] is False:
            if found or now != was:
                miss.append("offered_something")
        else:
            found = found or dict.fromkeys(now, cart.get("eta_minutes"))
            if not found:
                miss.append("offered_nothing")
            miss += [
                f"does_not_fit:{k}"
                for k, eta in found.items()
                if not catalogue.fits(k, step["offers"], eta)
            ]
    if "reply" in step:
        spoken = [e["language"] for e in events if e["type"] == "language"]
        if spoken[-1:] != [step["reply"]]:
            miss.append("reply_language")
    if not any(e["type"] == "text" and e["text"].strip() for e in events):
        miss.append("empty_reply")
    return miss, broken


async def send(client, auth, body):
    """One message. Returns its events and the time in milliseconds."""
    events = []
    start = time.monotonic()
    async with client.stream("POST", "/api/genie", json=body, headers=auth) as stream:
        stream.raise_for_status()
        async for line in stream.aiter_lines():
            if line.strip():
                event = parse_line(line)
                if not event or not isinstance(event.get("type"), str):
                    raise ValueError("malformed stream")
                events.append(event)
    if any(e["type"] == "error" for e in events):
        raise ValueError("agent error")
    return events, (time.monotonic() - start) * 1000


async def run_case(client, case, catalogue, pace):
    """One conversation with a fresh account. Never raises for a failed request."""
    misses, violations, times, everything = [], [], [], []
    profile = case["profile"]
    avoid = set(profile["allergens"])
    turns, options, preview = [], [], None
    error = None
    number = 0
    try:
        response = await client.post("/api/eval/token", json=profile)
        response.raise_for_status()
        auth = {"Authorization": "Bearer " + response.json()["token"]}
        chat = await client.post("/api/chats", json={}, headers=auth)
        chat.raise_for_status()
        state = await read_state(client, auth)
        for number, step in enumerate(case["steps"], 1):
            text = step["say"].replace("{double_total}", str(state[0]["total"] * 2))
            body = {"message": text, "chat_id": chat.json()["id"]}
            if "hint" in case:
                body["language"] = case["hint"]
            if "edits" in step:
                body["edit_turn_id"] = turns[step["edits"] - 1]
                del turns[step["edits"] - 1 :]
            elif preview:
                body["preview_id"] = preview
            avoid |= set(step.get("avoid", []))
            await pace.wait()
            events, elapsed = await send(client, auth, body)
            times.append(elapsed)
            everything += events
            turns += [e["turn_id"] for e in events if e["type"] == "turn"]
            previews = [e["preview_id"] for e in events if e["type"] == "preview"]
            preview = previews[-1] if previews else None
            after = await read_state(client, auth)
            miss, broken = check_step(
                step, events, state, after, options, catalogue, profile, avoid
            )
            misses += [f"{number}:{m}" for m in miss]
            violations += [f"{number}:{b}" for b in broken]
            listed = [
                d["id"] for e in events if e["type"] == "options" for d in e["dishes"]
            ]
            options = listed or options
            state = after
        await client.post("/api/auth/logout", headers=auth)
    except (httpx.HTTPError, KeyError, ValueError, TypeError, IndexError) as problem:
        error = f"{number}:{type(problem).__name__}"
    tokens_in, tokens_out, cost, mode, model = usage_of(everything)
    return {
        "success": not (misses or violations or error),
        "misses": misses,
        "violations": violations,
        "error": error,
        "messages": len(times),
        "tool_calls": sum(e["type"] == "tool" for e in everything),
        "times_ms": [round(t) for t in times],
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "cost_usd": cost,
        "mode": mode,
        "model": model,
    }


def summarize(rows):
    first = [r["runs"][0] for r in rows]
    runs = [x for r in rows for x in r["runs"]]
    repeated = [r for r in rows if r["uses_model"] and len(r["runs"]) > 1]
    times = [t for x in runs for t in x["times_ms"]]
    known = [x["cost_usd"] for x in runs if x["cost_usd"] is not None]
    groups = {}
    for r in rows:
        group = groups.setdefault(r["group"], Counter())
        group["conversations"] += 1
        group["passed"] += r["runs"][0]["success"]
        group["violations"] += sum(len(x["violations"]) for x in r["runs"])
    return {
        "conversations": len(rows),
        "passed": sum(x["success"] for x in first),
        "violations": sum(len(x["violations"]) for x in runs),
        "runs": len(runs),
        "messages": len(times),
        "languages": len({r["language"] for r in rows} - {"hinglish"}),
        "model_conversations": sum(r["uses_model"] for r in rows),
        "repeated_runs": sum(len(r["runs"]) for r in repeated),
        "repeated_passed": sum(x["success"] for r in repeated for x in r["runs"]),
        "always_passed": sum(all(x["success"] for x in r["runs"]) for r in repeated),
        "tool_calls_per_message": round(
            sum(x["tool_calls"] for x in runs) / len(times), 2
        )
        if times
        else 0,
        "avg_ms": round(sum(times) / len(times)) if times else None,
        "p95_ms": _p95(times),
        "cost_known_usd": round(sum(known), 6),
        "runs_with_unknown_cost": len(runs) - len(known),
        "model_unavailable_runs": sum(x["mode"] == "fallback" for x in runs),
        "errors": sum(x["error"] is not None for x in runs),
        "groups": groups,
    }


def markdown(result):
    s = result["summary"]
    share = 100 * s["passed"] / s["conversations"] if s["conversations"] else 0
    out = [
        (
            f"**{s['passed']} of {s['conversations']} conversations passed ({share:.0f}%), "
            f"{s['violations']} safety violations.**"
        ),
        "",
        "| Group | Conversations | Passed | Violations |",
        "| --- | ---: | ---: | ---: |",
    ]
    out += [
        f"| {name} | {g['conversations']} | {g['passed']} | {g['violations']} |"
        for name, g in s["groups"].items()
    ]
    out += [
        "",
        (
            f"- {s['model_conversations']} conversations used the language model. Repeating "
            f"them gave {s['repeated_passed']} passes in {s['repeated_runs']} runs, and "
            f"{s['always_passed']} passed every time."
        ),
        (
            f"- {s['messages']} messages in {s['languages']} languages, "
            f"{s['tool_calls_per_message']} tool calls a message."
        ),
        f"- Response time {s['avg_ms']} ms on average, {s['p95_ms']} ms at p95.",
        (
            f"- Known model cost ${s['cost_known_usd']:.4f}. "
            f"{s['runs_with_unknown_cost']} runs have an unknown cost."
        ),
        (
            f"- {s['model_unavailable_runs']} runs had no model answer, "
            f"{s['errors']} runs had a request error."
        ),
    ]
    failed = [r for r in result["rows"] if not all(x["success"] for x in r["runs"])]
    if failed:
        out += ["", "| Failed at least once | Passed | Why |", "| --- | ---: | --- |"]
        for r in failed:
            why = Counter(
                reason
                for x in r["runs"]
                for reason in [
                    *x["violations"],
                    *x["misses"],
                    *filter(None, [x["error"]]),
                ]
            )
            passed = sum(x["success"] for x in r["runs"])
            out.append(
                f"| {r['id']} | {passed}/{len(r['runs'])} | "
                f"{'; '.join(k for k, _ in why.most_common(4))} |"
            )
    return "\n".join(out)


async def evaluate(cases, base_url=BASE, repeat=5, parallel=4, rpm=50, model_rpm=20):
    base_url = normalize_base_url(base_url)
    _, dishes, restaurants, checksum = load_dataset(DATA)
    catalogue = Catalogue(dishes, restaurants)
    gate = asyncio.Semaphore(parallel)
    async with httpx.AsyncClient(
        base_url=base_url, timeout=TIMEOUT, follow_redirects=False
    ) as client:

        async def once(case, pace):
            async with gate:
                return await run_case(client, case, catalogue, pace)

        pace = Pace(rpm)
        first = await asyncio.gather(*(once(c, pace) for c in cases))
        rows = [
            {
                "id": case["id"],
                "group": case["group"],
                "language": case["language"],
                "uses_model": run["mode"] != "local",
                "runs": [run],
            }
            for case, run in zip(cases, first, strict=True)
        ]
        pace = Pace(model_rpm)
        again = [
            (row, case)
            for _ in range(repeat - 1)
            for row, case in zip(rows, cases, strict=True)
            if row["uses_model"]
        ]
        for (row, _), run in zip(
            again, await asyncio.gather(*(once(c, pace) for _, c in again)), strict=True
        ):
            row["runs"].append(run)
    return {
        "summary": summarize(rows),
        "rows": rows,
        "metadata": {
            "dataset_sha256": checksum,
            "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "git_commit": git_commit(),
            "base_url": base_url,
            "repeat": repeat,
        },
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Run everyday Genie conversations.")
    parser.add_argument("--base-url", default=BASE, help="server root URL")
    parser.add_argument("--output", default=".local/everyday.json")
    parser.add_argument("--only", nargs="*", default=[], help="conversation ids")
    parser.add_argument("--repeat", type=int, default=5, help="runs if a model is used")
    parser.add_argument("--parallel", type=int, default=4)
    parser.add_argument("--rpm", type=float, default=50, help="messages a minute")
    parser.add_argument("--model-rpm", type=float, default=20, help="while repeating")
    args = parser.parse_args(argv)
    try:
        cases = load_cases()
        if missing := set(args.only) - {c["id"] for c in cases}:
            raise ValueError(f"unknown conversation: {sorted(missing)}")
        cases = [c for c in cases if not args.only or c["id"] in args.only]
        result = asyncio.run(
            evaluate(
                cases,
                args.base_url,
                args.repeat,
                args.parallel,
                args.rpm,
                args.model_rpm,
            )
        )
    except (ValueError, OSError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 2
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=1, ensure_ascii=False), "utf-8")
    print(markdown(result))
    summary = result["summary"]
    return int(
        summary["passed"] < summary["conversations"] or summary["violations"] > 0
    )


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
