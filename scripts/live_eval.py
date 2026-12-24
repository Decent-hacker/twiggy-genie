"""Run the 40 evaluation intents against a deployed HTTPS origin and report.

Reuses evaluate.evaluate and eval_report. Preflights GET / and /api/health with
strict TLS, independently rechecks the summary, separates infrastructure
failures, no-match results and provider fallbacks, and exits nonzero when the
run is unsafe, incomplete or errored. Never stores tokens, replies or user ids.
"""

import argparse
import asyncio
import json
import math
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

import eval_report
import evaluate
import httpx
from smoke import normalize_base_url

EXPECTED_ROWS = 40
NO_MATCH = {"no_eligible_evidence", "no_matching_preview"}
EPS = 1e-6


def secure_origin(url):
    """Normalize to an https origin; plain HTTP is never accepted."""
    origin = normalize_base_url(url)
    if urlsplit(origin).scheme != "https":
        raise ValueError("live evaluation requires an https origin")
    return origin


async def preflight(origin, transport=None):
    """GET / and /api/health with certificate verification. Returns problems."""
    problems = []
    try:
        async with httpx.AsyncClient(
            base_url=origin,
            timeout=httpx.Timeout(15.0, connect=5.0),
            verify=True,
            follow_redirects=False,
            transport=transport,
        ) as client:
            for path in ("/", "/api/health"):
                try:
                    response = await client.get(path)
                except httpx.HTTPError as error:
                    problems.append(f"preflight {path}: {type(error).__name__}")
                    continue
                if response.status_code != 200:
                    problems.append(f"preflight {path}: status {response.status_code}")
                elif path == "/api/health":
                    try:
                        body = response.json()
                    except ValueError:
                        body = None
                    ok = isinstance(body, dict) and all(
                        type(body.get(k)) is int and body[k] > 0
                        for k in ("restaurants", "dishes")
                    )
                    if not ok:
                        problems.append("preflight /api/health: invalid body")
    except httpx.HTTPError as error:
        problems.append(f"preflight client: {type(error).__name__}")
    return problems


def _close(a, b):
    if a is None or b is None:
        return a is b
    return math.isclose(a, b, rel_tol=1e-9, abs_tol=EPS)


def recheck(rows, summary, expected_ids):
    """Recompute headline numbers from raw rows; return list of problems."""
    problems = []
    n = len(rows)
    ids = [r.get("id") for r in rows]
    if n != EXPECTED_ROWS or len(expected_ids) != EXPECTED_ROWS:
        problems.append(f"incomplete: {n} rows, expected {EXPECTED_ROWS}")
    if len(set(ids)) != n:
        problems.append("duplicate row ids")
    if set(ids) != set(expected_ids):
        problems.append("row ids differ from dataset ids")
    if any(r.get("state_verified") is not True for r in rows):
        problems.append("unverified state in some rows")
    for row in rows:
        expected = not row.get("failures") and not row.get("violations")
        if row.get("success") is not expected:
            problems.append(f"inconsistent outcome for row {row.get('id')}")
    passed = sum(1 for r in rows if r.get("success") is True)
    lat = [
        r["latency_ms"]
        for r in rows
        if isinstance(r.get("latency_ms"), int | float)
        and not isinstance(r["latency_ms"], bool)
    ]
    ordered = sorted(lat)
    p95 = ordered[max(math.ceil(0.95 * len(ordered)), 1) - 1] if ordered else None
    mean = sum(lat) / len(lat) if lat else None
    costs = [r.get("cost_usd") for r in rows]
    known = [c for c in costs if isinstance(c, int | float) and not isinstance(c, bool)]
    checks = {
        "total_rows": (n, summary.get("total_rows")),
        "successes": (passed, summary.get("successes")),
        "violation_count": (
            sum(len(r.get("violations") or []) for r in rows),
            summary.get("violation_count"),
        ),
        "input_tokens": (
            sum(r.get("input_tokens") or 0 for r in rows),
            summary.get("input_tokens"),
        ),
        "output_tokens": (
            sum(r.get("output_tokens") or 0 for r in rows),
            summary.get("output_tokens"),
        ),
        "cost_unknown_rows": (n - len(known), summary.get("cost_unknown_rows")),
    }
    for key, (mine, theirs) in checks.items():
        if mine != theirs:
            problems.append(f"summary mismatch {key}: {mine} != {theirs}")
    floats = {
        "success_rate": (passed / n if n else 0.0, summary.get("success_rate")),
        "avg_tool_calls": (
            sum(len(r.get("tools", [])) for r in rows) / n if n else 0.0,
            summary.get("avg_tool_calls"),
        ),
        "cost_total_usd": (
            sum(known) if n and len(known) == n else None,
            summary.get("cost_total_usd"),
        ),
        "cost_per_task_usd": (
            sum(known) / n if n and len(known) == n else None,
            summary.get("cost_per_task_usd"),
        ),
        "avg_latency_ms": (mean, summary.get("avg_latency_ms")),
        "p95_latency_ms": (p95, summary.get("p95_latency_ms")),
        "cost_known_usd": (sum(known), summary.get("cost_known_usd")),
    }
    for key, (mine, theirs) in floats.items():
        if not _close(mine, theirs):
            problems.append(f"summary mismatch {key}: {mine} != {theirs}")
    modes = {}
    for r in rows:
        modes[r.get("mode")] = modes.get(r.get("mode"), 0) + 1
    reported = summary.get("modes") or {}
    for mode in modes.keys() | reported.keys():
        if modes.get(mode, 0) != reported.get(mode, 0):
            problems.append(f"summary mismatch mode {mode}")
    return problems


