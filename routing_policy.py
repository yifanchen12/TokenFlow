"""Private routing ledger. No prompts, generated text, connection secrets or account IDs."""

from __future__ import annotations

import copy
import hashlib
import json
import math
import time
import uuid
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor

DEFAULT = dict(
    strategy="balanced",
    currency="USD",
    allow_managed=False,
    failover=True,
    parallel=True,
    explore=False,
    channels={},
)
MODES = {"balanced": "均衡", "cost": "成本优先", "quality": "质量优先", "manual": "按原计划"}
TTL = 90
CATEGORIES = {
    "plan": "规划",
    "review": "验收",
    "code": "编程",
    "extract": "提取",
    "reason": "推理",
    "write": "写作",
    "translate": "翻译",
    "general": "通用",
}


def _get(db, key, default):
    row = db.execute("SELECT data FROM settings WHERE id=?", ("routing:" + key,)).fetchone()
    return json.loads(row[0]) if row else copy.deepcopy(default)


def _put(db, key, value):
    db.execute(
        "INSERT OR REPLACE INTO settings VALUES(?,?)", ("routing:" + key, json.dumps(value, allow_nan=False))
    )


@contextmanager
def transaction(store):
    with store.connect() as db:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        yield db


def options(store):
    if store.path is None or not store.path.exists():
        return copy.deepcopy(DEFAULT)
    with store.connect() as db:
        return _policy(db)


def _policy(db):
    return {**DEFAULT, **_get(db, "policy", {})}


def profiles(store):
    rows = {p["id"]: p for p in store.profiles()}
    native = store.public()["native"]["codex"]
    rows["native:codex"] = dict(
        id="native:codex",
        name="Codex CLI",
        protocol="native",
        base_url=native.get("base_url", ""),
        models=list(
            dict.fromkeys(m for m in [native["default_model"], *native["models"]] if m and m != "auto")
        ),
    )
    return rows


def endpoint(p):
    return hashlib.sha256(json.dumps([p.get("base_url"), p["protocol"]]).encode()).hexdigest()[:24]


def channel_key(store, target):
    if target.startswith("managed:"):
        return target
    p = profiles(store)[target] if target == "native:codex" else store.profile(target)
    return target + "/" + endpoint(p)


def _number(value, *, whole=False):
    if value is None:
        return None
    if type(value) not in ((int,) if whole else (int, float)) or not 0 <= value <= 10**12:
        raise ValueError("单价和额度必须为非负数，Token 额度须为整数。")
    return value


def save(store, data):
    available = profiles(store)
    new = {k: data.get(k, DEFAULT[k]) for k in DEFAULT if k != "channels"}
    if (
        new["strategy"] not in MODES
        or new["currency"] not in ("USD", "CNY")
        or any(type(new[k]) is not bool for k in ("allow_managed", "failover", "parallel", "explore"))
    ):
        raise ValueError("调度策略或币种无效。")
    with transaction(store) as db:
        old = _get(db, "policy", DEFAULT)
        new["channels"] = {}
        for row in data["channels"]:
            target = row["id"]
            if target not in available or target in new["channels"]:
                raise ValueError("连接已变化，请重新打开调度设置。")
            profile = available[target]
            key = channel_key(store, target)
            allowed = (
                ("off", "codex")
                if target == "native:codex"
                else ("off", "openrouter", "deepseek", "compatible")
            )
            if row["source"] not in allowed:
                raise ValueError("该连接不支持所选的同步来源。")
            rates = {}
            for m in row["models"]:
                if m["id"] not in profile["models"]:
                    raise ValueError("模型目录已更新，请重新打开设置。")
                pair = [_number(m.get(k)) for k in ("input", "output")]
                if pair == [None, None]:
                    continue
                if None in pair:
                    raise ValueError("手动价格请同时填写输入和输出单价。")
                rates[m["id"]] = pair
            entry = dict(key=key, source=row["source"], rates=rates)
            previous = old["channels"].get(target, {})
            state = _get(db, key, {})
            if previous.get("source") != entry["source"] or previous.get("key") != key:
                state.pop("feed", None)
                state.pop("attempt", None)
                state.pop("sync_failed", None)
            if row.get("reset_quota") is True:
                if holds(state):
                    raise ValueError("该渠道仍有任务运行，请在完成后重设额度。")
                state["manual"] = _number(row.get("quota"), whole=True)
                state.pop("cooldown", None)
                state.pop("cause", None)
                entry["revision"] = uuid.uuid4().hex
            else:
                entry["revision"] = previous.get("revision", "")
            _put(db, key, state)
            new["channels"][target] = entry
        if available.keys() != new["channels"].keys():
            raise ValueError("连接列表已变更，请重新打开调度设置。")
        _put(db, "policy", new)


