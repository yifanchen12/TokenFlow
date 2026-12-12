"""Paired replay keeps costs, labels and latency distinct from vendor billing."""

import unittest

from scripts.benchmark_routing import example, replay


class BenchmarkTests(unittest.TestCase):
    def test_common_subset_and_unknown_billing(self):
        report = replay(example())
        self.assertEqual((report["tasks"], report["common_tasks"]), (12, 4))
        for group in report["all_passed"].values():
            self.assertEqual(group["passed"], 4)
            self.assertIsNone(group["billed"])
        self.assertLess(report["total"]["adaptive"]["premium_calls"], 48)
        self.assertGreater(report["total"]["adaptive"]["passed"], report["total"]["economy"]["passed"])

    def test_outcome_cannot_affect_same_task(self):
        case = example()
        case["tasks"] = case["tasks"][:1]
        before = replay(case)["total"]["adaptive"]
        for step in case["tasks"][0]:
            for model in step["outcomes"].values():
                model.update(passed=False, completion=1, billed=0.1)
        report = replay(case)
        self.assertIsNone(report["all_passed"])
        after = report["total"]["adaptive"]
        self.assertEqual(before["premium_calls"], after["premium_calls"])
        self.assertEqual(after["billed"], 0.4)
        case["tasks"][0][0]["outcomes"]["economy"]["passed"] = "true"
        with self.assertRaises(ValueError):
            replay(case)
