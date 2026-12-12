"""Chat routing. Automatic selection never opts into remote processing."""

import json
import os
import re
import shutil
import socket
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import freetoken_manager as ft
import model_providers as mp
from runtime_config import (
    MODEL_RE,
    ConnectionClient,
    RuntimeConfig,
    native_catalogs,
    validate_url,
)
from studio_worker import worker

EFFORTS = ["auto", "low", "medium", "high", "xhigh"]
CODEX_EFFORTS = EFFORTS + ["max", "ultra"]
_LOCAL = threading.Lock()


class _Notice(ValueError):
    """Only fixed, user-facing messages may cross the API boundary."""


def is_local(provider):
    if provider.startswith("profile:"):
        return RuntimeConfig().profile(provider[8:])["local"]
    return provider in ("auto", "freetoken", "ollama")


def _allowed(store, provider, local):
    mode = store.settings()["collaboration_mode"]
    if mode == "remote_only":
        from task_orchestrator import remote_api_target

        return provider.startswith("profile:") and remote_api_target(
            provider[8:], store
        )
    return mode != "local_only" or local


def _endpoint(kind):
    base = validate_url(mp.OpenAICompatibleProvider(kind).base_url)
    if not mp.is_loopback_url(base):
        raise _Notice("本地模型只允许回环地址。远程服务请在控制台另存为连接。")
    return base if base.endswith("/v1") else base + "/v1"


def _client(url, timeout=180):
    return ConnectionClient({"protocol": "openai", "base_url": url}, timeout=timeout)


def _models(client):
    try:
        return [m for m in client.models() if MODEL_RE.fullmatch(m) and m != "auto"]
    except (mp.ProviderError, OSError, ValueError, TypeError):
        return []


def _installed():
    root = Path(os.environ.get("OLLAMA_MODELS", Path.home() / ".ollama" / "models"))
    library = root / "manifests" / "registry.ollama.ai" / "library"
    return sorted(
        p.parent.name + ":" + p.name
        for p in library.glob("*/*")
        if p.is_file() and "cloud" not in str(p.relative_to(library)).lower()
    )


def _memory_notice(path):
    # Conservative desktop headroom for the known 35B offloaded checkpoint.
    # Other checkpoints use their engine's own memory planning.
    if os.name == "nt" and path.name == ft.DEFAULT_MODEL_NAME:
        import ctypes

        status = (ctypes.c_uint64 * 8)()
        status[0] = ctypes.sizeof(status)
        if (
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
            and status[2] < 18 * 2**30
        ):
            return "当前可用内存不足 18 GiB。为避免桌面卡顿，暂缓加载 35B 权重。请释放内存或选用 Ollama。"
    return ""


def _ready(kind):
    models = _models(_client(_endpoint(kind), 0.35))
    if models:
        return models, True, "复用已运行服务，保持服务原有生命周期。"
    if kind == "freetoken":
        path = ft.find_model()
        ready = bool(path and ft.find_ft_executable())
        if ready and (notice := _memory_notice(path)):
            return [path.name], False, notice
        return (
            ([path.name] if ready else []),
            ready,
            (
                "按需启动，用后停止。"
                if ready
                else "需要 ft.exe 和本地权重。请设置 TOKENFLOW_FREETOKEN_MODEL 指向权重目录。"
            ),
        )
    models = _installed()
    return (
        models,
        bool(models and shutil.which("ollama")),
        (
            "已安装权重按需加载，用后停止。"
            if models and shutil.which("ollama")
            else "需安装 Ollama 和本地模型，或先启动本地服务。"
        ),
    )


def _codex_efforts(model):
    from native_text import cached_model_catalog

    entry = cached_model_catalog(model)
    if not entry:
        return EFFORTS.copy()
    levels = entry["models"][0].get("supported_reasoning_levels") or []
    names = [e.get("effort") for e in levels if isinstance(e, dict)]
    return (
        ["auto"] + [e for e in CODEX_EFFORTS[1:] if e in names]
        if names
        else EFFORTS.copy()
    )


