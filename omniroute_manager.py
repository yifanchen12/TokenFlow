"""User-triggered OmniRoute setup and local lifecycle; never persists Endpoint Keys."""

from __future__ import annotations

import atexit
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import ExitStack
from pathlib import Path
from typing import Any
from urllib.error import URLError
from urllib.request import ProxyHandler, build_opener

from model_providers import (
    NoProviderRedirect,
    ProviderError,
    omniroute_allowed_models,
    omniroute_config,
    omniroute_key,
)
from studio_worker import worker

LOCAL_URL = "http://127.0.0.1:20128/v1"
UPSTREAM_URL = "https://github.com/diegosouzapw/OmniRoute"


# OmniRoute 3.8.50 embeds a Next standalone config that eagerly imports
# thousands of routes before answering HTTP. Change only that one setting,
# only in the child process, and only for the exact installed server module.
_LAZY = r"""
const {registerHooks} = require("node:module");
const {pathToFileURL} = require("node:url");
const target = pathToFileURL(process.env.TOKENFLOW_OMNI_SERVER).href;
if (registerHooks) registerHooks({load(url, context, next) {
  const result = next(url, context);
  if (url !== target || result.source == null) return result;
  const source = result.source.toString();
  const flag = '"preloadEntriesOnStart":true';
  if (source.split(flag).length !== 2) return result;
  return {...result, source:source.replace(flag, '"preloadEntriesOnStart":false')};
}});
"""
_lock = threading.RLock()
_owned = ExitStack()
_alive = None
_cancel = threading.Event()


def _health() -> bool:
    opener = build_opener(ProxyHandler({}), NoProviderRedirect())
    for path in ("/api/monitoring/health", "/api/health"):
        try:
            with opener.open("http://127.0.0.1:20128" + path, timeout=1.5) as response:
                return response.status == 200 and isinstance(
                    json.loads(response.read(65536)), dict
                )
        except URLError as exc:
            if getattr(exc, "code", None) != 404:
                return False
        except (OSError, ValueError):
            return False
    return False


def _occupied():
    with socket.socket() as probe:
        try:
            probe.bind(("127.0.0.1", 20128))
        except OSError:
            return True
    return False


def _command(executable, env, stack):
    root = Path(executable).resolve().parent
    package = root / "node_modules" / "omniroute"
    cli = package / "bin" / "omniroute.mjs"
    server = package / "dist" / "server.js"
    args = ["serve", "--port", "20128", "--no-open", "--no-tray"]
    if not cli.is_file():
        if os.name == "nt" and Path(executable).suffix.lower() in (
            ".cmd",
            ".bat",
        ):
            raise RuntimeError(
                "未找到 npm 安装的 OmniRoute 入口，请在外部启动自定义安装。"
            )
        return [executable, *args]
    node = shutil.which("node")
    if not node:
        raise RuntimeError("未检测到 Node.js。")
    if os.name == "nt" and server.is_file():
        directory = stack.enter_context(
            tempfile.TemporaryDirectory(prefix="tokenflow-omni-")
        )
        preload = Path(directory) / "lazy.cjs"
        preload.write_text(_LAZY, encoding="utf-8")
        env["TOKENFLOW_OMNI_SERVER"] = str(server)
        env["NODE_OPTIONS"] = (
            env.get("NODE_OPTIONS", "") + ' --require="' + preload.as_posix() + '"'
        ).strip()
    return [node, str(cli), *args]


def _managed():
    with _lock:
        return bool(_alive and _alive())


def stop():
    global _alive
    _cancel.set()
    with _lock:
        owned = _alive is not None
        _alive = None
        _owned.close()
        return {"ok": True, "action": "stopped" if owned else "not_owned"}


atexit.register(stop)


