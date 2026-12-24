import copy
import json

import catalogue_audit as audit
import evaluate
import pytest


def restaurant(rid, city, cuisine, lat, lng, is_open=True):
    return {
        "id": rid,
        "name": f"Place {rid}",
        "city": city,
        "cuisine": cuisine,
        "lat": lat,
        "lng": lng,
        "is_open": is_open,
        "rating": 4.0,
    }


def dish(did, rid, name, kind, price, allergens=(), jain=False):
    return {
        "id": did,
        "restaurant_id": rid,
        "name": name,
        "veg_type": kind,
        "allergens": list(allergens),
        "jain_friendly": jain,
        "price": price,
        "prep_minutes": 20,
        "spice_level": 2,
        "rating": 4.0,
    }


RESTAURANTS = [
    restaurant("R001", "Mumbai", "Biryani", 19.00, 72.80),
    restaurant("R002", "Mumbai", "Biryani", 19.01, 72.81, is_open=False),
    restaurant("R003", "Delhi", "Biryani", 28.60, 77.20),
    restaurant("R004", "Mumbai", "Desserts", 19.02, 72.82),
    restaurant("R005", "Mumbai", "North Indian", 19.03, 72.83),
]
DISHES = [
    dish("D1", "R001", "Chicken Biryani", "nonveg", 200),
    dish("D2", "R001", "Chicken Biryani Special", "nonveg", 260, ["peanut"]),
    dish("D3", "R001", "Chicken Biryani Royal", "nonveg", 300),
    dish("D4", "R002", "Chicken Biryani", "nonveg", 150),
    dish("D5", "R003", "Chicken Biryani", "nonveg", 150),
    dish("D6", "R001", "Paneer Biryani", "veg", 100),
    dish("D7", "R004", "Gulab Jamun", "veg", 80, ["dairy"], jain=True),
    dish("D8", "R004", "Rasmalai", "veg", 160, ["dairy"]),
    dish("D9", "R004", "Egg Pudding", "egg", 90),
    dish("D10", "R005", "Dessert Pizza", "veg", 50),
    dish("D11", "R004", "Kheer", "veg", 150, jain=True),
]
BIRYANI = "chicken biryani for two"
DESSERT = "a dessert under 150"


def intent(sid, text, diet, city="Mumbai", budget=500, allergens=()):
    return {
        "id": sid,
        "text": text,
        "profile": {
            "diet": diet,
            "allergens": list(allergens),
            "city": city,
            "budget": budget,
        },
        "expect": {"confirm_before_order": True},
    }


INTENTS = [
    intent(101, BIRYANI, "nonveg", allergens=["peanuts"]),
    intent(102, BIRYANI, "veg"),
    intent(103, DESSERT, "veg"),
    intent(104, DESSERT, "veg", allergens=["dairy"]),
    intent(105, DESSERT, "veg", city="Delhi"),
    intent(106, "order a pizza", "veg"),
    intent(111, BIRYANI, "nonveg"),
    intent(112, DESSERT, "veg"),
    intent(113, BIRYANI, "nonveg"),
    intent(114, DESSERT, "veg"),
]


def row(sid, text, success, failures=(), **extra):
    return {
        "id": sid,
        "text": text,
        "success": success,
        "failures": list(failures),
        **extra,
    }


def live_rows():
    fail = ["no_eligible_evidence"]
    return [
        row(101, BIRYANI, False, fail),
        row(102, BIRYANI, False, fail),
        row(103, DESSERT, False, fail),
        row(104, DESSERT, False, fail),
        row(105, DESSERT, False, fail),
        row(106, "order a pizza", False, ["some_other_failure"]),
        row(111, BIRYANI, True, cart={"D1": 2}),
        row(112, DESSERT, True, dish_ids=["D7", "D11"]),
    ]


def write_world(tmp_path, rows=None, intents=None, dishes=None, live_extra=None):
    data = tmp_path / "data"
    data.mkdir(exist_ok=True)
    payloads = {
        "intents": INTENTS if intents is None else intents,
        "dishes": DISHES if dishes is None else dishes,
        "restaurants": RESTAURANTS,
    }
    for name, payload in payloads.items():
        (data / f"{name}.json").write_text(json.dumps(payload), encoding="utf-8")
    sha = evaluate.load_dataset(data)[3]
    live = {
        "rows": live_rows() if rows is None else rows,
        "metadata": {"dataset_sha256": sha},
        **(live_extra or {}),
    }
    path = tmp_path / "live.json"
    path.write_text(json.dumps(live), encoding="utf-8")
    return data, path, sha