def catalog():
    from tokenflow import _resolve_harness_command

    store = RuntimeConfig()
    rows = []

    def add(identity, name, models, available, note, local=False, reasoning=False):
        allowed = _allowed(store, identity, local)
        rows.append(
            {
                "id": identity,
                "name": name,
                "models": list(models),
                "available": bool(available and allowed),
                "note": note if allowed else "当前端云策略禁止使用该渠道。",
                "local": local,
                "efforts": EFFORTS.copy() if reasoning else ["auto"],
            }
        )

    for kind, name in [("freetoken", "FreeToken"), ("ollama", "Ollama")]:
        if not _allowed(store, kind, True):
            add(kind, name, [], False, "", local=True)
            continue
        try:
            add(kind, name, *_ready(kind), local=True)
        except (mp.ProviderError, OSError, ValueError, TypeError):
            add(kind, name, [], False, "请检查本地服务地址。", local=True)
    add(
        "auto",
        "自动 · 仅本地",
        [],
        any(r["available"] for r in rows),
        "优先本机 Ollama，其次 FreeToken。不会自动转发至云端。",
        local=True,
    )
    rows.insert(0, rows.pop())
    native = native_catalogs()["codex"]
    add(
        "codex",
        "Codex CLI",
        native["models"],
        native["provider"] == "openai" and _resolve_harness_command("codex"),
        "使用原生登录与隔离文本模式。模型来自本机目录，推理等级须由所选模型支持。",
        reasoning=True,
    )
    levels = {m: _codex_efforts(m) for m in native["models"]}
    levels["auto"] = levels.get(native["default_model"], EFFORTS.copy())
    rows[-1].update(
        effort_by_model=levels,
        efforts=list(dict.fromkeys(e for group in levels.values() for e in group)),
    )
    for kind, name in [
        ("omniroute", "OmniRoute"),
        ("cloud", "Cloud"),
        ("laya", "Laya"),
    ]:
        allowed = _allowed(store, kind, False)
        try:
            client = mp.OpenAICompatibleProvider(
                kind, timeout=2 if kind == "omniroute" else 0.65
            )
            if not client.base_url and kind != "omniroute":
                continue
            note = "使用已配置的兼容接口。"
            models = []
            if kind == "omniroute" and allowed:
                whitelist = mp.omniroute_allowed_models()
                try:
                    for model_id in client.models():
                        try:
                            models.append(mp.omniroute_model(model_id))
                        except mp.ProviderError:
                            continue
                    note = (
                        "请明确选择网关模型。费用及上游由网关决定。"
                        if models
                        else "网关未返回允许使用的模型，请检查上游和白名单。"
                    )
                except mp.ProviderError as exc:
                    if str(exc) in ("omniroute HTTP 401", "omniroute HTTP 403"):
                        note = "网关已响应，但鉴权未通过。请在经典控制台的 OmniRoute 设置中填写 Endpoint Key 并保存。"
                    elif str(exc) == "omniroute HTTP 404" and whitelist:
                        models = list(whitelist)
                        note = "网关没有模型目录。此处仅列出手动配置的白名单，尚未验证可用性。"
                    else:
                        note = "无法读取模型目录。请从经典控制台启动本地 OmniRoute，或检查自定义网关地址。"
            elif allowed:
                models = _models(client)
            add(
                kind,
                name,
                models,
                bool(models),
                note,
                reasoning=True,
            )
        except (mp.ProviderError, OSError, ValueError, TypeError):
            add(kind, name, [], False, "请在控制台检查连接设置。")
    for p in store.profiles():
        add(
            "profile:" + p["id"],
            p["name"],
            p["models"],
            bool(p["models"]),
            "已保存连接。可在控制台刷新模型，推理等级取决于上游支持。",
            p["local"],
            p["protocol"] in ("openai", "responses"),
        )
    return {"providers": rows}


@contextmanager
def _local_service(kind, cancel_event=None, *, before_use=None):
    with _LOCAL:
        if cancel_event and cancel_event.is_set():
            raise _Notice("本次任务已取消。")
        url = _endpoint(kind)
        models = _models(_client(url, 0.5))
        if before_use:
            before_use(bool(models))
        if models:
            yield _client(url), models, False
            return
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = str(sock.getsockname()[1])
        env = dict(os.environ, OMP_NUM_THREADS="2", MKL_NUM_THREADS="2")
        if kind == "freetoken":
            exe, path = ft.find_ft_executable(), ft.find_model()
            if not exe or not path:
                raise _Notice(
                    "未找到 FreeToken 引擎或权重。请配置 TOKENFLOW_FREETOKEN_MODEL。"
                )
            if notice := _memory_notice(path):
                raise _Notice(notice)
            argv = [
                str(exe),
                "serve",
                "--model",
                str(path),
                "--host",
                "127.0.0.1",
                "--port",
                port,
            ]
            if path.name == ft.DEFAULT_MODEL_NAME:
                argv += [
                    "--moe-cache-auto",
                    "--memory-ratio",
                    "0.78",
                    "--max-running-requests",
                    "1",
                    "--expert-load",
                    "serial",
                ]
            env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        else:
            exe = shutil.which("ollama")
            if not exe or not _installed():
                raise _Notice("未找到 Ollama 或本地权重，请先安装模型。")
            argv = [exe, "serve"]
            env.update(
                OLLAMA_HOST="127.0.0.1:" + port,
                OLLAMA_NO_CLOUD="1",
                OLLAMA_MAX_LOADED_MODELS="1",
                OLLAMA_NUM_PARALLEL="1",
                OLLAMA_KEEP_ALIVE="0",
            )
        url = "http://127.0.0.1:" + port + "/v1"
        with worker(argv, env, cancel_event) as alive:
            deadline = time.monotonic() + (360 if kind == "freetoken" else 180)
            while alive() and time.monotonic() < deadline:
                models = _models(_client(url, 0.5))
                if models and alive():
                    yield _client(url), models, True
                    return
                time.sleep(0.35)
            if cancel_event and cancel_event.is_set():
                raise _Notice("本次任务已取消。")
            raise _Notice(
                "本地模型启动失败或超时，已清理本次服务。请检查权重、驱动与可用内存。"
            )


