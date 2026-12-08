import base64
import importlib.util
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from studio_store import StudioStore


def encoded(raw):
    return base64.b64encode(raw).decode()


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = StudioStore(temp.name)
        self.call = self.store.dispatch
        self.p = self.call("project", {"name": "研究"})["id"]

    def upload(self, name, raw):
        return self.call("upload", {"project": self.p, "name": name, "data": encoded(raw)})["id"]

    def test_instructions_scope_clear_and_restore(self):
        args = {"project": self.p}
        self.call("instructions", {**args, "text": "标题使用黑体"})
        self.assertEqual(self.call("state", {})["instructions"], "")
        with self.assertRaises(ValueError):
            self.call("instructions", {**args, "text": "字" * 4001})
        backup = self.call("backup", args)
        self.call("instructions", {**args, "text": ""})
        self.assertEqual(self.call("state", args)["instructions"], "")
        restored = self.call("restore", backup)
        self.assertEqual(restored["projects"], 1)
        self.assertEqual(
            self.call("state", {"project": restored["project"]})["instructions"], "标题使用黑体"
        )

    def test_project_boundaries_and_search(self):
        f = self.upload("笔记.md", "期末复习 Signals".encode())
        c = self.store.append(self.p, "", "你好", "中文答案", {"steps": ["本机"]})
        self.assertEqual(self.call("search", {"query": "signals 复习"})["hits"][0]["file"], f)
        self.assertEqual(self.call("search", {"query": "答案"})["hits"][0]["chat"], c)
        self.assertEqual(self.call("search", {"query": "答案", "project": "default"})["hits"], [])
        for action in ("read", "remove", "download", "export"):
            with self.assertRaises(ValueError):
                self.call(action, {"project": "default", "file": f})
        with self.assertRaises(ValueError):
            self.store.append("default", c, "x", "y", {})
        with self.assertRaises(ValueError):
            self.call("state", {"project": "default", "chat": c})
        self.assertEqual(self.store.context(self.p)[0]["id"], f)
        self.call("remove", {"project": self.p, "file": f})
        self.assertFalse(self.store.context(self.p))

    def test_rename_delete_and_isolation(self):
        c = self.store.append(self.p, "", "hello", "world")
        args = {"project": self.p}
        self.call("rename", {**args, "name": "论文"})
        self.call("rename", {**args, "chat": c, "name": "提纲"})
        state = self.call("state", args)
        self.assertEqual(state["projects"][-1]["name"], "论文")
        self.assertEqual(state["chats"][0]["title"], "提纲")
        for invalid in (
            args,
            {"project": "default", "confirm": True},
            {"project": "default", "chat": c, "confirm": True},
            {**args, "chat": "", "confirm": True},
        ):
            with self.assertRaises(ValueError):
                self.call("delete", invalid)
        self.call("delete", {**args, "chat": c, "confirm": True})
        self.assertFalse(self.call("state", args)["chats"])
        self.upload("notes.txt", b"hello")
        self.store.append(self.p, "", "hello", "world")
        self.call("instructions", {**args, "text": "formal"})
        self.call("delete", {**args, "confirm": True})
        self.assertFalse(self.call("search", {"query": "hello"})["hits"])
        with self.assertRaises(ValueError):
            self.call("state", args)

    def test_snapshot_rotation_recovery_and_cleanup(self):
        initial = self.call("snapshots", {})
        self.assertFalse(initial["enabled"])
        self.assertFalse(initial["items"])
        self.assertFalse(Path(initial["path"]).exists())
        first = self.call("snapshots", {"enabled": True})["items"][0]["id"]
        self.upload("a.txt", b"version")
        self.store.append(self.p, "", "question", "answer")
        before = self.call("snapshots", {})["items"][0]["id"]
        self.call("delete", {"project": self.p, "confirm": True})
        snapshots = StudioStore(self.store.path.parent).dispatch("snapshots", {})
        self.assertEqual(len(snapshots["items"]), 3)
        self.assertNotIn(first, [r["id"] for r in snapshots["items"]])
        self.assertTrue(self.call("download_snapshot", {"id": before})["data"])
        new = self.call("restore_snapshot", {"id": before})["ids"][-1]
        self.assertEqual(self.store.context(new)[0]["text"], "version")
        self.assertTrue(self.call("state", {"project": new})["chats"])
        with self.assertRaises(ValueError):
            self.call("download_snapshot", {"id": "../studio.sqlite3"})
        with self.assertRaises(ValueError):
            self.call("clear_snapshots", {"confirm": True})
        self.assertTrue(self.call("snapshots", {"enabled": False})["items"])
        other = Path(snapshots["path"]) / "unrelated.zip"
        other.write_bytes(b"keep")
        with self.assertRaises(ValueError):
            self.call("clear_snapshots", {})
        self.assertFalse(self.call("clear_snapshots", {"confirm": True})["items"])
        self.assertTrue(other.exists())

    def test_snapshot_failure_preserves_previous_and_new_chat(self):
        old = self.call("snapshots", {"enabled": True})["items"]
        with patch("studio_store.os.replace", side_effect=OSError("disk full")):
            chat = self.store.append(self.p, "", "question", "answer")
        status = self.call("snapshots", {})
        self.assertTrue(status["error"])
        self.assertEqual(status["items"], old)
        self.assertEqual(len(list(Path(status["path"]).iterdir())), 1)
        self.assertEqual(
            self.call("state", {"project": self.p, "chat": chat})["messages"][1]["content"], "answer"
        )
        with patch("studio_store.MAX_BACKUP", 1):
            self.upload("a.txt", b"ok")
        self.assertEqual(self.call("snapshots", {})["items"], old)
        self.store.append(self.p, chat, "next", "reply")
        self.assertFalse(self.call("snapshots", {})["error"])

    def test_restore_rejects_extra_entry(self):
        import zipfile

        stream = io.BytesIO(base64.b64decode(self.call("backup", {})["data"]))
        with zipfile.ZipFile(stream, "a") as z:
            z.writestr("../other", b"unexpected")
        with self.assertRaises(ValueError):
            self.call("restore", {"data": encoded(stream.getvalue())})
        self.assertEqual(len(self.call("state", {})["projects"]), 2)

    def test_portable_roundtrip_and_rollback(self):
        import zipfile

        self.upload("a.txt", b"original")
        self.store.append(self.p, "", "question", "reply", {"n": 42})
        backup = self.call("backup", {})
        new = self.call("restore", backup)["ids"][-1]
        self.assertNotEqual(new, self.p)
        s = self.call("state", {"project": new})
        self.assertEqual(
            self.call("download", {"project": new, "file": s["files"][0]["id"]})["data"],
            encoded(b"original"),
        )
        self.assertEqual(
            self.call("state", {"project": new, "chat": s["chats"][0]["id"]})["messages"][1]["meta"],
            {"n": 42},
        )
        with zipfile.ZipFile(io.BytesIO(base64.b64decode(backup["data"]))) as z:
            manifest = z.read("studio.json")
        bad = io.BytesIO()
        with zipfile.ZipFile(bad, "w") as z:
            z.writestr("studio.json", manifest)
        with self.assertRaises(ValueError):
            self.call("restore", {"data": encoded(bad.getvalue())})
        self.assertEqual(self.call("state", {})["projects"], s["projects"])

    def export(self, doc, name, text):
        buf = io.BytesIO()
        doc.save(buf)
        f = self.upload(name, buf.getvalue())
        result = self.call("export", {"project": self.p, "file": f, "text": text})
        self.assertEqual(
            self.call("download", {"project": self.p, "file": f})["data"], encoded(buf.getvalue())
        )
        self.assertTrue(self.store.context(self.p)[0]["style"])
        return io.BytesIO(base64.b64decode(result["data"]))

    @unittest.skipUnless(importlib.util.find_spec("docx"), "optional python-docx")
    def test_word(self):
        from docx import Document
        from docx.shared import Pt

        d = Document()
        d.add_heading("old heading", 1)
        d.add_paragraph("old body").runs[0].font.size = Pt(17)
        out = Document(self.export(d, "格式.docx", "# 新标题\n新**正文**"))
        self.assertEqual([p.text for p in out.paragraphs], ["新标题", "新正文"])
        self.assertEqual(out.paragraphs[0].style.name, "Heading 1")
        self.assertEqual(out.paragraphs[1].runs[0].font.size.pt, 17)
        self.assertTrue(out.paragraphs[1].runs[1].font.bold)

    @unittest.skipUnless(importlib.util.find_spec("pptx"), "optional python-pptx")
    def test_ppt(self):
        from pptx import Presentation
        from pptx.util import Pt

        d = Presentation()
        s = d.slides.add_slide(d.slide_layouts[1])
        s.shapes.title.text = "old"
        s.placeholders[1].text = "old body"
        s.placeholders[1].text_frame.paragraphs[0].runs[0].font.size = Pt(21)
        s.notes_slide.notes_text_frame.text = "old notes"
        out = Presentation(self.export(d, "模板.pptx", "# 甲\n**第一段**\n---\n# 乙\n第二段"))
        self.assertEqual([s.shapes.title.text for s in out.slides], ["甲", "乙"])
        self.assertEqual(out.slides[0].placeholders[1].text, "第一段")
        self.assertTrue(out.slides[0].placeholders[1].text_frame.paragraphs[0].runs[0].font.bold)
        self.assertEqual(out.slides[0].placeholders[1].text_frame.paragraphs[0].runs[0].font.size.pt, 21)
        self.assertFalse(out.slides[0].notes_slide.notes_text_frame.text)
        shorter = Presentation(self.export(out, "模板.pptx", "单页"))
        self.assertEqual(len(shorter.slides), 1)
        self.assertFalse(shorter.slides[0].placeholders[1].text)


if __name__ == "__main__":
    unittest.main()
