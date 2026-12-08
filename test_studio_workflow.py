"""Offline integration tests through the project API and real task queue."""

import base64
import json
import os
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from runtime_config import ConnectionClient, RuntimeConfig
from studio_api import dispatch


class ProjectWorkflow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(
            os.environ,
            TOKENFLOW_DB_PATH=str(Path(tmp.name) / "docs.db"),
            TOKENFLOW_CONFIG_DB=str(Path(tmp.name) / "config.db"),
        )
        env.start()
        self.addCleanup(env.stop)
        self.config = RuntimeConfig()
        roles = {r: r for r in ("planner", "local", "executor", "reviewer")}
        for role in roles:
            self.config.save_profile(
                {
                    "id": role,
                    "name": role,
                    "local": role == "local",
                    "base_url": "http://127.0.0.1:9/v1",
                    "protocol": "openai",
                    "models": [role],
                }
            )
        self.config.save_settings(
            {
                "api_dispatch": False,
                "collaboration_mode": "hybrid",
                "roles": roles,
                "role_models": roles,
            }
        )
        source = "R17 合成压测记录。9499 次为 80 ms，501 次为 480 ms。发布要求 P95 ≤ 300 ms。"

        def upload(name, text):
            return dispatch(
                "upload",
                {
                    "project": "default",
                    "name": name,
                    "data": base64.b64encode(text.encode()).decode(),
                },
            )["id"]

        selected = upload("R17.md", source)
        upload("other.md", "R17 EXCLUDED")
        self.args = {
            "project": "default",
            "text": "分析 R17 推理服务压测资料，提取分布与发布规则，给出上线建议及依据。",
            "files": [selected],
            "request_id": uuid.uuid4().hex,
            "refine": True,
        }
        self.calls = []
        self.passed = True
        self.routes = None

    def adapter(self, client, model, messages, **kwargs):
        self.calls.append(model)
        prompt = json.dumps(messages, ensure_ascii=False)
        self.assertNotIn("EXCLUDED", prompt)
        if model == "planner":
            self.assertIn("9499", prompt)
            output = {
                "steps": [
                    {
                        "id": "extract",
                        "kind": "local_model",
                        "instruction": "提取分布与门槛",
                        "depends_on": [],
                        "input_scope": "source",
                        "expected_output": "分布",
                    },
                    {
                        "id": "decide",
                        "kind": "model",
                        "instruction": "给出建议",
                        "depends_on": ["extract"],
                        "input_scope": "dependencies",
                        "expected_output": "完整意见",
                    },
                ],
                "acceptance_criteria": ["复核门槛与结论"],
            }
            if self.routes:
                for step, route in zip(output["steps"], self.routes):
                    step.update(kind="model", route=route)
        elif model in ("local", "extractor"):
            output = "HANDOFF 9499 80 501 480 300"
        elif model == "executor":
            self.assertIn("HANDOFF", prompt)
            self.assertNotIn("R17 合成压测记录", prompt)
            output = "暂缓发布，P95 为 480 ms，超过 300 ms。"
        else:
            output = {
                "passed": self.passed,
                "issues": [] if self.passed else ["复核失败"],
                "reason": "测试复核",
                "evidence": [],
            }
        return {
            "choices": [
                {
                    "message": {
                        "content": output
                        if isinstance(output, str)
                        else json.dumps(output, ensure_ascii=False)
                    }
                }
            ]
        }

    def preview(self):
        result = dispatch("workflow_preview", self.args)
        self.assertNotIn("EXCLUDED", result["content"])
        self.args["confirmation"] = result["confirmation"]
        return result

    def test_smart_two_models_on_one_connection(self):
        profile = self.config.profile("executor")
        self.config.save_profile(dict(profile, models=["executor", "extractor"]))
        original = self.config.settings()
        self.args["smart"] = True
        pool = self.preview()["candidates"]
        ids = {row["label"].split(" · ")[-1]: row["id"] for row in pool}
        self.args["smart_ids"] = [ids[m] for m in ("planner", "executor", "extractor", "reviewer")]
        preview = self.preview()
        self.assertTrue(any("extractor" in row for row in preview["routes"]))
        self.assertFalse(self.calls)
        self.routes = [ids["extractor"], ids["executor"]]
        with patch.object(ConnectionClient, "chat", autospec=True, side_effect=self.adapter):
            result = dispatch("workflow_send", self.args)
        self.assertEqual(result["meta"]["workflow_status"], "completed", result["answer"])
        self.assertEqual(self.calls, ["planner", "extractor", "executor", "reviewer"])
        self.assertIn("480 ms", result["answer"])
        self.assertEqual(self.config.settings(), original)

    def test_smart_rejects_deselected_route_before_execution(self):
        self.args["smart"] = True
        pool = self.preview()["candidates"]
        ids = {row["label"].split(" · ")[-1]: row["id"] for row in pool}
        self.args["smart_ids"] = [ids[m] for m in ("planner", "executor", "reviewer")]
        self.preview()
        self.routes = [ids["executor"], ids["local"]]
        with patch.object(ConnectionClient, "chat", autospec=True, side_effect=self.adapter):
            result = dispatch("workflow_send", self.args)
        self.assertEqual(result["meta"]["workflow_status"], "failed")
        self.assertEqual(self.calls, ["planner"])

    def test_smart_requires_its_own_confirmation(self):
        self.preview()
        with patch("studio_workflow.start_task") as start:
            with self.assertRaises(ValueError):
                dispatch("workflow_send", dict(self.args, smart=True))
            start.assert_not_called()

    def test_smart_local_only_filters_external_candidates(self):
        self.config.save_settings({"collaboration_mode": "local_only"})
        self.args["smart"] = True
        preview = self.preview()
        self.assertTrue(preview["local_only"])
        self.assertEqual(len(preview["candidates"]), 1)
        self.assertTrue(preview["candidates"][0]["label"].endswith(" · local"))
        self.args["smart_ids"] = ["m999999"]
        with self.assertRaises(ValueError):
            self.preview()

    def test_handoff_and_rejection(self):
        with patch.object(
            ConnectionClient, "chat", autospec=True, side_effect=self.adapter
        ):
            self.preview()
            self.assertFalse(self.calls)
            first = dispatch("workflow_send", self.args)
            self.assertEqual(
                self.calls,
                ["planner", "local", "executor", "reviewer"],
                first["answer"],
            )
            self.assertEqual(first["meta"]["workflow_status"], "completed")
            self.assertIn("480 ms", first["answer"])
            self.passed = False
            self.args.update(chat=first["chat"], request_id=uuid.uuid4().hex)
            self.preview()
            second = dispatch("workflow_send", self.args)
            self.assertEqual(
                second["meta"]["workflow_status"], "needs_review", second["answer"]
            )
            self.assertNotIn("暂缓发布", second["answer"])
            state = dispatch("state", {"project": "default", "chat": first["chat"]})
            self.assertEqual(len(state["messages"]), 4)
            self.assertEqual(
                state["messages"][-1]["meta"]["workflow_id"],
                second["meta"]["workflow_id"],
            )

    def test_reconfirm_changed_inputs_and_routes(self):
        self.preview()
        with patch("studio_workflow.start_task") as start:
            with self.assertRaisesRegex(ValueError, "重新预览"):
                dispatch("workflow_send", dict(self.args, text="changed"))
            self.config.save_settings({"max_calls": 4})
            with self.assertRaisesRegex(ValueError, "重新预览"):
                dispatch("workflow_send", self.args)
            start.assert_not_called()
        with self.assertRaisesRegex(ValueError, "预览"):
            dispatch("send", dict(self.args, provider="workflow"))

    def test_count_excludes_prompt_and_history(self):
        self.args["text"] = "统计字符数"
        preview = dispatch("workflow_preview", self.args)
        self.args["confirmation"] = preview["confirmation"]
        self.assertTrue(preview["content"].startswith("R17 合成"))
        with patch.object(ConnectionClient, "chat") as generate:
            answer = dispatch("workflow_send", self.args)
            generate.assert_not_called()
        self.assertEqual(answer["meta"]["workflow_status"], "completed")
        self.assertIn(str(len(preview["content"])), answer["answer"])

    def test_cancellation_reaches_queue_and_does_not_append(self):
        self.preview()

        def stop(identity):
            self.assertTrue(dispatch("cancel", self.args)["cancelled"])
            return {"status": "running"}

        with (
            patch("studio_workflow.start_task", return_value={"id": "test"}),
            patch.object(RuntimeConfig, "runs", side_effect=stop),
            patch("studio_workflow.cancel_task") as cancel,
        ):
            with self.assertRaisesRegex(ValueError, "已停止"):
                dispatch("workflow_send", self.args)
            cancel.assert_called_once()
        self.assertFalse(dispatch("state", {"project": "default"})["messages"])
