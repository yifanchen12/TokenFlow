"""Constrained assignment across a confirmed model pool, recalculated after each handoff."""

from __future__ import annotations

from contextlib import nullcontext
import math
import re

import routing_policy as ledger


def category(purpose, instruction):
    if purpose == "planner":
        return "plan"
    if purpose in ("reviewer", "recheck"):
        return "review"
    for kind, pattern in (
        ("code", r"代码|编程|程序|脚本|debug|python|implement|function"),
        ("translate", r"翻译|译成|translat"),
        ("reason", r"推理|判断|验证|分析|证明|计算|推导|比较|reason|analy[sz]"),
        ("extract", r"提取|抽取|分类|汇总|概括|摘要|总结|extract|summar"),
        ("write", r"撰写|改写|润色|写作|报告|起草|draft|rewrite"),
    ):
        if re.search(pattern, instruction, re.I):
            return kind
    return "general"


def preview_routes(store, candidates, tokens):
    policy = store.routing_policy
    ledger.refresh(store, policy, {r["target"] for r in store.smart_routes.values()})
    states = ledger.snapshot(store, store.routing_pool, policy)
    only = all(r.get("managed") for r in store.smart_routes.values())
    for row in candidates:
        route = store.routing_pool[row["id"]]
        if route.get("managed"):
            from routing_local import assess

            row["note"] = assess(route, tokens, store.settings()["output_limits"]["executor"], only_local=only)[
                "reason"
            ]
            continue
        target = route["target"]
        info = states[target]
        rate, note = ledger.price(policy, target, route["model"], info["state"], info["key"])
        if rate is not None:
            note += f" {rate[0]:g} / {rate[1]:g} {policy['currency']} 每百万 Token"
        if info["balance"].get("currency_mismatch"):
            note += " · 余额币种不符，暂停分配"
        elif rate is None and math.isfinite(info["balance"]["money"]):
            note += " · 有余额限制，请补全单价后再使用"
        row["note"] = " · ".join(filter(None, (note, ledger.describe(info["state"], policy["currency"]))))
    automatic = policy["failover"] and policy["strategy"] != "manual"
    return [
        ledger.MODES[policy["strategy"]]
        + (" · 渠道拒绝、服务不可用或规划 JSON 无效时，可在勾选范围内改派" if automatic else " · 失败后不重试"),
        "按同类任务的预计输出比价，按输出上限预留。余额受限且缺少同币种报价时暂停分配。",
    ]


def _enough(b, tokens, money):
    return (
        not b["blocked"]
        and not b.get("currency_mismatch")
        and b["percent"] > 0
        and b["tokens"] >= tokens
        and b["money"] > 0
        and b["money"] >= money
    )


