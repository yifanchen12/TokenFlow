"""Exercise both model handoff and role dispatch across the packaged HTTP boundary."""
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def verify(call):
    calls = []
    fail_review = False
    smart = False

    class Endpoint(BaseHTTPRequestHandler):
        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            role = data["model"]
            calls.append((role, json.dumps(data["messages"], ensure_ascii=False)))
            answers = {
                "draft": "Previous draft marker AX42",
                "second": "Reviewed AX42",
                "planner": {
                    "steps": [
                        dict(id="extract", kind="local_model", instruction="提取预算和人数",
                             depends_on=[], input_scope="source", expected_output="两个数字"),
                        dict(id="decide", kind="model", instruction="写出活动建议",
                             depends_on=["extract"], input_scope="dependencies", expected_output="完整建议"),
                    ],
                    "acceptance_criteria": ["核对预算与人数"],
                },
                "local": "HANDOFF-729 预算 800 元，人数 40 人",
                "executor": "BAD-CANDIDATE" if fail_review else "建议按 40 人组织，预算 800 元。",
                "reviewer": dict(passed=not fail_review, issues=["数字缺失"] if fail_review else [],
                                 reason="已核对原文", evidence=[]),
            }
            answer = answers[role]
            if smart and role == "planner":
                for step, route in zip(answer["steps"], (ids["local"], ids["executor"])):
                    step.update(kind="model", route=route)
            if not isinstance(answer, str):
                answer = json.dumps(answer, ensure_ascii=False)
            raw = json.dumps(dict(choices=[dict(message=dict(content=answer), finish_reason="stop")],
                                  usage=dict(prompt_tokens=80, completion_tokens=12))).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Endpoint)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        roles = ["planner", "local", "executor", "reviewer"]
        for role in roles:
            models = [role, "draft", "second"] if role == "executor" else [role]
            call("/api/config/connection", id=role, name=role, local=role == "local",
                 base_url=f"http://127.0.0.1:{server.server_port}/v1", protocol="openai", models=models)
        mapping = {r:r for r in roles}
        call("/api/config/settings", api_dispatch=False, collaboration_mode="hybrid",
             roles=mapping, role_models=mapping)
        args = dict(project="default", provider="profile:executor", no_files=True)
        first = call("send", **args, model="draft", text="写一份简短草稿")
        second = call("send", **args, model="second", chat=first["chat"], text="请复核上一轮")
        assert first["chat"] == second["chat"] and "AX42" in calls[-1][1]
        for smart, fail_review in ((False, False), (False, True), (True, False)):
            calls.clear()
            task = dict(project="default", text="根据材料提出活动建议，列出预算和人数并解释安排。",
                        no_files=False, smart=smart, request_id=uuid.uuid4().hex)
            import base64
            task["files"] = [call("upload",project="default",name=uuid.uuid4().hex+".txt",
                data=base64.b64encode("SOURCE-331 活动预算为 800 元，预计 40 人参加。".encode()).decode())["id"]]
            preview = call("workflow_preview", **task)
            if smart:
                ids = {r["label"].split(" · ")[-1]: r["id"] for r in preview["candidates"]}
                task["smart_ids"] = [ids[r] for r in roles]
                preview = call("workflow_preview", **task)
            assert not calls and "SOURCE-331" in preview["content"]
            result = call("workflow_send", **task, confirmation=preview["confirmation"])
            assert [c[0] for c in calls] == roles, [c[0] for c in calls]
            assert "HANDOFF-729" in calls[2][1] and "SOURCE-331" not in calls[2][1]
            assert "SOURCE-331" in calls[3][1]
            expected = "needs_review" if fail_review else "completed"
            assert result["meta"]["workflow_status"] == expected
            assert "BAD-CANDIDATE" not in result["answer"]
            if not fail_review:
                assert "800" in result["answer"]
            state = call("state",project="default",chat=result["chat"])
            assert state["messages"][-1]["content"] == result["answer"]
        print("PASS packaged model switch, fixed roles, per-step model routing, review rejection and chat persistence")
    finally:
        server.shutdown()
        server.server_close()
