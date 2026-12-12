"""Packaged workflow against synthetic pricing, quota and generation endpoints."""

import base64
import json
import math
import os
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def verify_desktop(call):
    """Only for smoke_studio's isolated, fresh settings database. Never send keystrokes."""
    state = call("desktop_settings")
    assert not state["tray"] and not state["hotkey"]
    assert not state["tray_active"] and not state["hotkey_active"]
    if os.name != "nt":
        assert not state["available"] and state["notice"]
        return
    assert state["available"] and state["choices"]
    try:
        # RegisterHotKey refuses occupied combinations. Do not disturb their owners.
        for key in reversed(state["choices"]):
            live = call("desktop_save", tray=True, hotkey=key)
            assert live["tray"] and live["hotkey"] == key
            if live["hotkey_active"]:
                break
            assert live["notice"]
        assert call("desktop_settings") == live
        if not (live["tray_active"] and live["hotkey_active"]):
            assert live["notice"]
            if not os.environ.get("CI"):
                assert live["tray_active"], live["notice"]
                assert live["hotkey_active"] or "占用" in live["notice"]
    finally:
        off = call("desktop_save", tray=False, hotkey="")
        assert not off["tray_active"] and not off["hotkey_active"] and not off["notice"]
        assert call("desktop_settings") == state
    print(
        "PASS packaged desktop settings and cleanup",
        f"tray_active={live['tray_active']} hotkey_active={live['hotkey_active']}",
    )


def verify_insights(call, before, run_id, fallback, cheap, rate):
    summary = call("efficiency")
    delta = {"runs": 1, "passed": 1, "retries": 1, "calls": 3, "complete": 2, "tokens": 184, "priced": 2}
    assert all(summary[k] - before[k] == value for k, value in delta.items())
    cost = summary["costs"]["USD"] - before["costs"].get("USD", 0)
    assert math.isclose(cost, 2 * (80 * rate + 12 * rate * 2) / 1e6)
    groups = {row["model"]: row for row in summary["models"]}
    assert groups[fallback]["calls"] == 2 and groups[fallback]["tokens"] == 184
    assert groups[cheap]["calls"] == 1 and groups[cheap]["complete"] == 0
    items = call("routing_feedback", run_id=run_id)["items"]
    assert "ALPHA-829" not in json.dumps([summary, items])
    # Only the successful executor is rateable. The quota rejection and reviewer are not.
    assert len(items) == 1 and items[0]["model"] == fallback and items[0]["vote"] == 0
    for vote in (1, -1, 0):
        expected = [dict(items[0], vote=vote)]
        saved = call("routing_feedback", run_id=run_id, index=items[0]["index"], vote=vote)
        assert saved["items"] == expected == call("routing_feedback", run_id=run_id)["items"]
        row = next(r for r in call("routing_settings")["channels"] if r["id"] == fallback)
        stats = row["models"][0]["stats"]
        if vote:
            assert "人工" in stats and stats.endswith("1/1" if vote == 1 else "0/1")
        else:
            assert "人工" not in stats
    print("PASS packaged model usage, priced calls, feedback replacement and withdrawal")


