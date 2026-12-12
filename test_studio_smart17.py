"""Synthetic contract checks for call admission and cross-task answer reuse."""

import json
import os
import tempfile
import threading
import unittest
from decimal import Decimal
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import tokenflow
from scripts.smoke_smart17 import verify


class SmartRoutingContracts(unittest.TestCase):
    def test_arithmetic_and_mixed_requests(self):
        from task_intent import assess

        for a in range(1, 101):
            b = a % 11 + 1
            # Exact integer reference results, computed independently of the parser.
            for prompt, expected in (
                (f"{a} + {b}", a + b),
                (f"{a} - {b}", a - b),
                (f"{a} * {b}", a * b),
                (f"{a * b} / {b}", a),
                (f"({a} + {b}) * 2", (a + b) * 2),
                (f"{a} + {b} * 2", a + b * 2),
                (f"({a * b + 17} - 17) / {b}", a),
                (f"只回答数字，{a} 加 {b} 等于多少？", a + b),
            ):
                with self.subTest(prompt=prompt):
                    outcome = assess(prompt, "")
                    self.assertEqual(outcome["path"], "calculate")
                    self.assertEqual(Decimal(str(outcome["answer"])), expected)
            for prompt in (
                f"先计算 {a} + {b}，再根据材料解释变化。",
                f"如果每组 {a} 人，{b} 组共多少人？写出推理。",
                f"翻译成英文：预算为 {a} 元。然后比较 {b} 个方案。",
                f"分别提取 {a} 个项目的预算，再按总费用排序。",
            ):
                with self.subTest(prompt=prompt):
                    self.assertEqual(assess(prompt, "")["path"], "standard")

    def test_loopback_paths(self):
        class QuietHandler(tokenflow.TokenFlowHandler):
            def log_message(self, *_):
                pass

        def call(action, **fields):
            path = action if action.startswith("/") else "/api/studio/" + action
            headers = {"Content-Type": "application/json", "X-TokenFlow-Token": tokenflow.SESSION_TOKEN}
            client = HTTPConnection("127.0.0.1", server.server_port, timeout=30)
            try:
                client.request("POST", path, json.dumps(fields), headers)
                response = client.getresponse()
                payload = json.loads(response.read())
                if response.status == 400:
                    raise RuntimeError(action, payload.get("error"))
                self.assertEqual(response.status, 200, action)
                return payload
            finally:
                client.close()

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(
                os.environ,
                TOKENFLOW_CONFIG_DB=str(Path(tmp) / "settings.db"),
                TOKENFLOW_DB_PATH=str(Path(tmp) / "project.db"),
                CODEX_HOME=str(Path(tmp) / "native"),
            ),
            ThreadingHTTPServer(("127.0.0.1", 0), QuietHandler) as server,
        ):
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                results = verify(call)
                self.assertEqual(results["repeat"], 0)
                self.assertEqual(results["changed"], results["bid"])
            finally:
                server.shutdown()
                worker.join()


if __name__ == "__main__":
    unittest.main()
