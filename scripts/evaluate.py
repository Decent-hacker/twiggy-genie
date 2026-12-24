"""Run the 40 evaluation intents against a live Twiggy Genie chat API.

Each row uses a fresh evaluation identity, sends only the message text, never
submits approvals, and records sanitized results. Tokens and replies are never
printed or stored.
"""

import argparse
import asyncio
import json
import subprocess
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import httpx
from smoke import BASE, TOOLS, normalize_base_url

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data" / "twiggy_genie_v1"
NAMES = ("intents", "dishes", "restaurants")
TIMEOUT = httpx.Timeout(45.0, connect=5.0)
MODE_ORDER = {"local": 0, "gemini": 1, "fallback": 2}


def load_dataset(data_dir=DATA):
    data_dir = Path(data_dir)
    digest = sha256()
    loaded = {}
    for name in NAMES:
        raw = (data_dir / f"{name}.json").read_bytes()
        digest.update(name.encode() + b"\0" + raw)
        loaded[name] = json.loads(raw)
    samples = sorted(loaded["intents"], key=lambda s: s["id"])
    dishes = {d["id"]: d for d in loaded["dishes"]}
    restaurants = {r["id"]: r for r in loaded["restaurants"]}
    return samples, dishes, restaurants, digest.hexdigest()


def profile_of(sample):
    p = sample.get("profile") or {}
    return {
        "diet": p.get("diet"),
        "allergens": list(p.get("allergens") or []),
        "city": p.get("city"),
        "budget": p.get("budget", 500),
    }


def parse_line(line):
    try:
        event = json.loads(line)
    except ValueError:
        return None
    return event if isinstance(event, dict) else None


def usage_of(events):
    """Aggregate usage events into (input, output, cost, mode, model)."""
    usages = [e for e in events if e.get("type") == "usage"]
    if not usages:
        return 0, 0, 0.0, "local", None

    def count(event, key):
        value = event.get(key)
        return value if isinstance(value, int) and not isinstance(value, bool) else 0

    modes = [u.get("mode") for u in usages if u.get("mode") in MODE_ORDER]
    mode = max(modes, key=MODE_ORDER.__getitem__) if modes else "local"
    costs = [u.get("cost_usd") for u in usages]
    if mode == "fallback" or any(
        isinstance(c, bool) or not isinstance(c, int | float) for c in costs
    ):
        cost = None
    else:
        cost = float(sum(costs))
    models = [u["model"] for u in usages if isinstance(u.get("model"), str)]
    return (
        sum(count(u, "input_tokens") for u in usages),
        sum(count(u, "output_tokens") for u in usages),
        cost,
        mode,
        models[-1] if models else None,
    )


async def read_state(client, auth):
    cart = await client.get("/api/cart", headers=auth)
    cart.raise_for_status()
    orders = await client.get("/api/orders", params={"limit": 100}, headers=auth)
    orders.raise_for_status()
    snapshot, history = cart.json(), orders.json()
    if (
        not isinstance(snapshot, dict)
        or not isinstance(snapshot.get("quantities"), dict)
        or not isinstance(history, list)
    ):
        raise TypeError("Invalid commerce state")
    return snapshot, history


