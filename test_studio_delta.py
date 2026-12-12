"""Offline checks for incremental indexing and workflow source boundaries."""

import random
import unittest
from unittest.mock import Mock, patch

from studio_chat import _ChunkIndex, chat, chunks, rank


class DeltaIndexTests(unittest.TestCase):
    def setUp(self):
        self.index = _ChunkIndex()
        active = patch("studio_chat._index", self.index)
        active.start()
        self.addCleanup(active.stop)

    def test_reupload_keeps_content_matches_and_discards_deleted_text(self):
        source = "".join(
            f"第{i}页 发布记录：样本编号 {i * 83}，修订编号 {i % 23}，用户反馈摘要记录请查看第{i * 2}项的答复。\n"
            for i in range(1200)
        ).replace("第620页", "旧约定 keystone997")
        store = Mock(path="a")
        store.dispatch.return_value = {"project": "p", "messages": []}
        data = {"project": "p", "text": "keystone997;magnolia822"}
        store.context.return_value = [{"id": "a", "name": "old.txt", "text": source}]
        first = chat(store, data, preview=True)
        self.assertIn("keystone997", first["content"])
        self.assertEqual(first["meta"]["index"]["reused"], 0)
        updated = "  资料新增一行\n" + source.replace("旧约定 keystone997", "新约定 magnolia822")
        store.context.return_value = [{"id": "b", "name": "new.txt", "text": updated}]
        revised = chat(store, data, preview=True)
        self.assertIn("magnolia822", revised["content"])
        self.assertNotIn("keystone997", revised["content"])
        self.assertTrue(all(s.startswith("new.txt") for s in revised["meta"]["sources"]))
        stats = revised["meta"]["index"]
        self.assertGreater(stats["indexed"], 0)
        self.assertGreater(stats["reused"], stats["indexed"] * 4)
        self.assertEqual(chat(store, data, preview=True)["meta"]["index"]["indexed"], 0)
        self.assertNotIn("magnolia822", repr(self.index.entries))
        self.assertNotIn("new.txt", repr(self.index.entries))
        store.path = "b"
        self.assertEqual(chat(store, data, preview=True)["meta"]["index"]["reused"], 0)
        store.context.return_value = []
        self.assertEqual(chat(store, data, preview=True)["content"], "")

    def test_dense_ocr_realigns_and_offsets_point_to_the_current_text(self):
        rng = random.Random(170)
        text = "".join(chr(rng.randrange(0x4E00, 0x6000)) for _ in range(50000))
        before = {piece for _, piece in chunks({"name": "ocr", "text": text})}
        updated = "  增补说明" + text
        after = list(chunks({"name": "ocr", "text": updated}))
        self.assertGreater(sum(piece in before for _, piece in after), len(before) * 0.8)
        end = 0
        for label, piece in after:
            pos = int(label.split()[-1]) - 1
            self.assertEqual(piece, updated[pos : pos + len(piece)])
            self.assertLessEqual(pos, max(2, end - 64))
            end = pos + len(piece)
        self.assertEqual(end, len(updated))

    def test_large_function_excerpt_keeps_referenced_module_constants(self):
        source = "MAX_SIZE = 4096\n" + "# filler\n" * 1500 + "def capacity():\n    return MAX_SIZE"
        with patch("tokenflow.compact_content", return_value=source):
            evidence, _ = rank([{"name": "f.py", "text": source}], "capacity")
        self.assertIn("MAX_SIZE = 4096", "\n".join(text for _, text in evidence))


class Capture:
    def __init__(self, path="standard"):
        self.intent = {"path": path}

    def execute(self, question, content, meta, event):
        self.content = content
        return "ok"


class WorkflowSourcesTests(unittest.TestCase):
    def setUp(self):
        self.store = Mock(path="studio")
        self.state = self.store.dispatch.return_value = {
            "project": "p",
            "chat": "c",
            "instructions": "preference",
            "messages": [{"role": "user", "content": "earlier"}],
            "memories": [{"text": "remembered", "pinned": True}],
        }
        self.docs = self.store.context.return_value = [
            {"id": "z", "name": "z.txt", "text": "zulu"},
            {"id": "a", "name": "a.txt", "text": "alpha"},
            {"id": "t", "name": "style.txt", "text": "omitted", "style": "bold"},
        ]
        self.data = {
            "project": "p",
            "chat": "c",
            "text": "alpha",
            "template": "t",
            "provider": "workflow",
            "smart": True,
            "incremental": True,
        }

    def capture(self, path="standard", limit=None):
        preview, send = Capture(path), Capture(path)
        response = chat(self.store, self.data, True, preview, limit)
        with patch("studio_workflow.Workflow", Capture):
            chat(self.store, self.data, False, send, limit)
        self.assertEqual(preview.source_signature, send.source_signature)
        self.assertEqual(response["content"], send.content)
        self.assertEqual(getattr(preview, "documents", None), getattr(send, "documents", None))
        self.assertEqual(getattr(preview, "background", None), getattr(send, "background", None))
        return response["meta"], send

    def test_full_documents_separate_from_background_and_budget_is_enforced(self):
        meta, flow = self.capture()
        self.assertEqual(meta["context_mode"], "full")
        self.assertEqual(flow.documents, [("a.txt", "alpha"), ("z.txt", "zulu")])
        self.assertLess(flow.content.index("alpha"), flow.content.index("zulu"))
        self.assertNotIn("omitted", flow.content)
        self.assertNotIn("alpha", flow.background)
        for phrase in ("earlier", "remembered", "preference", "bold"):
            self.assertIn(phrase, flow.background)
        with self.assertRaisesRegex(ValueError, "输入上限"):
            self.capture(limit=1)
        self.docs[0]["text"] = "x" * 160001
        with self.assertRaisesRegex(ValueError, "16 万"):
            self.capture()

    def test_document_statistics_and_standalone_calculation_have_no_parts(self):
        self.data.update(text="统计字符数", files=["z"])
        _, counter = self.capture()
        self.assertFalse(hasattr(counter, "documents"))
        self.assertEqual(counter.content, "zulu")
        self.store.context.reset_mock()
        self.data.update(text="3+5", template="gone", files=["missing"], mode="full")
        self.state["messages"][0]["content"] = "x" * 160001
        meta, calculator = self.capture("calculate", limit=1)
        self.store.context.assert_not_called()
        self.assertEqual(calculator.content, "")
        self.assertEqual((meta["input_tokens"], meta["memory_count"], meta["sources"]), (0, 0, []))
        self.assertFalse(hasattr(calculator, "documents"))

    def test_signature_covers_unsent_text_source_identity_and_background(self):
        self.data["incremental"] = False
        self.docs[0]["text"] = "notselected " * 1000
        _, original = self.capture()
        self.assertFalse(hasattr(original, "documents"))
        self.assertNotIn("notselected", original.content)
        for obj, key in (
            (self.docs[0], "text"),
            (self.docs[0], "name"),
            (self.docs[0], "id"),
            (self.docs[2], "style"),
            (self.state, "instructions"),
            (self.state["memories"][0], "text"),
            (self.state["messages"][0], "content"),
        ):
            with self.subTest(key=key), patch.dict(obj, {key: obj[key] + "updated"}):
                _, changed = self.capture()
                self.assertNotEqual(original.source_signature, changed.source_signature)
        self.data["files"] = ["z", "a"]
        self.assertNotEqual(original.source_signature, self.capture()[1].source_signature)
