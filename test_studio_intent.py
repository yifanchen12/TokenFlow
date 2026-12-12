"""Shortcut admission, accounting and budget tests. No provider calls or model processes."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from runtime_config import ConnectionClient, RuntimeConfig
from studio_workflow import smart_config
from task_intent import assess
from task_orchestrator import TaskRun, stage_tokens


class IntentTests(unittest.TestCase):
    def test_exact_self_contained_arithmetic(self):
        for task, expected in (
            ("请计算：一百零二减去六十等于多少？", "42"),
            ("（３．５加上０．５）×１０．５＝？", "42"),
            ("请问七乘以六是多少？只回答数字。", "42"),
            ("负三除以二", "-1.5"),
            ("What is 8 x (3 + 2)?", "40"),
            ("0.1 + 0.2", "0.3"),
            ("1/3", "1/3"),
            ("1/3 * 3", "1"),
        ):
            with self.subTest(task=task):
                result = assess(task, "")
                self.assertEqual(result["path"], "calculate")
                self.assertEqual(result["answer"], expected)
                self.assertEqual(assess(task, "另有上下文")["path"], "standard")

    def test_ambiguous_or_unsupported_requests_keep_review(self):
        for task in (
            "__import__('sys').version",
            "2²+1",
            "2**6",
            "0x10 + 2",
            "一加加二",
            "9//4",
            "1/0",
            "1/3，只回答数字",
            "2 + 2 = 5",
            "1+2 元",
            "3一 + 4",
            "三负二",
            "一百二加五",
            "2026-12-13?",
            "请问 2026-12-13？",
            "12/13/2026",
            "2026/12/13",
            "9" * 120 + "+1",
            "1+" * 100 + "2",
            "润色：",
            "润色：第一段\n第二段",
            "翻译成中文：hello, then review the translation",
            "帮我改写：先整理材料再起草通知。",
            "润色：把第一句翻译成英语。",
            "请润色：请以 JSON 格式返回本次结果",
            "翻译：合同约定的权利与义务",
            "润色：项目进展顺利，解释修改原因",
            "润色：" + "短" * 500,
        ):
            with self.subTest(task=task):
                self.assertEqual(assess(task, "")["path"], "standard")

    def test_only_inline_short_transformations(self):
        for task in (
            "请润色：项目推进比较顺利，预计周五发布。",
            "翻译成英文：会议安排在周五。",
            "请帮我把这句话译成中文：The meeting is at noon.",
            "Please rewrite this sentence: We meet at noon.",
        ):
            with self.subTest(task=task):
                self.assertEqual(assess(task, "")["path"], "direct")
                self.assertEqual(assess(task, "之前的对话")["path"], "standard")


class ExecutionTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        env = patch.dict(
            os.environ, TOKENFLOW_CONFIG_DB=str(base / "settings.db"), TOKENFLOW_DB_PATH=str(base / "files.db")
        )
        env.start()
        self.addCleanup(env.stop)
        self.runtime = RuntimeConfig()

    def test_arithmetic_needs_no_models_or_sync(self):
        self.runtime.task_intent = assess("19+23", "")
        with (
            patch.object(RuntimeConfig, "public", side_effect=AssertionError),
            patch.object(RuntimeConfig, "freeze", side_effect=AssertionError),
            patch.object(RuntimeConfig, "profile", side_effect=AssertionError),
            patch("routing_policy.refresh", side_effect=AssertionError),
            patch.object(ConnectionClient, "chat", side_effect=AssertionError),
        ):
            result = TaskRun(self.runtime, "19+23", "").execute()
        self.assertEqual(result["task_path"], "calculate")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["result"], "42")
        self.assertEqual(result["calls"], [])
        self.assertEqual(result["metrics"]["model_count"], 0)
        self.assertEqual(result["metrics"]["reported_total_tokens"], 0)
        self.assertEqual(result["acceptance"]["method"], "deterministic")

    def test_invalidated_shortcut_cannot_supply_an_answer(self):
        self.runtime.task_intent = assess("19+23", "")
        for kwargs in ({"evaluation_mode": "raw"}, {"source_path": "a.txt"}, {"source_warnings": ["OCR"]}):
            with self.subTest(args=kwargs), self.assertRaises(ValueError):
                TaskRun(self.runtime, "19+23", "", **kwargs)
        with self.assertRaises(ValueError):
            TaskRun(self.runtime, "19+23", "参考资料")
        self.runtime.task_intent["answer"] = "123"
        with self.assertRaises(ValueError):
            TaskRun(self.runtime, "19+23", "")

    def test_direct_admits_one_executor_but_still_enforces_budget(self):
        self.runtime.save_profile(
            {
                "id": "alpha",
                "name": "alpha",
                "base_url": "https://alpha.example.org/v1",
                "models": ["short"],
                "protocol": "openai",
            }
        )
        self.runtime.save_settings(
            {
                "collaboration_mode": "remote_only",
                "roles": dict.fromkeys(("planner", "executor", "reviewer"), "alpha"),
            }
        )
        store, _ = smart_config(self.runtime.freeze(), None)
        task = "请润色：项目推进比较顺利，预计周五发布。"
        store.task_intent = assess(task, "")
        limit = stage_tokens(task, "", "alpha") + store.settings()["output_limits"]["executor"]
        response = {
            "choices": [{"message": {"content": "进展顺利，预计周五发布。"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 14, "completion_tokens": 2},
        }
        with (
            patch.object(TaskRun, "review_reservation", side_effect=AssertionError),
            patch.object(TaskRun, "review_forecast", side_effect=AssertionError),
            patch.object(ConnectionClient, "chat", return_value=response) as chat,
        ):
            runner = TaskRun(store, task, "")
            runner.settings.update(max_calls=1, max_task_tokens=limit - 1)
            rejected = runner.execute()
            self.assertEqual(rejected["status"], "failed")
            self.assertIn("预算", rejected["error"])
            chat.assert_not_called()
            runner = TaskRun(store, task, "")
            runner.settings.update(max_calls=1, max_task_tokens=limit)
            result = runner.execute()
            chat.assert_called_once()
        self.assertEqual(result["task_path"], "direct")
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["acceptance"]["status"], "not_evaluated")
        self.assertIn("未独立验收", result["acceptance"]["reason"])
        self.assertEqual([c["purpose"] for c in result["calls"]], ["executor"])
        self.assertEqual(result["metrics"]["reported_total_tokens"], 16)
        self.assertFalse({"planner", "reviewer"} & {r["role"] for r in result["dispatch"]["routes"]})