def status() -> dict[str, Any]:
    try:
        url, key = omniroute_config()
        allowed = list(omniroute_allowed_models())
        error = None
    except (ProviderError, ValueError) as exc:
        url, key, error = None, omniroute_key(), str(exc)
        allowed = []
    return {
        "installed": shutil.which("omniroute") is not None,
        "npm_available": shutil.which("npm") is not None,
        "running": _health(),
        "managed": _managed(),
        "url": url,
        "key_configured": bool(key),
        "allowed_models": allowed,
        "local_start_available": url == LOCAL_URL,
        "install_guide": UPSTREAM_URL,
        **({"error": error} if error else {}),
    }


def install() -> dict[str, Any]:
    if shutil.which("omniroute"):
        return {"ok": True, "action": "already_installed"}
    if sys.platform != "win32":
        raise RuntimeError("自动安装目前仅支持 Windows；请打开 OmniRoute 官方安装说明")
    npm = shutil.which("npm")
    if not npm:
        raise RuntimeError("未找到 npm；请先按官方说明安装兼容的 Node.js")
    command = [
        os.environ.get("ComSpec", "cmd.exe"),
        "/d",
        "/s",
        "/k",
        f'""{npm}" install -g omniroute"',
    ]
    subprocess.Popen(
        command,
        cwd=str(Path.home()),
        shell=False,
        creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
    )
    return {"ok": True, "action": "installer_launched"}


def start() -> dict[str, Any]:
    if omniroute_config()[0] != LOCAL_URL:
        raise RuntimeError("页面启动仅支持默认本机地址；自定义网关请自行启动")
    global _alive
    with _lock:
        if _health():
            return {"ok": True, "action": "already_running", "managed": _managed()}
        if _managed() or _occupied():
            raise RuntimeError(
                "20128 端口已有服务但健康检查未通过。未重复启动或关闭其他进程。"
            )
        executable = shutil.which("omniroute")
        if not executable:
            raise RuntimeError("未检测到 OmniRoute，请先安装")
        _owned.close()
        _alive = None
        _cancel.clear()
        environment = os.environ.copy()
        environment.pop("TOKENFLOW_OMNIROUTE_API_KEY", None)
        environment.update(
            OMNIROUTE_SERVER_HOST="127.0.0.1", API_PORT="20128", DASHBOARD_PORT="20128"
        )
        try:
            command = _command(executable, environment, _owned)
            alive = _owned.enter_context(worker(command, environment))
            deadline = time.monotonic() + 90
            while alive() and not _cancel.is_set() and time.monotonic() < deadline:
                if _health() and alive():
                    _alive = alive
                    return {"ok": True, "action": "server_started", "managed": True}
                _cancel.wait(0.4)
            raise RuntimeError(
                "OmniRoute 启动未通过健康检查，已释放本次进程。请检查 Node.js 与本机网关安装。"
            )
        except OSError:
            raise RuntimeError(
                "无法启动本机网关，请检查 Node.js 与 OmniRoute 安装。"
            ) from None
        finally:
            if _alive is None:
                _owned.close()


def self_check() -> None:
    from unittest.mock import patch

    with (
        patch(
            "omniroute_manager.shutil.which",
            side_effect=lambda name: "C:/node/" + name + ".cmd",
        ),
        patch(
            "omniroute_manager.omniroute_config",
            return_value=(LOCAL_URL, "test-secret"),
        ),
        patch("omniroute_manager._health", return_value=False),
        patch("omniroute_manager.subprocess.Popen") as launch,
    ):
        assert status()["installed"] and status()["npm_available"]
        assert "key" not in install()
        launch.assert_not_called()  # installed binaries are never reinstalled
    with (
        patch("omniroute_manager.sys.platform", "win32"),
        patch(
            "omniroute_manager.shutil.which",
            side_effect=lambda name: None if name == "omniroute" else "C:/node/npm.cmd",
        ),
        patch("omniroute_manager.subprocess.Popen") as launch,
    ):
        assert install()["action"] == "installer_launched"
        assert "omniroute" in launch.call_args.args[0][-1]
    with patch("omniroute_manager.shutil.which", return_value=None):
        try:
            install()
        except RuntimeError:
            pass
        else:
            raise AssertionError("missing npm must fail")
