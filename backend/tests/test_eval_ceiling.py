import json
from unittest.mock import MagicMock

import eval_ceiling


def test_ceiling(monkeypatch):
    restaurants = {"R": {"city": "Pune", "is_open": True, "lat": 18.5, "lng": 73.8}}
    dishes = {
        "D": {
            "id": "D",
            "restaurant_id": "R",
            "name": "Chicken biryani",
            "veg_type": "nonveg",
            "price": 250,
            "prep_minutes": 15,
        }
    }
    samples = [
        {
            "id": row,
            "text": "chicken biryani for two",
            "profile": {"city": "Pune", "diet": "nonveg", "budget": budget},
            "expect": {"confirm_before_order": True},
        }
        for row, budget in [(1, 500), (2, 499)]
    ]
    root = MagicMock()
    monkeypatch.setattr(eval_ceiling, "ROOT", root)
    monkeypatch.setattr(
        eval_ceiling, "load_dataset", lambda: (samples, dishes, restaurants, "")
    )

    report = root / "docs/evaluation-gemini.json"
    for sample, expected in zip(samples, [{2: 1}, {}], strict=True):
        ctx = eval_ceiling._Ctx(sample, [], {}, [], dishes, restaurants)
        assert eval_ceiling.check(ctx, sample).passes == expected

    for success, expected_code in [(True, 0), (False, 1)]:
        rows = [{"id": 1, "success": success}, {"id": 2, "success": not success}]
        report.read_bytes.return_value = json.dumps({"rows": rows}).encode()
        for row in samples:
            assert eval_ceiling.main(["--rows", str(row["id"])]) == expected_code
        assert eval_ceiling.main(["--all"]) == expected_code
