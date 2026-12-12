"""Loopback project API. Never return tracebacks or raw provider responses."""

import json


def dispatch(action, data):
    if action in ("desktop_settings", "desktop_save"):
        from desktop_shell import settings_api

        return settings_api(action, data)
    if action == "routing_feedback":
        from routing_policy import feedback_api

        return feedback_api(data)
    if action == "efficiency":
        from routing_policy import efficiency

        return efficiency()
    if action in ("routing_settings", "routing_save", "routing_refresh", "routing_reset"):
        from routing_policy import settings_api
        return settings_api(action, data)
    if action == "progress":
        from studio_chat import progress

        return progress(data.get("request_id"))
    if action == "cancel":
        from studio_chat import cancel

        return cancel(data.get("request_id"))
    if action == "catalog":
        from studio_models import catalog

        return catalog()
    if action in ("observe", "act"):
        from studio_desktop import act, observe

        return observe() if action == "observe" else act(data)
    from studio_store import StudioStore

    store = StudioStore()
    if action == "clear_results":
        if not data.get("project") or data.get("confirm") is not True:
            raise ValueError("请先确认清除当前项目的复用记录")
        return store.clear_results(data["project"])
    if action in ("workflow_preview", "workflow_send"):
        from studio_workflow import dispatch as workflow

        return workflow(store, data, preview=action == "workflow_preview")
    if action in ("preview", "send"):
        if data.get("provider") in ("workflow", "smart") or data.get("smart") is True:
            raise ValueError("请通过自动分工预览后再运行")
        from runtime_config import RuntimeConfig
        from studio_chat import chat

        settings = RuntimeConfig().settings()
        limit = min(settings["max_task_tokens"], settings["context_window_tokens"])
        return chat(store, data, preview=action == "preview", limit=limit)
    return store.dispatch(action, data)


def handle(action, headers, stream):
    try:
        size = int(headers.get("Content-Length", 0))
        if not 0 < size <= 96 * 1024**2:
            return {"error": "请求为空或超过 96 MiB"}, 413
        data = json.loads(stream.read(size))
        if not isinstance(data, dict):
            raise TypeError
        return dispatch(action, data), 200
    except (
        TypeError,
        AttributeError,
        KeyError,
        IndexError,
        UnicodeError,
        json.JSONDecodeError,
    ):
        return {"error": "请求格式无效，请刷新后重试"}, 400
    except ValueError as exc:
        return {"error": str(exc)[:300] or "参数无效"}, 400
    except Exception:  # noqa: BLE001 - never expose raw library errors at the HTTP boundary
        return {"error": "操作失败，请检查本地依赖、文件和服务状态"}, 503
