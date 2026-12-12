"""No external services, model processes or real account data."""

import json
import os
import tempfile
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import adaptive_routing as ar
import routing_policy as ledger
from model_providers import ProviderError
from runtime_config import ConnectionClient, RuntimeConfig
from studio_api import dispatch
from studio_workflow import smart_config


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        base = Path(directory.name)
        env = patch.dict(
            os.environ, TOKENFLOW_CONFIG_DB=str(base / "settings.db"), TOKENFLOW_DB_PATH=str(base / "files.db")
        )
        env.start()
        self.addCleanup(env.stop)
        self.runtime = RuntimeConfig()
        for t in ["alpha", "bravo"]:
            self.runtime.save_profile(
                dict(id=t, name=t, base_url=f"https://{t}.example.org/v1", models=[t], protocol="openai")
            )
        self.runtime.save_settings(
            dict(
                collaboration_mode="remote_only",
                max_calls=6,
                roles=dict.fromkeys(("planner", "executor", "reviewer"), "alpha"),
            )
        )
        self.opts = dispatch("routing_settings", {})
        self.rows = {r["id"]: r for r in self.opts["channels"]}
        self.save()

    def save(self):
        dispatch("routing_save", self.opts)
        self.store, _ = smart_config(self.runtime.freeze(), None)
        self.policy = self.store.routing_policy

    def choose(self, kind="code", target="alpha"):
        task = dict(kind=kind, input=500, native=500, output=500, preferred=(target, target), limit=8000)
        state = ledger.snapshot(self.store, self.store.smart_routes, self.policy)
        return ar.candidates(self.store, state, task)

    def test_window_and_expiry(self):
        with patch.object(
            self.runtime,
            "_codex_read",
            return_value={
                "rateLimits": {
                    "primary": {"usedPercent": 95, "resetsAt": time.time() + 30},
                    "secondary": {"usedPercent": 100, "resetsAt": time.time() - 10},
                }
            },
        ):
            feed = ledger.codex_quota(self.runtime)
            self.assertEqual(ledger.balance({"feed": feed}, "USD")["percent"], 5)
            with patch.object(ledger.time, "time", return_value=time.time() + 31):
                self.assertEqual(ledger.balance({"feed": feed}, "USD")["percent"], 100)

    def test_minimum_total_cost_respects_shared_capacity(self):
        # First stage can save 1 on alpha, second saves 8. Alpha only has room for one.
        state = {
            t: {"balance": dict(tokens=1000, money=20, blocked=False, percent=100)} for t in ("alpha", "bravo")
        }

        def item(t, cost):
            return dict(target=t, tokens=800, money=cost, score=(0, cost, 0))

        plan, limited = ar.assignment(
            [[item("alpha", 1), item("bravo", 2)], [item("alpha", 1), item("bravo", 9)]], state
        )
        self.assertFalse(limited)
        self.assertEqual([r["target"] for r in plan], ["bravo", "alpha"])
        self.assertEqual(sum(r["money"] for r in plan), 3)

    def test_atomic_holds_and_actual_settlement(self):
        self.rows["alpha"].update(quota=1200, reset_quota=True)
        self.save()
        choice = next(c for c in self.choose() if c["target"] == "alpha")

        def claim(_):
            return ledger.reserve(self.store, self.policy, choice)

        with ThreadPoolExecutor(max_workers=6) as pool:
            held = list(filter(bool, pool.map(claim, range(6))))
        self.assertEqual(len(held), 1)
        ledger.settle(
            self.store,
            choice,
            held[0],
            dict(
                usage={"prompt_tokens": 90, "completion_tokens": 10},
                estimated_input_tokens=500,
                max_output_tokens=500,
            ),
        )
        after = dispatch("routing_settings", {})
        self.assertEqual(after["channels"][0]["quota"], 1100)
        after["strategy"] = "quality"
        dispatch("routing_save", after)
        self.assertEqual(dispatch("routing_settings", {})["channels"][0]["quota"], 1100)
        with self.assertRaises(ValueError):
            claim(0)

    def test_learns_only_matching_task_type_and_can_forget(self):
        self.opts["strategy"] = "quality"
        self.save()
        for passed, t in [(False, "alpha"), (True, "bravo")]:
            run = dict(
                status="completed" if passed else "needs_review",
                acceptance={"status": "passed" if passed else "failed"},
                calls=[dict(status="completed", category="code", target=t, model=t, step_id="")],
            )
            ledger.learn(self.store, run)
        self.assertEqual(self.choose()[0]["target"], "bravo")
        self.assertEqual(self.choose("translate")[0]["target"], "alpha")
        dispatch("routing_reset", {})
        self.assertEqual(self.choose()[0]["target"], "alpha")

    def test_live_rate_currency_expiry_zero_and_failure(self):
        self.opts.update(strategy="cost")
        self.rows["alpha"].update(source="openrouter")
        self.rows["bravo"]["models"][0].update(input=1, output=2)
        self.save()
        self.assertEqual(self.choose()[0]["target"], "bravo")
        with patch(
            "routing_feeds.fetch",
            return_value=dict(currency="USD", prices={"alpha": dict(input=0.1, output=0.2)}, remaining_money=1),
        ):
            ledger.refresh(self.store, self.policy, force=True)
        self.assertEqual(self.choose()[0]["target"], "alpha")
        with patch.object(ledger.time, "time", return_value=time.time() + 1000):
            self.assertEqual(self.choose()[0]["target"], "bravo")
        with patch("routing_feeds.fetch", return_value=dict(currency="USD", prices={}, remaining_money=0)):
            ledger.refresh(self.store, self.policy, force=True)
        with patch("routing_feeds.fetch", return_value=dict(currency="USD", prices={}, quota_failed=True)):
            ledger.refresh(self.store, self.policy, force=True)
        self.assertEqual([c["target"] for c in self.choose()], ["bravo"])
        self.assertIsNone(
            ledger.price(
                self.policy,
                "alpha",
                "alpha",
                {
                    "feed": {
                        "prices": {"alpha": {"input": 1, "output": 2}},
                        "currency": "CNY",
                        "at": time.time(),
                    }
                },
                self.policy["channels"]["alpha"]["key"],
            )[0]
        )

    def test_429_window_and_later_release(self):
        choice = self.choose()[0]
        ticket = ledger.reserve(self.store, self.policy, choice)
        ledger.settle(
            self.store,
            choice,
            ticket,
            dict(quota_headers=dict(remaining_tokens=0, reset_at=time.time() + 30)),
            "rate",
            5,
        )
        with patch.object(ledger.time, "time", return_value=time.time() + 6):
            self.assertEqual([r["target"] for r in self.choose()], ["bravo"])
        with patch.object(ledger.time, "time", return_value=time.time() + 32):
            self.assertEqual(self.choose()[0]["target"], "alpha")

    def run_task(self, targets, smart_ids=None):
        args = dict(
            project="default",
            text="先逐项提取项目编号，再给出完整申请建议",
            smart=True,
            request_id=uuid.uuid4().hex,
            no_files=True,
        )
        if smart_ids:
            args.update(smart_ids=smart_ids)
        pre = dispatch("workflow_preview", args)
        calls = []

        def reply(client, model, messages, **kw):
            calls.append(model)
            value = targets.pop(0)
            if isinstance(value, int):
                err = ProviderError("controlled")
                err.http_status = value
                raise err
            if isinstance(value, dict):
                value = json.dumps(value, ensure_ascii=False)
            return dict(choices=[dict(message=dict(content=value), finish_reason="stop")])

        with patch.object(ConnectionClient, "chat", autospec=True, side_effect=reply):
            result = dispatch("workflow_send", dict(args, confirmation=pre["confirmation"]))
        return calls, result

    def test_midplan_429_retries_only_failed_step(self):
        plan = dict(
            acceptance_criteria=["保留编号"],
            steps=[
                dict(
                    id="a",
                    kind="model",
                    route="m1",
                    instruction="提取编号",
                    input_scope="source",
                    expected_output="编号",
                    depends_on=[],
                ),
                dict(
                    id="b",
                    kind="model",
                    route="m1",
                    instruction="起草申请",
                    input_scope="dependencies",
                    expected_output="完整申请",
                    depends_on=["a"],
                ),
            ],
        )
        calls, result = self.run_task(
            [plan, "A91", 429, "申请 A91。", dict(passed=True, issues=[], reason="符合", evidence=[])]
        )
        self.assertEqual(calls, ["alpha", "alpha", "alpha", "bravo", "bravo"], result["answer"])
        self.assertEqual(result["meta"]["workflow_status"], "completed")
        self.assertIn("bravo", result["meta"]["workflow_steps"][-1]["route_label"])

    def test_no_failover_outside_selection_or_for_auth_errors(self):
        calls, _ = self.run_task([401])
        self.assertEqual(calls, ["alpha"])
        calls, result = self.run_task([402], ["m1"])
        self.assertEqual(calls, ["alpha"])
        self.assertEqual(result["meta"]["workflow_status"], "failed")

    def run_limited_review(self, reason, selected=None, **policy):
        from task_orchestrator import TaskRun

        dispatch("routing_save", {**self.opts, **policy})
        store, _ = smart_config(self.runtime.freeze(), selected)

        def response(text, finish="stop", tokens=10):
            return {
                "choices": [{"message": {"content": text}, "finish_reason": finish}],
                "usage": {"prompt_tokens": 20, "completion_tokens": tokens},
            }

        replies = [
            response("申请 A91。"),
            response('{"passed":true', reason, 1024),
            response(json.dumps({"passed": True, "issues": [], "reason": "符合", "evidence": []})),
        ]
        with patch.object(ConnectionClient, "_request", side_effect=replies) as request:
            result = TaskRun(store, "翻译这段话", "Apply for A91.").execute()
        return result, [call.args[1] for call in request.call_args_list]

    def test_review_output_limit_retries_only_the_review(self):
        for reason in ("length", "max_tokens"):
            with self.subTest(reason=reason):
                result, requests = self.run_limited_review(reason)
                self.assertEqual(result["status"], "completed")
                self.assertEqual(result["result"], "申请 A91。")
                self.assertEqual([c["purpose"] for c in result["calls"]], ["executor", "reviewer", "reviewer"])
                self.assertEqual(result["calls"][1]["retry_cause"], "review_limit")
                self.assertEqual(result["calls"][1]["usage"]["completion_tokens"], 1024)
                self.assertEqual(result["metrics"]["reported_total_tokens"], 1104)
                self.assertEqual(len(requests), 3)
                self.assertNotEqual(requests[1]["model"], requests[2]["model"])
                self.assertEqual(requests[1]["messages"], requests[2]["messages"])

    def test_review_output_limit_respects_scope_and_filtering(self):
        for reason, options in (
            ("length", {"selected": ["m1"]}),
            ("length", {"strategy": "manual"}),
            ("length", {"failover": False}),
            ("content_filter", {}),
        ):
            with self.subTest(reason=reason, options=options):
                result, requests = self.run_limited_review(reason, **options)
                self.assertEqual(len(requests), 2)
                self.assertEqual(result["status"], "needs_review")
                self.assertEqual(result["result"], "申请 A91。")
                self.assertNotEqual(result["acceptance"]["status"], "passed")

    def test_invalid_planner_json_is_not_a_success(self):
        plan = dict(
            acceptance_criteria=["保留编号"],
            steps=[
                dict(
                    id="a",
                    kind="model",
                    route="m1",
                    instruction="起草申请",
                    input_scope="source",
                    expected_output="完整申请",
                    depends_on=[],
                )
            ],
        )
        calls, result = self.run_task(
            ["{truncated", plan, "申请 A91。", dict(passed=True, issues=[], reason="符合", evidence=[])]
        )
        self.assertEqual(calls, ["alpha", "bravo", "alpha", "alpha"])
        self.assertEqual(result["meta"]["workflow_status"], "completed")
        rows = dispatch("routing_settings", {})["channels"]
        self.assertIn("规划 0/1", rows[0]["models"][0]["stats"])
        self.assertIn("规划 1/1", rows[1]["models"][0]["stats"])

    def test_no_replanning_without_execution_budget(self):
        self.runtime.save_settings({"max_calls": 3})
        calls, result = self.run_task([429])
        self.assertEqual(calls, ["alpha"])
        self.assertEqual(result["meta"]["workflow_status"], "failed")

    def test_local_alias_guard_runs_before_prompt(self):
        self.runtime.save_profile(
            dict(
                id="alias",
                name="alias",
                base_url="http://127.0.0.1:11434/v1",
                models=["alias"],
                protocol="ollama",
                local=True,
            )
        )
        self.runtime.save_settings({"collaboration_mode": "local_only"})
        with patch.object(ConnectionClient, "_request", return_value={"remote_model": "remote"}) as query:
            calls, result = self.run_task([])
        self.assertEqual(calls, [])
        self.assertEqual(result["meta"]["workflow_status"], "failed")
        self.assertEqual(query.call_args.args, ("/api/show", {"model": "alias"}))

    def test_native_quota_requires_failed_event(self):
        from native_text import parse_events

        failed = parse_events(json.dumps(dict(type="turn.failed", error={"code": "usage_limit_reached"})))
        self.assertTrue(failed["quota_exhausted"])
        self.assertFalse(failed["ok"])
        text = parse_events(
            json.dumps(
                dict(type="item.completed", item={"type": "agent_message", "text": "usage limit reached"})
            )
        )
        self.assertNotIn("quota_exhausted", text)

    def test_manual_strategy_and_policy_change(self):
        self.opts["strategy"] = "manual"
        self.save()
        args = dict(
            project="default", text="分析申请项目", smart=True, no_files=True, request_id=uuid.uuid4().hex
        )
        pre = dispatch("workflow_preview", args)
        self.rows["alpha"].update(quota=0, reset_quota=True)
        self.save()
        with self.assertRaisesRegex(ValueError, "重新预览"):
            dispatch("workflow_send", dict(args, confirmation=pre["confirmation"]))
        self.assertFalse(self.choose())

    def test_managed_local_only_admission_and_lifecycle(self):
        self.runtime.save_settings({"collaboration_mode": "local_only"})
        self.opts["allow_managed"] = True
        dispatch("routing_save", self.opts)
        with (
            patch(
                "routing_local.discover",
                return_value=[
                    dict(target="managed:ollama", model="tiny", label="本机 · tiny", local=True, managed=True)
                ],
            ),
            patch(
                "routing_local.assess", return_value=dict(eligible=True, reason="已驻留", penalty=0, warm=True)
            ),
            patch("routing_local.chat") as chat,
            patch.object(ConnectionClient, "chat") as remote,
        ):
            import base64

            source = dispatch(
                "upload",
                dict(project="default", name="a.txt", data=base64.b64encode("活动资料".encode()).decode()),
            )
            args = dict(
                project="default",
                text="概括内容",
                smart=True,
                files=[source["id"]],
                request_id=uuid.uuid4().hex,
            )
            pre = dispatch("workflow_preview", args)
            self.assertEqual(len(pre["candidates"]), 1)
            chat.assert_not_called()
            chat.side_effect = [
                dict(choices=[dict(message=dict(content=v), finish_reason="stop")])
                for v in ["活动资料", json.dumps(dict(passed=True, issues=[], reason="ok", evidence=[]))]
            ]
            result = dispatch("workflow_send", dict(args, confirmation=pre["confirmation"]))
            self.assertEqual(result["meta"]["workflow_status"], "completed", result["answer"])
            self.assertEqual(chat.call_count, 2)
            remote.assert_not_called()


if __name__ == "__main__":
    unittest.main()
