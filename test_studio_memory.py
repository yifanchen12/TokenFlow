"""Offline regression tests for project memory, reviewed prompts and incremental retrieval."""

import base64
import io
import json
import os
import tempfile
import unittest
import uuid
import zipfile
from pathlib import Path
from unittest.mock import Mock, patch

from runtime_config import RuntimeConfig
from studio_api import dispatch
from studio_chat import _ChunkIndex, chat, rank
from studio_store import StudioStore


class ProjectMemory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        env = patch.dict(
            os.environ,
            TOKENFLOW_DB_PATH=str(root / "docs.db"),
            TOKENFLOW_CONFIG_DB=str(root / "settings.db"),
        )
        env.start()
        self.addCleanup(env.stop)
        self.store = StudioStore()
        self.project = dispatch("project", {"name": "甲组"})["id"]
        self.data = {"project": self.project, "text": "上线条件是什么？", "provider": "fixture"}

    def save(self, text, pinned=False, **extra):
        return dispatch(
            "memory_save",
            dict(project=self.project, text=text, pinned=pinned, **extra),
        )["memories"]

    def upload(self, text):
        dispatch(
            "upload",
            {"project": self.project, "name": "参考.md", "data": base64.b64encode(text.encode()).decode()},
        )

    def test_pins_recall_scope_search_and_exclusion(self):
        self.save("未提及的私有信息")
        for i in range(5):
            self.save(f"发布门槛记录 {i}")
        saved = self.save("固定的版本 R17", True)
        self.assertEqual(saved[0]["text"], "固定的版本 R17")
        self.assertEqual(dispatch("state", {})["memories"], [])
        self.assertEqual(dispatch("search", {"project": "default", "query": "R17"})["hits"], [])
        hit = dispatch("search", {"query": "R17"})["hits"][0]
        self.assertEqual(hit["memory"], saved[0]["id"])
        preview = dispatch("preview", self.data)
        self.assertIn("固定的版本 R17", preview["content"])
        self.assertIn("发布门槛记录 4", preview["content"])
        self.assertNotIn("未提及", preview["content"])
        self.assertNotIn("发布门槛记录 0", preview["content"])
        self.assertEqual(preview["meta"]["memory_count"], 4)
        for override in ({"no_memory": True}, {"provider": "offline"}, {"project": "default"}):
            other = dispatch("preview", {**self.data, **override})
            self.assertFalse(other.get("memory_confirmation"))
            self.assertNotIn("R17", other["content"])

    def test_edit_delete_and_validate(self):
        args = {"project": self.project}
        key = self.save("第一版")[0]["id"]
        for bad in ("", " \n", "\0", "a" * 501, None, "第一版"):
            with self.assertRaises(ValueError):
                self.save(bad)
        with self.assertRaises(ValueError):
            self.save("不能使用数字 1 代替布尔值", 1)
        for action in ("memory_save", "memory_delete"):
            with self.assertRaises(ValueError):
                dispatch(
                    action, {"project": "default", "id": key, "text": "修改", "pinned": True, "confirm": True}
                )
        edited = self.save("第二版", True, id=key)
        self.assertEqual(edited, [{"id": key, "text": "第二版", "pinned": True}])
        with self.assertRaises(ValueError):
            dispatch("memory_delete", dict(args, id=key))
        self.assertFalse(dispatch("memory_delete", dict(args, id=key, confirm=True))["memories"])
        self.save("第三版", True)
        dispatch("delete", dict(args, confirm=True))
        self.assertFalse(dispatch("search", {"query": "第三版"})["hits"])

    def test_backup_restore_and_invalid_archive_rollback(self):
        self.save("预算 500")
        self.save("截止日期 8 月")
        before = self.save("保留中英文名称", True)
        backup = dispatch("backup", {"project": self.project})
        result = dispatch("restore", backup)
        after = dispatch("state", {"project": result["project"]})["memories"]
        self.assertEqual([m["text"] for m in before], [m["text"] for m in after])
        self.assertTrue(after[0]["pinned"])
        self.assertNotEqual(before[0]["id"], after[0]["id"])
        with self.assertRaises(ValueError):
            dispatch("send", dict(self.data, project=result["project"]))
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(backup["data"]))) as z:
            manifest = json.loads(z.read("studio.json"))

        def restore():
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w") as z:
                z.writestr("studio.json", json.dumps(manifest))
            return dispatch("restore", {"data": base64.b64encode(buf.getvalue()).decode()})

        projects = dispatch("state", {})["projects"]
        manifest["projects"][0]["memories"][0]["pinned"] = "false"
        with self.assertRaises(ValueError):
            restore()
        self.assertEqual(dispatch("state", {})["projects"], projects)
        del manifest["projects"][0]["memories"]
        self.assertFalse(dispatch("state", {"project": restore()["project"]})["memories"])

    def test_restored_history_has_no_control_over_original_run(self):
        meta = dict(workflow_id="1"*32, resume_id="2"*32, resume_args={"files": ["original"]},
                    workflow_metrics={"model_count": 2}, workflow_steps=[{"instruction":"提取编号"}])
        self.store.append(self.project, "", "问题", "回答", meta)
        copy = dispatch("restore", dispatch("backup", {"project": self.project}))["project"]
        chat_id = dispatch("state", {"project": copy})["chats"][0]["id"]
        saved = dispatch("state", {"project": copy, "chat": chat_id})["messages"][-1]["meta"]
        self.assertEqual(saved, {k: meta[k] for k in ("workflow_steps", "workflow_metrics")})

    def test_single_model_binds_preview_before_selector_and_final_call(self):
        self.upload("上线条件一")
        self.upload("上线条件二")
        key = self.save("固定提示", True)[0]["id"]
        args = dict(self.data, refine=True)
        model = Mock(side_effect=[{"answer": "1"}, {"answer": "通过"}])
        preview = chat(self.store, args, preview=True)
        confirmed = dict(args, memory_confirmation=preview["memory_confirmation"])
        for bad in (args, dict(confirmed, model="other"), dict(confirmed, no_files=True)):
            with self.assertRaises(ValueError):
                chat(self.store, bad, generate=model)
        self.save("更新提示", True, id=key)
        with self.assertRaises(ValueError):
            chat(self.store, confirmed, generate=model)
        model.assert_not_called()
        preview = chat(self.store, args, preview=True)
        confirmed = dict(args, memory_confirmation=preview["memory_confirmation"])
        chat(self.store, confirmed, generate=model)
        self.assertEqual(model.call_count, 2)
        self.assertNotIn("更新提示", model.call_args_list[0].args[1])
        self.assertIn("更新提示", model.call_args_list[1].args[1])
        dispatch("memory_delete", {"project": self.project, "id": key, "confirm": True})
        with self.assertRaises(ValueError):
            chat(self.store, confirmed, generate=model)
        self.assertEqual(model.call_count, 2)

    def test_workflow_confirmation_includes_memory(self):
        key = self.save("固定版本号 R17", True)[0]["id"]
        args = dict(self.data, request_id=uuid.uuid4().hex)
        preview = dispatch("workflow_preview", args)
        self.assertIn("固定版本号 R17", preview["content"])
        self.save("固定版本号 R18", True, id=key)
        with patch("studio_workflow.start_task") as start:
            with self.assertRaisesRegex(ValueError, "重新预览"):
                dispatch("workflow_send", dict(args, confirmation=preview["confirmation"]))
            start.assert_not_called()

    def test_memory_confirmation_rejects_changed_endpoint_under_same_id(self):
        config = RuntimeConfig()
        profile = {
            "id": "saved",
            "name": "fixture",
            "local": False,
            "base_url": "http://127.0.0.1:9/v1",
            "protocol": "openai",
            "models": ["fixture"],
        }
        config.save_profile(profile)
        self.save("经审阅的项目资料", True)
        args = dict(self.data, provider="profile:saved", model="fixture")
        preview = dispatch("preview", args)
        config.save_profile(dict(profile, base_url="http://127.0.0.1:8/v1"))
        with patch("studio_models.generate") as model:
            with self.assertRaisesRegex(ValueError, "请先预览"):
                dispatch("send", dict(args, memory_confirmation=preview["memory_confirmation"]))
            model.assert_not_called()

    def test_incremental_retrieval_same_file_id_new_content(self):
        docs = [
            {"id": "1", "name": "alpha", "text": "发布门槛 P95 310 ms"},
            {"id": "2", "name": "beta", "text": "交付期限为明年"},
        ]

        def search(project):
            stats = {"reused": 0, "indexed": 0}
            evidence, _ = rank(docs, "上线条件？deadline?", project=project, stats=stats)
            return evidence, stats

        first, cold = search(self.project)
        self.assertEqual(len(first), 2)
        self.assertEqual(cold, {"reused": 0, "indexed": 2})
        self.assertEqual(search(self.project), (first, {"reused": 2, "indexed": 0}))
        self.assertEqual(search(self.project + "x"), (first, cold))
        docs[0]["text"] = "无关内容"
        updated, partial = search(self.project)
        self.assertEqual(len(updated), 1)
        self.assertIn("明年", updated[0][1])
        self.assertEqual(partial, {"reused": 1, "indexed": 1})
        index = _ChunkIndex(capacity=16)
        for doc in docs:
            index.vocabulary(self.project, doc["id"], doc["text"], partial)
        self.assertEqual(len(index.entries), 1)
        self.assertLessEqual(index.used, index.capacity)


if __name__ == "__main__":
    unittest.main()
