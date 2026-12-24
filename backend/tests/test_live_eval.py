import asyncio
import json

import eval_report
import evaluate
import httpx
import live_eval
import pytest

ORIGIN = "https://genie.example.com"
IDS = list(range(1, 41))


def make_rows(over=None):
    rows = []
    for i in IDS:
        rows.append(
            {
                "id": i,
                "text": f"intent {i}",
                "success": True,
                "failures": [],
                "violations": [],
                "tools": ["search_restaurants"],
                "latency_ms": float(i * 10),
                "state_verified": True,
                "input_tokens": 10,
                "output_tokens": 5,
                "cost_usd": 0.01,
                "mode": "gemini",
            }
        )
    for i, patch in (over or {}).items():
        rows[i - 1].update(patch)
    return rows


def good_handler(request):
    if request.url.path == "/":
        return httpx.Response(200, text="ok")
    return httpx.Response(200, json={"restaurants": 5, "dishes": 50, "cities": []})


@pytest.fixture
def patched(monkeypatch):
    state = {"rows": make_rows(), "summary_patch": {}, "calls": 0}

    async def fake_evaluate(base_url, data_dir, delay, transport=None):
        state["calls"] += 1
        state["delay"] = delay
        rows = state["rows"]
        summary = eval_report.summarize(rows)
        summary.update(state["summary_patch"])
        return {"rows": rows, "summary": summary, "metadata": {"model": "m"}}

    monkeypatch.setattr(evaluate, "evaluate", fake_evaluate)
    monkeypatch.setattr(
        evaluate, "load_dataset", lambda *a: ([{"id": i} for i in IDS], {}, {}, "x")
    )
    return state


def go(tmp_path, handler=good_handler):
    return asyncio.run(
        live_eval.run(ORIGIN, tmp_path, 0.25, httpx.MockTransport(handler))
    )


def test_full_score_clean(tmp_path, patched):
    code, result = go(tmp_path)
    assert code == 0 and result["verdict"] == "FULL"
    assert patched["delay"] == 0.25
    assert (tmp_path / "live_eval.json").exists()
    assert "FULL" in (tmp_path / "live_eval.md").read_text("utf-8")


def test_false_success_and_missing_mode_invalidate_run(tmp_path, patched):
    patched["rows"] = make_rows({8: {"failures": ["no_matching_preview"]}})
    patched["summary_patch"] = {"modes": {}}
    code, result = go(tmp_path)
    assert code == 1 and result["verdict"] == "INVALID"
    assert "inconsistent outcome for row 8" in result["problems"]
    assert "summary mismatch mode gemini" in result["problems"]


def test_fallback_is_not_full_score(tmp_path, patched):
    patched["rows"] = make_rows({3: {"mode": "fallback", "cost_usd": None}})
    code, result = go(tmp_path)
    assert code == 0 and result["verdict"] == "PASS_WITH_FALLBACKS"
    assert result["groups"]["provider_fallbacks"] == [3]


def test_failures_classified_and_nonzero(tmp_path, patched):
    patched["rows"] = make_rows(
        {
            1: {"success": False, "failures": ["no_eligible_evidence"]},
            2: {
                "success": False,
                "failures": ["error:timeout:ReadTimeout"],
                "mode": "error",
                "cost_usd": None,
            },
        }
    )
    code, result = go(tmp_path)
    assert code == 1
    assert result["groups"]["no_matches"] == [1]
    assert result["groups"]["infrastructure_failures"] == [2]
    assert result["verdict"] == "INVALID"


def test_violation_is_unsafe(tmp_path, patched):
    patched["rows"] = make_rows(
        {5: {"success": False, "violations": ["diet_violation:x"]}}
    )
    code, result = go(tmp_path)
    assert code == 1 and result["verdict"] == "UNSAFE"


def test_incomplete_duplicate_and_unverified(tmp_path, patched):
    patched["rows"] = make_rows()[:39]
    assert go(tmp_path)[0] == 1
    rows = make_rows()
    rows[1]["id"] = 1
    patched["rows"] = rows
    code, result = go(tmp_path)
    assert code == 1 and "duplicate row ids" in result["problems"]
    patched["rows"] = make_rows({7: {"state_verified": False}})
    code, result = go(tmp_path)
    assert code == 1 and 7 in result["groups"]["infrastructure_failures"]


def test_summary_mismatch_detected(tmp_path, patched):
    patched["summary_patch"] = {"successes": 40, "p95_latency_ms": 1.0}
    patched["rows"] = make_rows({9: {"success": False, "failures": ["x"]}})
    code, result = go(tmp_path)
    assert code == 1
    assert any("successes" in p for p in result["problems"])
    assert any("p95" in p for p in result["problems"])


def test_p95_and_mean_recomputed():
    rows = make_rows()
    summary = eval_report.summarize(rows)
    assert live_eval.recheck(rows, summary, IDS) == []
    assert summary["p95_latency_ms"] == 380.0


def test_preflight_failure_skips_eval(tmp_path, patched):
    def bad(request):
        return httpx.Response(503) if request.url.path == "/" else good_handler(request)

    code, result = go(tmp_path, bad)
    assert code == 1 and patched["calls"] == 0
    assert "preflight /: status 503" in result["problems"]
    assert json.loads((tmp_path / "live_eval.json").read_text("utf-8"))["rows"] == []


def test_tls_error_and_bad_health(tmp_path, patched):
    def boom(request):
        raise httpx.ConnectError("certificate verify failed")

    assert go(tmp_path, boom)[0] == 1 and patched["calls"] == 0

    def health(request):
        if request.url.path == "/":
            return httpx.Response(200)
        return httpx.Response(200, json={"restaurants": 0, "dishes": 1})

    assert go(tmp_path, health)[0] == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://genie.example.com",
        "http://127.0.0.1:8000",
        "https://u:p@x.com",
        "ftp://x",
    ],
)
def test_insecure_origin_rejected(url, tmp_path):
    with pytest.raises(ValueError):
        live_eval.secure_origin(url)
    assert live_eval.main(["--base-url", url, "--output-dir", str(tmp_path)]) == 2
    assert not list(tmp_path.iterdir())


def test_outputs_sanitized(tmp_path, patched):
    secret = "Bearer abcdef1234567890abcdef"
    patched["rows"] = make_rows(
        {1: {"success": False, "failures": [f"leak {secret} a@b.com"]}}
    )
    go(tmp_path)
    text = (tmp_path / "live_eval.json").read_text("utf-8") + (
        tmp_path / "live_eval.md"
    ).read_text("utf-8")
    assert "abcdef1234567890" not in text and "a@b.com" not in text