def codex_quota(store):
    response = store._codex_read("account/rateLimits/read")
    limits = (response.get("rateLimitsByLimitId") or {}).get("codex") or response.get("rateLimits") or {}
    windows = []
    for name in ("primary", "secondary"):
        window = limits.get(name) or {}
        used = window.get("usedPercent")
        reset = window.get("resetsAt")
        if type(used) in (int, float) and 0 <= used <= 100 and (not reset or reset > time.time()):
            windows.append(dict(percent=100 - used, reset=reset, minutes=window.get("windowDurationMins")))
    if not windows:
        raise ValueError("没有可读取的 Codex 额度窗口")
    return dict(windows=windows, prices={})


def refresh(store, policy, targets=None, force=False):
    mode = store.settings()["collaboration_mode"]
    jobs = []
    now = time.time()
    from task_orchestrator import remote_api_target

    for target, profile in profiles(store).items():
        if targets is not None and target not in targets:
            continue
        if mode == "local_only" and not profile.get("local"):
            continue
        if mode == "remote_only" and not remote_api_target(target, store):
            continue
        entry = policy["channels"].get(target, {})
        key = channel_key(store, target)
        if entry.get("key") != key or entry["source"] == "off":
            continue
        with store.connect() as db:
            state = _get(db, key, {})
        if force or now - state.get("attempt", 0) > TTL:
            jobs.append((target, key, entry, profile["models"]))

    def read(job):
        target, key, entry, models = job
        from routing_feeds import fetch

        try:
            result = (
                codex_quota(store)
                if target == "native:codex"
                else fetch(store.profile(target, True), entry["source"])
            )
            result["prices"] = {k: v for k, v in result.get("prices", {}).items() if k in models}
            result["at"] = time.time()
        except Exception:
            result = None
        with transaction(store) as db:
            state = _get(db, key, {})
            if _policy(db) != policy or state.get("attempt", 0) > now:
                return
            state.update(attempt=now, sync_failed=result is None)
            if result is not None:
                if state.get("settled_at", 0) > now or result.get("quota_failed"):
                    # Never overwrite usage accounted while the request was in flight.
                    result.pop("remaining_money", None)
                    result.pop("remaining_tokens", None)
                    for k in ("remaining_money", "remaining_tokens"):
                        if k in state.get("feed", {}):
                            result[k] = state["feed"][k]
                state["feed"] = result
                if result.get("remaining_money", 0) > 0 and state.get("cause") == "quota":
                    state.pop("cooldown", None)
            _put(db, key, state)

    if jobs:
        with ThreadPoolExecutor(max_workers=4) as workers:
            list(workers.map(read, jobs))


def holds(state):
    now = time.time()
    return {k: v for k, v in state.get("holds", {}).items() if v["until"] > now}


def price(policy, target, model, state, key):
    if target.startswith("managed:"):
        return (0, 0), "本地推理，API 费用为零"
    entry = policy["channels"].get(target, {})
    if entry.get("key") != key:
        return None, "无报价"
    feed = state.get("feed", {})
    rate = feed.get("prices", {}).get(model)
    if rate and time.time() - feed["at"] < 900 and feed.get("currency") == policy["currency"]:
        return (rate["input"], rate["output"]), "同步价"
    if model in entry["rates"]:
        return tuple(entry["rates"][model]), "手动价"
    if rate and feed.get("currency") != policy["currency"]:
        return None, "报价币种不同，未比价"
    return None, "无有效报价"


def balance(state, currency):
    now = time.time()
    feed = state.get("feed", {})
    tokens = [v for v in (state.get("manual"), feed.get("remaining_tokens")) if v is not None]
    headers = state.get("headers", {})
    if headers.get("reset_at", 0) > now:
        tokens.append(headers["remaining_tokens"])
    money = feed.get("remaining_money")
    active = holds(state).values()
    percent = min(
        (w["percent"] for w in feed.get("windows", []) if not w["reset"] or w["reset"] > now), default=100
    )
    return dict(
        tokens=min(tokens) - sum(h["tokens"] for h in active) if tokens else math.inf,
        money=money - sum(h["money"] for h in active) if money is not None else math.inf,
        currency_mismatch=money is not None and feed.get("currency") != currency,
        percent=percent,
        blocked=state.get("cooldown", 0) > now,
    )


