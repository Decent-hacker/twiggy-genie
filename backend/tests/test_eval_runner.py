import asyncio
import json
import sys
import types

import evaluate
import httpx
import pytest

SAMPLES = [
    {
        "id": i,
        "profile": {"diet": "veg", "allergens": ["peanut"], "city": "Pune"},
        "text": f"order {i}",
        "expect": {"x": 1},
    }
    for i in (2, 1)
]


@pytest.fixture
def data_dir(tmp_path):
    (tmp_path / "intents.json").write_text(json.dumps(SAMPLES))
    (tmp_path / "dishes.json").write_text(json.dumps([{"id": "D0001"}]))
    (tmp_path / "restaurants.json").write_text(json.dumps([{"id": "R001"}]))
    return tmp_path


class Server:
    def __init__(self, fail_on=None, usage=True, stream=None):
        self.calls, self.tokens, self.logouts = [], [], []
        self.fail_on, self.usage, self.bodies = fail_on, usage, []
        self.stream = stream

    def handler(self, request):
        path = request.url.path
        self.calls.append((request.method, path))
        auth = request.headers.get("authorization")
        if path == "/api/eval/token":
            self.bodies.append(json.loads(request.content))
            token = f"t{len(self.tokens)}"
            self.tokens.append(token)
            return httpx.Response(200, json={"token": token})
        if path == "/api/genie":
            assert auth == "Bearer " + self.tokens[-1]
            assert set(json.loads(request.content)) == {"message"}
            if self.fail_on == len(self.tokens):
                raise httpx.ReadTimeout("slow")
            lines = [
                {"type": "tool", "name": "search_restaurants", "summary": "s"},
                {"type": "text", "text": "hi"},
            ]
            if self.usage:
                lines.append(
                    {
                        "type": "usage",
                        "input_tokens": 10,
                        "output_tokens": 5,
                        "mode": "gemini",
                        "model": "m1",
                        "cost_usd": 0.5,
                    }
                )
            body = "\n".join(json.dumps(x) for x in lines) + "\n"
            if self.stream is not None:
                body = self.stream
            return httpx.Response(200, content=body.encode())
        if path == "/api/cart":
            return httpx.Response(200, json={"quantities": {}, "total": 0})
        if path == "/api/orders":
            return httpx.Response(200, json=[])
        if path == "/api/auth/logout":
            self.logouts.append(auth)
            return httpx.Response(204)
        return httpx.Response(404)


@pytest.fixture
def fake_modules(monkeypatch):
    seen = []
    score = types.ModuleType("eval_score")

    def fake_score(sample, events, cart, orders, dishes, restaurants):
        seen.append((sample["id"], events, cart, orders, dishes, restaurants))
        return (["bad"], []) if sample["id"] == 2 else ([], [])

    score.score = fake_score
    report = types.ModuleType("eval_report")
    report.summarize = lambda rows: {"n": len(rows)}
    report.markdown = lambda s: f"# n={s['n']}"
    monkeypatch.setitem(sys.modules, "eval_score", score)
    monkeypatch.setitem(sys.modules, "eval_report", report)
    return seen


def run(server, data_dir, **kw):
    return asyncio.run(
        evaluate.evaluate(
            "http://127.0.0.1:8000",
            data_dir,
            transport=httpx.MockTransport(server.handler),
            **kw,
        )
    )