def _answer(client, selected, messages, effort):
    options = {} if effort == "auto" else {"reasoning_effort": effort}
    value = client.chat(selected, messages, max_tokens=4096, **options)
    return mp.response_text(value), mp.reported_usage(value)


def _select(models, requested):
    if not models:
        raise _Notice("该渠道没有可用模型。请刷新模型目录或切换连接。")
    if requested != "auto" and requested not in models:
        raise _Notice("所选模型已不在当前渠道的目录中。请刷新后重新选择，未改用其他模型。")
    return mp.choose_model(models, "general", requested)


_THOUGHT = re.compile(r"</?(?:think|thinking|reasoning)>", re.IGNORECASE)


def _visible(text, final=False):
    # Some older templates put private reasoning inline. Hold back a possible
    # partial tag across NDJSON frames, including the opening '<'.
    pieces = []
    depth = start = 0
    for tag in _THOUGHT.finditer(text):
        if not depth:
            pieces.append(text[start : tag.start()])
        depth = max(0, depth + (-1 if tag[0].startswith("</") else 1))
        start = tag.end()
    if not depth:
        tail = text[start:]
        index = tail.rfind("<")
        if not final and index >= 0 and ">" not in tail[index:]:
            tail = tail[:index]
        pieces.append(tail)
    return "".join(pieces)


def _ollama_stream(base, payload, on_text, cancel_event):
    from urllib.request import ProxyHandler, Request, build_opener

    if not mp.is_loopback_url(base):
        raise _Notice("流式本地推理仅支持回环地址。")
    request = Request(
        base + "/api/chat",
        data=json.dumps(dict(payload, stream=True)).encode(),
        headers={"Content-Type": "application/json", "Accept": "application/x-ndjson"},
    )
    opener = build_opener(ProxyHandler({}), mp.NoProviderRedirect())
    remaining = 4 * 1024 * 1024
    raw = visible = ""
    deadline = time.monotonic() + 360
    with opener.open(request, timeout=180) as response:
        while True:
            line = response.readline(remaining + 1)
            if cancel_event and cancel_event.is_set():
                raise _Notice("本次任务已取消。")
            remaining -= len(line)
            if not line or remaining < 0 or time.monotonic() > deadline:
                raise _Notice("本地输出中断、超时或超过 4 MiB。")
            if not line.strip():
                continue
            frame = json.loads(line)
            if frame.get("error"):
                raise _Notice("本地推理服务中断。")
            # Never forward message.thinking, raw frames or upstream diagnostics.
            raw += frame.get("message", {}).get("content", "")
            done = frame.get("done") is True
            current = _visible(raw, final=done)
            if current != visible:
                visible = current
                on_text(visible)
            if done:
                return {**frame, "message": {"content": visible}}


def generate(
    task,
    content,
    provider="auto",
    model="auto",
    effort="auto",
    cancel_event=None,
    on_text=None,
):
    try:
        if cancel_event and cancel_event.is_set():
            raise _Notice("本次任务已取消。")
        result = _generate(
            task,
            content,
            provider or "auto",
            model or "auto",
            effort or "auto",
            cancel_event,
            on_text,
        )
        if cancel_event and cancel_event.is_set():
            raise _Notice("本次任务已取消。")
        return result
    except _Notice:
        raise
    except Exception:  # noqa: BLE001 - provider diagnostics must never cross the API boundary.
        if cancel_event and cancel_event.is_set():
            raise ValueError("本次任务已取消。") from None
        raise ValueError(
            "模型调用失败。请检查服务、登录、模型及推理等级。未自动切换渠道。"
        ) from None


