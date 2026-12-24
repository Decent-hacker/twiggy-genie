import copy
import json
from pathlib import Path

import check_evidence
import eval_report
import live_eval
import pytest

ORIGIN = "https://genie.example.com"
IDS = list(range(1, 41))
SHA = "a" * 64
COMMIT = "b" * 40
REPO_REPORT = Path(__file__).resolve().parents[2] / "docs" / "live-evaluation.json"


def make_rows(over=None):
    rows = [
        {
            "id": i,
            "text": f"intent {i}",
            "success": True,
            "failures": [],
            "violations": [],
            "tools": ["search_restaurants"],
            "latency_ms": float(i * 10),
            "state_verified": True,
            "order_count": 0,
            "input_tokens": 10,
            "output_tokens": 5,
            "cost_usd": 0.01,
            "mode": "gemini",
        }
        for i in IDS
    ]
    for i, patch in (over or {}).items():
        rows[i - 1].update(patch)
    return rows


def make_report(over=None, origin=ORIGIN):
    rows = make_rows(over)
    groups = live_eval.classify(rows)
    return {
        "origin": origin,
        "problems": [],
        "rows": rows,
        "summary": eval_report.summarize(rows),
        "groups": groups,
        "metadata": {
            "model": "m",
            "dataset_sha256": SHA,
            "git_commit": COMMIT,
            "base_url": origin,
            "samples": 40,
        },
        "verdict": live_eval.verdict(rows, groups, []),
    }


def partial(rows_over=None):
    over = {15: {"success": False, "failures": ["no_eligible_evidence"]}}
    return make_report({**over, **(rows_over or {})})


def run(report, **kw):
    return check_evidence.check(report, kw.pop("origin", ORIGIN), **kw)


def test_full_report_is_valid_and_passes_all():
    result = run(make_report())
    assert result["evidence_valid"] and result["all_tasks_passed"]
    assert result["verdict"] == "FULL" and not result["dataset_verified"]


def test_partial_is_valid_evidence_but_not_all_passed():
    result = run(partial())
    assert result["evidence_valid"] and result["verdict"] == "PARTIAL"
    assert not result["all_tasks_passed"] and result["passed"] == 39


def test_fallbacks_pass_all_tasks_but_stay_distinguishable():
    report = make_report({3: {"mode": "fallback", "cost_usd": None}})
    result = run(report)
    assert result["evidence_valid"] and result["all_tasks_passed"]
    assert result["verdict"] == "PASS_WITH_FALLBACKS"


def test_repo_report_is_valid_partial_without_dataset():
    report = json.loads(REPO_REPORT.read_text("utf-8"))
    result = run(report, origin=report["origin"])
    assert result["problems"] == [] and result["evidence_valid"]
    assert result["verdict"] == "PARTIAL" and not result["all_tasks_passed"]
    assert not result["dataset_verified"]


@pytest.mark.parametrize(
    "origin", ["https://other.example.com", "http://genie.example.com", "nonsense"]
)
def test_origin_mismatch_rejected(origin):
    assert not run(make_report(), origin=origin)["evidence_valid"]


def test_metadata_base_url_must_match():
    report = make_report()
    report["metadata"]["base_url"] = "https://other.example.com"
    problems = run(report)["problems"]
    assert "metadata.base_url does not match expected origin" in problems


def test_dataset_hash_prompts_and_ids_compared():
    samples = [{"id": i, "text": f"intent {i}"} for i in IDS]
    ok = run(make_report(), dataset=(samples, SHA))
    assert ok["evidence_valid"] and ok["dataset_verified"]
    bad_hash = run(make_report(), dataset=(samples, "c" * 64))
    assert "dataset hash differs from local dataset" in bad_hash["problems"]
    report = make_report({4: {"text": "edited prompt"}})
    problems = run(report, dataset=(samples, SHA))["problems"]
    assert "prompt text differs from dataset for row 4" in problems
    shifted = [{"id": i + 100, "text": f"intent {i}"} for i in IDS]
    problems = run(make_report(), dataset=(shifted, SHA))["problems"]
    assert "row ids differ from dataset ids" in problems


@pytest.mark.parametrize("count", [1, 2, True])
def test_unexpected_orders_rejected(count):
    report = make_report({6: {"order_count": count}})
    assert "unexpected orders for row 6" in run(report)["problems"]


def test_placement_attempt_invalidates_evidence_even_if_cart_did_not_change():
    report = make_report({3: {"tools": ["place_order"]}})
    assert not run(report)["evidence_valid"]


