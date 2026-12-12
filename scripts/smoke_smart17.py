"""Count model calls at a loopback provider, using only disposable synthetic projects."""

from __future__ import annotations

import base64
import json
import re
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL = "synthetic-routing"
POLISH = "请润色：项目推进比较顺利，预计周五发布。"
POLISHED = "项目进展顺利，预计周五发布。"
QUESTION = "先逐项提取设备报价与预算，再核对交期并给出唯一入围方案及剩余预算。"
TERMS = "设备采购预算 820 元，交付不晚于 3 月 24 日。"


def quotes(price):
    return f"甲方报价 770 元，25 日交付。乙方报价 {price} 元，23 日交付。"


def verify(call):
    events = []
    counts = {}

    def step(name, instruction, parents=()):
        return {
            "id": name,
            "kind": "model",
            "route": route,
            "instruction": instruction,
            "depends_on": list(parents),
            "input_scope": "dependencies" if parents else "source",
            "expected_output": "完整结果",
        }

    def respond(prompt):
        if "只返回 JSON 任务计划" in prompt:
            events.append("plan")
            steps = (
                [step("polish", "润色原文")]
                if POLISH in prompt
                else [
                    step("extract", "提取设备报价和交付日期"),
                    step("choose", "根据报价与交期选出入围者", ["extract"]),
                ]
            )
            return {"steps": steps, "acceptance_criteria": ["完整保留材料中的约束条件"]}
        if "核对 candidate_answer" in prompt:
            events.append("review")
            return {"passed": True, "issues": [], "reason": "模拟验收", "evidence": []}
        if POLISH in prompt:
            events.append("polish")
            return POLISHED
        price = re.search(r"乙方报价 (\d+) 元", prompt)
        if "只从本份原文提取" in prompt:
            assert (TERMS in prompt) != bool(price), "Each extractor should see exactly one document"
            events.append("part")
            return TERMS if not price else quotes(price[1])
        assert price and TERMS in prompt, "Expected both terms and quotes in the model input"
        if "提取设备报价和交付日期" in prompt:
            events.append("extract")
            return TERMS + quotes(price[1])
        events.append("choose")
        return f"乙方入围，剩余 {820 - int(price[1])} 元。"

    class Provider(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            try:
                assert self.path == "/v1/chat/completions" and payload["model"] == MODEL
                reply = respond(payload["messages"][-1]["content"])
            except AssertionError:
                events.append("unexpected input")
                self.send_error(400)
                return
            text = reply if isinstance(reply, str) else json.dumps(reply, ensure_ascii=False)
            data = json.dumps(
                {
                    "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 40, "completion_tokens": 10},
                }
            ).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    def preview(args):
        before = len(events)
        data = call("workflow_preview", **args)
        assert len(events) == before
        return data

    def submit(label, args, path, expected, answer, reused=()):
        data = preview(args)
        assert data["task_path"] == ("standard" if path == "reuse" else path)
        if args.get("incremental"):
            assert len(data["parts"]) == 2
            assert tuple(p["id"] for p in data["parts"] if p["reused"]) == reused
        if path == "reuse":
            cached = data["reuse"]
            assert cached["answer"] == answer
            approval = {"reuse_id": cached["id"], "confirmation": cached["confirmation"]}
        else:
            approval = {"confirmation": data["confirmation"]}
        before = len(events)
        result = call("workflow_send", **args, **approval, request_id=uuid.uuid4().hex)
        meta = result["meta"]
        counts[label] = len(events) - before
        assert events[before:] == expected, (label, events[before:])
        assert meta["workflow_metrics"]["model_calls"] == counts[label]
        assert meta["task_path"] == path and meta["workflow_status"] == "completed"
        assert tuple(s["id"] for s in meta["workflow_steps"] if s["reused"]) == reused
        assert result["answer"] == answer
        return result

    def reject(args, cached):
        before = len(events)
        try:
            call(
                "workflow_send",
                **args,
                confirmation=cached["confirmation"],
                reuse_id=cached["id"],
                request_id=uuid.uuid4().hex,
            )
        except RuntimeError as error:
            assert error.args[0] == "workflow_send" and "预览" in error.args[1]
        else:
            raise AssertionError("Stale result accepted")
        assert len(events) == before

    def upload(project, source, name="报价.txt"):
        return call("upload", project=project, name=name, data=base64.b64encode(source.encode()).decode())["id"]

    with ThreadingHTTPServer(("127.0.0.1", 0), Provider) as server:
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            call(
                "/api/config/connection",
                id=MODEL,
                name=MODEL,
                models=[MODEL],
                base_url=f"http://127.0.0.1:{server.server_port}/v1",
                protocol="openai",
                local=False,
            )
            roles = dict.fromkeys(("planner", "executor", "reviewer"), MODEL)
            call(
                "/api/config/settings",
                collaboration_mode="hybrid",
                api_dispatch=False,
                roles=roles,
                role_models=roles,
                max_calls=6,
            )
            project = call("project", name="Synthetic bids")["id"]
            base = {"project": project, "smart": True, "no_files": True, "text": POLISH}
            pool = preview(base)["candidates"]
            route = next(c["id"] for c in pool if c["label"].endswith(" · " + MODEL))
            base["smart_ids"] = [route]
            submit("math", dict(base, text="(360 - 24) / 8"), "calculate", [], "42")
            submit("rewrite", base, "direct", ["polish"], POLISHED)
            assert not preview(base).get("reuse")
            submit("forced", dict(base, force_review=True), "standard", ["plan", "polish", "review"], POLISHED)

            old = upload(project, TERMS + quotes(815))
            bid = dict(base, no_files=False, text=QUESTION)
            expected = ["plan", "extract", "choose", "review"]
            answer = "乙方入围，剩余 5 元。"
            first = submit("bid", bid, "standard", expected, answer)
            assert not preview(dict(bid, chat=first["chat"])).get("reuse")
            assert not preview(dict(bid, text=QUESTION + "请附理由。")).get("reuse")
            offer = preview(bid)
            reject(bid, dict(offer["reuse"], confirmation=offer["confirmation"]))
            reject(bid, dict(offer["reuse"], id="unrelated"))
            second = submit("repeat", bid, "reuse", [], answer)
            assert first["chat"] != second["chat"]
            assert call("state", project=project, chat=second["chat"])["messages"][-1]["content"] == answer

            skip = dict(bid, skip_reuse=True)
            assert not preview(skip).get("reuse")
            reject(skip, offer["reuse"])
            submit("bypass", skip, "standard", expected, answer)
            cached = preview(bid)["reuse"]
            other = call("project", name="Synthetic bids")["id"]
            upload(other, TERMS + quotes(815))
            assert not preview(dict(bid, project=other)).get("reuse")
            reject(dict(bid, project=other), cached)
            call("remove", project=project, file=old)
            upload(project, TERMS + quotes(811))
            assert not preview(bid).get("reuse")
            reject(bid, cached)
            submit("changed", bid, "standard", expected, "乙方入围，剩余 9 元。")

            project = call("project", name="Synthetic revisions")["id"]
            fixed = upload(project, TERMS, "01-条件.txt")
            old = upload(project, quotes(815), "02-报价.txt")
            split = dict(bid, project=project, incremental=True, files=[fixed, old])
            initial = submit("both", split, "standard", ["part", "part", "choose", "review"], answer)
            call("remove", project=project, file=old)
            split["files"] = [fixed, upload(project, quotes(811), "02-报价.txt")]
            assert not preview(split).get("reuse")
            assert not any(p["reused"] for p in preview(dict(split, skip_reuse=True))["parts"])
            latest = submit(
                "delta", split, "standard", ["part", "choose", "review"], "乙方入围，剩余 9 元。", ("part1",)
            )
            assert initial["chat"] != latest["chat"]
            print("PASS synthetic loopback model calls", counts)
            return counts
        finally:
            server.shutdown()
            worker.join()
