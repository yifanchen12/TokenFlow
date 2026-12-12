"""Feedback updates, deletions and ledger-only efficiency summaries."""

import os
from pathlib import Path
import tempfile
import unittest
import uuid
from unittest.mock import patch

from adaptive_routing import candidates
from runtime_config import RuntimeConfig
from studio_api import dispatch
from studio_workflow import smart_config
import routing_policy as ledger


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        config = patch.dict(os.environ, TOKENFLOW_CONFIG_DB=str(Path(folder.name) / "empty.db"))
        config.start()
        self.addCleanup(config.stop)
        runtime = self.runtime = RuntimeConfig()
        for t in ("alpha", "bravo"):
            runtime.save_profile(
                dict(id=t, name=t, base_url=f"https://{t}.example.org/v1", models=[t], protocol="openai")
            )
        runtime.save_settings(dict(collaboration_mode="remote_only"))
        with ledger.transaction(runtime) as db:
            ledger._put(
                db,
                "policy",
                dict(strategy="quality", currency="USD", channels={}, failover=True, allow_managed=False),
            )
        self.store, _ = smart_config(runtime.freeze(), None)
        self.identity = uuid.uuid4().hex
        key = ledger.channel_key(self.store, "bravo")
        self.call = dict(
            routing_key=key,
            category="code",
            purpose="model_step",
            target="bravo",
            model="bravo",
            step_id="a",
            estimated_input_tokens=1000,
            status="completed",
            usage=dict(prompt_tokens=100, completion_tokens=40),
            currency="USD",
            estimated_cost=0.001,
        )
        self.run = dict(
            id=self.identity,
            task="private task text",
            result="private output",
            status="completed",
            calls=[self.call, dict(self.call, purpose="reviewer", category="review", usage={})],
            metrics=dict(model_count=1),
            step_results=[dict(id="a", status="completed")],
        )
        runtime.save_run(self.run)

    def rank(self, n=1000, kind="code"):
        policy = self.store.routing_policy
        states = ledger.snapshot(self.store, self.store.smart_routes, policy)
        stage = dict(kind=kind, input=n, native=n, output=500, preferred=("alpha", "alpha"), limit=10000)
        return candidates(self.store, states, stage)[0]

    def vote(self, value):
        return dispatch("routing_feedback", dict(run_id=self.identity, index=0, vote=value))["items"][0]["vote"]

    def test_feedback_reversible_and_contextual(self):
        self.assertTrue(self.store.routing_policy["parallel"])
        self.assertEqual(self.rank()["target"], "alpha")
        self.assertEqual(self.vote(1), 1)
        self.assertEqual(self.vote(1), 1)
        self.assertEqual(self.rank()["target"], "bravo")
        self.assertIn("认可 1/1", self.rank()["reason"])
        self.assertEqual(self.rank(3000)["target"], "alpha")
        self.assertEqual(self.rank(kind="write")["target"], "alpha")
        self.assertEqual(self.vote(-1), -1)
        self.assertEqual(self.rank()["target"], "alpha")
        self.assertEqual(self.vote(0), 0)
        self.assertFalse(
            any(m["stats"] for r in dispatch("routing_settings", {})["channels"] for m in r["models"])
        )
        self.vote(1)
        dispatch("routing_reset", {})
        self.assertEqual(self.rank()["target"], "alpha")

    def test_unrated_steps_and_invented_indices_rejected(self):
        for index in (1, -1, True):
            with self.assertRaises(ValueError):
                dispatch("routing_feedback", dict(run_id=self.identity, index=index, vote=1))
        self.run["step_results"][0]["reused"] = True
        self.runtime.save_run(self.run)
        with self.assertRaises(ValueError):
            self.vote(1)

    def test_dashboard_excludes_unreported_usage_and_task_text(self):
        result = dispatch("efficiency", {})
        self.assertNotIn("private", str(result))
        self.assertEqual((result["runs"], result["passed"], result["calls"]), (1, 1, 2))
        self.assertEqual((result["complete"], result["tokens"]), (1, 140))
        self.assertEqual(result["costs"], {"USD": 0.002})

    def test_exploration_is_opt_in_and_respects_cost_mode(self):
        self.vote(1)
        self.assertNotIn("探索", self.rank()["reason"])
        self.store.routing_policy["explore"] = True
        self.assertIn("探索", self.rank()["reason"])
        self.store.routing_policy["strategy"] = "cost"
        self.assertNotIn("探索", self.rank()["reason"])