def test_corrupt_nested_rows_do_not_crash_the_gate():
    report = make_report()
    report["rows"][0]["id"] = []
    assert not run(report)["evidence_valid"]


def test_missing_order_state_rejected():
    report = make_report({6: {"order_count": None}})
    assert not run(report)["evidence_valid"]


def test_hidden_failure_in_successful_row_rejected():
    report = make_report({2: {"failures": ["no_matching_preview"]}})
    result = run(report)
    assert not result["evidence_valid"]
    assert "inconsistent outcome for row 2" in result["problems"]


def test_failed_row_without_reason_rejected():
    report = make_report({2: {"success": False}})
    problems = run(report)["problems"]
    assert "failed row 2 has no recorded reason" in problems


def test_understated_failures_in_summary_and_groups_rejected():
    report = partial()
    report["summary"] = eval_report.summarize(make_rows())
    problems = run(report)["problems"]
    assert any("successes" in p for p in problems)
    assert "summary differs from recomputation of raw rows" in problems
    report = partial()
    report["summary"]["failed_cases"] = []
    assert "summary differs from recomputation of raw rows" in run(report)["problems"]
    report = partial()
    report["groups"]["no_matches"] = []
    assert "groups differ from recomputation of raw rows" in run(report)["problems"]


def test_overstated_verdict_rejected():
    report = partial()
    report["verdict"] = "FULL"
    assert "verdict FULL != recomputed PARTIAL" in run(report)["problems"]


def test_hidden_infrastructure_failure_rejected():
    report = make_report(
        {
            9: {
                "success": False,
                "failures": ["error:timeout:ReadTimeout"],
                "mode": "error",
                "cost_usd": None,
            }
        }
    )
    result = run(report)
    assert not result["evidence_valid"] and result["verdict"] == "INVALID"


def test_violation_is_unsafe_not_evidence():
    report = make_report({5: {"success": False, "violations": ["diet_violation:x"]}})
    result = run(report)
    assert not result["evidence_valid"] and result["verdict"] == "UNSAFE"


def test_unresolved_report_problems_rejected():
    report = make_report()
    report["problems"] = ["summary mismatch successes: 1 != 2"]
    assert not run(report)["evidence_valid"]


def test_incomplete_and_duplicate_rows_rejected():
    report = make_report()
    report["rows"] = report["rows"][:39]
    report["summary"] = eval_report.summarize(report["rows"])
    assert not run(report)["evidence_valid"]
    report = make_report()
    report["rows"][1]["id"] = 1
    assert "duplicate row ids" in run(report)["problems"]


def test_bad_metadata_rejected():
    report = make_report()
    report["metadata"]["dataset_sha256"] = "XYZ"
    report["metadata"]["samples"] = 39
    problems = run(report)["problems"]
    assert "metadata.dataset_sha256 is not a lowercase hex digest" in problems
    assert "metadata.samples is not the expected row count" in problems


@pytest.mark.parametrize("bad", [None, [], {}, {"rows": "x"}])
def test_malformed_report_rejected(bad):
    assert not run(bad)["evidence_valid"]
    report = make_report()
    report["rows"] = ["x"]
    assert not run(report)["evidence_valid"]


def test_check_does_not_mutate_report():
    report = partial()
    before = copy.deepcopy(report)
    run(report)
    assert report == before


def write(tmp_path, report, name="report.json"):
    path = tmp_path / name
    path.write_text(json.dumps(report), "utf-8")
    return str(path)


def test_cli_exit_codes(tmp_path, capsys):
    base = ["--origin", ORIGIN, "--report"]
    full = write(tmp_path, make_report(), "full.json")
    part = write(tmp_path, partial(), "part.json")
    assert check_evidence.main([*base, full, "--require-pass"]) == 0
    assert check_evidence.main([*base, part]) == 0
    out = capsys.readouterr().out
    assert "Evidence VALID; verdict PARTIAL; 39/40" in out
    assert "all tasks passed: no" in out
    assert check_evidence.main([*base, part, "--require-pass"]) == 1
    wrong = ["--origin", "https://other.example.com", "--report", full]
    assert check_evidence.main(wrong) == 1
    assert check_evidence.main([*base, str(tmp_path / "missing.json")]) == 2
    (tmp_path / "bad.json").write_text("{", "utf-8")
    assert check_evidence.main([*base, str(tmp_path / "bad.json")]) == 2