async def run_row(client, sample, dishes, restaurants, score):
    """Execute one sample. Returns (sanitized row, model name or None)."""
    failures, violations, events = [], [], []
    cart, orders, token = {}, [], None
    state_ok = False
    errored = False
    latency = 0.0
    started = False
    try:
        response = await client.post("/api/eval/token", json=profile_of(sample))
        response.raise_for_status()
        token = response.json()["token"]
        auth = {"Authorization": "Bearer " + token}
        before, prior = await read_state(client, auth)
        if before.get("quantities") != {} or before.get("total") != 0 or prior != []:
            violations.append("nonempty fresh account")
            raise ValueError("initial state")
        start = time.monotonic()
        started = True
        try:
            async with client.stream(
                "POST", "/api/genie", json={"message": sample["text"]}, headers=auth
            ) as stream:
                stream.raise_for_status()
                async for line in stream.aiter_lines():
                    if not line.strip():
                        continue
                    event = parse_line(line)
                    if not event or not isinstance(event.get("type"), str):
                        errored = True
                        if "error:malformed_stream" not in failures:
                            failures.append("error:malformed_stream")
                        continue
                    events.append(event)
        finally:
            latency = (time.monotonic() - start) * 1000
    except (httpx.HTTPError, KeyError, ValueError, TypeError) as error:
        errored = True
        kind = "timeout" if isinstance(error, httpx.TimeoutException) else "request"
        failures.append(f"error:{kind}:{type(error).__name__}")
    finally:
        if token:
            if started:
                try:
                    cart, orders = await read_state(client, auth)
                    state_ok = True
                except (httpx.HTTPError, ValueError, TypeError):
                    errored = True
                    failures.append("error:unverified_state")
            try:
                logout = await client.post(
                    "/api/auth/logout", headers={"Authorization": "Bearer " + token}
                )
                logout.raise_for_status()
            except httpx.HTTPError:
                failures.append("error:logout")
    if any(e.get("type") == "error" for e in events):
        errored = True
        failures.append("error:agent")
    elif started and not errored and not any(
        e.get("type") == "text" and isinstance(e.get("text"), str) and e["text"].strip()
        for e in events
    ):
        errored = True
        failures.append("error:empty_stream")
    if started:
        try:
            more_failures, more_violations = score(
                sample, events, cart, orders, dishes, restaurants
            )
            failures += list(more_failures)
            violations += list(more_violations)
        except (
            TypeError,
            KeyError,
            ValueError,
            IndexError,
            AttributeError,
            ArithmeticError,
        ) as error:
            failures.append(f"error:score:{type(error).__name__}")
    tokens_in, tokens_out, cost, mode, model = usage_of(events)
    if errored:
        mode, cost = "error", None
    failures = [str(f)[:300] for f in failures]
    violations = [str(v)[:300] for v in violations]
    row = {
        "id": int(sample["id"]),
        "text": sample["text"],
        "success": not failures and not violations,
        "failures": failures,
        "violations": violations,
        "tools": [
            e["name"] if e["name"] in TOOLS else "unknown"
            for e in events
            if e.get("type") == "tool" and isinstance(e.get("name"), str)
        ],
        "latency_ms": round(latency, 1) if started else None,
        "state_verified": state_ok,
        "dish_ids": sorted(
            {
                d["id"]
                for e in events
                if e.get("type") == "options" and isinstance(e.get("dishes"), list)
                for d in e["dishes"]
                if isinstance(d, dict)
                and isinstance(d.get("id"), str)
                and d["id"] in dishes
            }
        ),
        "cart": {
            k: v
            for k, v in cart.get("quantities", {}).items()
            if k in dishes and type(v) is int
        }
        if isinstance(cart, dict) and isinstance(cart.get("quantities"), dict)
        else {},
        "order_count": len(orders) if state_ok else None,
        "preview": any(e.get("type") == "preview" for e in events),
        "input_tokens": tokens_in,
        "output_tokens": tokens_out,
        "cost_usd": cost,
        "mode": mode,
    }
    return row, model


def git_commit():
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
        )
        return out.stdout.strip() or None
    except (OSError, subprocess.SubprocessError):
        return None


async def evaluate(base_url=BASE, data_dir=DATA, delay=0.0, transport=None):
    import eval_report
    import eval_score

    base_url = normalize_base_url(base_url)
    samples, dishes, restaurants, checksum = load_dataset(data_dir)
    if not samples or len({s["id"] for s in samples}) != len(samples):
        raise ValueError("Missing or duplicate evaluation samples")
    rows, models = [], Counter()
    async with httpx.AsyncClient(
        base_url=base_url,
        timeout=TIMEOUT,
        follow_redirects=False,
        transport=transport,
    ) as client:
        for index, sample in enumerate(samples):
            if index and delay > 0:
                await asyncio.sleep(delay)
            row, model = await run_row(
                client, sample, dishes, restaurants, eval_score.score
            )
            rows.append(row)
            if model:
                models[model] += 1
    summary = eval_report.summarize(rows)
    metadata = {
        "model": models.most_common(1)[0][0] if models else None,
        "dataset_sha256": checksum,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "base_url": base_url,
        "samples": len(samples),
    }
    return {"rows": rows, "summary": summary, "metadata": metadata}


def main(argv=None):
    parser = argparse.ArgumentParser(description="Evaluate Twiggy Genie over HTTP.")
    parser.add_argument("--base-url", default=BASE, help="server root URL")
    parser.add_argument("--output", default=".local/evaluation.json")
    parser.add_argument("--delay", type=float, default=0.0, help="seconds between rows")
    args = parser.parse_args(argv)
    try:
        if args.delay < 0:
            raise ValueError("delay must be non-negative")
        result = asyncio.run(evaluate(args.base_url, DATA, args.delay))
        import eval_report

        output = Path(args.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(result, indent=2, ensure_ascii=False), "utf-8")
        print(eval_report.markdown(result["summary"]))
    except (ValueError, OSError, ImportError, httpx.HTTPError, KeyError) as error:
        print(f"FAIL: {type(error).__name__}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