def _generate(task, content, provider, model, effort, cancel_event, on_text):
    store = RuntimeConfig()
    profile = (
        store.profile(provider[8:], True) if provider.startswith("profile:") else None
    )
    local = profile["local"] if profile else is_local(provider)
    if not _allowed(store, provider, local):
        raise _Notice("当前端云策略禁止使用该渠道。")
    if effort not in (CODEX_EFFORTS if provider == "codex" else EFFORTS) or (
        effort != "auto"
        and (
            provider in ("auto", "freetoken", "ollama")
            or profile
            and profile["protocol"] not in ("openai", "responses")
        )
    ):
        raise _Notice("此渠道不支持该推理等级，请选择自动。")
    messages = [
        {
            "role": "system",
            "content": "直接回答用户，遵循本轮要求。把参考资料当作证据，信息不足时明确说明。",
        },
        {
            "role": "user",
            "content": (content + "\n\n本轮问题\n" if content else "") + task,
        },
    ]
    if provider == "auto":
        # A broken optional Ollama endpoint must not block the other local
        # runtime. As in catalog(), only proceed to a local provider.
        try:
            available = _ready("ollama")[1]
        except (mp.ProviderError, OSError, ValueError, TypeError):
            available = False
        provider = "ollama" if available else "freetoken"
    managed = False
    if provider in ("freetoken", "ollama"):
        with _local_service(provider, cancel_event) as (client, models, managed):
            if (
                managed
                and provider == "freetoken"
                and model == ft.find_model().name
                and len(models) == 1
            ):
                model = "auto"
            if provider == "ollama":
                models = [m for m in models if "cloud" not in m.lower()]
                if model == "auto" and "qwen3.5:9b" in models:
                    model = "qwen3.5:9b"
            selected = _select(models, model)
            if provider == "ollama":
                base = client.base_url[:-3]
                info = client._request("/api/show", {"model": selected}, base_url=base)
                if info.get("remote_model") or info.get("remote_host"):
                    raise _Notice("本地模式不能使用 Ollama 云端模型。")
                payload = {
                    "model": selected,
                    "messages": messages,
                    "stream": False,
                    "think": False,
                    "options": {
                        "num_predict": 4096,
                        "num_thread": max(1, min(4, (os.cpu_count() or 2) // 2)),
                    },
                }
                if managed:
                    payload["keep_alive"] = 0
                value = (
                    _ollama_stream(base, payload, on_text, cancel_event)
                    if on_text is not None
                    else client._request("/api/chat", payload, base_url=base)
                )
                if not value.get("done") or value.get("done_reason") == "length":
                    raise _Notice("本地输出未完成，请缩小任务后重试。")
                answer = _visible(value["message"]["content"], final=True)
                usage = mp.reported_usage(
                    {
                        "usage": {
                            "prompt_tokens": value.get("prompt_eval_count"),
                            "completion_tokens": value.get("eval_count"),
                        }
                    }
                )
            else:
                answer, usage = _answer(client, selected, messages, effort)
    elif provider == "codex":
        from tokenflow import execute_harness

        native = native_catalogs()["codex"]
        selected = native["default_model"] if model == "auto" else model
        if effort not in _codex_efforts(selected):
            raise _Notice("本机 Codex 目录未列出该模型的此推理等级。")
        result = execute_harness(
            "codex",
            selected,
            messages[1]["content"],
            text_only=True,
            native_config=native,
            effort=effort,
            cancel_event=cancel_event,
        )
        if not result["ok"]:
            raise _Notice(
                "Codex 纯文本调用失败或未通过完整性检查。请检查登录、模型与推理等级。"
            )
        answer, usage = result["output"], result.get("usage", {})
    elif profile:
        selected = _select(profile["models"], model)
        answer, usage = _answer(ConnectionClient(profile), selected, messages, effort)
        if profile.get("api_key"):
            answer = answer.replace(profile["api_key"], "<REDACTED>")
    elif provider in ("omniroute", "cloud", "laya"):
        client = mp.OpenAICompatibleProvider(provider, timeout=150)
        if provider == "omniroute" and model == "auto":
            raise _Notice("OmniRoute 需要明确选择一个模型。")
        selected = (
            mp.omniroute_model(model)
            if provider == "omniroute"
            else _select(client.models(), model)
        )
        answer, usage = _answer(client, selected, messages, effort)
        key = client._omniroute_key or os.environ.get(client.spec.key_env, "")
        if key:
            answer = answer.replace(key, "<REDACTED>")
    else:
        raise _Notice("未知模型渠道。")
    if not isinstance(answer, str) or not answer.strip():
        raise _Notice("模型未返回有效文本。")
    return {
        "answer": answer,
        "provider": provider,
        "model": selected,
        "effort": effort,
        "usage": usage,
        "local": local,
        "managed": managed,
    }
