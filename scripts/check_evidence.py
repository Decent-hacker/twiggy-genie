"""Offline gate for submitted live-evaluation evidence (docs/live-evaluation.json).

Makes no network requests. Re-derives summary, groups and verdict from the raw
rows with live_eval/eval_report, and checks origin, dataset hash, original
prompts and ids, zero orders and hidden failure discrepancies. "Evidence valid"
means the report is trustworthy; "all tasks passed" is reported separately, so
an honest PARTIAL report is valid evidence but not a pass of every task.
"""

import argparse
import json
import math
import re
import sys
from pathlib import Path

import eval_report
import live_eval

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "docs" / "live-evaluation.json"
VALID_VERDICTS = ("FULL", "PASS_WITH_FALLBACKS", "PARTIAL")
KEYS = ("origin", "problems", "rows", "summary", "groups", "metadata", "verdict")


def _same(a, b):
    """Deep equality with float tolerance; bools never equal numbers."""
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b
    if isinstance(a, int | float) and isinstance(b, int | float):
        return math.isclose(a, b, rel_tol=1e-9, abs_tol=live_eval.EPS)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    if isinstance(a, list) and isinstance(b, list):
        return len(a) == len(b) and all(map(_same, a, b))
    return a == b


def _origin(value):
    try:
        return live_eval.secure_origin(value)
    except ValueError:
        return None


def check(report, origin, dataset=None):
    """Return a result dict. dataset is (samples, sha256) or None (not checked)."""
    try:
        return _check(report, origin, dataset)
    except (KeyError, TypeError, ValueError, AttributeError, ArithmeticError):
        return _result(report, ["malformed evaluation data"], dataset)


def _check(report, origin, dataset):
    if not isinstance(report, dict) or any(k not in report for k in KEYS):
        return _result(report, ["report is missing required fields"], dataset)
    rows, summary = report["rows"], report["summary"]
    meta = report["metadata"]
    if not (
        isinstance(rows, list)
        and all(isinstance(r, dict) for r in rows)
        and isinstance(summary, dict)
        and isinstance(meta, dict)
        and isinstance(report["groups"], dict)
    ):
        return _result(report, ["report fields have the wrong types"], dataset)

    problems = []
    want = _origin(origin)
    if want is None:
        problems.append("expected origin is not a valid https origin")
    for label, found in (
        ("origin", report["origin"]),
        ("metadata.base_url", meta.get("base_url")),
    ):
        if want is None or _origin(found) != want:
            problems.append(f"{label} does not match expected origin")

    ids = [r.get("id") for r in rows]
    if dataset is not None:
        samples, sha = dataset
        ids = [s["id"] for s in samples]
        if meta.get("dataset_sha256") != sha:
            problems.append("dataset hash differs from local dataset")
        by_id = {s["id"]: s["text"] for s in samples}
        for r in rows:
            if r.get("id") in by_id and r.get("text") != by_id[r["id"]]:
                problems.append(f"prompt text differs from dataset for row {r['id']}")
    for name, size in (("git_commit", 40), ("dataset_sha256", 64)):
        value = meta.get(name)
        if not (isinstance(value, str) and re.fullmatch(f"[0-9a-f]{{{size}}}", value)):
            problems.append(f"metadata.{name} is not a lowercase hex digest")
    if meta.get("samples") != live_eval.EXPECTED_ROWS:
        problems.append("metadata.samples is not the expected row count")

    rechecked = live_eval.recheck(rows, summary, ids)
    problems += rechecked
    if not _same(summary, eval_report.summarize(rows)):
        problems.append("summary differs from recomputation of raw rows")
    groups = live_eval.classify(rows)
    if not _same(report["groups"], groups):
        problems.append("groups differ from recomputation of raw rows")
    if report["problems"] != []:
        problems.append("report lists unresolved verification problems")

    for r in rows:
        rid = r.get("id")
        if (
            type(r.get("order_count")) is not int
            or r["order_count"] != 0
            or "place_order" in r["tools"]
        ):
            problems.append(f"unexpected orders for row {rid}")
        if r.get("mode") not in ("local", "gemini", "fallback"):
            problems.append(f"unusable mode for row {rid}")
        if not isinstance(r.get("success"), bool):
            problems.append(f"non-boolean success for row {rid}")
        elif not r["success"] and not (r.get("failures") or r.get("violations")):
            problems.append(f"failed row {rid} has no recorded reason")
        if r.get("success") is True and r.get("mode") == "error":
            problems.append(f"error row {rid} marked successful")

    recomputed = live_eval.verdict(rows, groups, rechecked)
    if report["verdict"] != recomputed:
        problems.append(f"verdict {report['verdict']} != recomputed {recomputed}")
    if recomputed not in VALID_VERDICTS:
        problems.append(f"verdict {recomputed} is not acceptable evidence")
    return _result(report, problems, dataset, recomputed)


def _result(report, problems, dataset, verdict=None):
    rows = report.get("rows") if isinstance(report, dict) else None
    rows = rows if isinstance(rows, list) else []
    passed = sum(1 for r in rows if isinstance(r, dict) and r.get("success") is True)
    return {
        "evidence_valid": not problems,
        "verdict": verdict,
        "all_tasks_passed": not problems and bool(rows) and passed == len(rows),
        "passed": passed,
        "total": len(rows),
        "dataset_verified": dataset is not None,
        "problems": problems,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description="Offline live-evidence gate.")
    parser.add_argument("--origin", required=True, help="expected https origin")
    parser.add_argument("--report", default=str(REPORT))
    parser.add_argument("--data-dir", help="dataset dir; enables hash/prompt checks")
    parser.add_argument(
        "--require-pass", action="store_true", help="also fail unless every task passed"
    )
    args = parser.parse_args(argv)
    try:
        report = json.loads(Path(args.report).read_text("utf-8"))
        dataset = None
        if args.data_dir:
            import evaluate

            samples, _, _, sha = evaluate.load_dataset(args.data_dir)
            dataset = (samples, sha)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"FAIL: {type(error).__name__}: {error}", file=sys.stderr)
        return 2
    result = check(report, args.origin, dataset)
    state = "VALID" if result["evidence_valid"] else "INVALID"
    print(
        f"Evidence {state}; verdict {result['verdict']}; "
        f"{result['passed']}/{result['total']} tasks passed; "
        f"all tasks passed: {'yes' if result['all_tasks_passed'] else 'no'}; "
        f"dataset checked: {'yes' if result['dataset_verified'] else 'no'}"
    )
    for problem in result["problems"]:
        print(f"- {problem}")
    if not result["evidence_valid"]:
        return 1
    return 1 if args.require_pass and not result["all_tasks_passed"] else 0


if __name__ == "__main__":
    sys.exit(main())