def expected_output(info, model, kind, n, limit):
    """Shrink the observed mean toward a short task-specific cold-start estimate."""
    prior = {
        "plan": 420,
        "review": 180,
        "extract": max(96, n // 6),
        "translate": n,
        "code": 800,
        "reason": 640,
        "write": 720,
        "general": 384,
    }[kind]
    total, count = info.get("lengths", {}).get(model, {}).get(kind, (0, 0))
    estimate = round((total + 2 * min(prior, limit)) / (count + 2))
    return min(limit, max(1, estimate))


def candidates(store, snapshot, stage, skipped=()):
    policy = store.routing_policy
    currency, strategy = policy["currency"], policy["strategy"]
    only = all(r.get("managed") for r in store.smart_routes.values())
    rows = []
    for identity, route in store.smart_routes.items():
        target, model = route["target"], route["model"]
        preferred = stage["preferred"] == (target, model)
        if target in skipped or (strategy == "manual" and not preferred):
            continue
        info = snapshot[target]
        b = info["balance"]
        n = stage["native"] if target.startswith("native:") else stage["input"]
        out = stage["output"]
        if n + out > stage["limit"]:
            continue
        rate, source = ledger.price(policy, target, model, info["state"], info["key"])
        if rate is None and math.isfinite(b["money"]):
            continue
        money = (rate[0] * n + rate[1] * out) / 1e6 if rate else 0
        if not _enough(b, n + out, money):
            continue
        warm_penalty = 0
        if route.get("managed"):
            from routing_local import assess

            verdict = assess(route, n, out, only_local=only)
            if not verdict["eligible"]:
                continue
            warm_penalty = verdict["penalty"]
            source = verdict["reason"]
        kind = stage["kind"]
        predicted = expected_output(info, model, kind, n, out)
        cost = (rate[0] * n + rate[1] * predicted) / 1e6 if rate else None
        wins, count = info["stats"].get(model, {}).get(kind, (0, 0))
        # Limit the weight of automatic acceptance. Explicit feedback is specific to
        # the type and size of this step. A small optional UCB bonus breaks close ties.
        size = ledger.input_group(n)
        liked, rated = info.get("feedback", {}).get((model, kind, size), (0, 0))
        weight = min(1, 8 / max(1, count))
        evidence = count * weight + 3 * rated
        quality = (wins * weight + 3 * liked + 2) / (evidence + 4)
        pressure = max((n + out) / b["tokens"], money / b["money"], max(0, 1 - b["percent"] / 25))
        reason = [ledger.CATEGORIES[kind], "原计划" if preferred else "动态选择"]
        if count:
            reason.append(f"同类通过 {wins}/{count}")
        if rated:
            reason.append(f"人工评价 · {size}认可 {liked}/{rated}")
        if rate and not route.get("managed"):
            reason.append(f"{source} · 预计输出 {predicted} Token，约 {cost:.6g} {currency}，预留 {money:.6g}")
        else:
            reason.append(source)
        if pressure > 0.2:
            reason.append("额度紧张")
        rows.append(
            dict(
                id=identity,
                target=target,
                model=model,
                key=info["key"],
                currency=currency,
                rate=rate,
                money=money,
                expected_cost=cost,
                expected_output=predicted,
                tokens=n + out,
                kind=kind,
                preferred=preferred,
                quality=quality,
                observations=count + rated,
                pressure=pressure,
                penalty=warm_penalty,
                reason=" · ".join(reason),
            )
        )
    high = max((r["expected_cost"] or 0 for r in rows), default=0)
    explore = policy.get("explore") and strategy in ("quality", "balanced") and len(rows) > 1
    trials = sum(r["observations"] for r in rows)
    for r in rows:
        deviation = 0 if r["preferred"] else 0.15
        normalized = (
            r["expected_cost"] / high if high and r["rate"] else (0.65 if not r["rate"] and high else 0)
        )
        loss = (1 - r["quality"]) + deviation + 0.5 * r["pressure"] + r["penalty"]
        if explore and trials:
            bonus = min(0.12, 0.08 * math.sqrt(math.log1p(trials) / (1 + r["observations"])))
            loss -= bonus
            r["reason"] += f" · 探索加分 {bonus:.3f}"
        if strategy == "cost":
            r["score"] = (int(r["rate"] is None), r["expected_cost"] or 0, loss)
        elif strategy == "quality":
            r["score"] = (0, loss - 0.6 * deviation, normalized)
        else:
            r["score"] = (0, loss + 0.26 * normalized, normalized)
    return sorted(rows, key=lambda row: row["score"])


def assignment(groups, snapshot):
    """Minimize additive stage costs with shared per-channel token and currency constraints."""

    # A cheaper sibling on the same endpoint may consume more *reserved* money.
    # Only discard it if every resource and the objective are dominated.
    def frontier(rows):
        kept, by_channel = [], {}
        for row in sorted(rows, key=lambda r: r["score"]):
            if not _enough(snapshot[row["target"]]["balance"], row["tokens"], row["money"]):
                continue
            earlier = by_channel.setdefault(row["target"], [])
            if any(r["tokens"] <= row["tokens"] and r["money"] <= row["money"] for r in earlier):
                continue
            earlier.append(row)
            kept.append(row)
        return kept

    groups = [frontier(g) for g in groups]
    if any(not group for group in groups):
        return [], False
    order = sorted(range(len(groups)), key=lambda i: (len(groups[i]), -min(r["tokens"] for r in groups[i])))
    groups = [groups[i] for i in order]
    best, plan, visits = None, [], 0
    suffix = [(0, 0, 0)] * (len(groups) + 1)

    def add(a, b):
        return tuple(x + y for x, y in zip(a, b))

    for i in reversed(range(len(groups))):
        suffix[i] = add(groups[i][0]["score"], suffix[i + 1])
    used = {}

    def search(i, score, path):
        nonlocal best, plan, visits
        if i == len(groups):
            if best is None or score < best:
                best, plan = score, path
            return
        for row in groups[i]:
            visits += 1
            if visits > 50000:
                return
            value = add(score, row["score"])
            if best is not None and add(value, suffix[i + 1]) >= best:
                break
            target = row["target"]
            prev = used.get(target, (0, 0))
            combined = (prev[0] + row["tokens"], prev[1] + row["money"])
            if _enough(snapshot[target]["balance"], *combined):
                used[target] = combined
                search(i + 1, value, path + [row])
                used[target] = prev

    search(0, (0, 0, 0), [])
    return [row for _, row in sorted(zip(order, plan))], visits > 50000


def stage(store, target, model, purpose, instruction, content, category_text=None):
    from task_orchestrator import stage_tokens

    settings = store.settings()
    role = (
        "reviewer" if purpose in ("reviewer", "recheck") else "planner" if purpose == "planner" else "executor"
    )
    return dict(
        preferred=(target, model),
        kind=category(purpose, category_text or instruction),
        input=stage_tokens(instruction, content, "profile"),
        native=stage_tokens(instruction, content, "native:codex"),
        limit=settings["context_window_tokens"],
        output=settings["output_limits"][role],
    )


def classify_error(exc, route):
    status = getattr(exc, "http_status", None)
    if status == 402 or getattr(exc, "quota_exhausted", False):
        return "quota"
    if status == 429:
        return "rate"
    if status in (502, 503, 504):
        return "busy"
    if route.get("managed"):
        from model_providers import ProviderError

        if isinstance(exc, ProviderError) and not exc.usage:
            return "local"
    return ""


REASONS = {"quota": "额度用尽", "rate": "触发限流", "busy": "服务暂不可用", "local": "本地资源或服务不可用"}


def execute(runner, target, task, content, purpose, model, schema):
    store = runner.store
    policy = store.routing_policy
    current = next((s for s in runner.run["step_results"] if s["id"] == runner.current_step), None)
    now = stage(store, target, model, purpose, task, content, current and current["instruction"])
    skipped = set()
    while True:
        runner.check_cancel()
        with getattr(runner, "allocation", nullcontext()):
            future = runner.route_lookahead if purpose not in ("reviewer", "recheck") else []
            snapshot = ledger.snapshot(store, runner.smart_routes, policy)
            groups = [candidates(store, snapshot, now, skipped)]
            groups.extend(candidates(store, snapshot, item) for item in future)
            plan, limited = assignment(groups, snapshot)
            if limited:
                runner.run.setdefault("routing_notes", []).append("候选组合较多，已达到搜索上限。")
            if not plan:
                if limited:
                    raise RuntimeError("在搜索上限内未找到可用组合，请缩小候选范围后重试。")
                raise RuntimeError(
                    "当前候选无法满足阶段额度、报价、上下文或本机负载要求。请检查调度设置和候选范围。"
                )
            choice = plan[0]
            route = runner.smart_routes[choice["id"]]
            ticket = ledger.reserve(store, policy, choice)
            if not ticket:
                skipped.add(choice["target"])
                continue
            if hasattr(runner, "allocated"):
                runner.allocated()
        before = len(runner.run["calls"])
        cause, retry, record = "", 0, {}
        try:
            if current is not None:
                from task_orchestrator import target_info

                current.update(
                    target_info(choice["target"], store, runner.settings),
                    route_label=route["label"],
                    actual_route=choice["id"],
                )
            runner.stage("route", f"{ledger.MODES[policy['strategy']]} · {route['label']} · {choice['reason']}")
            output = runner._call_once(
                choice["target"], task, content, purpose, choice["model"], response_schema=schema
            )
            if purpose == "planner":
                from task_orchestrator import json_object

                try:
                    json_object(output)
                except ValueError:
                    # Keep the malformed response out of every other channel. The next
                    # planner gets only the original stage and must pass full validation.
                    last = runner.run["calls"][-1]
                    last["error_code"] = "invalid_plan_json"
                    if (
                        not skipped
                        and policy["failover"]
                        and policy["strategy"] != "manual"
                        and runner.settings["max_calls"] - len(runner.run["calls"]) >= 3
                        and any(r["target"] != choice["target"] for r in groups[0])
                    ):
                        skipped.add(choice["target"])
                        last["retry_note"] = "规划 JSON 无效，改用另一渠道重新规划"
                        continue
                    raise
            return output
        except Exception as exc:
            runner.check_cancel()
            # A truncated verdict is not a quota failure. Charge the attempt,
            # keep the channel available and pass only the original review input.
            if getattr(exc, "output_limit", False):
                if (
                    purpose in ("reviewer", "recheck")
                    and not skipped
                    and policy["failover"]
                    and policy["strategy"] != "manual"
                    and len(runner.run["calls"]) < runner.settings["max_calls"]
                    and any(r["target"] != choice["target"] for r in groups[0])
                ):
                    skipped.add(choice["target"])
                    runner.run["calls"][-1].update(
                        retry_cause="review_limit", retry_note="验收输出达到上限，改用另一已选渠道复核"
                    )
                    continue
                raise
            cause = classify_error(exc, route)
            if not cause:
                raise
            retry = getattr(exc, "retry_after", 0)
            skipped.add(choice["target"])
            remaining = runner.settings["max_calls"] - len(runner.run["calls"])
            if (
                not policy["failover"]
                or policy["strategy"] == "manual"
                or len(skipped) >= 3
                or remaining < len(future) + 1 + int(purpose == "planner")
            ):
                raise RuntimeError(REASONS[cause] + "，已停止，未超出调用范围和次数上限。") from None
        finally:
            if len(runner.run["calls"]) > before:
                record = runner.run["calls"][-1]
                record.update(
                    category=now["kind"],
                    decision=choice["reason"],
                    expected_output_tokens=choice["expected_output"],
                    expected_cost=choice["expected_cost"],
                    routing_key=choice["key"],
                )
                if cause:
                    record.update(retry_cause=cause, retry_note=REASONS[cause])
            ledger.settle(store, choice, ticket, record, cause, retry)
