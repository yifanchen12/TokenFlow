"""The project API must recheck eligibility at send time, even across process restarts."""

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
from workflow_reuse import eligible, groups


class ReuseTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        env = patch.dict(
            os.environ,
            TOKENFLOW_DB_PATH=str(Path(folder.name) / "docs.db"),
            TOKENFLOW_CONFIG_DB=str(Path(folder.name) / "config.db"),
            CODEX_HOME=str(Path(folder.name) / "native"),
        )
        env.start()
        self.addCleanup(env.stop)
        self.store = RuntimeConfig()
        self.store.save_profile(
            {
                "id": "provider",
                "name": "provider",
                "local": False,
                "protocol": "openai",
                "base_url": "https://example.org/v1",
                "models": ["test"],
            }
        )
        self.store.save_settings({"collaboration_mode": "remote_only"})
        self.args = {
            "project": "default",
            "smart": True,
            "incremental": True,
            "text": "分别提取各区标识，再列出汇总。",
        }
        self.upload("B")
        self.calls = []
        mock = patch.object(ConnectionClient, "chat", autospec=True, side_effect=self.reply)
        mock.start()
        self.addCleanup(mock.stop)

    def upload(self, value):
        text = f"## 东区\n原始标识 AQ1\n## 西区\n原始标识 {value}Q2"
        file = dispatch(
            "upload", {"project": "default", "name": "map.md", "data": base64.b64encode(text.encode()).decode()}
        )
        self.args["files"] = [file["id"]]

    def reply(self, client, model, messages, **kwargs):
        prompt = json.dumps(messages, ensure_ascii=False)
        self.calls.append(prompt)
        if "核对 candidate_answer" in prompt:
            self.assertIn("原始标识 AQ1", prompt)
            self.assertIn("Q2", prompt)
            answer = json.dumps({"passed": True, "issues": [], "reason": "ok", "evidence": []})
        elif "只从本份原文提取" in prompt:
            self.assertIn("[1] map.md", prompt)
            self.assertNotEqual("AQ1" in prompt, "Q2" in prompt)
            answer = "AQ1" if "AQ1" in prompt else ("BQ2" if "BQ2" in prompt else "CQ2")
        else:
            self.assertIn("综合所有分份证据", prompt)
            self.assertNotIn("原始标识", prompt)
            self.assertIn("AQ1", prompt)
            self.assertIn("Q2", prompt)
            answer = "东区 AQ1，西区 " + ("BQ2" if "BQ2" in prompt else "CQ2")
        return {"choices": [{"message": {"content": answer}}]}

    def preview(self, **changes):
        return dispatch("workflow_preview", dict(self.args, **changes))

    def send(self, preview, **changes):
        return dispatch(
            "workflow_send",
            dict(self.args, confirmation=preview["confirmation"], request_id=uuid.uuid4().hex, **changes),
        )

    def test_single_document_and_changed_scope(self):
        first = self.send(self.preview())
        self.assertEqual(first["answer"], "东区 AQ1，西区 BQ2")
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(self.preview()["reuse"]["id"], first["meta"]["workflow_id"])
        self.upload("C")
        preview = self.preview()
        self.assertNotIn("reuse", preview)
        self.assertEqual([p["reused"] for p in preview["parts"]], [True, False])
        altered = self.preview(text="仅提取每区最后一个标识。")
        self.assertFalse(any(p["reused"] for p in altered["parts"]))
        result = self.send(preview)
        self.assertEqual(result["answer"], "东区 AQ1，西区 CQ2")
        self.assertEqual(len(self.calls), 7)
        self.assertTrue(all("BQ2" not in p for p in self.calls[4:]))
        self.assertEqual(result["meta"]["workflow_metrics"]["reused_steps"], 1)
        self.assertNotIn("_result_links", result["meta"])
        self.assertIn("reuse", self.preview())
        dispatch("routing_feedback", {"run_id": first["meta"]["workflow_id"], "index": 0, "vote": -1})
        self.assertNotIn("reuse", self.preview())
        self.assertEqual([p["reused"] for p in self.preview()["parts"]], [False, True])

    def test_expiry_negative_feedback_and_deletion(self):
        first = self.send(self.preview())
        preview = self.preview()
        original = preview["reuse"]["id"]
        with patch("workflow_reuse.MAX_AGE", -1):
            self.assertNotIn("reuse", self.preview())
            with self.assertRaises(ValueError):
                self.send(preview["reuse"], reuse_id=original)
        dispatch("routing_feedback", {"run_id": original, "index": 0, "vote": -1})
        self.assertNotIn("reuse", self.preview())
        with self.assertRaises(ValueError):
            self.send(preview)
        dispatch("routing_feedback", {"run_id": original, "index": 0, "vote": 0})
        self.assertIn("reuse", self.preview())
        dispatch("delete", {"project": "default", "chat": first["chat"], "confirm": True})
        self.assertFalse(any(p["reused"] for p in self.preview()["parts"]))
        self.assertNotIn("reuse", self.preview())
        self.assertEqual(len(self.calls), 4)

    def test_explicit_clear_invalidates_outstanding_previews(self):
        first = self.send(self.preview())
        preview = self.preview()
        with self.assertRaises(ValueError):
            dispatch("clear_results", {"project": "default"})
        self.assertEqual(dispatch("clear_results", {"project": "default", "confirm": True}), {"cleared": 3})
        with self.assertRaises(ValueError):
            self.send(preview["reuse"], reuse_id=preview["reuse"]["id"])
        self.assertEqual(len(self.calls), 4)
        chat = dispatch("state", {"project": "default", "chat": first["chat"]})
        self.assertEqual(chat["messages"][-1]["content"], first["answer"])

    def test_conservative_limits(self):
        for text in [
            "按目前的政策汇总",
            "今日天气",
            "过去 24 小时",
            "明日交付",
            "最近三天",
            "last 24 hours",
            "latest version",
            "重新分析",
        ]:
            self.assertFalse(eligible({}, text))
        for docs in [[], [("a", "one")], [("a", "a"), ("a", "b")], [("a", "a")] * 4]:
            with self.assertRaises(ValueError):
                groups(docs)