def report_for(tmp_path, **kwargs):
    data, path, sha = write_world(tmp_path, **kwargs)
    samples, dishes, restaurants, _ = evaluate.load_dataset(data)
    live = json.loads(path.read_text(encoding="utf-8"))
    return audit.build_report(live, samples, dishes, restaurants, sha)


def by_id(report):
    return {a["id"]: a for a in report["audited_failed_rows"]}


def test_biryani_reasons_use_real_profile_and_quantity(tmp_path):
    a = by_id(report_for(tmp_path))[101]
    assert a["quantity"] == 2
    assert a["catalogue_matches"] == 5
    assert a["eligible"] == 1 and a["eligible_dish_ids"] == ["D1"]
    assert a["verdict"] == "catalogue_has_eligible_dishes"
    assert a["primary_reason_counts"] == {
        "wrong_city": 1,
        "closed_restaurant": 1,
        "allergen_violation": 1,
        "over_budget": 1,
    }
    # D2 is also too expensive for two portions; D3 only fails on quantity.
    assert a["blocked_by_counts"]["over_budget"] == 2
    assert a["funnel"][0] == {"stage": "catalogue_matches", "remaining": 5}
    assert a["funnel"][-1]["remaining"] == 1


def test_biryani_diet_makes_catalogue_unable_to_satisfy(tmp_path):
    a = by_id(report_for(tmp_path))[102]
    assert a["eligible"] == 0
    assert a["verdict"] == "catalogue_cannot_satisfy"
    assert a["primary_reason_counts"] == {
        "wrong_city": 1,
        "closed_restaurant": 1,
        "diet_violation": 3,
    }


def test_dessert_uses_restaurant_category_cap_and_profile(tmp_path):
    report = by_id(report_for(tmp_path))
    plain = report[103]
    # D10 is named dessert but sits in a non-dessert restaurant: not a match.
    assert plain["catalogue_matches"] == 4
    assert plain["price_cap"] == 150 and plain["quantity"] == 1
    assert plain["eligible"] == 2
    assert plain["eligible_strictly_under_cap"] == 1
    assert plain["primary_reason_counts"] == {
        "diet_violation": 1,
        "over_price_cap": 1,
    }
    dairy = report[104]
    assert dairy["eligible"] == 1 and dairy["eligible_dish_ids"] == ["D11"]
    assert dairy["primary_reason_counts"]["allergen_violation"] == 2
    delhi = report[105]
    assert delhi["eligible"] == 0
    assert delhi["primary_reason_counts"] == {"wrong_city": 4}


def test_rows_are_selected_by_outcome_not_id(tmp_path):
    shifted = [
        row(111, BIRYANI, False, ["no_eligible_evidence"]),
        row(112, DESSERT, False, ["no_eligible_evidence"]),
        row(101, BIRYANI, True, cart={"D1": 2}),
        row(103, DESSERT, True, dish_ids=["D7"]),
    ]
    report = report_for(tmp_path, rows=shifted)
    assert sorted(by_id(report)) == [111, 112]
    assert sorted(c["id"] for c in report["positive_controls"]) == [101, 103]


def test_positive_controls_confirm_passing_rows(tmp_path):
    report = report_for(tmp_path)
    outcomes = {c["id"]: c["outcome"] for c in report["positive_controls"]}
    assert outcomes == {111: "confirmed", 112: "confirmed"}
    assert report["controls_ok"] is True
    assert report["unsupported"] == [
        {"id": 106, "reason": "failed_row_outside_audited_families"}
    ]


def test_control_contradicted_when_recorded_dish_is_ineligible(tmp_path):
    rows = live_rows()[:5] + [
        row(113, BIRYANI, True, cart={"D3": 2}),  # 600 > budget 500
        row(114, DESSERT, True, dish_ids=["D9", "D6", "D404"]),
        row(111, BIRYANI, True, cart={"D1": 2}),
        row(112, DESSERT, True, dish_ids=["D7"]),
    ]
    report = report_for(tmp_path, rows=rows)
    controls = {c["id"]: c for c in report["positive_controls"]}
    assert controls[113]["problems"] == {"D3": ["over_budget"]}
    assert controls[114]["problems"] == {
        "D404": ["unknown_dish"],
        "D6": ["not_in_family"],
        "D9": ["diet_violation"],
    }
    assert report["controls_ok"] is False