def describe(state, currency):
    notes = []
    feed = state.get("feed", {})
    if state.get("sync_failed"):
        notes.append("同步失败，保留最近数据")
    if "at" in feed:
        notes.append(time.strftime("%m-%d %H:%M", time.localtime(feed["at"])) + " 同步")
        if feed.get("note"):
            notes.append(feed["note"])
    if "remaining_money" in feed:
        notes.append(f"余额约 {feed['remaining_money']:.5g} {feed['currency']}")
        if currency != feed["currency"]:
            notes.append("币种不同，暂停分配")
    for w in feed.get("windows", []):
        if not w["reset"] or w["reset"] > time.time():
            notes.append(f"{w['minutes'] or '当前'} 分钟窗口剩余 {w['percent']:g}%")
    b = balance(state, currency)
    if b["blocked"]:
        notes.append("暂停至 " + time.strftime("%H:%M:%S", time.localtime(state["cooldown"])))
    if math.isfinite(b["tokens"]):
        notes.append(f"可分配 {max(0, b['tokens']):,} Token")
    return " · ".join(notes)


def input_group(tokens):
    return "短输入" if tokens <= 2048 else "中输入" if tokens <= 8192 else "长输入"


def votes(db, key):
    result = {}
    for model, kind, size, positive in _get(db, "votes/" + key, {}).values():
        bucket = result.setdefault((model, kind, size), [0, 0])
        bucket[0] += positive
        bucket[1] += 1
    return result


def vote_id(identity, index):
    return hashlib.sha256(f"{identity}/{index}".encode()).hexdigest()[:32]


def disapproved(db, run):
    indices = {s["id"]: i for i, s in enumerate(run.get("step_results", []))}
    for call in run["calls"]:
        if call.get("routing_key") and call["purpose"] in ("executor", "model_step"):
            key = "votes/" + call["routing_key"]
            entry = _get(db, key, {}).get(vote_id(run["id"], indices.get(call["step_id"], -1)))
            if entry and not entry[-1]:
                return True
    return False


def feedback_api(data):
    """Only completed executions can be rated. Never accept routing labels from the UI."""
    from runtime_config import RuntimeConfig

    store = RuntimeConfig()
    identity = data["run_id"]
    if not isinstance(identity, str) or len(identity) != 32:
        raise ValueError("任务编号无效")
    action = "vote" in data
    selected = data.get("index")
    if action and (
        type(selected) is not int or type(data["vote"]) is not int or data["vote"] not in (-1, 0, 1)
    ):
        raise ValueError("评价无效")
    with transaction(store) as db:
        row = db.execute("SELECT data FROM runs WHERE id=?", (identity,)).fetchone()
        if not row:
            raise ValueError("任务已清理或来自其他设备，无法评价")
        run = json.loads(row[0])
        if run["status"] not in ("completed", "needs_review", "failed"):
            raise ValueError("仅可评价已结束任务的有效输出")
        steps = run.get("step_results", [])
        indices = {
            s["id"]: i for i, s in enumerate(steps) if s["status"] == "completed" and not s.get("reused")
        }
        items = []
        for c in run["calls"]:
            if (
                not c.get("routing_key")
                or c["purpose"] not in ("executor", "model_step")
                or c["status"] != "completed"
                or c.get("error_code")
            ):
                continue
            index = indices.get(c["step_id"]) if steps else -1
            if index is None or (index == -1 and not run.get("result")):
                continue
            key = "votes/" + c["routing_key"]
            entries = _get(db, key, {})
            token = vote_id(identity, index)
            size = input_group(c["estimated_input_tokens"])
            if action and selected == index:
                entries.pop(token, None)
                if data["vote"]:
                    entries[token] = [c["model"], c["category"], size, int(data["vote"] > 0)]
                _put(db, key, dict(list(entries.items())[-512:]))
            value = (1 if entries[token][-1] else -1) if token in entries else 0
            items.append(
                dict(index=index, group=size, kind=CATEGORIES[c["category"]], model=c["model"], vote=value)
            )
        if action and not any(item["index"] == selected for item in items):
            raise ValueError("没有找到该步骤的有效调用")
        return {"items": sorted(items, key=lambda x: x["index"])}


