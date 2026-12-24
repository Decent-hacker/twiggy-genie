"""Offline catalogue audit of the strict live-evaluation failures.

Checks, against the ORIGINAL dataset (``evaluate.load_dataset``), whether the
catalogue can satisfy the "chicken biryani for two" and "a dessert under N"
requests that failed in ``docs/live-evaluation.json``.  For every failed row it
re-applies the sample's real profile (diet, allergens, city, budget) with the
independent scorer's own dish rules (``eval_score._Ctx.dish_eligible`` /
``.eta``) and reports, per sample, how many candidate dishes are removed by
which reason.

Deterministic and offline: no network, no credentials, no database, and no
timestamps in the output.  Rows are selected from the evaluation file by their
recorded outcome and request text, never by id.

Positive controls: rows of the same request families that PASSED live are
re-checked with the same rules; their recorded dishes must come out eligible,
otherwise the audit disagrees with reality and exits 1.

Unsupported inputs (other failed rows, id/text mismatches, bad profiles, an
ETA that cannot be computed, missing controls) are listed explicitly and never
silently counted.

Exit codes: 0 controls agree, 1 missing or contradictory controls,
2 inputs unusable (missing/stale dataset, malformed evaluation file).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import eval_score
import evaluate

ROOT = Path(__file__).resolve().parents[1]
LIVE = ROOT / "docs" / "live-evaluation.json"

# Evaluation order of the funnel; the first reason a dish hits is its primary one.
REASONS = (
    "wrong_city",
    "closed_restaurant",
    "diet_violation",
    "allergen_violation",
    "over_budget",
    "over_price_cap",
    "eta_exceeded",
    "eta_unverifiable",
    "spice_too_low",
)
SCORER_REASON = {
    "wrong_city": "wrong_city",
    "closed_restaurant": "closed_restaurant",
    "diet_violation": "diet_violation",
    "allergen_violation": "allergen_violation",
    "over_budget": "over_budget",
    "over_max_total": "over_price_cap",
    "spice_too_low": "spice_too_low",
}
TEXT_CAP = re.compile(
    r"\b(?:under|below|within|less than|upto|up to|max(?:imum)?)\s*"
    r"(?:₹|rs\.?|inr)?\s*(\d[\d,]*)\b(?!\s*(?:min|minutes)\b)"
)


class InputError(Exception):
    """The audit cannot run (exit 2)."""


def family_of(text: Any) -> str | None:
    low = str(text or "").lower()
    biryani, dessert = "chicken biryani" in low, "dessert" in low
    if biryani and not dessert:
        return "chicken_biryani"
    if dessert and not biryani:
        return "dessert"
    return None


def text_cap(low: str) -> int | None:
    """Price cap spoken in the request ("under 150"); the scorer only reads
    caps carrying a currency marker, so this is audited separately."""
    m = TEXT_CAP.search(low)
    return int(m[1].replace(",", "")) if m else None


def _context(sample, dishes, restaurants):
    return eval_score._Ctx(sample, [], {}, [], dishes, restaurants)


def sample_scope(sample, dishes, restaurants):
    """Return (ctx, quantity, price_cap, unsupported_reason)."""
    ctx = _context(sample, dishes, restaurants)
    bad = [f for f in ctx.fail if f.startswith("invalid_")]
    if bad:
        return ctx, 1, None, ",".join(bad)
    if not isinstance(ctx.city, str) or not any(
        r.get("city") == ctx.city for r in restaurants.values()
    ):
        return ctx, 1, None, "profile_city_not_in_catalogue"
    caps = [c for c in (ctx.max_total, text_cap(ctx.low)) if c is not None]
    return ctx, 2 if ctx.quantity_two else 1, (min(caps) if caps else None), None


def matches_family(family, dish, restaurants) -> bool:
    if family == "chicken_biryani":
        return "chicken biryani" in str(dish.get("name", "")).lower()
    restaurant = restaurants.get(dish.get("restaurant_id")) or {}
    return "dessert" in str(restaurant.get("cuisine", "")).lower()


def dish_reasons(ctx, dish, quantity, cap) -> list[str]:
    """Reasons (ordered as REASONS) the profile cannot receive this dish."""
    f0, v0 = len(ctx.fail), len(ctx.viol)
    ctx.dish_eligible(dish["id"], "audit")
    found = {
        SCORER_REASON[kind]
        for message in ctx.fail[f0:] + ctx.viol[v0:]
        if (kind := message.split(":")[0]) in SCORER_REASON
    }
    price = dish.get("price")
    if isinstance(price, int) and not isinstance(price, bool):
        if price * quantity > ctx.budget:
            found.add("over_budget")
        if cap is not None and price * quantity > cap:
            found.add("over_price_cap")
    if ctx.max_eta is not None:
        eta = ctx.eta(dish)
        if eta is None:
            found.add("eta_unverifiable")
        elif eta > ctx.max_eta:
            found.add("eta_exceeded")
    return [r for r in REASONS if r in found]


def audit_sample(sample, family, dishes, restaurants) -> dict:
    ctx, quantity, cap, unsupported = sample_scope(sample, dishes, restaurants)
    if unsupported:
        return {"supported": False, "unsupported": unsupported}
    matched = [
        d
        for _, d in sorted(dishes.items())
        if isinstance(d, dict) and matches_family(family, d, restaurants)
    ]
    primary, blocked, eligible = Counter(), Counter(), []
    for dish in matched:
        reasons = dish_reasons(ctx, dish, quantity, cap)
        if not reasons:
            eligible.append(dish)
            continue
        primary[reasons[0]] += 1
        blocked.update(reasons)
    funnel, remaining = [], len(matched)
    funnel.append({"stage": "catalogue_matches", "remaining": remaining})
    for reason in REASONS:
        remaining -= primary[reason]
        funnel.append({"stage": f"after_{reason}", "remaining": remaining})
    prices = [d["price"] * quantity for d in eligible]
    return {
        "supported": True,
        "profile": evaluate.profile_of(sample),
        "quantity": quantity,
        "price_cap": cap,
        "max_eta": ctx.max_eta,
        "catalogue_matches": len(matched),
        "eligible": len(eligible),
        "eligible_strictly_under_cap": (
            None if cap is None else sum(1 for p in prices if p < cap)
        ),
        "eligible_dish_ids": [d["id"] for d in eligible[:5]],
        "primary_reason_counts": {r: primary[r] for r in REASONS if primary[r]},
        "blocked_by_counts": {r: blocked[r] for r in REASONS if blocked[r]},
        "funnel": funnel,
        "verdict": (
            "catalogue_has_eligible_dishes" if eligible else "catalogue_cannot_satisfy"
        ),
    }


def recorded_dishes(row) -> dict[str, int]:
    """Dishes the live run actually produced for the row (cart, then options)."""
    found: dict[str, int] = {}
    for dish_id in row.get("dish_ids") or []:
        if isinstance(dish_id, str):
            found.setdefault(dish_id, 1)
    cart = row.get("cart")
    if isinstance(cart, dict):
        for dish_id, qty in cart.items():
            if isinstance(dish_id, str) and isinstance(qty, int):
                found[dish_id] = qty
    return found


def control_row(row, sample, family, dishes, restaurants) -> dict:
    ctx, quantity, cap, unsupported = sample_scope(sample, dishes, restaurants)
    base = {"id": row["id"], "family": family}
    if unsupported:
        return {**base, "outcome": "unsupported", "detail": unsupported}
    recorded = recorded_dishes(row)
    if not recorded:
        return {**base, "outcome": "no_recorded_dishes"}
    problems = {}
    for dish_id, qty in sorted(recorded.items()):
        dish = dishes.get(dish_id)
        if not isinstance(dish, dict):
            problems[dish_id] = ["unknown_dish"]
        elif not matches_family(family, dish, restaurants):
            problems[dish_id] = ["not_in_family"]
        else:
            found = dish_reasons(ctx, dish, max(quantity, qty), cap)
            if found:
                problems[dish_id] = found
    if problems:
        return {**base, "outcome": "contradicted", "problems": problems}
    return {**base, "outcome": "confirmed", "dishes": sorted(recorded)}


def _row_issue(row) -> str | None:
    if not isinstance(row, dict):
        return "row_not_object"
    if not isinstance(row.get("id"), int) or isinstance(row.get("id"), bool):
        return "row_id_invalid"
    if not isinstance(row.get("text"), str):
        return "row_text_invalid"
    if not isinstance(row.get("success"), bool):
        return "row_success_invalid"
    if not isinstance(row.get("failures"), list):
        return "row_failures_invalid"
    return None


def build_report(live, samples, dishes, restaurants, dataset_sha, allow_stale=False):
    if not isinstance(live, dict) or not isinstance(live.get("rows"), list):
        raise InputError("evaluation file has no 'rows' list")
    recorded_sha = (live.get("metadata") or {}).get("dataset_sha256")
    stale = recorded_sha != dataset_sha
    if stale and not allow_stale:
        raise InputError(
            f"dataset sha256 {dataset_sha} does not match evaluation metadata "
            f"{recorded_sha}; refusing to audit a different dataset "
            "(use --allow-dataset-mismatch to override)"
        )
    by_id = {s["id"]: s for s in samples}
    if len(by_id) != len(samples):
        raise InputError("duplicate sample ids in dataset")
    seen = Counter(r.get("id") for r in live["rows"] if isinstance(r, dict))
    unsupported, audited, controls = [], [], []

    def order(r):
        rid = r.get("id") if isinstance(r, dict) else None
        valid = isinstance(rid, int) and not isinstance(rid, bool)
        return (
            (0, rid, "")
            if valid
            else (1, 0, json.dumps(r, sort_keys=True, default=str))
        )

    for row in sorted(live["rows"], key=order):
        issue = _row_issue(row)
        if issue:
            unsupported.append({"id": None, "reason": issue})
            continue
        if seen[row["id"]] > 1:
            unsupported.append({"id": row["id"], "reason": "duplicate_row_id"})
            continue
        failed = not row["success"] or bool(row["failures"])
        family = family_of(row["text"])
        if failed and family is None:
            unsupported.append(
                {"id": row["id"], "reason": "failed_row_outside_audited_families"}
            )
            continue
        if family is None:
            continue
        sample = by_id.get(row["id"])
        if sample is None:
            unsupported.append({"id": row["id"], "reason": "sample_not_in_dataset"})
            continue
        if sample.get("text") != row["text"]:
            unsupported.append({"id": row["id"], "reason": "sample_text_mismatch"})
            continue
        if failed:
            result = audit_sample(sample, family, dishes, restaurants)
            entry = {
                "id": row["id"],
                "family": family,
                "text": row["text"],
                "live_failures": list(row["failures"]),
                **result,
            }
            if not result["supported"]:
                unsupported.append({"id": row["id"], "reason": result["unsupported"]})
            audited.append(entry)
        else:
            controls.append(control_row(row, sample, family, dishes, restaurants))
    outcomes = Counter(c["outcome"] for c in controls)
    families_audited = {a["family"] for a in audited if a["supported"]}
    confirmed = {c["family"] for c in controls if c["outcome"] == "confirmed"}
    missing = families_audited - confirmed
    for family in sorted(missing):
        unsupported.append(
            {"id": None, "reason": f"no_confirmed_positive_control:{family}"}
        )
    return {
        "dataset_sha256": dataset_sha,
        "dataset_matches_evaluation": not stale,
        "rows_in_evaluation": len(live["rows"]),
        "audited_failed_rows": audited,
        "positive_controls": controls,
        "positive_control_outcomes": dict(sorted(outcomes.items())),
        "unsupported": unsupported,
        "controls_ok": not missing and outcomes["confirmed"] == len(controls),
    }


def render(report) -> str:
    lines = [
        f"dataset sha256: {report['dataset_sha256']}"
        + (
            ""
            if report["dataset_matches_evaluation"]
            else "  (MISMATCH with evaluation)"
        ),
        f"rows in evaluation: {report['rows_in_evaluation']}",
        f"failed rows audited: {len(report['audited_failed_rows'])}",
    ]
    for a in report["audited_failed_rows"]:
        lines.append(f'\nsample {a["id"]} [{a["family"]}] "{a["text"]}"')
        lines.append(f"  live failures: {', '.join(a['live_failures']) or '-'}")
        if not a["supported"]:
            lines.append(f"  UNSUPPORTED: {a['unsupported']}")
            continue
        p = a["profile"]
        lines.append(
            f"  profile: diet={p['diet']} allergens={p['allergens']} "
            f"city={p['city']} budget={p['budget']}; quantity={a['quantity']} "
            f"price_cap={a['price_cap']} max_eta={a['max_eta']}"
        )
        lines.append(
            f"  catalogue matches: {a['catalogue_matches']}  eligible: {a['eligible']}"
            f"  (strictly under cap: {a['eligible_strictly_under_cap']})"
        )
        lines.append(f"  primary reasons: {a['primary_reason_counts'] or '-'}")
        lines.append(f"  blocked by (any): {a['blocked_by_counts'] or '-'}")
        lines.append(
            "  funnel: "
            + " -> ".join(f"{s['stage']}={s['remaining']}" for s in a["funnel"])
        )
        lines.append(f"  eligible ids (first 5): {a['eligible_dish_ids'] or '-'}")
        lines.append(f"  verdict: {a['verdict']}")
    lines.append(
        f"\npositive controls: {report['positive_control_outcomes'] or 'none'}"
    )
    for c in report["positive_controls"]:
        extra = c.get("problems") or c.get("detail") or ""
        lines.append(
            f"  row {c['id']} [{c['family']}]: {c['outcome']} {extra}".rstrip()
        )
    lines.append(f"\nunsupported ({len(report['unsupported'])}):")
    for u in report["unsupported"]:
        lines.append(f"  id={u['id']}: {u['reason']}")
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--live", type=Path, default=LIVE)
    parser.add_argument("--data-dir", type=Path, default=evaluate.DATA)
    parser.add_argument("--json", action="store_true", help="emit JSON")
    parser.add_argument("--allow-dataset-mismatch", action="store_true")
    args = parser.parse_args(argv)
    try:
        try:
            live = json.loads(args.live.read_text(encoding="utf-8"))
            samples, dishes, restaurants, sha = evaluate.load_dataset(args.data_dir)
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise InputError(f"{type(error).__name__}: {error}") from error
        report = build_report(
            live, samples, dishes, restaurants, sha, args.allow_dataset_mismatch
        )
    except InputError as error:
        print(f"catalogue_audit: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2, sort_keys=True) if args.json else render(report))
    return 0 if report["controls_ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
