"""Opt-in routing metadata. No prompts, arbitrary feed URLs or redirects."""

import json
import math
import re
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from model_providers import NoProviderRedirect, is_loopback_url
from runtime_config import MODEL_RE, validate_url


def _duration(value):
    # The API uses strings such as 6m0s, 1.25s and 250ms.
    if not re.fullmatch(r"(?:[0-9]{1,8}(?:\.[0-9]{1,6})?(?:ms|[dhms])){1,5}", value):
        return None
    units = {"d": 86400, "h": 3600, "m": 60, "s": 1, "ms": 0.001}
    seconds = sum(float(n) * units[u] for n, u in re.findall(r"([0-9.]+)(ms|[dhms])", value))
    return seconds if seconds <= 7 * 86400 else None


def headers_quota(headers):
    """Return the tightest observed rate window, never infer an account balance."""
    values = {
        k.lower(): str(v).strip().lower()
        for k, v in (headers or {}).items()
        if isinstance(k, str) and k.lower().startswith("x-ratelimit-")
    }
    result = {}
    for scope in ("tokens", "project-tokens"):
        remaining = values.get("x-ratelimit-remaining-" + scope, "")
        if not re.fullmatch("[0-9]{1,16}", remaining):
            continue
        if result and result["remaining_tokens"] <= int(remaining):
            continue
        result = {"remaining_tokens": int(remaining)}
        seconds = _duration(values.get("x-ratelimit-reset-" + scope, ""))
        if seconds is not None:
            result["reset_at"] = time.time() + seconds
    return result


def _get(url, key="", *, catalog=False):
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = "Bearer " + key
    handlers = [NoProviderRedirect()]
    if is_loopback_url(url):
        handlers.append(ProxyHandler({}))
    limit = 8 * 1024 * 1024 if catalog else 256 * 1024
    try:
        deadline = time.monotonic() + 8
        with build_opener(*handlers).open(Request(url, headers=headers), timeout=5) as response:
            if response.status != 200:
                raise ValueError
            data = bytearray()
            while part := response.read1(65536):
                if len(data) + len(part) > limit or time.monotonic() > deadline:
                    raise ValueError
                data.extend(part)
        payload = json.loads(data.decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError
        return payload
    except HTTPError as exc:
        exc.close()
        raise ValueError(f"同步失败，服务返回 HTTP {exc.code}") from None
    except (OSError, HTTPException, ValueError, RecursionError, OverflowError):
        raise ValueError("同步超时、连接失败或响应无效") from None


def _number(value):
    if type(value) not in (str, int, float) or isinstance(value, str) and len(value) > 48:
        return None
    try:
        n = float(value)
    except (ValueError, OverflowError):
        return None
    return n if math.isfinite(n) and abs(n) <= 1e12 else None


def _prices(payload, models):
    rows = payload.get("data")
    if not isinstance(rows, list):
        raise ValueError("模型目录缺少 data 数组")
    prices = {}
    unit = None
    allowed = set(models)
    for row in rows:
        if not isinstance(row, dict):
            continue
        model, pricing = row.get("id"), row.get("pricing")
        if not (
            isinstance(model, str)
            and MODEL_RE.fullmatch(model)
            and model in allowed
            and isinstance(pricing, dict)
        ):
            continue
        currency = pricing.get("currency", row.get("currency", payload.get("currency", "USD")))
        if currency not in ("USD", "CNY") or _number(pricing.get("request", 0)) != 0:
            continue
        if "input_per_million" in pricing or "output_per_million" in pricing:
            a, b, scale = "input_per_million", "output_per_million", 1
        else:
            a, b, scale = "prompt", "completion", 1_000_000
        x, y = _number(pricing.get(a)), _number(pricing.get(b))
        # Negative catalog values denote a dynamic router, not a discount.
        if x is None or y is None or min(x, y) < 0:
            continue
        if unit and unit != currency:
            raise ValueError("同一模型目录包含多种货币，请单独配置")
        unit = currency
        prices[model] = {"input": x * scale, "output": y * scale}
    return prices, unit or "USD"


def _deepseek(key):
    if not key:
        raise ValueError("查询 DeepSeek 余额需要已保存的连接密钥")
    payload = _get("https://api.deepseek.com/user/balance", key)
    balances = payload.get("balance_infos")
    if not isinstance(balances, list):
        raise ValueError("DeepSeek 余额格式无效")
    options = []
    for item in balances:
        if isinstance(item, dict) and item.get("currency") in ("CNY", "USD"):
            amount = _number(item.get("total_balance"))
            if amount is not None:
                options.append((item["currency"], max(0.0, amount)))
    positive = [item for item in options if item[1] > 0]
    if not options or len(positive) > 1:
        raise ValueError("没有可独立核算的单币种余额")
    currency, amount = (positive or options)[0]
    return {
        "prices": {},
        "currency": currency,
        "remaining_money": 0.0 if payload.get("is_available") is False else amount,
        "note": "DeepSeek 账户余额，模型单价需另行配置",
    }


def fetch(profile, source):
    """Refresh one saved connection. The caller controls opt-in and cache lifetime."""
    base = validate_url(profile.get("base_url", ""))
    parsed = urlsplit(base)
    if any(c in base for c in "?#") or "@" in parsed.netloc or "%" in parsed.netloc:
        raise ValueError("请检查连接地址")
    key = profile.get("api_key", "")
    models = profile.get("models", [])
    if source == "deepseek":
        if not re.fullmatch(r"https://api\.deepseek\.com(?::443)?(?:/v1|/anthropic(?:/v1)?|/beta)?", base):
            raise ValueError("仅支持 DeepSeek 官方连接")
        return _deepseek(key)
    if source == "openrouter":
        if not re.fullmatch(r"https://openrouter\.ai(?::443)?/api/v1", base):
            raise ValueError("仅支持 OpenRouter 官方连接")
        # Public catalog requests do not carry the key.
        prices, currency = _prices(_get(base + "/models", catalog=True), models)
        result = {"prices": prices, "currency": currency, "note": "OpenRouter 目录价，未取得密钥预算"}
        if key:
            try:
                info = _get(base + "/key", key).get("data")
            except ValueError:
                info = None
            budget = info.get("effective_budget") if isinstance(info, dict) else None
            if (
                not isinstance(info, dict)
                or "limit_remaining" not in info
                or info["limit_remaining"] is not None
                and _number(info["limit_remaining"]) is None
                or budget is not None
                and (not isinstance(budget, dict) or _number(budget.get("remaining_usd")) is None)
            ):
                result.update(quota_failed=True, note="已同步 OpenRouter 目录价，密钥预算同步失败")
                return result
            limits = [_number(info["limit_remaining"])]
            if budget:
                limits.append(_number(budget["remaining_usd"]))
            amounts = [v for v in limits if v is not None]
            if amounts:
                result.update(remaining_money=max(0.0, min(amounts)), note="OpenRouter 目录价与密钥可用预算")
        return result
    if source == "compatible":
        prices, currency = _prices(_get(base + "/models", key, catalog=True), models)
        if not prices:
            raise ValueError("兼容目录未提供已登记模型的有效输入及输出价格")
        return {"prices": prices, "currency": currency, "note": "同源模型目录价格"}
    raise ValueError("未知价格或额度来源")
