"""Policy and confirmation boundaries for per-step routing."""
import unittest
from unittest.mock import patch

from runtime_config import FrozenConfig
from studio_workflow import Workflow, smart_config


class SmartRoutes(unittest.TestCase):
    def setUp(self):
        profiles = {
            "edge": dict(id="edge", name="Local", local=True, protocol="ollama",
                         base_url="http://127.0.0.1:11434/v1", models=["small", "large", "x-cloud"]),
            "cloud": dict(id="cloud", name="Cloud", local=False, protocol="openai",
                          base_url="https://example.org/v1", models=["remote"]),
        }
        from runtime_config import _runtime_settings
        self.store = FrozenConfig(None, profiles, _runtime_settings(), {"codex": {
            "provider": "openai", "default_model": "codex-test", "models": ["codex-test"]}})
        cli = patch("tokenflow._resolve_harness_command", return_value=["codex"])
        cli.start()
        self.addCleanup(cli.stop)

    def test_policy_filters_before_role_assignment(self):
        for mode, expected in [("local_only", ["small", "large"]), ("remote_only", ["remote"]),
                               ("hybrid", ["small", "large", "remote", "codex-test"])]:
            self.store._settings["collaboration_mode"] = mode
            scoped, _ = smart_config(self.store, None)
            self.assertEqual([r["model"] for r in scoped.smart_routes.values()], expected)
            for role in ("planner", "executor", "reviewer"):
                self.assertIn(scoped.settings()["role_models"][role], expected)
            self.assertEqual(self.store.settings()["roles"]["planner"], "native:codex")

    def test_selection_binds_confirmation_and_all_roles(self):
        with patch("studio_workflow.RuntimeConfig") as config:
            config.return_value.freeze.return_value = self.store
            args = dict(project="default", smart=True)
            full = Workflow(args)
            limited = Workflow(dict(args, smart_ids=["m2"]))
            self.assertNotEqual(full.digest("q", "c"), limited.digest("q", "c"))
            self.assertEqual(list(limited.config.smart_routes), ["m2"])
            self.assertEqual(set(limited.policy["role_models"].values()), {"large"})
            self.assertEqual(sum(c["selected"] for c in limited.candidates), 1)
            for bad in ([], ["native:codex"], ["m99"], "m1"):
                with self.assertRaises(ValueError):
                    Workflow(dict(args, smart_ids=bad))