def verify(call):
    verify_desktop(call)
    fallback, cheap = "adaptive-backup", "adaptive-cheap"
    rates = {fallback: 9, cheap: 1}
    catalogs, attempts = [], []
    review_limit = False

    class Endpoint(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def reply(self, status, payload):
            data = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            model = self.path.split("/")[1]
            if model not in rates or self.path != f"/{model}/v1/models":
                return self.reply(404, {})
            catalogs.append(model)
            price = rates[model]
            self.reply(
                200,
                {
                    "data": [
                        {
                            "id": model,
                            "pricing": {
                                "input_per_million": price,
                                "output_per_million": price * 2,
                                "currency": "USD",
                            },
                        }
                    ]
                },
            )

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            model = data["model"]
            if model not in rates or self.path != f"/{model}/v1/chat/completions":
                return self.reply(404, {})
            prompt = json.dumps(data["messages"], ensure_ascii=False)
            review = "candidate_answer" in prompt
            attempts.append((model, review))
            if model == cheap and not review_limit:
                return self.reply(402, {"error": {"code": "insufficient_quota"}})
            if "ALPHA-829" not in prompt or "PARTIAL_VERDICT" in prompt:
                return self.reply(400, {})
            if model == cheap and review:
                return self.reply(200, {
                    "choices": [{"message": {"content": "PARTIAL_VERDICT"}, "finish_reason": "length"}],
                    "usage": {"prompt_tokens": 80, "completion_tokens": 1024, "total_tokens": 1104},
                })
            answer = (
                json.dumps(dict(passed=True, issues=[], reason="已核对", evidence=[]))
                if review
                else "ALPHA-829 通过测试。"
            )
            self.reply(
                200,
                dict(
                    choices=[dict(message=dict(content=answer), finish_reason="stop")],
                    usage=dict(prompt_tokens=80, completion_tokens=12, total_tokens=92),
                ),
            )

    with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            # Put the more expensive channel first and bind it to all three roles.
            # A cheaper first call must therefore come from the routing policy.
            for model in rates:
                call(
                    "/api/config/connection",
                    id=model,
                    name=model,
                    local=False,
                    protocol="openai",
                    base_url=f"http://127.0.0.1:{server.server_port}/{model}/v1",
                    models=[model],
                )
            roles = dict.fromkeys(("planner", "executor", "reviewer"), fallback)
            call(
                "/api/config/settings",
                api_dispatch=False,
                collaboration_mode="hybrid",
                roles=roles,
                role_models=roles,
                max_calls=6,
            )
            config = call("routing_settings")
            config.update(strategy="cost", currency="USD", allow_managed=False, failover=True)
            for row in config["channels"]:
                row["source"] = "off"
                if row["id"] in rates:
                    row.update(source="compatible", quota=50000, reset_quota=True)
            call("routing_save", **config)
            refreshed = call("routing_refresh")
            assert set(catalogs) == rates.keys()
            for row in refreshed["channels"]:
                if row["id"] in rates:
                    assert "同步价" in row["models"][0]["note"]
            source = call(
                "upload",
                project="default",
                name="adaptive.txt",
                data=base64.b64encode("ALPHA-829 通过测试。".encode()).decode(),
            )["id"]
            task = dict(
                project="default",
                smart=True,
                files=[source],
                text="概括材料内容，保留编号。",
                request_id=uuid.uuid4().hex,
            )
            pool = call("workflow_preview", **task)["candidates"]
            task["smart_ids"] = [c["id"] for c in pool if any(m in c["label"] for m in rates)]
            assert len(task["smart_ids"]) == 2
            preview = call("workflow_preview", **task)
            assert not attempts
            before = call("efficiency")
            result = call("workflow_send", **task, confirmation=preview["confirmation"])
            assert attempts == [(cheap, False), (fallback, False), (fallback, True)], attempts
            assert result["meta"]["workflow_status"] == "completed"
            assert "ALPHA-829" in result["answer"]
            after = {row["id"]: row for row in call("routing_settings")["channels"]}
            assert after[fallback]["quota"] == 50000 - 2 * 92
            assert "1/1" in after[fallback]["models"][0]["stats"]
            verify_insights(call, before, result["meta"]["workflow_id"], fallback, cheap, rates[fallback])
            print(
                "PASS packaged live catalog fixture, cost routing, HTTP 402 failover, review, quota and learning"
            )
            review_limit = True
            attempts.clear()
            call("routing_save", **config)
            task.update(request_id=uuid.uuid4().hex, skip_reuse=True)
            preview = call("workflow_preview", **task)
            result = call("workflow_send", **task, confirmation=preview["confirmation"])
            assert attempts == [(cheap, False), (cheap, True), (fallback, True)], attempts
            assert result["meta"]["workflow_status"] == "completed"
            assert result["meta"]["workflow_metrics"]["retry_count"] == 1
            after = {row["id"]: row for row in call("routing_settings")["channels"]}
            assert after[cheap]["quota"] == 50000 - 92 - 1104
            assert after[fallback]["quota"] == 50000 - 92
            print("PASS packaged review-only failover, isolated partial output and charged usage")
        finally:
            server.shutdown()
            thread.join()
