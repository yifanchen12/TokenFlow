"""Opt-in Windows desktop entry points for the loopback workspace."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import webbrowser
from contextlib import contextmanager

_KEYS = {"Ctrl+Alt+Space": 0x20, "Ctrl+Alt+T": ord("T"), "Ctrl+Alt+Q": ord("Q")}
_DEFAULTS = {"tray": False, "hotkey": ""}
_guard = threading.Lock()
_active = None


def _preferences(data):
    tray, key = data.get("tray"), data.get("hotkey")
    if type(tray) is not bool or not isinstance(key, str) or (key and key not in _KEYS):
        raise ValueError("请从列表选择快捷键和托盘设置")
    return {"tray": tray, "hotkey": key}


class _Worker:
    """One message loop per active configuration. No polling or keyboard hooks."""

    def __init__(self, server, prefs):
        self.url = f"http://127.0.0.1:{server.server_port}/"
        self.shutdown = server.shutdown
        self.tray = prefs["tray"]
        self.key = _KEYS.get(prefs["hotkey"])
        self.tray_active = self.hotkey_active = False
        self.notice = ""
        self.ready = threading.Event()
        self.closing = threading.Event()
        self.wake = None
        self.thread = threading.Thread(target=self.run, daemon=True, name="TokenFlow desktop")

    def open(self, quick=True):
        if not self.closing.is_set():
            try:
                opened = webbrowser.open_new_tab(self.url + ("#quick" if quick else ""))
            except (OSError, ValueError, webbrowser.Error):
                opened = False
            self.notice = "" if opened else "无法打开默认浏览器，请检查 Windows 默认应用设置。"

    def run(self):
        try:
            from desktop_win32 import message_loop

            message_loop(self)
        except Exception:  # noqa: BLE001 - lack of a Windows shell must never disable the HTTP service
            self.notice = "Windows 桌面组件不可用，仍可通过浏览器使用。"
        finally:
            self.tray_active = self.hotkey_active = False
            self.ready.set()

    def close(self):
        self.closing.set()
        wake = self.wake
        if wake:
            wake()
        self.thread.join(timeout=2)
        return not self.thread.is_alive()


class _Desktop:
    def __init__(self, server, store):
        self.server, self.store = server, store
        self.prefs = _DEFAULTS
        self.worker = None
        self.notice = ""
        if store.path.exists():
            try:
                with store.connect() as db:
                    row = db.execute("SELECT data FROM settings WHERE id='desktop:v1'").fetchone()
                if row:
                    self.apply(_preferences(json.loads(row[0])))
            except (sqlite3.Error, OSError, ValueError, TypeError, AttributeError, RecursionError):
                self.notice = "无法读取桌面设置，本次未启用。"

    def apply(self, prefs):
        self.prefs = prefs
        self.notice = ""
        if self.worker and not self.worker.close():
            self.notice = "请关闭托盘菜单，再次保存以应用设置。"
            return
        self.worker = None
        if prefs["tray"] or prefs["hotkey"]:
            worker = _Worker(self.server, prefs)
            try:
                worker.thread.start()
            except RuntimeError:
                self.notice = "系统暂时无法启动桌面服务。"
                return
            self.worker = worker
            if not worker.ready.wait(timeout=3):
                worker.close()
                self.notice = "启动桌面服务超时，请重试。"

    def save(self, data):
        prefs = _preferences(data)
        with self.store.connect() as db:
            db.execute("INSERT OR REPLACE INTO settings VALUES('desktop:v1', ?)", (json.dumps(prefs),))
        self.apply(prefs)


@contextmanager
def desktop_service(server, store):
    global _active
    if os.name != "nt" or server.server_address[0] != "127.0.0.1":
        yield
        return
    with _guard:
        _active = _Desktop(server, store)
    try:
        yield
    finally:
        with _guard:
            worker = _active.worker
            _active = None
            if worker:
                worker.close()


def settings_api(action, data):
    with _guard:
        if not _active:
            if action == "desktop_save":
                raise ValueError("仅支持 Windows 本机服务")
            return dict(
                _DEFAULTS,
                available=False,
                choices=[],
                tray_active=False,
                hotkey_active=False,
                notice="托盘和全局快捷键仅支持 Windows 本机服务。",
            )
        if action == "desktop_save":
            _active.save(data)
        worker = _active.worker
        notice = _active.notice or (worker.notice if worker else "")
        if worker and not notice:
            reasons = []
            if worker.key and not worker.hotkey_active:
                reasons.append("快捷键被占用或无法注册，请更换组合。")
            if worker.tray and not worker.tray_active:
                reasons.append("托盘图标暂不可用，请检查 Windows 通知区域后重试。")
            notice = "".join(reasons)
        return dict(
            _active.prefs,
            available=True,
            choices=list(_KEYS),
            notice=notice,
            tray_active=bool(worker and worker.tray_active),
            hotkey_active=bool(worker and worker.hotkey_active),
        )
