"""Independent oracle and pricing regression tests for the stage allocator."""

import itertools
import random
import unittest
from types import SimpleNamespace

from adaptive_routing import assignment, candidates


def capacity(n):
    return dict(tokens=n, money=100, blocked=False, percent=100)


class AssignmentTests(unittest.TestCase):
    def test_duplicates_cannot_hide_only_feasible_assignment(self):
        states = {t: dict(balance=capacity(n)) for t, n in [("A", 8), ("B", 1)]}
        stages = [
            [dict(target=t, tokens=n, money=1, score=(0, 1, 0)) for t in ["A"] * 40 + ["B"]]
            for n in [1, 2, 2, 2, 2]
        ]
        plan, limited = assignment(stages, states)
        self.assertFalse(limited)
        self.assertEqual([r["target"] for r in plan], list("BAAAA"))

    def test_matches_exhaustive_search_with_shared_budgets(self):
        rng = random.Random(202612)
        for _ in range(180):
            states = {
                t: dict(balance=dict(capacity(rng.randrange(2, 15)), money=rng.randrange(1, 10))) for t in "ab"
            }
            stages = [
                [
                    dict(
                        target=rng.choice("ab"),
                        tokens=rng.randrange(1, 5),
                        money=rng.randrange(4),
                        score=(rng.randrange(2), rng.randrange(5), rng.randrange(4)),
                    )
                    for _ in range(3)
                ]
                for _ in range(4)
            ]

            def score(path):
                return tuple(map(sum, zip(*(r["score"] for r in path)))) if path else None

            def fits(path):
                return all(
                    sum(r[k] for r in path if r["target"] == t) <= s["balance"][k]
                    for t, s in states.items()
                    for k in ("money", "tokens")
                )

            best = min((score(p) for p in itertools.product(*stages) if fits(p)), default=None)
            plan, limited = assignment(stages, states)
            self.assertFalse(limited)
            self.assertEqual(score(plan), best)
            self.assertTrue(fits(plan))
            self.assertTrue(all(r in group for r, group in zip(plan, stages)))

    def test_price_by_forecast_but_hold_by_limit(self):
        channels = {t: dict(key=t, rates={t: rates}) for t, rates in [("a", [0.2, 4]), ("b", [2, 1])]}
        store = SimpleNamespace(
            routing_policy=dict(currency="USD", strategy="cost", channels=channels),
            smart_routes={t: dict(target=t, model=t) for t in channels},
        )
        states = {t: dict(key=t, state={}, balance=capacity(9000), stats={}) for t in channels}
        stage = dict(input=1000, native=1000, preferred=("b", "b"), limit=9000, output=2400, kind="extract")
        rows = candidates(store, states, stage)
        self.assertEqual(rows[0]["target"], "a")
        self.assertAlmostEqual(rows[0]["money"], 0.0098)
        self.assertLess(rows[0]["expected_cost"], 0.001)
        states["a"]["lengths"] = {"a": {"extract": [20000, 10]}}
        self.assertEqual(candidates(store, states, stage)[0]["target"], "b")
        states["a"]["lengths"] = {}
        states["a"]["balance"]["money"] = 0.003
        self.assertEqual([r["target"] for r in candidates(store, states, stage)], ["b"])
        channels["a"]["rates"].clear()
        self.assertEqual([r["target"] for r in candidates(store, states, stage)], ["b"])
        states["b"]["balance"]["currency_mismatch"] = True
        self.assertEqual(candidates(store, states, stage), [])