def efficiency():
    """Aggregate only completed ledgers. Keep task content out of this response."""
    from runtime_config import RuntimeConfig

    store = RuntimeConfig()
    grouped, costs = {}, {}
    summary = dict(runs=0, passed=0, calls=0, retries=0, reused=0, priced=0, complete=0, tokens=0,
                   calculate=0, direct=0, reuse=0, reviewed=0)
    with store.connect() as db:
        rows = db.execute("""
            SELECT json_extract(data,'$.metrics'), json_extract(data,'$.calls'),
                   json_extract(data,'$.status'), json_extract(data,'$.task_path'),
                   json_extract(data,'$.acceptance.status')
            FROM runs WHERE json_type(data,'$.metrics.model_count') IS NOT NULL
            ORDER BY updated DESC LIMIT 100
        """)
        for raw_metrics, raw_calls, status, path, verdict in rows:
            metrics = json.loads(raw_metrics)
            summary["runs"] += 1
            if path in ("calculate", "direct", "reuse"):
                summary[path] += int(status == "completed")
            else:
                summary["reviewed"] += 1
                summary["passed"] += int(status == "completed" and verdict in ("passed", None))
            summary["retries"] += metrics.get("retry_count", 0)
            summary["reused"] += metrics.get("reused_steps", 0) + int(metrics.get("candidate_reused", False))
            for call in json.loads(raw_calls):
                model = call.get("model") or "未识别"
                group = grouped.setdefault(
                    model, dict(model=model, calls=0, tokens=0, complete=0, duration_ms=0)
                )
                group["duration_ms"] += call.get("duration_ms", 0)
                usage = call.get("usage", {})
                for row in (group, summary):
                    row["calls"] += 1
                    if "prompt_tokens" in usage and "completion_tokens" in usage:
                        row["complete"] += 1
                        row["tokens"] += usage.get(
                            "total_tokens", usage["prompt_tokens"] + usage["completion_tokens"]
                        )
                if "estimated_cost" in call:
                    currency = call["currency"]
                    costs[currency] = costs.get(currency, 0) + call["estimated_cost"]
                    summary["priced"] += 1
    return dict(summary, costs=costs, models=sorted(grouped.values(), key=lambda r: -r["tokens"]))


def settings_api(action, data):
    from runtime_config import RuntimeConfig

    store = RuntimeConfig().freeze()
    if action == "routing_save":
        save(store, data)
    policy = options(store)
    if action == "routing_refresh":
        refresh(store, policy, force=True)
    if action == "routing_reset":
        with transaction(store) as db:
            db.execute("""DELETE FROM settings WHERE id LIKE 'routing:learn/%'
                          OR id LIKE 'routing:length/%' OR id LIKE 'routing:votes/%'""")
    rows = []
    available = profiles(store)
    with store.connect() as db:
        for target, p in available.items():
            key = channel_key(store, target)
            entry = policy["channels"].get(target, {})
            if entry.get("key") != key:
                entry = {}
            state = _get(db, key, {})
            stats = _get(db, "learn/" + key, {})
            feedback = votes(db, key)
            items = []
            for model in p["models"]:
                pair = entry.get("rates", {}).get(model, [None, None])
                live, note = price(policy, target, model, state, key)
                if live:
                    note += f" {live[0]:g} / {live[1]:g} {policy['currency']}"
                notes = [f"{CATEGORIES[k]} {v[0]}/{v[1]}" for k, v in stats.get(model, {}).items()]
                for (name, kind, size), (wins, total) in feedback.items():
                    if name == model:
                        notes.append(f"人工 · {CATEGORIES[kind]} · {size} {wins}/{total}")
                info = " · ".join(notes)
                items.append(dict(id=model, input=pair[0], output=pair[1], stats=info, note=note))
            live_tokens = state.get("feed", {}).get("remaining_tokens")
            if state.get("headers", {}).get("reset_at", 0) > time.time():
                live_tokens = state["headers"]["remaining_tokens"]
            rows.append(
                dict(
                    id=target,
                    name=p["name"],
                    source=entry.get("source", "off"),
                    quota=state.get("manual"),
                    remaining=live_tokens,
                    note=describe(state, policy["currency"]),
                    models=items,
                )
            )
    return dict(policy, channels=rows)


def snapshot(store, routes, policy):
    values = {}
    keys = {r["target"]: channel_key(store, r["target"]) for r in routes.values()}
    with store.connect() as db:
        for target, key in keys.items():
            state = _get(db, key, {})
            values[target] = dict(
                key=key,
                state=state,
                balance=balance(state, policy["currency"]),
                stats=_get(db, "learn/" + key, {}),
                lengths=_get(db, "length/" + key, {}),
                feedback=votes(db, key),
            )
    return values