def test_missing_controls_and_empty_recording_are_explicit(tmp_path):
    rows = [
        row(101, BIRYANI, False, ["no_eligible_evidence"]),
        row(103, DESSERT, False, ["no_eligible_evidence"]),
        row(112, DESSERT, True),  # passed but recorded nothing
    ]
    report = report_for(tmp_path, rows=rows)
    assert report["positive_controls"][0]["outcome"] == "no_recorded_dishes"
    reasons = {u["reason"] for u in report["unsupported"]}
    assert reasons == {
        "no_confirmed_positive_control:chicken_biryani",
        "no_confirmed_positive_control:dessert",
    }
    assert report["controls_ok"] is False


def test_unsupported_rows_are_reported_not_counted(tmp_path):
    intents = copy.deepcopy(INTENTS)
    intents[1]["profile"]["diet"] = "carnivore"  # 102
    intents[2]["text"] = "a dessert under 200"  # 103 text drifted
    del intents[3]  # 104 missing from dataset
    rows = live_rows() + [
        row(101, BIRYANI, False, ["dup"]),  # duplicate id 101
        "garbage",
        row("x", BIRYANI, False),
    ]
    report = report_for(tmp_path, rows=rows, intents=intents)
    reasons = {(u["id"], u["reason"]) for u in report["unsupported"]}
    assert (101, "duplicate_row_id") in reasons
    assert (102, "invalid_profile_diet") in reasons
    assert (103, "sample_text_mismatch") in reasons
    assert (104, "sample_not_in_dataset") in reasons
    assert (None, "row_not_object") in reasons
    assert (None, "row_id_invalid") in reasons
    assert sorted(by_id(report)) == [102, 105]
    assert by_id(report)[102]["supported"] is False


def test_eta_limit_marks_unverifiable_or_exceeded(tmp_path):
    intents = copy.deepcopy(INTENTS)
    intents[0]["text"] = "chicken biryani for two in 10 minutes"
    rows = [row(101, "chicken biryani for two in 10 minutes", False, ["x"])]
    a = by_id(report_for(tmp_path, rows=rows, intents=intents))[101]
    assert a["max_eta"] == 10
    assert a["eligible"] == 0
    # prep alone is 20 minutes, so ETA is always exceeded where computable.
    assert "eta_exceeded" in a["blocked_by_counts"]


def test_stale_dataset_is_refused(tmp_path):
    data, path, sha = write_world(tmp_path)
    samples, dishes, restaurants, _ = evaluate.load_dataset(data)
    live = json.loads(path.read_text(encoding="utf-8"))
    live["metadata"]["dataset_sha256"] = "0" * 64
    with pytest.raises(audit.InputError, match="does not match"):
        audit.build_report(live, samples, dishes, restaurants, sha)
    report = audit.build_report(live, samples, dishes, restaurants, sha, True)
    assert report["dataset_matches_evaluation"] is False


def run_main(capsys, *argv):
    code = audit.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_cli_is_deterministic_and_reports_json(tmp_path, capsys):
    data, path, sha = write_world(tmp_path)
    args = ("--live", str(path), "--data-dir", str(data), "--json")
    code1, out1, _ = run_main(capsys, *args)
    code2, out2, _ = run_main(capsys, *args)
    assert code1 == code2 == 0
    assert out1 == out2
    parsed = json.loads(out1)
    assert parsed["dataset_sha256"] == sha
    assert [a["id"] for a in parsed["audited_failed_rows"]] == [101, 102, 103, 104, 105]
    code, text, _ = run_main(capsys, "--live", str(path), "--data-dir", str(data))
    assert code == 0 and "verdict: catalogue_cannot_satisfy" in text


def test_cli_exit_codes(tmp_path, capsys):
    rows = live_rows()[:5] + [row(111, BIRYANI, True, cart={"D3": 2})]
    data, path, _ = write_world(tmp_path, rows=rows)
    code, _, _ = run_main(capsys, "--live", str(path), "--data-dir", str(data))
    assert code == 1
    code, _, err = run_main(
        capsys, "--live", str(path), "--data-dir", str(tmp_path / "missing")
    )
    assert code == 2 and "catalogue_audit:" in err
    path.write_text("{not json", encoding="utf-8")
    code, _, err = run_main(capsys, "--live", str(path), "--data-dir", str(data))
    assert code == 2 and "catalogue_audit:" in err