def test_full_run(data_dir, fake_modules):
    server = Server()
    result = run(server, data_dir)
    rows = result["rows"]
    assert [r["id"] for r in rows] == [1, 2]
    assert rows[0]["success"] and not rows[1]["success"]
    assert rows[1]["failures"] == ["bad"]
    assert rows[0]["tools"] == ["search_restaurants"]
    assert rows[0]["input_tokens"] == 10 and rows[0]["cost_usd"] == 0.5
    assert rows[0]["mode"] == "gemini"
    assert result["metadata"]["model"] == "m1"
    assert len(result["metadata"]["dataset_sha256"]) == 64
    assert result["summary"] == {"n": 2}
    assert server.bodies[0]["budget"] == 500
    assert len(set(server.tokens)) == 2
    assert server.logouts == ["Bearer t0", "Bearer t1"]
    assert all("expect" not in b for b in server.bodies)
    assert ("POST", "/api/orders") not in server.calls
    order = [p for _, p in server.calls[:8]]
    assert order == [
        "/api/eval/token",
        "/api/cart",
        "/api/orders",
        "/api/genie",
        "/api/cart",
        "/api/orders",
        "/api/auth/logout",
        "/api/eval/token",
    ]
    assert fake_modules[0][1][0]["type"] == "tool"


def test_timeout_counts_and_logs_out(data_dir, fake_modules):
    server = Server(fail_on=1)
    rows = run(server, data_dir)["rows"]
    assert len(rows) == 2
    assert not rows[0]["success"] and rows[0]["mode"] == "error"
    assert rows[0]["failures"][0].startswith("error:timeout")
    assert rows[0]["cost_usd"] is None
    assert server.logouts[0] == "Bearer t0"
    assert [s[0] for s in fake_modules] == [1, 2]
    assert rows[0]["state_verified"]


def test_local_stream_without_usage_succeeds(data_dir, fake_modules):
    row = run(Server(usage=False), data_dir)["rows"][0]
    assert row["success"] and row["mode"] == "local"
    assert row["cost_usd"] == 0.0


@pytest.mark.parametrize(
    ("stream", "failure"),
    [
        ("", "error:empty_stream"),
        ('{"type": "text", "text": "  "}\n', "error:empty_stream"),
        ('{"type": "text"}\n{"type": "tool", "name": "x"}\n', "error:empty_stream"),
        ('{"type": "text", "text": "hi"}\nnot json\n', "error:malformed_stream"),
        ('{"type": "text", "text": "hi"}\n[1]\n', "error:malformed_stream"),
    ],
)
def test_bad_streams_are_error_failures(data_dir, fake_modules, stream, failure):
    row = run(Server(stream=stream), data_dir)["rows"][0]
    assert not row["success"] and row["failures"] == [failure]
    assert row["mode"] == "error" and row["cost_usd"] is None


def test_agent_error_event_fails_row(data_dir, fake_modules):
    stream = '{"type": "error", "text": "x"}\n'
    row = run(Server(stream=stream), data_dir)["rows"][0]
    assert row["failures"] == ["error:agent"]
    assert row["mode"] == "error" and row["cost_usd"] is None


def test_usage_defaults():
    assert evaluate.usage_of([]) == (0, 0, 0.0, "local", None)
    events = [{"type": "usage", "mode": "fallback", "input_tokens": 3}]
    assert evaluate.usage_of(events)[2:4] == (None, "fallback")


def test_cli_writes_output(data_dir, fake_modules, tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(evaluate, "DATA", data_dir)
    out = tmp_path / "sub" / "e.json"
    real = evaluate.evaluate

    async def patched(base, data, delay):
        return await real(
            base, data, delay, transport=httpx.MockTransport(Server().handler)
        )

    monkeypatch.setattr(evaluate, "evaluate", patched)
    assert evaluate.main(["--output", str(out)]) == 0
    assert set(json.loads(out.read_text())) == {"rows", "summary", "metadata"}
    assert "# n=2" in capsys.readouterr().out


def test_rejects_remote_http():
    assert evaluate.main(["--base-url", "http://example.com"]) == 1


def test_cost_accounts_for_thinking_and_missing_usage():
    from app.genie.planner import usage_fields

    model = "gemini-3.1-flash-lite"
    usage = {
        "promptTokenCount": 100,
        "candidatesTokenCount": 15,
        "thoughtsTokenCount": 5,
    }
    assert usage_fields(model, usage)["cost_usd"] == pytest.approx(0.000055)
    assert usage_fields(model, {})["cost_usd"] is None
    assert usage_fields("other-model", usage)["cost_usd"] is None
