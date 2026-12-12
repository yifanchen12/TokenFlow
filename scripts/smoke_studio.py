"""Smoke test the packaged project workspace with synthetic files and a loopback gateway."""

import base64
import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request as http
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import ClassVar
import runpy

VERSION = runpy.run_path(str(Path(__file__).resolve().parents[1] / "tokenflow_version.py"))["VERSION"]

from docx import Document
from PIL import Image, ImageDraw, ImageFont
from pptx import Presentation


class Gateway(BaseHTTPRequestHandler):
    calls: ClassVar[list] = []

    def do_POST(self):
        self.calls.append(
            json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        )
        self.send_response(200)
        self.end_headers()
        self.wfile.write(
            json.dumps(
                {
                    "choices": [
                        {
                            "message": {"content": "fixture answer"},
                            "finish_reason": "stop",
                        }
                    ],
                    "usage": {"prompt_tokens": 100, "completion_tokens": 2},
                }
            ).encode()
        )


def test(exe, root):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = dict(
        os.environ,
        TOKENFLOW_HOST="127.0.0.1",
        TOKENFLOW_PORT=str(port),
        TOKENFLOW_OPEN_BROWSER="0",
        TOKENFLOW_DB_PATH=str(root / "files.db"),
        TOKENFLOW_CONFIG_DB=str(root / "settings.db"),
    )
    gateway = ThreadingHTTPServer(("127.0.0.1", 0), Gateway)
    threading.Thread(target=gateway.serve_forever, daemon=True).start()
    proc = subprocess.Popen(
        [exe], env=env, cwd=root, creationflags=subprocess.CREATE_NO_WINDOW
    )
    headers = {"Content-Type": "application/json"}

    def call(action, **kw):
        path = action if action.startswith("/") else "/api/studio/" + action
        request = http.Request(base + path, json.dumps(kw).encode(), headers)
        try:
            with http.urlopen(request, timeout=240) as r:
                return json.load(r)
        except http.HTTPError as e:
            raise RuntimeError(action, json.load(e).get("error")) from None

    def upload(name, raw):
        return call(
            "upload", project="default", name=name, data=base64.b64encode(raw).decode()
        )["id"]

    try:
        for _ in range(120):
            try:
                with http.urlopen(base + "/api/session", timeout=1) as r:
                    headers["X-TokenFlow-Token"] = json.load(r)["token"]
                break
            except OSError:
                time.sleep(0.5)
        assert "X-TokenFlow-Token" in headers
        with http.urlopen(base + "/health") as response:
            assert json.load(response)["version"] == VERSION
        try:
            http.urlopen(http.Request(base + "/api/session", headers={"Host":"untrusted.invalid"}))
        except http.HTTPError as exc:
            assert exc.code == 403
        else:
            raise AssertionError("Unexpected Host accepted")
        for path, marker in [
            ("/", "/api/studio/"),
            ("/classic", "orchestrateTask"),
            ("/desktop", "observe"),
        ]:
            with http.urlopen(base + path) as r:
                assert marker in r.read().decode()
        call(
            "/api/omniroute/config",
            url=f"http://127.0.0.1:{gateway.server_port}/v1",
            allowed_models=["fixture"],
        )
        call("instructions", project="default", text="Use short paragraphs")
        upload(
            "record.txt",
            ("北邮学费金额 3800 元。\n" + "无关背景材料。" * 3000).encode(),
        )
        args = {
            "project": "default",
            "text": "学费金额？",
            "provider": "omniroute",
            "model": "fixture",
            "effort": "high",
        }
        p = call("preview", **args)
        assert not Gateway.calls and "3800" in p["content"]
        result = call("send", **args)
        assert result["answer"] == "fixture answer" and len(Gateway.calls) == 1
        sent = Gateway.calls[0]
        assert sent["reasoning_effort"] == "high" and "Use short paragraphs" in str(
            sent
        )
        m = result["meta"]
        assert (
            m["input_tokens"] < m["original_tokens"] // 5
            and m["usage"]["prompt_tokens"] == 100
        )
        print("Synthetic input estimate", m["original_tokens"], "->", m["input_tokens"])
        for ext, doc in [("docx", Document()), ("pptx", Presentation())]:
            if ext == "docx":
                doc.add_paragraph("Old text")
            else:
                doc.slides.add_slide(
                    doc.slide_layouts[0]
                ).shapes.title.text = "Old title"
            buf = io.BytesIO()
            doc.save(buf)
            key = upload("example." + ext, buf.getvalue())
            out = call(
                "export", project="default", file=key, text="# New title\nNew paragraph"
            )
            buf = io.BytesIO(base64.b64decode(out["data"]))
            if ext == "docx":
                assert any("New paragraph" in p.text for p in Document(buf).paragraphs)
            else:
                assert "New title" in Presentation(buf).slides[0].shapes.title.text
        im = Image.new("RGB", (680, 140), "white")
        chinese = (Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts/msyh.ttc").exists()
        sample = "北京邮电大学" if chinese else "TOKENFLOW"
        ImageDraw.Draw(im).text(
            (20, 30),
            sample,
            font=ImageFont.truetype("msyh.ttc" if chinese else "arial.ttf", 50),
            fill="black",
        )
        buf = io.BytesIO()
        im.save(buf, "PNG")
        key = upload("sample.png", buf.getvalue())
        assert sample in call("read", project="default", file=key)[
            "text"
        ].replace(" ", "")
        restored = call("restore", data=call("backup")["data"])["project"]
        assert (
            restored != "default"
            and call("search", project=restored, query="fixture answer")["hits"]
        )
        assert call("state", project=restored)["instructions"] == "Use short paragraphs"
        print(
            "PASS packaged chat, gateway, reasoning, preview, Office, OCR, backup, search"
        )
        if "--local" in sys.argv:
            result = call(
                "send",
                project="default",
                text="只回答数字，21 加 21 等于多少？",
                no_files=True,
                provider="ollama",
                model="qwen3.5:9b",
            )
            assert "42" in result["answer"]
            print("PASS packaged Ollama inference")
            upload("date.txt", "住宿日期为九月三日。".encode())
            hybrid = call(
                "send", **dict(args, text="学费金额？住宿日期？", refine=True)
            )
            assert len(Gateway.calls) == 2
            assert any("本地模型 " in s for s in hybrid["meta"]["steps"])
            print("PASS real local selection and single simulated gateway call")
        if "--codex" in sys.argv:
            result = call(
                "send",
                project="default",
                text="只回答数字，19 加 23 等于多少？",
                no_files=True,
                provider="codex",
                model="gpt-6-astra",
                effort="low",
            )
            assert "42" in result["answer"]
            print("PASS packaged Codex inference")
        from smoke_handoff import verify
        verify(call)
        from smoke_checkpoints import verify as verify_checkpoints
        verify_checkpoints(call)
        from smoke_smart17 import verify as verify_smart17
        verify_smart17(call)
        from smoke_adaptive import verify as verify_adaptive
        verify_adaptive(call)
    finally:
        gateway.shutdown()
        gateway.server_close()
        try:
            call("/api/shutdown")
            proc.wait(20)
        finally:
            if proc.poll() is None:
                subprocess.run(
                    ["taskkill", "/PID", str(proc.pid), "/T", "/F"], check=False
                )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        test(str(Path(sys.argv[1]).resolve()), Path(folder))
