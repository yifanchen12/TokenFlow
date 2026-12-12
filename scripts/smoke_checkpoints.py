"""Verify a real packaged server against a deliberately failing loopback provider."""

import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def verify(call):
    events = []
    ready = threading.Barrier(2, timeout=12)
    route = None

    def step(key, dependencies=()):
        return dict(
            id=key,
            kind="model",
            route=route,
            instruction="读取编号 " + key,
            input_scope="dependencies" if dependencies else "source",
            depends_on=list(dependencies),
            expected_output="转交编号",
        )

    class Endpoint(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            prompt = payload["messages"][-1]["content"]
            if "只返回 JSON 任务计划" in prompt:
                events.append("plan")
                reply = dict(
                    steps=[step("alpha"), step("beta"), step("merge", ("alpha", "beta"))],
                    acceptance_criteria=["两个编号均保留"],
                )
            elif "核对 candidate_answer" in prompt:
                events.append("review")
                reply = dict(passed=True, issues=[], reason="一致", evidence=[])
            elif "读取编号 merge" in prompt:
                events.append("merge")
                assert "A17" in prompt and "B23" in prompt
                reply = "A17 B23"
            else:
                assert "A17" in prompt and "B23" in prompt
                branch = "alpha" if "读取编号 alpha" in prompt else "beta"
                events.append(branch)
                if events.count(branch) == 1:
                    ready.wait()
                    if branch == "beta":
                        self.send_error(401)
                        return
                reply = "A17" if branch == "alpha" else "B23"
            text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
            raw = json.dumps(
                dict(
                    choices=[dict(message=dict(content=text), finish_reason="stop")],
                    usage=dict(prompt_tokens=60, completion_tokens=20),
                )
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

    with ThreadingHTTPServer(("127.0.0.1", 0), Endpoint) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            call(
                "/api/config/connection",
                id="pair",
                name="pair",
                models=["pair"],
                base_url=f"http://127.0.0.1:{server.server_port}/v1",
                protocol="openai",
                local=False,
            )
            project = call("project", name="Checkpoint")["id"]
            call("memory_save", project=project, text="北区 A17，南区 B23", pinned=True)
            args = dict(project=project, smart=True, no_files=True, text="分别读取两个区域编号，再合并。")
            pool = call("workflow_preview", **args)["candidates"]
            route = next(row["id"] for row in pool if row["label"].endswith(" · pair"))
            args["smart_ids"] = [route]

            def submit():
                preview = call("workflow_preview", **args)
                assert preview["meta"]["memory_count"] == 1
                return call(
                    "workflow_send", **args, confirmation=preview["confirmation"], request_id=uuid.uuid4().hex
                )

            failed = submit()
            assert failed["meta"]["workflow_status"] == "failed"
            assert failed["meta"]["workflow_metrics"]["parallel_batches"] == 1
            assert sorted(events) == ["alpha", "beta", "plan"]
            assert not call("workflow_preview", **args).get("resume_id")
            args.update(chat=failed["chat"], resume_id=failed["meta"]["resume_id"])
            preview = call("workflow_preview", **args)
            assert preview["resume_id"] == args["resume_id"] and "已完成产出" in preview["content"]
            result = submit()
            assert result["meta"]["workflow_status"] == "completed" and result["answer"] == "A17 B23"
            assert events[3:] == ["beta", "merge", "review"]
            assert result["meta"]["workflow_metrics"]["reused_steps"] == 1
            print("PASS packaged project memory, parallel barrier, failed branch recovery and review")
        finally:
            server.shutdown()
            thread.join()
