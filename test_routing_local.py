"""Offline routing checks. Workers and inference APIs are simulated."""

import json
import os
from contextlib import contextmanager
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

import routing_local as local

OLLAMA = dict(target="managed:ollama", model="small:1b")
FT = dict(target="managed:freetoken", model="checkpoint")
MESSAGES = [{"role": "user", "content": "test"}]


class LocalDispatch(unittest.TestCase):
    def start(self, patcher):
        self.addCleanup(patcher.stop)
        return patcher.start()

    def setUp(self):
        local._inventory.cache_clear()
        self.addCleanup(local._inventory.cache_clear)
        self.memory = self.start(patch.object(local, "_available_gib", return_value=24))
        self.busy = self.start(patch.object(local, "_busy", return_value=0.25))
        self.client = Mock(base_url="http://127.0.0.1:11434/v1")
        self.start(patch.object(local.sm, "_client", return_value=self.client))
        self.worker = self.start(patch.object(local.sm, "worker", side_effect=AssertionError("inference")))
        self.start(
            patch.dict(
                os.environ,
                TOKENFLOW_OLLAMA_URL=self.client.base_url,
                TOKENFLOW_FREETOKEN_URL="http://127.0.0.1:1919",
            )
        )

    def test_inventory_excludes_cloud_and_does_not_launch(self):
        self.client.models.return_value = ["checkpoint"]
        self.client._request.side_effect = [
            {
                "models": [
                    {"name": "small:1b", "size": 8_000_000},
                    {"name": "other:cloud"},
                    {"name": "alias", "remote_host": "remote"},
                ]
            },
            {"models": [{"name": "small:1b"}]},
        ]
        routes = local.discover()
        self.assertEqual([r["model"] for r in routes], ["small:1b", "checkpoint"])
        self.assertTrue(all(r["local"] and r["managed"] for r in routes))
        self.worker.assert_not_called()
        self.client.chat.assert_not_called()

    def test_remote_endpoint_is_never_queried(self):
        with patch.dict(
            os.environ,
            TOKENFLOW_OLLAMA_URL="https://example.org",
            TOKENFLOW_FREETOKEN_URL="https://example.org",
        ):
            self.assertEqual(local.discover(), [])
            with self.assertRaises(local.mp.ProviderError):
                local.chat(FT, MESSAGES, 32, None)
            local.sm._client.assert_not_called()

    def test_cold_inventory_uses_local_manifest(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            manifest = root / "manifests" / "registry.ollama.ai" / "library" / "small" / "1b"
            manifest.parent.mkdir(parents=True)
            manifest.write_text(json.dumps({"layers": [{"size": 2**30}]}))
            self.client._request.side_effect = local.mp.ProviderError("offline")
            with (
                patch.dict(os.environ, OLLAMA_MODELS=folder),
                patch.object(local.shutil, "which", return_value="test"),
            ):
                self.assertEqual(local._models("managed:ollama"), {"small:1b": (False, 2**30)})

    def test_warm_cold_and_hard_resource_limits(self):
        with patch.object(local, "_models", return_value={"small:1b": (False, 5 * 2**30)}) as models:
            self.assertFalse(local.assess(OLLAMA, 50, 2400)["eligible"])
            self.assertTrue(local.assess(OLLAMA, 50, 2400, only_local=True)["eligible"])
            cold = local.assess(OLLAMA, 1800, 500)
            self.assertTrue(cold["eligible"])
            self.memory.return_value = 4.0
            self.assertFalse(local.assess(OLLAMA, 1800, 500, only_local=True)["eligible"])
            models.return_value = {"small:1b": (True, 5 * 2**30)}
            warm = local.assess(OLLAMA, 50, 500)
            self.assertTrue(warm["warm"] and warm["eligible"])
            self.assertLess(warm["penalty"], cold["penalty"])
            self.busy.return_value = 0.95
            self.assertFalse(local.assess(OLLAMA, 50, 500, only_local=True)["eligible"])
            with self.assertRaisesRegex(local.mp.ProviderError, "CPU"):
                local.chat(OLLAMA, MESSAGES, 50, None)
            self.worker.assert_not_called()

    def test_ollama_checks_show_before_sending_and_keeps_warm_model(self):
        self.client.models.return_value = ["small:1b"]
        with patch.object(local, "_models", return_value={"small:1b": (True, 2**30)}):
            self.client._request.return_value = {"remote_model": "cloud"}
            with self.assertRaisesRegex(local.mp.ProviderError, "远程"):
                local.chat(OLLAMA, MESSAGES, 50, None)
            self.assertEqual(self.client._request.call_count, 1)
            self.assertNotIn("messages", self.client._request.call_args.args[1])
            for warm in [True, False]:
                self.client._request.side_effect = [
                    {"details": {}},
                    {"models": [{"name": "small:1b"}] if warm else []},
                    {
                        "done": True,
                        "message": {"content": "<think>abc</think>ok"},
                        "prompt_eval_count": 10,
                        "eval_count": 3,
                    },
                ]
                result = local.chat(OLLAMA, MESSAGES, 50, None, response_schema={"type": "object"})
                self.assertEqual(local.mp.response_text(result), "ok")
                self.assertEqual(result["usage"]["total_tokens"], 13)
                payload = self.client._request.call_args.args[1]
                self.assertEqual(payload["options"]["num_predict"], 50)
                self.assertEqual(payload["format"], {"type": "object"})
                self.assertEqual(payload.get("keep_alive"), None if warm else 0)
            self.worker.assert_not_called()

    def test_cold_freetoken_releases_on_success_and_failure(self):
        events = []

        @contextmanager
        def worker(argv, env, cancel):
            self.assertEqual(env["HF_HUB_OFFLINE"], "1")
            events.append("start")
            try:
                yield lambda: True
            finally:
                events.append("stop")

        self.worker.side_effect = worker
        with (
            patch.object(local, "_models", return_value={"checkpoint": (False, 2**30)}),
            patch.object(local.sm.ft, "find_ft_executable", return_value="ft"),
            patch.object(local.sm.ft, "find_model", return_value=Path("checkpoint")),
        ):
            self.client.models.side_effect = [[], ["alias"], [], ["alias"]]
            self.client.chat.return_value = {"choices": [{"message": {"content": "ok"}}]}
            self.assertEqual(local.mp.response_text(local.chat(FT, MESSAGES, 100, None)), "ok")
            self.client.chat.side_effect = OSError
            with self.assertRaises(local.mp.ProviderError):
                local.chat(FT, MESSAGES, 100, None)
            self.assertEqual(events, ["start", "stop"] * 2)

    def test_cancel_before_start_skips_probe(self):
        cancelled = threading.Event()
        cancelled.set()
        with self.assertRaisesRegex(local.mp.ProviderError, "取消"):
            local.chat(FT, MESSAGES, 100, cancelled)
        local.sm._client.assert_not_called()
        self.worker.assert_not_called()
