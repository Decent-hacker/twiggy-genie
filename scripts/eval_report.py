"""Aggregate and render sanitized evaluation rows (no secrets, no user ids)."""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

MODES = ("local", "gemini", "fallback", "error")
_MAX_TEXT = 200
_MAX_REASON = 160

_REDACTIONS = (
    (re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]+"), "[redacted]"),
    (re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*"), "[redacted]"),
    (
        re.compile(
            r"(?i)\b(api[_-]?key|token|secret|password|authorization|key)\b(\s*[=:]\s*)\S+"
        ),
        r"\1\2[redacted]",
    ),
    (re.compile(r"\bAIza[0-9A-Za-z_-]{20,}"), "[redacted]"),
    (re.compile(r"\b(?:sk|pk|ghp|gho|xox[a-z])[-_][A-Za-z0-9_-]{12,}"), "[redacted]"),
    (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), "[email]"),
    (
        re.compile(
            r"(?i)\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b"
        ),
        "[id]",
    ),
    (re.compile(r"(?i)\b(user[_ -]?id|uid|user)\s*[=:]\s*\S+"), r"\1=[id]"),
    (re.compile(r"\b[A-Za-z0-9_-]{32,}\b"), "[redacted]"),
)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    f = float(value)
    if math.isnan(f) or math.isinf(f) or f < 0:
        return None
    return f


def _int(value: Any) -> int:
    n = _num(value)
    return int(n) if n is not None else 0


