"""Resource-aware, opt-in local candidates for per-step dispatch.

Inventory queries are read-only and restricted to loopback. A cold start rechecks
the available memory under the same lock used by ordinary Studio generation.
"""

import ctypes
import json
import os
import shutil
import time
from functools import lru_cache
from pathlib import Path

import model_providers as mp
import studio_models as sm
from token_counter import count_tokens

_GIB = 1 << 30
_TARGETS = {"managed:ollama": "Ollama", "managed:freetoken": "FreeToken"}


def _available_gib():
    if os.name == "nt":
        status = (ctypes.c_uint64 * 8)()
        status[0] = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return status[2] / _GIB
    else:
        try:
            for row in Path("/proc/meminfo").read_text().splitlines():
                if row.startswith("MemAvailable:"):
                    return int(row.split()[1]) / 2**20
        except (OSError, ValueError):
            pass
    return None


@lru_cache(maxsize=2)
def _busy(second):
    # Sample once per second across candidates. Kernel time includes idle time.
    if os.name != "nt":
        try:
            return min(1.0, os.getloadavg()[0] / (os.cpu_count() or 1))
        except OSError:
            return None

    def times():
        idle, kernel, user = (ctypes.c_uint64() for _ in range(3))
        if ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            return idle.value, kernel.value + user.value

    start = times()
    time.sleep(0.12)
    end = times()
    if start and end and end[1] > start[1]:
        return max(0.0, 1 - (end[0] - start[0]) / (end[1] - start[1]))
    return None


def _ollama_rows(client, path):
    data = client._request(path, base_url=client.base_url[:-3])
    return {r.get("name") or r.get("model"): r for r in data["models"] if isinstance(r, dict)}


def _manifest_bytes(model):
    root = Path(os.environ.get("OLLAMA_MODELS", Path.home() / ".ollama" / "models"))
    name, tag = model.split(":", 1)
    path = root / "manifests" / "registry.ollama.ai" / "library" / name / tag
    if path.stat().st_size > 1024 * 1024:
        return 0
    data = json.loads(path.read_text(encoding="utf-8"))
    return sum(int(layer["size"]) for layer in data["layers"])


@lru_cache(maxsize=8)
def _inventory(kind, url, window):
    """Briefly share metadata across preview candidates. Never request inference."""
    client = sm._client(url, 0.35)
    if kind == "freetoken":
        live = sm._models(client)
        if live:
            return {m: (True, 0) for m in live}
        path = sm.ft.find_model()
        if path and sm.ft.find_ft_executable():
            size = sum(
                p.stat().st_size
                for p in path.iterdir()
                if p.suffix.lower() in {".safetensors", ".gguf", ".bin"} and p.is_file()
            )
            return {path.name: (False, size)}
        return {}
    try:
        tags = _ollama_rows(client, "/api/tags")
        running = _ollama_rows(client, "/api/ps")
        return {
            m: (m in running, int(r.get("size", 0)))
            for m, r in tags.items()
            if m and not r.get("remote_host") and not r.get("remote_model")
        }
    except (mp.ProviderError, OSError, KeyError, ValueError, TypeError):
        if not shutil.which("ollama"):
            return {}
        sizes = {}
        for m in sm._installed():
            try:
                sizes[m] = (False, _manifest_bytes(m))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        return sizes


def _models(target):
    kind = target.split(":")[1]
    try:
        url = sm._endpoint(kind)  # Validates loopback and rejects embedded credentials.
        return {
            m: state
            for m, state in _inventory(kind, url, int(time.monotonic() / 2)).items()
            if isinstance(m, str)
            and sm.MODEL_RE.fullmatch(m)
            and m != "auto"
            and (kind != "ollama" or "cloud" not in m.lower())
        }
    except (mp.ProviderError, ValueError, OSError, TypeError):
        return {}


def discover():
    return [
        dict(target=target, model=m, label=f"{name}（本机按需加载） · {m}", local=True, managed=True)
        for target, name in _TARGETS.items()
        for m in sorted(_models(target))
    ]


