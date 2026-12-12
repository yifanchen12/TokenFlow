"""Packaged workflow against synthetic pricing, quota and generation endpoints."""

import base64
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def verify(call):
    fallback, cheap = "adaptive-backup", "adaptive-cheap"
    rates = {fallback: 9, cheap: 1}
    catalogs, attempts = [], []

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
            if model == cheap:
                return self.reply(402, {"error": {"code": "insufficient_quota"}})
            if "ALPHA-829" not in prompt:
                return self.reply(400, {})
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
            result = call("workflow_send", **task, confirmation=preview["confirmation"])
            assert attempts == [(cheap, False), (fallback, False), (fallback, True)], attempts
            assert result["meta"]["workflow_status"] == "completed"
            assert "ALPHA-829" in result["answer"]
            after = {row["id"]: row for row in call("routing_settings")["channels"]}
            assert after[fallback]["quota"] == 50000 - 2 * 92
            assert "1/1" in after[fallback]["models"][0]["stats"]
            print(
                "PASS packaged live catalog fixture, cost routing, HTTP 402 failover, review, quota and learning"
            )
        finally:
            server.shutdown()
            thread.join()
