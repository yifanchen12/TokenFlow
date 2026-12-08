import io
import json
import os
import sys
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import Mock, patch

import studio_models as sm
from studio_worker import worker


class StudioModelTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        env = patch.dict(os.environ, TOKENFLOW_CONFIG_DB=str(self.root / "config.db"))
        env.start()
        self.addCleanup(env.stop)

    def test_worker_cancel(self):
        event = threading.Event()
        with worker(
            [sys.executable, "-c", "import time; time.sleep(30)"],
            dict(os.environ),
            event,
        ) as alive:
            self.assertTrue(alive())
            event.set()
            deadline = time.monotonic() + 4
            while alive() and time.monotonic() < deadline:
                time.sleep(0.05)
            self.assertFalse(alive())

    def test_frozen_checkpoint(self):
        path = self.root / "models" / "custom"
        path.mkdir(parents=True)
        (path / "config.json").write_text("{}")
        with (
            patch.object(sys, "frozen", True, create=True),
            patch.object(sys, "executable", str(self.root / "app.exe")),
            patch.dict(
                os.environ, TOKENFLOW_FREETOKEN_MODEL="", LOCALAPPDATA=str(self.root)
            ),
        ):
            self.assertTrue(path.samefile(sm.ft.find_model()))

    def test_existing_service_borrowed(self):
        client = Mock()
        client.models.return_value = ["local"]
        client.chat.return_value = {"choices": [{"message": {"content": "ok"}}]}
        with (
            patch.object(sm, "_client", return_value=client),
            patch.object(sm, "worker") as spawn,
        ):
            result = sm.generate("question", "", "freetoken")
            self.assertFalse(result["managed"])
            spawn.assert_not_called()

    def test_owned_released_after_error(self):
        state = []

        @contextmanager
        def spawn(argv, env, cancel):
            state.append("start")
            try:
                yield lambda: True
            finally:
                state.append("stop")

        client = Mock()
        client.models.side_effect = [[], ["local"]]
        client.chat.side_effect = RuntimeError("internal diagnostic")
        with (
            patch.object(sm, "_client", return_value=client),
            patch.object(sm, "worker", spawn),
            patch.object(sm.ft, "find_model", return_value=self.root),
            patch.object(sm.ft, "find_ft_executable", return_value="ft"),
        ):
            with self.assertRaises(ValueError) as error:
                sm.generate("question", "", "freetoken")
            self.assertNotIn("internal diagnostic", str(error.exception))
            self.assertEqual(state, ["start", "stop"])

    def test_auto_no_cloud(self):
        with (
            patch.object(sm, "_ready", return_value=([], False, "")),
            patch.object(sm, "_local_service", side_effect=RuntimeError) as local,
        ):
            with self.assertRaises(ValueError):
                sm.generate("question", "")
            self.assertEqual(local.call_args.args[0], "freetoken")

    def test_policy(self):
        for mode, provider in [
            ("local_only", "codex"),
            ("remote_only", "auto"),
            ("local_only", "omniroute"),
        ]:
            with (
                patch.object(
                    sm.RuntimeConfig,
                    "settings",
                    return_value={"collaboration_mode": mode},
                ),
                self.assertRaisesRegex(ValueError, "策略"),
            ):
                sm.generate("question", "", provider)

    def test_stale_model_never_substitutes_another(self):
        client = Mock()

        @contextmanager
        def local(*args):
            yield client, ["available"], False

        with patch.object(sm, "_local_service", local):
            with self.assertRaisesRegex(ValueError, "重新选择"):
                sm.generate("question", "", "freetoken", "previous-channel-model")
        client.chat.assert_not_called()

    def test_auto_ignores_unusable_optional_ollama_configuration(self):
        client = Mock()
        client.chat.return_value = {"choices": [{"message": {"content": "ok"}}]}

        @contextmanager
        def local(kind, *args):
            self.assertEqual(kind, "freetoken")
            yield client, ["available"], False

        with (
            patch.object(sm, "_ready", side_effect=ValueError("bad optional endpoint")),
            patch.object(sm, "_local_service", local),
        ):
            result = sm.generate("question", "", "auto")
        self.assertEqual(result["provider"], "freetoken")

    def test_codex_effort(self):
        native = {"codex": {"default_model": "sample", "provider": "openai"}}
        with (
            patch.object(sm, "native_catalogs", return_value=native),
            patch(
                "tokenflow.execute_harness", return_value={"ok": True, "output": "ok"}
            ) as run,
        ):
            event = threading.Event()
            sm.generate("question", "", "codex", "auto", "high", event)
            self.assertEqual(run.call_args.kwargs["effort"], "high")
            self.assertTrue(run.call_args.kwargs["text_only"])
            self.assertIs(run.call_args.kwargs["cancel_event"], event)

    def test_api_efforts(self):
        for protocol in ("responses", "openai"):
            client = sm.ConnectionClient(
                {"protocol": protocol, "base_url": "http://127.0.0.1"}
            )
            with patch.object(client, "_request", return_value={}) as request:
                client.chat("sample", [], reasoning_effort="medium")
                sent = request.call_args.args[1]
                self.assertEqual(
                    sent["reasoning"]["effort"]
                    if protocol == "responses"
                    else sent["reasoning_effort"],
                    "medium",
                )

    def test_omniroute_explicit(self):
        with self.assertRaisesRegex(ValueError, "明确"):
            sm.generate("question", "", "omniroute")

    def test_pre_cancel(self):
        event = threading.Event()
        event.set()
        with self.assertRaisesRegex(ValueError, "取消"):
            sm.generate("question", "", cancel_event=event)

    def test_stream_visible_only(self):
        frames = [
            {"message": {"thinking": "private", "content": "<thi"}},
            {"message": {"content": "nk>private</think>答"}},
            {"message": {"content": "案"}},
            {"done": True, "prompt_eval_count": 12, "eval_count": 7},
        ]
        data = b"".join(json.dumps(frame).encode() + b"\n" for frame in frames)
        chunks = []
        with patch("urllib.request.build_opener") as opener:
            opener.return_value.open.return_value = io.BytesIO(data)
            result = sm._ollama_stream(
                "http://127.0.0.1", {"think": False}, chunks.append, None
            )
            request = opener.return_value.open.call_args.args[0]
            self.assertTrue(json.loads(request.data)["stream"])
        self.assertEqual(chunks, ["答", "答案"])
        self.assertEqual(result["message"], {"content": "答案"})
        self.assertEqual(result["eval_count"], 7)

    def test_stream_requires_done_and_honors_cancel(self):
        data = b'{"message":{"content":"partial"}}\n'
        for cancel in (False, True):
            event = threading.Event()
            if cancel:
                event.set()
            chunks = []
            with patch("urllib.request.build_opener") as opener:
                opener.return_value.open.return_value = io.BytesIO(data)
                with self.assertRaisesRegex(ValueError, "取消" if cancel else "中断"):
                    sm._ollama_stream("http://127.0.0.1", {}, chunks.append, event)
            self.assertEqual(chunks, [] if cancel else ["partial"])


if __name__ == "__main__":
    unittest.main()
