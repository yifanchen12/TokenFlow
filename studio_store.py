"""Local project library. Only explicit uploads enter the library or its portable backup."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import sqlite3
import tempfile
import time
import uuid
import zipfile
from contextlib import contextmanager
from pathlib import Path

from document_parser import MAX_FILE_BYTES, SUPPORTED_EXTENSIONS, parse_document_bytes
from tokenflow_store import _db_path

MAX_BACKUP = 64 * 1024 * 1024
MAX_MEMORIES = 40


def _id():
    return uuid.uuid4().hex


def _string(value, limit=None):
    if not isinstance(value, str) or (limit and len(value) > limit) or "\0" in value:
        raise ValueError("字段无效或过长")
    return value


def _name(value):
    value = _string(value, 240).strip()
    if not value or any(c in value for c in "/\\:\r\n") or value in (".", ".."):
        raise ValueError("请使用有效名称")
    return value


def _memory(value):
    text = _string(value.get("text"), 500).strip()
    pinned = value.get("pinned")
    if not text or type(pinned) is not bool:
        raise ValueError("请填写 1 至 500 字的项目记忆，并选择是否固定")
    return text, pinned


def _decode(data, limit):
    try:
        raw = base64.b64decode(data, validate=True)
    except (ValueError, TypeError):
        raise ValueError("文件编码错误") from None
    if not raw or len(raw) > limit:
        raise ValueError(f"文件为空或超过 {limit >> 20} MB")
    return raw


def _download(name, raw):
    return {"name": name, "data": base64.b64encode(raw).decode("ascii")}


def _extract(name, raw, allow_ocr):
    if Path(name).suffix.lower() in (".docx", ".pptx"):
        from studio_templates import inspect_template

        return inspect_template(name, raw)
    return parse_document_bytes(name, raw, allow_ocr=allow_ocr)["text"], ""


class StudioStore:
    def __init__(self, directory=None):
        root = Path(directory) if directory is not None else _db_path().parent
        root.mkdir(parents=True, exist_ok=True)
        self.path = root / "studio.sqlite3"
        with self.db() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS projects(id TEXT PRIMARY KEY,name TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS snapshot_settings(id INTEGER PRIMARY KEY, enabled INTEGER, error TEXT);
                INSERT OR IGNORE INTO snapshot_settings VALUES (1,0,'');
                CREATE TABLE IF NOT EXISTS preferences(project TEXT PRIMARY KEY REFERENCES projects(id),instructions TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS memories(
                    id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                    text TEXT NOT NULL,pinned INTEGER NOT NULL,UNIQUE(project,text)
                );
                CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY,project TEXT REFERENCES projects(id),title TEXT,updated INTEGER);
                CREATE TABLE IF NOT EXISTS messages(seq INTEGER PRIMARY KEY,chat TEXT REFERENCES chats(id),role TEXT,content TEXT,meta TEXT);
                CREATE INDEX IF NOT EXISTS conversation ON messages(chat,seq);
                CREATE TABLE IF NOT EXISTS result_links(
                    fingerprint TEXT PRIMARY KEY,
                    message INTEGER NOT NULL REFERENCES messages(seq) ON DELETE CASCADE,
                    step TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS result_message ON result_links(message);
                CREATE TABLE IF NOT EXISTS files(id TEXT PRIMARY KEY,project TEXT REFERENCES projects(id),name TEXT,text TEXT,style TEXT,raw BLOB);
                CREATE INDEX IF NOT EXISTS project_files ON files(project);
                INSERT OR IGNORE INTO projects VALUES ('default','我的项目');
            """)

    @contextmanager
    def db(self, write=False, *, snapshot=True):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            with db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
            if write and snapshot:
                # Never roll back or report a failed chat because an optional backup failed.
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    self._rotate(db)
        finally:
            db.close()

    @staticmethod
    def _require(row):
        if row is None:
            raise ValueError("项目、对话或资料不存在")
        return row

    def context(self, project, query=""):
        with self.db() as db:
            self._require(db.execute("SELECT id FROM projects WHERE id=?", (project,)).fetchone())
            return [
                dict(r)
                for r in db.execute(
                    "SELECT id,name,text,style FROM files WHERE project=? ORDER BY rowid DESC", (project,)
                )
            ]

    def append(self, project, chat, user, answer, meta=None):
        with self.db(True) as db:
            self._require(db.execute("SELECT id FROM projects WHERE id=?", (project,)).fetchone())
            now = time.time_ns()
            if chat:
                if not db.execute(
                    "UPDATE chats SET updated=? WHERE id=? AND project=?", (now, chat, project)
                ).rowcount:
                    raise ValueError("对话不属于当前项目")
            else:
                chat = _id()
                db.execute(
                    "INSERT INTO chats VALUES (?,?,?,?)", (chat, project, " ".join(user.split())[:48], now)
                )
            insert = "INSERT INTO messages(chat,role,content,meta) VALUES (?,?,?,?)"
            db.execute(insert, (chat, "user", _string(user), "{}"))
            # Local links only. Backups contain the conversation, never authority
            # to reuse a run in another project or database.
            links = meta.pop("_result_links", {}) if meta else {}
            seq = db.execute(insert, (chat, "assistant", _string(answer),
                                      json.dumps(meta or {}, ensure_ascii=False))).lastrowid
            db.executemany(
                "INSERT OR REPLACE INTO result_links VALUES(?,?,?)",
                [(key, seq, step) for key, step in links.items()],
            )
            return chat

    def linked_result(self, project, fingerprint):
        with self.db() as db:
            row = db.execute(
                """SELECT json_extract(m.meta,'$.workflow_id') AS run_id, l.step
                   FROM result_links l JOIN messages m ON l.message=m.seq
                   JOIN chats c ON c.id=m.chat
                   WHERE l.fingerprint=? AND c.project=? AND m.role='assistant'""",
                (fingerprint, project),
            ).fetchone()
            return dict(row) if row else None

    def clear_results(self, project):
        with self.db(True, snapshot=False) as db:
            count = db.execute(
                """DELETE FROM result_links WHERE message IN (
                   SELECT m.seq FROM messages m JOIN chats c ON c.id=m.chat WHERE c.project=?)""",
                (project,),
            ).rowcount
        return {"cleared": count}

    @staticmethod
    def _messages(db, chat):
        return [
            {"role": r[0], "content": r[1], "meta": json.loads(r[2])}
            for r in db.execute("SELECT role,content,meta FROM messages WHERE chat=? ORDER BY seq", (chat,))
        ]

    @staticmethod
    def _instructions(db, project):
        row = db.execute("SELECT instructions FROM preferences WHERE project=?", (project,)).fetchone()
        return row[0] if row else ""

    @staticmethod
    def _memories(db, project):
        return [
            {"id": key, "text": text, "pinned": bool(pinned)}
            for key, text, pinned in db.execute(
                "SELECT id,text,pinned FROM memories WHERE project=? ORDER BY pinned DESC,rowid DESC",
                (project,),
            )
        ]

    def _edit_memory(self, db, project, action, data):
        if not data.get("project"):
            raise ValueError("请先选择项目")
        rows = self._memories(db, project)
        key = data.get("id")
        if "id" in data and not any(m["id"] == key for m in rows):
            raise ValueError("项目记忆已变更，请刷新")
        if action == "memory_delete":
            if not key or data.get("confirm") is not True:
                raise ValueError("请先选择并确认删除项目记忆")
            db.execute("DELETE FROM memories WHERE id=? AND project=?", (key, project))
        else:
            text, pinned = _memory(data)
            if any(m["id"] != key and m["text"] == text for m in rows):
                raise ValueError("此内容已在项目记忆中")
            if key:
                db.execute(
                    "UPDATE memories SET text=?,pinned=? WHERE id=? AND project=?",
                    (text, pinned, key, project),
                )
            elif len(rows) < MAX_MEMORIES:
                db.execute("INSERT INTO memories VALUES (?,?,?,?)", (_id(), project, text, pinned))
            else:
                raise ValueError(f"每个项目最多保存 {MAX_MEMORIES} 条记忆")
        return {"memories": self._memories(db, project)}

    def dispatch(self, action, data):
        project = data.get("project") or "default"
        chat = data.get("chat") or ""
        if action in ("snapshots", "clear_snapshots", "restore_snapshot", "download_snapshot"):
            return self._snapshots(action, data)
        if action == "restore":
            return self._restore(_decode(data.get("data"), MAX_BACKUP))
        if action == "upload":
            name = _name(data.get("name"))
            raw = _decode(data.get("data"), MAX_FILE_BYTES)
            allow = data.get("allow_ocr", True)
            text, style = _extract(name, raw, allow is True)
        writes = ("project", "upload", "remove", "instructions", "rename", "delete",
                  "memory_save", "memory_delete")
        with self.db(action in writes) as db:
            if action == "project":
                key = _id()
                db.execute("INSERT INTO projects VALUES (?,?)", (key, _name(data.get("name"))))
                return {"id": key}
            if action == "backup":
                return _download(
                    time.strftime("TokenFlow-%Y%m%d-%H%M%S.zip"), self._backup(db, data.get("project"))
                )
            if action == "search":
                return self._search(db, _string(data.get("query"), 512), data.get("project"))
            self._require(db.execute("SELECT id FROM projects WHERE id=?", (project,)).fetchone())
            if action in ("memory_save", "memory_delete"):
                return self._edit_memory(db, project, action, data)
            if action in ("rename", "delete"):
                if not data.get("project") or ("chat" in data and not chat):
                    raise ValueError("请明确选择项目或对话")
                if chat:
                    self._require(
                        db.execute(
                            "SELECT id FROM chats WHERE project=? AND id=?", (project, chat)
                        ).fetchone()
                    )
                if action == "rename":
                    name = _name(data.get("name"))
                    if chat:
                        db.execute("UPDATE chats SET title=? WHERE id=?", (name, chat))
                    else:
                        db.execute("UPDATE projects SET name=? WHERE id=?", (name, project))
                    return {"name": name}
                if data.get("confirm") is not True:
                    raise ValueError("请先确认删除")
                if chat:
                    db.execute("DELETE FROM messages WHERE chat=?", (chat,))
                    db.execute("DELETE FROM chats WHERE id=?", (chat,))
                else:
                    if project == "default":
                        raise ValueError("默认项目不可删除")
                    db.execute(
                        "DELETE FROM messages WHERE chat IN (SELECT id FROM chats WHERE project=?)",
                        (project,),
                    )
                    db.execute("DELETE FROM chats WHERE project=?", (project,))
                    db.execute("DELETE FROM preferences WHERE project=?", (project,))
                    db.execute("DELETE FROM files WHERE project=?", (project,))
                    db.execute("DELETE FROM projects WHERE id=?", (project,))
                return {"deleted": True}
            if action == "instructions":
                value = _string(data.get("text"), 4000)
                db.execute("INSERT OR REPLACE INTO preferences VALUES (?,?)", (project, value))
                return {"instructions": value}
            if action == "state":
                projects = [dict(r) for r in db.execute("SELECT id,name FROM projects ORDER BY rowid")]
                chats = [
                    dict(r)
                    for r in db.execute(
                        "SELECT id,title FROM chats WHERE project=? ORDER BY updated DESC", (project,)
                    )
                ]
                if chat and not any(c["id"] == chat for c in chats):
                    raise ValueError("对话不属于当前项目")
                files = [
                    dict(r)
                    for r in db.execute(
                        "SELECT id,name,style FROM files WHERE project=? ORDER BY rowid DESC", (project,)
                    )
                ]
                return {
                    "projects": projects,
                    "instructions": self._instructions(db, project),
                    "memories": self._memories(db, project),
                    "chats": chats,
                    "files": files,
                    "messages": self._messages(db, chat),
                    "project": project,
                    "chat": chat,
                }
            if action == "upload":
                key = _id()
                db.execute("INSERT INTO files VALUES (?,?,?,?,?,?)", (key, project, name, text, style, raw))
                return {"id": key, "name": name, "style": style, "characters": len(text)}
            if action in ("read", "download", "remove", "export"):
                key = data.get("file")
                row = self._require(
                    db.execute("SELECT * FROM files WHERE project=? AND id=?", (project, key)).fetchone()
                )
                if action == "remove":
                    db.execute("DELETE FROM files WHERE id=?", (key,))
                    return {"removed": True}
                if action == "read":
                    return {k: row[k] for k in ("id", "name", "text", "style")}
                if action == "download":
                    return _download(row["name"], row["raw"])
                from studio_templates import render

                text = _string(data.get("text"), 500000).strip()
                if not text:
                    raise ValueError("没有可导出的正文")
                suffix = Path(row["name"]).suffix.lower()
                return _download("TokenFlow" + suffix, render(suffix, row["raw"], text))
        raise ValueError("未知资料操作")

    @staticmethod
    def _search(db, query, project):
        terms = query.casefold().split()
        hits = []
        if not terms:
            return {"hits": []}
        sql = """SELECT id project,NULL chat,NULL file,name title,'' text,NULL memory FROM projects
                 UNION ALL SELECT project,NULL,NULL,'项目记忆',text,id FROM memories
                 UNION ALL SELECT project,NULL,id,name,text,NULL FROM files
                 UNION ALL SELECT project,c.id,NULL,title,content,NULL FROM chats c JOIN messages m ON m.chat=c.id"""
        for row in db.execute(
            "SELECT * FROM (" + sql + ") WHERE ?='' OR project=?", (project or "", project or "")
        ):
            title, body = row["title"].casefold(), row["text"].casefold()
            if all(t in title or t in body for t in terms):
                pos = max(0, next((body.find(t) for t in terms if t in body), 0) - 60)
                hits.append({**dict(row), "text": row["text"][pos : pos + 240]})
                if len(hits) >= 100:
                    break
        return {"hits": hits}

    def _backup(self, db, project=None):
        # Reject large collections before loading their text and binary data into memory.
        minimum = db.execute(
            """
            SELECT COALESCE(SUM(bytes),0) FROM (
              SELECT project,length(raw)+length(CAST(text AS BLOB)) bytes FROM files
              UNION ALL
              SELECT project,length(CAST(content AS BLOB)) FROM messages JOIN chats ON messages.chat=chats.id
              UNION ALL
              SELECT project,length(CAST(text AS BLOB)) FROM memories
            ) WHERE ?='' OR project=?
        """,
            (project or "", project or ""),
        ).fetchone()[0]
        if minimum > MAX_BACKUP:
            raise ValueError("备份超过 64 MiB，请按项目导出")
        stream = io.BytesIO()
        projects = []
        size = 0
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
            for p, name in db.execute(
                "SELECT id,name FROM projects WHERE ?='' OR id=? ORDER BY rowid",
                (project or "", project or ""),
            ):
                chats = [
                    {"title": t, "messages": self._messages(db, c)}
                    for c, t in db.execute(
                        "SELECT id,title FROM chats WHERE project=? ORDER BY updated", (p,)
                    )
                ]
                files = []
                for r in db.execute("SELECT * FROM files WHERE project=? ORDER BY rowid", (p,)):
                    size += len(r["raw"])
                    if size > MAX_BACKUP:
                        raise ValueError("备份原件总量超过 64 MB")
                    z.writestr("files/" + r["id"], r["raw"])
                    files.append({k: r[k] for k in ("id", "name", "text", "style")})
                projects.append(
                    {
                        "name": name,
                        "chats": chats,
                        "files": files,
                        "instructions": self._instructions(db, p),
                        "memories": self._memories(db, p),
                    }
                )
            if not projects:
                raise ValueError("项目不存在")
            manifest = json.dumps({"version": 1, "projects": projects}, ensure_ascii=False).encode()
            if size + len(manifest) > MAX_BACKUP or len(z.infolist()) >= 10000:
                raise ValueError("备份超过恢复容量限制")
            z.writestr("studio.json", manifest)
        if stream.tell() > MAX_BACKUP:
            raise ValueError("备份超过 64 MB")
        return stream.getvalue()

    def _snapshot_files(self):
        folder = self.path.parent / "studio-backups"
        if folder.is_symlink() or (hasattr(folder, "is_junction") and folder.is_junction()):
            raise ValueError("备份目录不能是链接")
        return sorted(
            (
                p
                for p in folder.glob("studio-*.zip")
                if re.fullmatch(r"studio-[0-9]{19}-[a-f0-9]{32}\.zip", p.name)
                and not p.is_symlink()
                and p.is_file()
            ),
            reverse=True,
        )

    def _rotate(self, db):
        if not db.execute("SELECT enabled FROM snapshot_settings WHERE id=1").fetchone()[0]:
            return
        error = ""
        try:
            files = self._snapshot_files()
            # If an older cleanup failed, do not keep growing the directory.
            for old in files[3:]:
                old.unlink()
            folder = self.path.parent / "studio-backups"
            folder.mkdir(mode=0o700, exist_ok=True)
            raw = self._backup(db)
            target = folder / f"studio-{time.time_ns():019d}-{_id()}.zip"
            pending = None
            try:
                with tempfile.NamedTemporaryFile(dir=folder, delete=False) as temp:
                    pending = Path(temp.name)
                    temp.write(raw)
                    temp.flush()
                    os.fsync(temp.fileno())
                os.replace(pending, target)
            finally:
                if pending is not None:
                    pending.unlink(missing_ok=True)
            for old in files[2:3]:
                old.unlink()
        except (OSError, ValueError, zipfile.BadZipFile, sqlite3.Error, RecursionError):
            error = (
                "最近一次自动备份未完整完成，请检查目录权限、磁盘空间及全库 64 MiB 限制。可单独导出项目。"
            )
        db.execute("UPDATE snapshot_settings SET error=? WHERE id=1", (error,))

    def _snapshots(self, action, data):
        # Serialize file rotation and reads across server threads and processes.
        with self.db(True, snapshot=False) as db:
            if action == "snapshots" and "enabled" in data:
                if not isinstance(data["enabled"], bool):
                    raise ValueError("请选择是否启用自动备份")
                db.execute("UPDATE snapshot_settings SET enabled=?,error='' WHERE id=1", (data["enabled"],))
                self._rotate(db)
            enabled, error = db.execute("SELECT enabled,error FROM snapshot_settings WHERE id=1").fetchone()
            files = self._snapshot_files()
            if action == "clear_snapshots":
                if enabled or data.get("confirm") is not True:
                    raise ValueError("请先关闭自动备份并确认清理")
                for p in files:
                    p.unlink()
                files = []
            if action in ("snapshots", "clear_snapshots"):
                items = [
                    {
                        "id": p.name,
                        "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(p.stat().st_mtime)),
                        "size": p.stat().st_size,
                    }
                    for p in files
                ]
                return {
                    "enabled": bool(enabled),
                    "error": error,
                    "items": items,
                    "path": str(self.path.parent / "studio-backups"),
                }
            selected = self._require(next((p for p in files if p.name == data.get("id")), None))
            if selected.stat().st_size > MAX_BACKUP:
                raise ValueError("快照超过容量限制")
            raw = selected.read_bytes()
        return self._restore(raw) if action == "restore_snapshot" else _download(selected.name, raw)

    def _restore(self, raw):
        # Never extract paths to disk, execute SQL from archives, or overwrite existing data.
        ids = []
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as z, self.db(True) as db:
                entries = z.infolist()
                if len(entries) > 10000 or sum(i.file_size for i in entries) > MAX_BACKUP:
                    raise ValueError("备份解压后过大")
                if len({i.filename for i in entries}) != len(entries) or any(
                    i.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED) or i.flag_bits & 1
                    for i in entries
                ):
                    raise ValueError("备份存在重复条目或不支持的压缩方式")
                manifest = json.loads(z.read("studio.json"))
                if manifest["version"] != 1 or not isinstance(manifest["projects"], list):
                    raise ValueError("不支持的备份版本")
                used = set()
                for p in manifest["projects"]:
                    if not isinstance(p["files"], list) or not isinstance(p["chats"], list):
                        raise TypeError("项目格式错误")
                    project = _id()
                    ids.append(project)
                    db.execute(
                        "INSERT INTO projects VALUES (?,?)", (project, _name(p["name"])[:234] + "（恢复）")
                    )
                    db.execute(
                        "INSERT INTO preferences VALUES (?,?)",
                        (project, _string(p.get("instructions", ""), 4000)),
                    )
                    memories = p.get("memories", [])
                    if not isinstance(memories, list) or len(memories) > MAX_MEMORIES:
                        raise ValueError("项目记忆格式错误或超过上限")
                    seen_text = set()
                    for memory in reversed(memories):
                        if not isinstance(memory, dict):
                            raise TypeError("项目记忆格式错误")
                        text, pinned = _memory(memory)
                        if text in seen_text:
                            raise ValueError("项目记忆重复")
                        seen_text.add(text)
                        db.execute("INSERT INTO memories VALUES (?,?,?,?)", (_id(), project, text, pinned))
                    for f in p["files"]:
                        old = _string(f["id"], 32)
                        if not re.fullmatch("[a-f0-9]{32}", old) or Path(
                            _name(f["name"])
                        ).suffix.lower() not in SUPPORTED_EXTENSIONS | {".pptx"}:
                            raise ValueError("备份资料格式无效")
                        part = "files/" + old
                        if old in used or not 0 < z.getinfo(part).file_size <= MAX_FILE_BYTES:
                            raise ValueError("备份资料重复或大小无效")
                        used.add(old)
                        db.execute(
                            "INSERT INTO files VALUES (?,?,?,?,?,?)",
                            (
                                _id(),
                                project,
                                _name(f["name"]),
                                _string(f["text"]),
                                _string(f["style"], 4096),
                                z.read(part),
                            ),
                        )
                    for c in p["chats"]:
                        if not isinstance(c["messages"], list):
                            raise TypeError("对话格式错误")
                        chat = _id()
                        db.execute(
                            "INSERT INTO chats VALUES (?,?,?,?)",
                            (chat, project, _string(c["title"], 240), time.time_ns()),
                        )
                        for m in c["messages"]:
                            if m["role"] not in ("user", "assistant") or not isinstance(m["meta"], dict):
                                raise ValueError("无效消息")
                            # A restored project gets new identities. History is portable,
                            # but it must not control the original run or its feedback.
                            for field in ("workflow_id", "resume_id", "resume_args"):
                                m["meta"].pop(field, None)
                            db.execute(
                                "INSERT INTO messages(chat,role,content,meta) VALUES (?,?,?,?)",
                                (chat, m["role"], _string(m["content"]), json.dumps(m["meta"])),
                            )
                if len(entries) != len(used) + 1:
                    raise ValueError("存在未引用条目")
                if not ids:
                    raise ValueError("空备份")
        except (
            zipfile.BadZipFile,
            KeyError,
            TypeError,
            ValueError,
            RuntimeError,
            RecursionError,
            OSError,
            EOFError,
        ):
            raise ValueError("备份损坏、格式不支持或超过容量限制，未写入任何项目") from None
        return {"project": ids[0], "projects": len(ids), "ids": ids}