def reserve(store, policy, choice):
    """Short transaction only. Concurrent tasks cannot both spend the same balance."""
    with transaction(store) as db:
        if _policy(db) != policy:
            raise ValueError("调度设置已变化，请重新预览。")
        key = choice["key"]
        state = _get(db, key, {})
        b = balance(state, policy["currency"])
        if (
            b["blocked"]
            or b["currency_mismatch"]
            or (math.isfinite(b["money"]) and choice["rate"] is None)
            or price(policy, choice["target"], choice["model"], state, key)[0] != choice["rate"]
            or b["percent"] <= 0
            or b["tokens"] < choice["tokens"]
            or b["money"] < choice["money"]
            or b["money"] <= 0
        ):
            return None
        identity = uuid.uuid4().hex
        state["holds"] = holds(state)
        state["holds"][identity] = dict(
            tokens=choice["tokens"], money=choice["money"], until=time.time() + 1800
        )
        _put(db, key, state)
        return identity


def settle(store, choice, identity, record, cause="", retry=0):
    with transaction(store) as db:
        key = choice["key"]
        state = _get(db, key, {})
        state.get("holds", {}).pop(identity, None)
        usage = record.get("usage", {})
        # An explicit quota rejection with no reported usage consumes no model tokens.
        charge = bool(usage) or (record and not cause)
        if charge:
            prompt = usage.get("prompt_tokens", record["estimated_input_tokens"])
            output = usage.get(
                "completion_tokens", record.get("estimated_output_tokens", record["max_output_tokens"])
            )
            total = usage.get("total_tokens", prompt + output)
            if "prompt_tokens" in usage and "completion_tokens" in usage:
                total = max(total, prompt + output)
            if state.get("manual") is not None:
                state["manual"] = max(0, state["manual"] - total)
            feed = state.get("feed", {})
            if "remaining_tokens" in feed:
                feed["remaining_tokens"] = max(0, feed["remaining_tokens"] - total)
            if choice["rate"] is not None:
                x, y = choice["rate"]
                cost = (x * prompt + y * output) / 1e6
                record.update(estimated_cost=cost, currency=choice["currency"])
                if feed.get("currency") == choice["currency"] and "remaining_money" in feed:
                    feed["remaining_money"] = max(0, feed["remaining_money"] - cost)
            if "headers" in state:
                state["headers"]["remaining_tokens"] = max(0, state["headers"]["remaining_tokens"] - total)
            if record.get("status") == "completed" and not record.get("error_code") and output > 0:
                lengths = _get(db, "length/" + key, {})
                kinds = lengths.setdefault(choice["model"], {})
                size, count = kinds.get(choice["kind"], [0, 0])
                if count >= 32:
                    size, count = round(size / 2), count // 2
                kinds[choice["kind"]] = [size + output, count + 1]
                _put(db, "length/" + key, lengths)
        if record.get("quota_headers"):
            state["headers"] = dict(record["quota_headers"])
            state["headers"].setdefault("reset_at", time.time() + 60)
        if cause:
            wait = retry or {"quota": 900, "rate": 60, "busy": 30, "local": 15}[cause]
            state.update(cause=cause, cooldown=time.time() + wait)
        state["settled_at"] = time.time()
        _put(db, key, state)


def learn(store, run):
    """Credit execution only after acceptance. Quota and user cancellation are not quality labels."""
    if run["status"] == "cancelled":
        return
    review = run.get("acceptance", {}).get("status")
    with transaction(store) as db:
        for call in run["calls"]:
            if not call.get("category") or call.get("retry_cause") or call["status"] != "completed":
                continue
            kind = call["category"]
            if kind == "plan":
                if not run.get("plan") and run.get("error_code") != "invalid_plan":
                    continue
                success = bool(run.get("plan")) and call.get("error_code") != "invalid_plan_json"
            elif kind == "review":
                success = review in ("passed", "failed") and not call.get("error_code")
            elif review in ("passed", "failed"):
                success = review == "passed"
                if not success and call["step_id"] and call["step_id"] != run["step_results"][-1]["id"]:
                    continue
            else:
                continue
            key = "learn/" + channel_key(store, call["target"])
            stats = _get(db, key, {})
            bucket = stats.setdefault(call["model"], {})
            wins, total = bucket.get(kind, [0, 0])
            # Decay old experience to stay responsive when a provider updates its model.
            if total >= 100:
                wins, total = round(wins / 2), round(total / 2)
            bucket[kind] = [wins + int(success), total + 1]
            _put(db, key, stats)