def _strs(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if not isinstance(value, (list, tuple)):
        return []
    return [v if isinstance(v, str) else str(v) for v in value]


def _norm(row: Any) -> dict[str, Any]:
    r = row if isinstance(row, dict) else {}
    mode = r.get("mode")
    mode = mode if isinstance(mode, str) and mode in MODES else "unknown"
    cost = _num(r.get("cost_usd"))
    failures = _strs(r.get("failures"))
    violations = _strs(r.get("violations"))
    # A row can only pass when explicitly True and nothing failed or was violated.
    success = r.get("success") is True and not failures and not violations
    rid = r.get("id")
    return {
        "id": rid if isinstance(rid, int) and not isinstance(rid, bool) else -1,
        "text": r.get("text") if isinstance(r.get("text"), str) else "",
        "success": success,
        "failures": failures,
        "violations": violations,
        "tools": _strs(r.get("tools")),
        "latency_ms": _num(r.get("latency_ms")),
        "input_tokens": _int(r.get("input_tokens")),
        "output_tokens": _int(r.get("output_tokens")),
        "cost_usd": cost,
        "mode": mode,
    }


def _p95(values: list[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = math.ceil(0.95 * len(ordered))
    return ordered[max(rank, 1) - 1]


def _rate(num: int, den: int) -> float:
    return num / den if den else 0.0


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    items = [_norm(r) for r in (rows or [])]
    total = len(items)
    passed = sum(1 for r in items if r["success"])
    lat = [r["latency_ms"] for r in items if r["latency_ms"] is not None]
    costs = [r["cost_usd"] for r in items if r["cost_usd"] is not None]
    unknown_cost = total - len(costs)
    known_total = sum(costs)
    modes = {m: 0 for m in MODES}
    for r in items:
        modes[r["mode"]] = modes.get(r["mode"], 0) + 1
    violation_rows = [r for r in items if r["violations"]]

    groups: dict[str, list[dict[str, Any]]] = {}
    for r in items:
        groups.setdefault(r["text"], []).append(r)
    grouped = []
    for text, members in groups.items():
        g_costs = [m["cost_usd"] for m in members if m["cost_usd"] is not None]
        reasons = Counter(f for m in members for f in m["failures"])
        grouped.append(
            {
                "text": text,
                "rows": len(members),
                "successes": sum(1 for m in members if m["success"]),
                "success_rate": _rate(
                    sum(1 for m in members if m["success"]), len(members)
                ),
                "ids": [m["id"] for m in members],
                "failed_ids": [m["id"] for m in members if not m["success"]],
                "violation_count": sum(len(m["violations"]) for m in members),
                "reasons": dict(reasons),
                "cost_known_usd": sum(g_costs),
                "cost_unknown_rows": len(members) - len(g_costs),
            }
        )

    failed_cases = [
        {
            "id": r["id"],
            "text": r["text"],
            "mode": r["mode"],
            "failures": r["failures"],
            "violations": r["violations"],
        }
        for r in items
        if not r["success"]
    ]

    return {
        "total_rows": total,
        "successes": passed,
        "failed_rows": total - passed,
        "success_rate": _rate(passed, total),
        "distinct_texts": len(groups),
        "violation_count": sum(len(r["violations"]) for r in items),
        "rows_with_violations": len(violation_rows),
        "violation_row_ids": [r["id"] for r in violation_rows],
        "avg_tool_calls": _rate(sum(len(r["tools"]) for r in items), total),
        "avg_latency_ms": (sum(lat) / len(lat)) if lat else None,
        "p95_latency_ms": _p95(lat),
        "latency_unknown_rows": total - len(lat),
        "input_tokens": sum(r["input_tokens"] for r in items),
        "output_tokens": sum(r["output_tokens"] for r in items),
        "cost_known_usd": known_total,
        "cost_known_rows": len(costs),
        "cost_unknown_rows": unknown_cost,
        "cost_total_usd": known_total if total and not unknown_cost else None,
        "cost_per_task_usd": (known_total / total)
        if total and not unknown_cost
        else None,
        "cost_known_per_task_usd": (known_total / len(costs)) if costs else None,
        "modes": modes,
        "groups": grouped,
        "failed_cases": failed_cases,
    }


def _clean(value: Any, limit: int) -> str:
    s = value if isinstance(value, str) else str(value)
    s = " ".join(s.split())
    for pattern, repl in _REDACTIONS:
        s = pattern.sub(repl, s)
    if len(s) > limit:
        s = s[: limit - 1] + "…"
    return s.replace("\\", "\\\\").replace("|", "\\|").replace("`", "'")


def _usd(v: float | None) -> str:
    return "unknown" if v is None else f"${v:.4f}"


def _ms(v: float | None) -> str:
    return "unknown" if v is None else f"{v:.0f} ms"


def _pct(v: float) -> str:
    return f"{v * 100:.1f}%"


def markdown(summary: dict[str, Any]) -> str:
    s = summary
    lines = [
        "# Evaluation report",
        "",
        "## Overview",
        "",
        "| Metric | Value |",
        "| --- | --- |",
    ]

    def row(k: str, v: Any) -> None:
        lines.append(f"| {k} | {v} |")

    row("Rows", s["total_rows"])
    row("Distinct texts", s["distinct_texts"])
    row("Successful rows", f"{s['successes']} / {s['total_rows']}")
    row("Success rate", _pct(s["success_rate"]))
    row("Violations (total)", s["violation_count"])
    row("Rows with violations", s["rows_with_violations"])
    row("Mean tool calls", f"{s['avg_tool_calls']:.2f}")
    row("Mean latency", _ms(s["avg_latency_ms"]))
    row("p95 latency", _ms(s["p95_latency_ms"]))
    row("Input tokens", s["input_tokens"])
    row("Output tokens", s["output_tokens"])
    row("Total cost", _usd(s["cost_total_usd"]))
    row("Cost per task", _usd(s["cost_per_task_usd"]))
    row(
        "Known cost subtotal",
        f"{_usd(s['cost_known_usd'])} ({s['cost_known_rows']} rows)",
    )
    row("Known cost per priced task", _usd(s["cost_known_per_task_usd"]))
    row("Rows with unknown cost", s["cost_unknown_rows"])

    lines += ["", "## Mode breakdown", "", "| Mode | Rows |", "| --- | --- |"]
    for mode, n in s["modes"].items():
        lines.append(f"| {_clean(mode, 40)} | {n} |")

    lines += [
        "",
        "## Results by request text",
        "",
        "| Text | Rows | Passed | Rate | Failed IDs | Violations | Known cost | Unknown cost rows |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for g in s["groups"]:
        failed = ", ".join(str(i) for i in g["failed_ids"]) or "-"
        lines.append(
            f"| {_clean(g['text'], _MAX_TEXT)} | {g['rows']} | {g['successes']} "
            f"| {_pct(g['success_rate'])} | {failed} | {g['violation_count']} "
            f"| {_usd(g['cost_known_usd'])} | {g['cost_unknown_rows']} |"
        )

    lines += ["", "## Failed cases", ""]
    if not s["failed_cases"]:
        lines.append("None.")
    else:
        lines += ["| ID | Mode | Reasons | Violations |", "| --- | --- | --- | --- |"]
        for c in s["failed_cases"]:
            reasons = (
                "; ".join(_clean(f, _MAX_REASON) for f in c["failures"])
                or "no reason recorded"
            )
            viol = "; ".join(_clean(v, _MAX_REASON) for v in c["violations"]) or "-"
            lines.append(
                f"| {c['id']} | {_clean(c['mode'], 40)} | {reasons} | {viol} |"
            )

    lines.append("")
    return "\n".join(lines)
