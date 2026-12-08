import base64
import io
import tempfile
import unittest
from unittest.mock import Mock, patch

import studio_desktop as desktop
from studio_api import handle
from studio_chat import cancel, chat, progress
from studio_store import StudioStore


class ProjectChat(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store = StudioStore(root.name)
        self.data = {
            "project": "default",
            "text": "学费金额？住宿日期？",
            "provider": "fixture",
            "model": "m",
            "effort": "high",
        }
        self.put("费用.txt", "学费金额为 3800 元。" + "背景说明" * 5000)
        self.put("住宿.txt", "住宿日期为九月三日。")
        self.put("无关.txt", "无关原文")

    def put(self, name, text):
        return self.store.dispatch(
            "upload",
            {
                "project": "default",
                "name": name,
                "allow_ocr": True,
                "data": base64.b64encode(text.encode()).decode(),
            },
        )["id"]

    def test_preview_and_followup(self):
        model = Mock(return_value={"answer": "本轮结论"})
        preview = chat(self.store, self.data, True, model)
        model.assert_not_called()
        self.assertIn("3800", preview["content"])
        self.assertIn("九月三日", preview["content"])
        self.assertNotIn("无关原文", preview["content"])
        self.assertLess(
            preview["meta"]["input_tokens"], preview["meta"]["original_tokens"] // 5
        )
        result = chat(self.store, self.data, generate=model)
        model.assert_called_once_with(
            self.data["text"], preview["content"], "fixture", "m", "high"
        )
        self.assertIn(
            "本轮结论",
            chat(self.store, dict(self.data, chat=result["chat"]), True)["content"],
        )

    def test_full_and_isolation(self):
        self.assertIn(
            "无关原文",
            chat(self.store, dict(self.data, text="总结全文"), True)["content"],
        )
        pid = self.store.dispatch("project", {"name": "另一个项目"})["id"]
        self.assertEqual(
            "", chat(self.store, dict(self.data, project=pid), True)["content"]
        )
        with self.assertRaises(ValueError):
            chat(
                self.store,
                dict(self.data, project=pid, files=[self.put("限定.txt", "仅此文件")]),
                True,
            )

    def test_switch_reuses_offline_excerpt_without_repeating_it(self):
        offline = chat(self.store, dict(self.data, provider="offline"))
        follow = dict(self.data, chat=offline["chat"], model="next")
        preview = chat(self.store, follow, True)
        self.assertEqual(preview["meta"]["previous_provider"], "offline")
        self.assertEqual(preview["meta"]["context_mode"], "compact")
        self.assertEqual(preview["content"].count("学费金额为 3800 元"), 1)
        self.assertIn("见本轮资料", preview["content"])
        # If the next turn excludes those sources, do not create dangling
        # references or silently rewrite the stored transcript.
        omitted = chat(self.store, dict(follow, no_files=True), True)
        self.assertIn("学费金额为 3800 元", omitted["content"])
        self.assertNotIn("见本轮资料", omitted["content"])
        full = chat(self.store, dict(follow, mode="full"), True)
        self.assertEqual(full["content"].count("学费金额为 3800 元"), 2)
        model = Mock(return_value={"answer": "已核对"})
        chat(self.store, follow, generate=model)
        self.assertEqual(model.call_args.args[1], preview["content"])
        self.assertEqual(model.call_args.args[3], "next")

    def test_switch_keeps_question_and_both_ends_of_long_answer(self):
        thread = self.store.append(
            "default", "", "上轮必须保留的条件",
            "开头结论" + "正文" * 4000 + "结尾附注",
            {"provider": "fixture", "model": "first"},
        )
        preview = chat(
            self.store, dict(self.data, chat=thread, text="继续", no_files=True), True
        )
        self.assertEqual(preview["meta"]["previous_model"], "first")
        self.assertIn("user | 上轮必须保留的条件", preview["content"])
        self.assertIn("assistant | 开头结论", preview["content"])
        self.assertIn("结尾附注", preview["content"])
        self.assertLess(len(preview["content"]), 3400)

    def test_budget_blocks_selector_and_final_request(self):
        model = Mock()
        data = dict(self.data, refine=True)
        preview = chat(self.store, data, True, model, limit=1)
        self.assertTrue(preview["meta"]["over_budget"])
        with self.assertRaisesRegex(ValueError, "输入上限"):
            chat(self.store, data, generate=model, limit=1)
        model.assert_not_called()
        self.assertFalse(self.store.dispatch("state", {})["chats"])

    def test_automatic_full_mode_disclosed(self):
        data = dict(self.data, text="计算平均值")
        preview = chat(self.store, data, True)
        self.assertEqual(preview["meta"]["context_mode"], "full")
        self.assertEqual(preview["meta"]["original_tokens"], preview["meta"]["input_tokens"])
        self.assertFalse(preview["meta"]["over_budget"])

    def test_refine_only_copies_real_evidence(self):
        for answer in ("1", "伪造段落", "999"):
            model = Mock(side_effect=[{"answer": answer}, {"answer": "结论"}])
            result = chat(self.store, dict(self.data, refine=True), generate=model)
            self.assertEqual(model.call_count, 2)
            self.assertEqual(model.call_args_list[0].args[2], "auto")
            self.assertNotIn("伪造段落", model.call_args.args[1])
            self.assertEqual(len(result["meta"]["sources"]), 2)
            self.assertIn("九月三日", "".join(result["meta"]["excerpts"]))
            self.assertIn("3800", model.call_args.args[1])

    def test_offline_and_bad_request(self):
        model = Mock()
        result = chat(self.store, dict(self.data, provider="offline"), generate=model)
        model.assert_not_called()
        self.assertEqual(result["meta"]["input_tokens"], 0)
        self.assertIn("3800", result["answer"])
        self.assertEqual(
            handle("state", {"Content-Length": 2}, io.BytesIO(b"[]"))[1], 400
        )

    def test_effort_forwarding(self):
        import tokenflow

        with (
            patch.object(tokenflow, "_resolve_harness_command", return_value=["codex"]),
            patch("native_text.run_text", return_value={}) as run,
        ):
            tokenflow.execute_harness(
                "codex", "auto", "q", text_only=True, effort="high", native_config={}
            )
            self.assertIn('model_reasoning_effort="high"', run.call_args.args[0])

    def test_verified_code_without_inference(self):
        file = self.put("calc.py", "BASE = 39\ndef total():\n    return BASE + 3")
        model = Mock()
        data = {
            "project": "default",
            "text": "total 的返回值是多少？只回答数字。",
            "provider": "auto",
            "files": [file],
        }
        self.assertEqual(chat(self.store, data, True, model)["meta"]["input_tokens"], 0)
        self.assertEqual(chat(self.store, data, generate=model)["answer"], "42")
        model.assert_not_called()

    def test_cancel_and_budget_do_not_commit(self):
        def stop(*args):
            cancel("cancel-test")
            return {"answer": "late"}

        with self.assertRaisesRegex(ValueError, "已停止"):
            chat(self.store, dict(self.data, request_id="cancel-test"), generate=stop)
        with self.assertRaisesRegex(ValueError, "输入上限"):
            chat(self.store, self.data, generate=stop, limit=1)
        self.assertFalse(self.store.dispatch("state", {})["chats"])

    def test_older_context_and_no_files(self):
        thread = self.store.append("default", "", "宿舍门牌", "北楼 312")
        for i in range(6):
            self.store.append("default", thread, str(i), "无关消息")
        data = dict(self.data, chat=thread, no_files=True, text="宿舍门牌和学费金额")
        preview = chat(self.store, data, True)
        self.assertIn("北楼 312", preview["content"])
        self.assertNotIn("3800", preview["content"])

    def test_progress_only_lives_during_request(self):
        key = "stream-test"

        def stream(*args, on_text, cancel_event):
            on_text("第一段")
            self.assertEqual(progress(key)["text"], "第一段")
            self.assertEqual(progress("other-id")["text"], "")
            return {"answer": "第一段和第二段"}

        with patch("studio_models.generate", side_effect=stream):
            chat(self.store, dict(self.data, request_id=key))
        self.assertEqual(progress(key)["text"], "")

    def test_desktop_changed_or_replayed(self):
        from PIL import Image

        line = {
            "text": "示例",
            "confidence": 0.9,
            "box": [[1, 1], [19, 1], [19, 19], [1, 19]],
        }
        with (
            patch.object(
                desktop,
                "screen",
                side_effect=[Image.new("RGB", (40, 40), c) for c in ("white", "black")],
            ),
            patch("local_ocr.recognize", return_value={"lines": [line]}),
        ):
            obs = desktop.observe()
            self.assertEqual(obs["targets"][0]["x"], 10)
            for _ in range(2):
                with self.assertRaises(ValueError):
                    desktop.act(
                        {
                            "kind": "move",
                            "confirm": True,
                            "index": 0,
                            "nonce": obs["nonce"],
                        }
                    )

    def test_desktop_single_confirmed_click(self):
        from PIL import Image

        line = {
            "text": "示例",
            "confidence": 0.9,
            "box": [[1, 1], [19, 1], [19, 19], [1, 19]],
        }
        with (
            patch.object(desktop, "screen", return_value=Image.new("RGB", (40, 40))),
            patch("local_ocr.recognize", return_value={"lines": [line]}),
            patch.dict(desktop.os.environ, TOKENFLOW_PC_AGENT_EXECUTE="1"),
            patch.object(desktop.ctypes, "windll", create=True) as windows,
        ):
            obs = desktop.observe()
            data = {"kind": "click", "index": 0, "nonce": obs["nonce"]}
            with self.assertRaises(ValueError):
                desktop.act(data)
            data["confirm"] = True
            desktop.act(data)
            windows.user32.SetPhysicalCursorPos.assert_called_once_with(10, 10)
            self.assertEqual(windows.user32.mouse_event.call_count, 2)
            with self.assertRaises(ValueError):
                desktop.act(data)


if __name__ == "__main__":
    unittest.main()
