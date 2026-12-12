"""End-to-end Studio checks with synthetic models, an isolated DB and the real queue."""

import json
import os
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

import adaptive_routing
from model_providers import ProviderError
from runtime_config import ConnectionClient, RuntimeConfig
from studio_api import dispatch
from studio_workflow import smart_config
from task_orchestrator import TaskRun


def step(key, route, deps=()):
    return {
        "id": key,
        "kind": "model",
        "instruction": "提取 " + key,
        "route": route,
        "depends_on": list(deps),
        "input_scope": "dependencies" if deps else "source",
        "expected_output": "记录 " + key,
    }


PLAN = {
    "steps": [step("A", "m1"), step("B", "m2"), step("merge", "m1", ["B", "A"])],
    "acceptance_criteria": ["保留编号"],
}
PASS = {"passed": True, "issues": [], "reason": "一致", "evidence": []}


class SmartSteps(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name)
        env = patch.dict(
            os.environ,
            TOKENFLOW_CONFIG_DB=str(directory / "settings.db"),
            TOKENFLOW_DB_PATH=str(directory / "files.db"),
        )
        env.start()
        self.addCleanup(env.stop)
        self.runtime = RuntimeConfig()
        for target in ("one", "two"):
            self.runtime.save_profile(
                {
                    "id": target,
                    "name": target,
                    "base_url": f"https://{target}.example.org/v1",
                    "models": [target],
                    "protocol": "openai",
                }
            )
        self.runtime.save_settings(
            {
                "collaboration_mode": "remote_only",
                "max_calls": 6,
                "roles": dict.fromkeys(("planner", "executor", "reviewer"), "one"),
            }
        )
        self.args = {
            "project": "default",
            "text": "分别提取两个项目编号，合并为完整记录。",
            "smart": True,
            "no_files": True,
            "no_memory": True,
        }
        self.calls = []
        self.plan = PLAN
        self.barrier = threading.Barrier(2, timeout=6)
        self.issue = ""
        mock = patch.object(ConnectionClient, "chat", autospec=True, side_effect=self.reply)
        mock.start()
        self.addCleanup(mock.stop)

    def reply(self, client, model, messages, **kwargs):
        prompt = messages[-1]["content"]
        if "只返回 JSON 任务计划" in prompt:
            key, value = "plan", self.plan
        elif "核对 candidate_answer" in prompt:
            key, value = "review", PASS
            if self.issue == "invalid":
                value = "not JSON"
            if self.issue == "reject":
                value = {"passed": False, "issues": ["缺项"], "reason": "待补齐", "evidence": []}
        elif "提取 merge" in prompt:
            key, value = "merge", "记录 B23 A17"
            self.assertLess(prompt.index("B23"), prompt.index("A17"))
        else:
            key, value = ("A", "A17") if "提取 A" in prompt else ("B", "B23")
            if self.barrier:
                self.barrier.wait()
        self.calls.append((key, model))
        if key == "A" and self.issue in ("failure", "rate"):
            error = ProviderError("synthetic")
            error.http_status = 429 if self.issue == "rate" else 401
            self.issue = ""
            raise error
        if key == "A" and self.issue == "cancel":
            identity = self.runtime.runs()["runs"][0]["id"]
            self.wait_for(identity, lambda r: r["step_results"][1]["status"] == "completed")
            dispatch("cancel", {"request_id": self.request_id})
            self.wait_for(identity, lambda r: r["status"] == "cancelling")
        text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
        return {
            "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 40, "completion_tokens": 10, "total_tokens": 50},
        }

    def wait_for(self, identity, predicate):
        until = time.monotonic() + 6
        while time.monotonic() < until:
            record = self.runtime.runs(identity)
            if predicate(record):
                return record
            time.sleep(0.02)
        self.fail("checkpoint not persisted")

    def send(self, preview=None):
        if preview is None:
            preview = dispatch("workflow_preview", self.args)
        self.request_id = uuid.uuid4().hex
        reply = dispatch(
            "workflow_send", dict(self.args, request_id=self.request_id, confirmation=preview["confirmation"])
        )
        self.args.update(chat=reply["chat"])
        return reply["meta"]

    def test_nonprefix_checkpoint_and_reconfirmation(self):
        self.issue = "failure"
        failed = self.send()
        self.assertEqual(failed["workflow_status"], "failed")
        self.assertEqual(failed["workflow_metrics"]["parallel_batches"], 1)
        self.assertCountEqual(self.calls, [("plan", "one"), ("A", "one"), ("B", "two")])
        self.args.update(resume_id=failed["resume_id"], **failed["resume_args"])
        self.assertTrue(self.args["no_memory"])
        preview = dispatch("workflow_preview", self.args)
        self.assertEqual(preview["resume_id"], failed["workflow_id"])
        self.assertIn("B23", preview["content"])
        blank = dispatch("workflow_preview", dict(self.args, chat="", resume_id=None))
        self.assertNotIn("resume_id", blank)
        self.assertNotIn("B23", blank["content"])
        project = dispatch("project", {"name": "Other"})["id"]
        for change in (
            {"text": "新问题"},
            {"project": project, "chat": ""},
            {"chat": ""},
            {"smart_ids": ["m1"]},
        ):
            with self.assertRaisesRegex(ValueError, "不能续跑"):
                dispatch("workflow_preview", dict(self.args, **change))
        fresh = dispatch("workflow_preview", dict(self.args, restart=True, resume_id=None))
        self.assertNotIn("B23", fresh["content"])
        self.assertNotIn("resume_id", fresh)
        self.assertNotEqual(fresh["confirmation"], preview["confirmation"])
        with self.assertRaisesRegex(ValueError, "重新预览"):
            self.send(fresh)
        self.calls.clear()
        self.barrier = None
        final = self.send(preview)
        self.assertEqual(final["workflow_status"], "completed", final["steps"])
        self.assertEqual(self.calls, [("A", "one"), ("merge", "one"), ("review", "one")])
        self.assertTrue(final["workflow_steps"][1]["reused"])
        self.assertEqual(final["workflow_metrics"]["reused_steps"], 1)
        self.assertEqual(final["workflow_metrics"]["reported_input_tokens"], 120)
        self.assertEqual(self.runtime.runs(failed["workflow_id"])["status"], "failed")

    def test_top_up_requires_new_confirmation_and_preserves_earlier_work(self):
        self.issue = "failure"
        failed = self.send()
        self.args["resume_id"] = failed["resume_id"]
        old = dispatch("workflow_preview", self.args)
        for quota in (20000, 30000):
            settings = dispatch("routing_settings", {})
            row = next(c for c in settings["channels"] if c["id"] == "one")
            row.update(reset_quota=True, quota=quota)
            dispatch("routing_save", settings)
            with self.assertRaisesRegex(ValueError, "重新预览"):
                self.send(old)
            old = dispatch("workflow_preview", self.args)
            self.assertEqual(old["resume_id"], failed["workflow_id"])
        self.barrier = None
        self.issue = "failure"
        again = self.send(old)
        self.assertEqual(again["workflow_status"], "failed")
        self.args["resume_id"] = again["resume_id"]
        self.assertEqual(self.send()["workflow_status"], "completed")
        self.assertEqual([key for key, _ in self.calls].count("B"), 1)

    def test_cancelling_queued_retry_does_not_lose_saved_work(self):
        self.issue = "failure"
        failed = self.send()
        self.args["resume_id"] = failed["resume_id"]

        def stop_before_running(runner):
            dispatch("cancel", {"request_id": self.request_id})
            runner.cancel_event.wait(5)

        with patch.object(TaskRun, "await_turn", stop_before_running):
            with self.assertRaisesRegex(ValueError, "已停止"):
                self.send()
            identity = self.runtime.runs()["runs"][0]["id"]
            self.wait_for(identity, lambda r: r["status"] == "cancelled")
        self.barrier = None
        final = self.send()
        self.assertEqual(final["workflow_status"], "completed")
        self.assertEqual([key for key, _ in self.calls].count("B"), 1)

    def test_cancel_with_completed_sibling_and_reopen(self):
        self.issue = "cancel"
        with self.assertRaisesRegex(ValueError, "已停止"):
            self.send()
        identity = self.runtime.runs()["runs"][0]["id"]
        record = self.wait_for(identity, lambda r: r["status"] == "cancelled")
        self.assertEqual(record["step_results"][1]["status"], "completed")
        self.assertEqual(len(self.calls), 3)
        self.assertFalse(dispatch("state", {"project": "default"})["messages"])
        self.issue, self.barrier = "", None
        preview = dispatch("workflow_preview", self.args)
        self.assertEqual(preview["resume_id"], identity)
        self.assertEqual(self.send(preview)["workflow_status"], "completed")
        self.assertEqual([k for k, _ in self.calls].count("B"), 1)

    def test_parallel_failover_respects_last_call_and_review_reservation(self):
        self.runtime.save_settings({"max_calls": 5})
        self.issue = "rate"
        failed = self.send()
        self.assertEqual(failed["workflow_status"], "failed")
        self.assertEqual(len(self.calls), 3)
        run = self.runtime.runs(failed["workflow_id"])
        self.assertEqual(sum(c.get("retry_cause") == "rate" for c in run["calls"]), 1)
        self.assertEqual(run["step_results"][2]["status"], "blocked")

    def test_parallel_failover_is_billed_to_its_own_branch(self):
        self.issue = "rate"
        self.barrier = None
        success = self.send()
        self.assertEqual(success["workflow_status"], "completed", success["steps"])
        run = self.runtime.runs(success["workflow_id"])
        self.assertEqual(len(run["calls"]), 6)
        self.assertEqual([c["step_id"] for c in run["calls"] if c.get("retry_cause")], ["A"])
        self.assertEqual(run["metrics"]["budget_accounted_tokens"], 250)
        self.assertEqual(run["step_results"][0]["actual_route"], "m2")

    def test_shared_channel_quota_and_task_token_ceiling(self):
        self.plan = dict(PLAN, steps=[dict(s, route="m1") for s in PLAN["steps"]])
        self.args.update(smart_ids=["m1"])
        settings = dispatch("routing_settings", {})
        row = next(c for c in settings["channels"] if c["id"] == "one")
        # Enough for the planner plus the reserved review, not all three
        # execution steps. Each individual branch would fit by itself.
        row.update(reset_quota=True, quota=9000)
        dispatch("routing_save", settings)
        self.assertEqual(self.send()["workflow_status"], "failed")
        self.assertEqual(self.calls, [("plan", "one")])
        self.args.update(chat="", restart=True)
        row.update(quota=13000)
        dispatch("routing_save", settings)
        self.runtime.save_settings({"max_task_tokens": 9000})
        self.assertEqual(self.send()["workflow_status"], "failed")
        self.assertEqual(self.calls, [("plan", "one")] * 2)
        self.args.update(chat="")
        self.runtime.save_settings({"max_task_tokens": 13000})
        final = self.send()
        self.assertEqual(final["workflow_status"], "completed", final["steps"])
        self.assertEqual(final["workflow_metrics"]["model_calls"], 5)
        channels = dispatch("routing_settings", {})["channels"]
        self.assertEqual(next(c for c in channels if c["id"] == "one")["quota"], 13000 - 6 * 50)

    def test_serial_review_retry_and_rejection(self):
        settings = dispatch("routing_settings", {})
        dispatch("routing_save", dict(settings, parallel=False))
        self.barrier, self.issue = None, "invalid"
        invalid = self.send()
        self.assertEqual(invalid["workflow_status"], "needs_review")
        self.assertEqual([k for k, _ in self.calls], ["plan", "A", "B", "merge", "review"])
        self.assertEqual(invalid["workflow_metrics"]["parallel_batches"], 0)
        self.calls.clear()
        self.issue = ""
        final = self.send()
        self.assertTrue(final["workflow_metrics"]["candidate_reused"])
        self.assertEqual(self.calls, [("review", "one")])
        self.assertEqual(final["workflow_status"], "completed")
        self.issue = "reject"
        rejected = self.send()
        self.assertEqual(rejected["workflow_status"], "needs_review")
        self.issue = ""
        self.calls.clear()
        accepted = self.send()
        self.assertEqual(self.calls, [("merge", "one"), ("review", "one")])
        self.assertEqual(accepted["workflow_status"], "completed")

    def test_review_forecast_reserves_candidate_only_when_visible(self):
        store, _ = smart_config(self.runtime.freeze(), None)
        for question, visible in (("分析项目", True), ("事实是多少？只回答数字。", False)):
            runner = TaskRun(store, question, "项目 42")
            runner.run["local_statistics"] = {}
            bare = adaptive_routing.stage(
                store, "one", "one", "reviewer", *runner.review_input("", runner.content, {})
            )
            forecast = runner.review_forecast()
            for name in ("input", "native"):
                self.assertEqual(
                    forecast[name] - bare[name], runner.settings["output_limits"]["executor"] if visible else 0
                )


if __name__ == "__main__":
    unittest.main()