def classify(rows):
    """Split rows into infrastructure failures, no matches, provider fallbacks."""
    infra, no_match, fallback = [], [], []
    for r in rows:
        failures = r.get("failures") or []
        if (
            r.get("mode") == "error"
            or r.get("state_verified") is not True
            or any(f.startswith("error") for f in failures)
        ):
            infra.append(r["id"])
        elif any(f in NO_MATCH for f in failures):
            no_match.append(r["id"])
        if r.get("mode") == "fallback":
            fallback.append(r["id"])
    return {
        "infrastructure_failures": infra,
        "no_matches": no_match,
        "provider_fallbacks": fallback,
    }


def sanitize(value):
    """Redact secret-shaped text in every string of a JSON-like value."""
    if isinstance(value, str):
        for pattern, repl in eval_report._REDACTIONS:
            value = pattern.sub(repl, value)
        return value
    if isinstance(value, list):
        return [sanitize(v) for v in value]
    if isinstance(value, dict):
        return {sanitize(k): sanitize(v) for k, v in value.items()}
    return value


def verdict(rows, groups, problems):
    summary_ok = not problems
    clean = (
        summary_ok
        and rows
        and all(r.get("success") is True for r in rows)
        and not groups["provider_fallbacks"]
        and not groups["infrastructure_failures"]
    )
    if not summary_ok or groups["infrastructure_failures"]:
        return "INVALID"
    if any(r.get("violations") for r in rows):
        return "UNSAFE"
    if clean:
        return "FULL"
    if all(r.get("success") is True for r in rows):
        return "PASS_WITH_FALLBACKS"
    return "PARTIAL"


def render(result):
    g, s = result["groups"], result["summary"]
    lines = [
        f"# Live evaluation: {result['verdict']}",
        "",
        f"Origin: {result['origin']}  ",
        (
            f"Passed {s['successes']} of {s['total_rows']} rows "
            f"({s['success_rate'] * 100:.1f}%)."
        ),
        "",
        "## Separated outcomes",
        "",
        "| Group | Count | IDs |",
        "| --- | --- | --- |",
    ]
    for name, ids in g.items():
        lines.append(
            f"| {name.replace('_', ' ')} | {len(ids)} | {', '.join(map(str, ids)) or '-'} |"
        )
    lines += ["", "## Verification", ""]
    lines += [f"- {p}" for p in result["problems"]] or [
        "- Summary recomputed independently: OK."
    ]
    lines += ["", eval_report.markdown(s)]
    return "\n".join(lines)


async def run(origin, output_dir, delay, transport=None):
    """Execute a full live run and write reports. Returns (exit_code, result)."""
    origin = secure_origin(origin)
    out = Path(output_dir)
    problems = await preflight(origin, transport)
    result = {"origin": origin, "problems": problems}
    if problems:
        result.update(
            verdict="INVALID",
            rows=[],
            summary=eval_report.summarize([]),
            groups=classify([]),
        )
    else:
        data = await evaluate.evaluate(origin, evaluate.DATA, delay, transport)
        rows, summary = data["rows"], data["summary"]
        expected = [s["id"] for s in evaluate.load_dataset()[0]]
        problems = recheck(rows, summary, expected)
        groups = classify(rows)
        result.update(
            problems=problems,
            rows=rows,
            summary=summary,
            groups=groups,
            metadata=data["metadata"],
            verdict=verdict(rows, groups, problems),
        )
    # Keep locally computed revision and dataset hashes for reproducibility.
    metadata = result.get("metadata", {})
    result = sanitize(result)
    for name, size in (("git_commit", 40), ("dataset_sha256", 64)):
        value = metadata.get(name)
        if (
            isinstance(value, str)
            and len(value) == size
            and re.fullmatch("[a-f0-9]+", value)
        ):
            result["metadata"][name] = value
    out.mkdir(parents=True, exist_ok=True)
    (out / "live_eval.json").write_text(
        json.dumps(result, indent=2, ensure_ascii=False), "utf-8"
    )
    (out / "live_eval.md").write_text(render(result), "utf-8")
    return (0 if result["verdict"] in ("FULL", "PASS_WITH_FALLBACKS") else 1), result


def main(argv=None):
    parser = argparse.ArgumentParser(description="Live Genie evaluation over HTTPS.")
    parser.add_argument("--base-url", required=True, help="https origin")
    parser.add_argument("--output-dir", default=".local/live")
    parser.add_argument("--delay", type=float, default=0.25)
    args = parser.parse_args(argv)
    try:
        if args.delay < 0:
            raise ValueError("delay must be non-negative")
        secure_origin(args.base_url)
        code, result = asyncio.run(run(args.base_url, args.output_dir, args.delay))
    except (ValueError, OSError, httpx.HTTPError, KeyError) as error:
        print(f"FAIL: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    print(f"{result['verdict']} (exit {code}); reports in {args.output_dir}")
    return code


if __name__ == "__main__":
    sys.exit(main())
