"""Paired step replay. No credentials, model calls, project data or network activity.

Run directly for a synthetic regression check. Pass --input FILE for a paired,
independently scored trace dataset following the format emitted by --example.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from adaptive_routing import assignment, candidates
from routing_policy import CATEGORIES

MODELS = ("premium", "economy")
STRATEGIES = (*MODELS, "fixed", "adaptive")


def example():
    # Fictional tariffs, pass labels, latency and usage. These are test inputs.
    tasks = []
    for i in range(12):
        steps = []
        for kind, preferred, n in [
            ("extract", "economy", 2200 + i * 30),
            ("reason", "premium", 640),
            ("write", "premium", 900),
            ("review", "premium", 1800),
        ]:
            results = {}
            for model in MODELS:
                output = 110 if kind in ("extract", "review") else 350
                passed = not (model == "economy" and kind == "reason" and i % 3 != 1)
                results[model] = dict(
                    prompt=n,
                    completion=output,
                    passed=passed,
                    duration_ms=900 if model == "premium" else 450,
                    billed=None,
                )
            steps.append(dict(kind=kind, preferred=preferred, input=n, limit=1200, outcomes=results))
        tasks.append(steps)
    return dict(source="synthetic", currency="USD", rates=dict(premium=[4, 12], economy=[1, 3]), tasks=tasks)


def validate(data):
    def number(value, integer=False):
        return (
            type(value) in ((int,) if integer else (int, float))
            and 0 <= value <= 10**12
            and math.isfinite(value)
        )

    if data.get("source") not in ("synthetic", "paired") or data["currency"] not in ("USD", "CNY"):
        raise ValueError("Use synthetic or paired and a single USD or CNY currency")
    for key in MODELS:
        rates = data["rates"][key]
        if len(rates) != 2 or not all(number(rate) for rate in rates):
            raise ValueError("Expected two nonnegative rates per model")
    if not data["tasks"]:
        raise ValueError("No paired tasks")
    for steps in data["tasks"]:
        if not 1 <= len(steps) <= 8:
            raise ValueError("Each task needs 1 to 8 ordered steps")
        for step in steps:
            if (
                step["kind"] not in CATEGORIES
                or step["preferred"] not in MODELS
                or not all(number(step[k], True) and step[k] for k in ("input", "limit"))
            ):
                raise ValueError("Invalid step context")
            for model in MODELS:
                result = step["outcomes"][model]
                if (
                    type(result["passed"]) is not bool
                    or not all(number(result[k], True) for k in ("prompt", "completion", "duration_ms"))
                    or result["billed"] is not None
                    and not number(result["billed"])
                ):
                    raise ValueError("Expected independently graded usage and duration for both models")


def replay(data):
    validate(data)
    # Only the adaptive policy sees history. No labels from the current task are
    # available at assignment time, including scores for unselected alternatives.
    channels = {t: dict(key=t, rates={t: data["rates"][t]}) for t in MODELS}
    store = SimpleNamespace(
        routing_policy=dict(currency=data["currency"], strategy="balanced", channels=channels),
        smart_routes={t: dict(target=t, model=t) for t in MODELS},
    )
    states = {
        t: dict(
            key=t,
            state={},
            stats={t: {}},
            lengths={t: {}},
            balance=dict(tokens=math.inf, money=math.inf, percent=100, blocked=False),
        )
        for t in MODELS
    }
    runs = []
    for steps in data["tasks"]:
        groups = [
            candidates(
                store,
                states,
                dict(
                    input=s["input"],
                    native=s["input"],
                    kind=s["kind"],
                    preferred=(s["preferred"],) * 2,
                    limit=s["input"] + s["limit"],
                    output=s["limit"],
                ),
            )
            for s in steps
        ]
        selected, limited = assignment(groups, states)
        if not selected or limited:
            raise ValueError("Incomplete assignment")
        row = {}
        for policy in STRATEGIES:
            choices = (
                [c["model"] for c in selected]
                if policy == "adaptive"
                else [s["preferred"] for s in steps]
                if policy == "fixed"
                else [policy] * len(steps)
            )
            usage = [s["outcomes"][m] for m, s in zip(choices, steps)]
            cost = sum(
                (data["rates"][m][0] * u["prompt"] + data["rates"][m][1] * u["completion"]) / 1e6
                for m, u in zip(choices, usage)
            )
            row[policy] = dict(
                passed=all(u["passed"] for u in usage),
                quoted_cost=cost,
                billed=sum(u["billed"] for u in usage) if all(u["billed"] is not None for u in usage) else None,
                tokens=sum(u["prompt"] + u["completion"] for u in usage),
                serial_ms=sum(u["duration_ms"] for u in usage),
                premium_calls=choices.count("premium"),
            )
        runs.append(row)
        for s, c in zip(steps, selected):
            model, kind = c["model"], s["kind"]
            result = s["outcomes"][model]
            for field, x in (("stats", int(result["passed"])), ("lengths", result["completion"])):
                bucket = states[model][field][model]
                total, n = bucket.get(kind, (0, 0))
                bucket[kind] = (total + x, n + 1)

    def aggregate(records):
        if not records:
            return None
        return {
            policy: {
                k: (
                    round(sum(r[policy][k] for r in records), 9)
                    if all(r[policy][k] is not None for r in records)
                    else None
                )
                for k in records[0][policy]
            }
            for policy in STRATEGIES
        }

    common = [row for row in runs if all(r["passed"] for r in row.values())]
    return dict(
        source=data["source"],
        currency=data["currency"],
        tasks=len(runs),
        total=aggregate(runs),
        common_tasks=len(common),
        all_passed=aggregate(common),
    )


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--example", action="store_true")
    cli.add_argument("--input", type=Path)
    args = cli.parse_args()
    data = json.loads(args.input.read_text("utf-8")) if args.input else example()
    print(json.dumps(data if args.example else replay(data), indent=2, allow_nan=False))