def assess(route, input_tokens, output_tokens, *, only_local=False):
    target, model = route["target"], route["model"]
    state = _models(target).get(model) if target in _TARGETS else None
    warm = bool(state and state[0])

    def decline(reason):
        return dict(eligible=False, reason=reason, warm=warm, penalty=1.0)

    if not state:
        return decline("本机模型未就绪，请刷新候选列表")
    size = state[1] / _GIB
    if not warm and size <= 0:
        return decline("无法估计权重大小，暂缓自动加载")
    # Conservative estimates leave space for desktop apps and context buffers.
    required = 2.5 + (input_tokens + output_tokens) / 4096
    if not warm:
        required += size * 1.1
        if target == "managed:freetoken" and model == sm.ft.DEFAULT_MODEL_NAME:
            required = max(18, required)
    available = _available_gib()
    if available is None:
        return decline("无法读取可用内存，暂缓自动加载")
    if available < required:
        return decline(f"可用内存 {available:.1f} GiB，估计需 {required:.1f} GiB（含桌面预留）")
    busy = _busy(int(time.monotonic()))
    if busy is None or busy >= 0.90:
        return decline("无法读取 CPU 负载" if busy is None else "CPU 负载达到 90%，暂缓本机推理")
    # Output is a cap. Avoid assuming that even a one-line request fills it.
    work = input_tokens + min(output_tokens, max(96, input_tokens // 2))
    threshold = max(384, int(size * 128))
    if not warm and not only_local and work < threshold:
        return decline(f"当前步骤较短，暂不冷启动约 {size:.1f} GiB 的权重")
    penalty = 0 if warm else min(0.65, 0.15 + threshold / max(1, work) * 0.35)
    note = "已驻留" if warm else f"可按需加载约 {size:.1f} GiB 权重"
    return dict(
        eligible=True,
        warm=warm,
        reason=f"{note}，可用内存 {available:.1f} GiB，CPU {busy:.0%}",
        penalty=round(penalty + busy * 0.2, 3),
    )


def _ollama_chat(client, model, messages, max_tokens, owned, schema):
    base = client.base_url[:-3]
    info = client._request("/api/show", {"model": model}, base_url=base)
    if not info or info.get("remote_model") or info.get("remote_host") or "cloud" in model.lower():
        raise mp.ProviderError("本机分工拒绝使用远程 Ollama 模型")
    payload = {
        "model": model,
        "messages": messages,
        "stream": False,
        "think": False,
        "options": {"num_thread": min(4, max(1, (os.cpu_count() or 2) // 2)), "num_predict": max_tokens},
    }
    if schema is not None:
        payload["format"] = schema
    if owned or model not in _ollama_rows(client, "/api/ps"):
        payload["keep_alive"] = 0
    result = client._request("/api/chat", payload, base_url=base)
    if result.get("done") is not True:
        raise mp.ProviderError("Ollama 输出未完成")
    usage = mp.reported_usage(
        {
            "usage": {
                "prompt_tokens": result.get("prompt_eval_count"),
                "completion_tokens": result.get("eval_count"),
            }
        }
    )
    if len(usage) == 2:
        usage["total_tokens"] = sum(usage.values())
    return {
        "choices": [{"message": result["message"], "finish_reason": result.get("done_reason")}],
        "usage": usage,
    }


def chat(route, messages, max_tokens, cancel_event, response_schema=None):
    target, model = route["target"], route["model"]
    if target not in _TARGETS:
        raise mp.ProviderError("不支持的本地渠道")
    kind = target.split(":")[1]
    tokens = count_tokens(json.dumps(messages, ensure_ascii=False))["count"]

    def guard(borrowing):
        _inventory.cache_clear()
        verdict = assess(route, tokens, max_tokens, only_local=True)
        if not verdict["eligible"]:
            raise mp.ProviderError(verdict["reason"])
        if not borrowing:
            if verdict["warm"]:
                raise mp.ProviderError("本机服务状态已变化，请重新预览")
            if kind == "freetoken":
                checkpoint = sm.ft.find_model()
                if not checkpoint or checkpoint.name != model:
                    raise mp.ProviderError("FreeToken 权重已变化，请重新预览")
        if cancel_event and cancel_event.is_set():
            raise mp.ProviderError("本次任务已取消")

    try:
        with sm._local_service(kind, cancel_event, before_use=guard) as (client, models, owned):
            if not mp.is_loopback_url(client.base_url):
                raise mp.ProviderError("本机分工只允许回环地址")
            if kind == "freetoken" and owned and len(models) == 1:
                checkpoint = sm.ft.find_model()
                if checkpoint and model == checkpoint.name:
                    model = models[0]
            selected = sm._select(models, model)
            if kind == "ollama":
                result = _ollama_chat(client, selected, messages, max_tokens, owned, response_schema)
            else:
                result = client.chat(selected, messages, max_tokens=max_tokens)
            if cancel_event and cancel_event.is_set():
                raise mp.ProviderError("本次任务已取消")
            text = sm._visible(mp.response_text(result), final=True)
            if not text.strip():
                raise mp.ProviderError("本机模型未返回有效文本")
            return {
                "choices": [{"message": {"content": text}, "finish_reason": "stop"}],
                "usage": mp.reported_usage(result),
            }
    except mp.ProviderError:
        raise
    except (sm._Notice, OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        raise mp.ProviderError(str(exc) if isinstance(exc, sm._Notice) else "本地模型调用失败") from None
