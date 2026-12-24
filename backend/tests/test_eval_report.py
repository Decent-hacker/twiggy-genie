import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import eval_report
from eval_report import markdown, summarize


def mk(i, text="t", success=True, **kw):
    row = {
        "id": i,
        "text": text,
        "success": success,
        "failures": [],
        "violations": [],
        "tools": ["a", "b"],
        "latency_ms": 100.0,
        "input_tokens": 10,
        "output_tokens": 5,
        "cost_usd": 0.01,
        "mode": "local",
    }
    row.update(kw)
    return row


def test_empty():
    s = summarize([])
    assert s["total_rows"] == 0 and s["success_rate"] == 0.0
    assert s["avg_latency_ms"] is None and s["p95_latency_ms"] is None
    assert s["cost_total_usd"] is None
    assert "Evaluation report" in markdown(s)


def test_basic_aggregates():
    rows = [
        mk(1),
        mk(2, success=False, failures=["no cart"], tools=[], latency_ms=300.0),
    ]
    s = summarize(rows)
    assert s["success_rate"] == 0.5
    assert s["avg_tool_calls"] == 1.0
    assert s["avg_latency_ms"] == 200.0
    assert s["input_tokens"] == 20 and s["output_tokens"] == 10
    assert s["cost_total_usd"] == 0.02
    assert s["cost_per_task_usd"] == 0.01


def test_success_requires_no_failures_or_violations():
    s = summarize(
        [mk(1, failures=["x"]), mk(2, violations=["v"]), mk(3, success="yes")]
    )
    assert s["successes"] == 0


def test_violations_counted_separately():
    rows = [
        mk(1, violations=["a", "b"], success=False),
        mk(2, violations=["c"], success=False),
        mk(3),
    ]
    s = summarize(rows)
    assert s["violation_count"] == 3
    assert s["rows_with_violations"] == 2
    assert s["violation_row_ids"] == [1, 2]


def test_p95_nearest_rank():
    rows = [mk(i, latency_ms=float(i)) for i in range(1, 41)]
    s = summarize(rows)
    assert s["p95_latency_ms"] == 38.0
    assert summarize([mk(1, latency_ms=7.0)])["p95_latency_ms"] == 7.0


def test_unknown_cost_handling():
    rows = [
        mk(1, cost_usd=0.5),
        mk(2, cost_usd=None),
        mk(3, cost_usd=float("nan")),
        mk(4, cost_usd=-1),
    ]
    s = summarize(rows)
    assert s["cost_total_usd"] is None and s["cost_per_task_usd"] is None
    assert s["cost_known_usd"] == 0.5 and s["cost_known_rows"] == 1
    assert s["cost_unknown_rows"] == 3
    assert s["cost_known_per_task_usd"] == 0.5
    md = markdown(s)
    assert "| Total cost | unknown |" in md
    assert "$0.5000" in md


def test_missing_keys_and_bad_types_do_not_crash():
    s = summarize(
        [{}, {"id": "x", "tools": None, "latency_ms": "slow", "mode": 5}, None]
    )
    assert s["total_rows"] == 3 and s["successes"] == 0
    assert s["avg_latency_ms"] is None
    assert s["modes"]["unknown"] == 3
    markdown(s)


def test_mode_breakdown():
    rows = [
        mk(1, mode="gemini"),
        mk(2, mode="fallback"),
        mk(3, mode="error", success=False),
        mk(4),
    ]
    m = summarize(rows)["modes"]
    assert m == {"local": 1, "gemini": 1, "fallback": 1, "error": 1}


def test_grouping_by_text_and_failed_ids():
    rows = [
        mk(1, "A"),
        mk(2, "A", success=False, failures=["boom"]),
        mk(3, "B", success=False, failures=["boom", "other"], cost_usd=None),
    ]
    s = summarize(rows)
    assert s["distinct_texts"] == 2
    a = next(g for g in s["groups"] if g["text"] == "A")
    assert a["rows"] == 2 and a["successes"] == 1 and a["failed_ids"] == [2]
    b = next(g for g in s["groups"] if g["text"] == "B")
    assert b["reasons"] == {"boom": 1, "other": 1} and b["cost_unknown_rows"] == 1
    assert [c["id"] for c in s["failed_cases"]] == [2, 3]


def test_forty_rows_with_timeouts():
    rows = []
    for i in range(1, 41):
        text = f"text {i % 13}"
        if i % 10 == 0:
            rows.append(
                mk(
                    i,
                    text,
                    success=False,
                    failures=["timeout after 60s"],
                    mode="error",
                    tools=[],
                    latency_ms=60000.0,
                    cost_usd=None,
                    input_tokens=0,
                    output_tokens=0,
                )
            )
        else:
            rows.append(mk(i, text))
    s = summarize(rows)
    assert s["total_rows"] == 40 and s["successes"] == 36
    assert s["distinct_texts"] == 13
    assert s["modes"]["error"] == 4
    assert s["p95_latency_ms"] == 60000.0
    md = markdown(s)
    assert md.count("timeout after 60s") == 4
    assert "90.0%" in md


def test_markdown_sanitizes_secrets_ids_and_tables():
    secret = "AIza" + "A" * 30
    rows = [
        mk(
            1,
            "hi | there\nnewline user@example.com",
            success=False,
            failures=[
                f"api_key={secret}",
                "Authorization: Bearer abc.def.ghi",
                "user_id=12345 failed",
                "id 123e4567-e89b-12d3-a456-426614174000",
                "pipe | in `code`",
            ],
            violations=["token: sk-abcdefghijklmnop1234"],
        )
    ]
    md = markdown(summarize(rows))
    for leak in (
        secret,
        "abc.def.ghi",
        "12345",
        "user@example.com",
        "123e4567",
        "sk-abcdefghijklmnop1234",
    ):
        assert leak not in md
    assert "\\|" in md and "`" not in md.replace("\\`", "")
    # table rows stay single-line
    for line in md.splitlines():
        if line.startswith("| 1 |"):
            assert line.endswith("|")


def test_long_text_truncated():
    md = markdown(summarize([mk(1, "x " * 1000, success=False, failures=["y" * 1000])]))
    assert len(md) < 3000


def test_summary_does_not_mutate_input():
    rows = [mk(1)]
    before = repr(rows)
    summarize(rows)
    assert repr(rows) == before
    assert eval_report.MODES
