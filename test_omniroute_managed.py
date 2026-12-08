import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

import omniroute_manager as gateway
import studio_models


class GatewayTests(unittest.TestCase):
    def tearDown(self):
        gateway.stop()

    def test_borrowed_never_stopped(self):
        with (
            patch.object(gateway, "_health", return_value=True),
            patch.object(
                gateway, "omniroute_config", return_value=(gateway.LOCAL_URL, "")
            ),
            patch.object(gateway, "worker") as launch,
        ):
            self.assertFalse(gateway.start()["managed"])
            self.assertEqual(gateway.stop()["action"], "not_owned")
            launch.assert_not_called()

    def test_occupied_unhealthy_never_replaced(self):
        with (
            patch.object(gateway, "_health", return_value=False),
            patch.object(gateway, "_occupied", return_value=True),
            patch.object(
                gateway, "omniroute_config", return_value=(gateway.LOCAL_URL, "")
            ),
            patch.object(gateway, "worker") as launch,
        ):
            with self.assertRaisesRegex(RuntimeError, "20128"):
                gateway.start()
            launch.assert_not_called()

    def test_managed_success_and_early_exit(self):
        for alive in (True, False):
            lifecycle = []

            @contextmanager
            def run(argv, env, lifecycle=lifecycle, alive=alive):
                self.assertNotIn("TOKENFLOW_OMNIROUTE_API_KEY", env)
                self.assertEqual(env["OMNIROUTE_SERVER_HOST"], "127.0.0.1")
                lifecycle.append("start")
                try:
                    yield lambda: alive
                finally:
                    lifecycle.append("end")

            with (
                patch.object(gateway, "_health", side_effect=[False, True]),
                patch.object(gateway, "_occupied", return_value=False),
                patch.object(
                    gateway, "omniroute_config", return_value=(gateway.LOCAL_URL, "")
                ),
                patch.object(gateway.shutil, "which", return_value="fake"),
                patch.object(gateway, "worker", run),
                patch.dict(os.environ, TOKENFLOW_OMNIROUTE_API_KEY="placeholder"),
            ):
                if alive:
                    self.assertTrue(gateway.start()["managed"])
                    self.assertEqual(lifecycle, ["start"])
                    self.assertEqual(gateway.stop()["action"], "stopped")
                else:
                    with self.assertRaises(RuntimeError):
                        gateway.start()
                self.assertEqual(lifecycle, ["start", "end"])

    def test_catalog_auth_diagnostic(self):
        with (
            tempfile.TemporaryDirectory() as directory,
            patch.dict(
                os.environ, TOKENFLOW_CONFIG_DB=str(Path(directory) / "config.db")
            ),
            patch.object(studio_models, "_ready", return_value=([], False, "")),
            patch.object(
                studio_models.mp.OpenAICompatibleProvider,
                "models",
                side_effect=studio_models.mp.ProviderError("omniroute HTTP 401"),
            ),
            patch.object(
                studio_models.mp,
                "omniroute_config",
                return_value=(gateway.LOCAL_URL, ""),
            ),
            patch.object(
                studio_models.mp, "omniroute_allowed_models", return_value=("manual",)
            ),
        ):
            row = next(
                p
                for p in studio_models.catalog()["providers"]
                if p["id"] == "omniroute"
            )
            self.assertFalse(row["available"])
            self.assertIn("Endpoint Key", row["note"])

    @unittest.skipUnless(shutil.which("node"), "requires Node.js")
    def test_lazy_only_changes_target_in_memory(self):
        node = shutil.which("node")
        if (
            subprocess.check_output(
                [node, "-p", "typeof require('node:module').registerHooks"]
            ).strip()
            != b"function"
        ):
            self.skipTest("Node lacks registerHooks")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            preload = root / "lazy.cjs"
            target = root / "server.js"
            other = root / "other.js"
            source = 'module.exports={"preloadEntriesOnStart":true}'
            preload.write_text(gateway._LAZY, encoding="utf-8")
            for path in (target, other):
                path.write_text(source, encoding="utf-8")
            output = subprocess.check_output(
                [
                    node,
                    "--require",
                    str(preload),
                    "-e",
                    "console.log(JSON.stringify([require('./server.js'),require('./other.js')]))",
                ],
                cwd=root,
                env=dict(os.environ, TOKENFLOW_OMNI_SERVER=str(target)),
            )
            self.assertEqual(
                json.loads(output),
                [{"preloadEntriesOnStart": False}, {"preloadEntriesOnStart": True}],
            )
            self.assertEqual(target.read_text(), source)


if __name__ == "__main__":
    unittest.main()
