"""Native Windows tray and RegisterHotKey loop. Imported only after opt-in."""

import ctypes as c
import sys
import tempfile
import threading
import time
from ctypes import wintypes as w
from pathlib import Path

_proc = c.WINFUNCTYPE(w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM)


class _WindowClass(c.Structure):
    _fields_ = [
        ("style", w.UINT),
        ("proc", _proc),
        ("extra", c.c_int),
        ("window_extra", c.c_int),
        ("instance", w.HINSTANCE),
        ("icon", w.HICON),
        ("cursor", w.HANDLE),
        ("background", w.HBRUSH),
        ("menu", w.LPCWSTR),
        ("name", w.LPCWSTR),
    ]


class _TrayIcon(c.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("window", w.HWND),
        ("id", w.UINT),
        ("flags", w.UINT),
        ("callback", w.UINT),
        ("icon", w.HICON),
        ("tip", w.WCHAR * 128),
        ("state", w.DWORD),
        ("mask", w.DWORD),
        ("info", w.WCHAR * 256),
        ("version", w.UINT),
        ("title", w.WCHAR * 64),
        ("info_flags", w.DWORD),
        ("guid", w.BYTE * 16),
        ("balloon_icon", w.HICON),
    ]


_user32 = c.WinDLL("user32")


def _bind(name, result, *args, lib=_user32):
    func = getattr(lib, name)
    func.argtypes, func.restype = args, result
    return func


# Declare handles and message parameters explicitly to avoid truncating them on x64.
_instance = _bind("GetModuleHandleW", w.HINSTANCE, w.LPCWSTR, lib=c.WinDLL("kernel32"))
_register = _bind("RegisterClassW", w.ATOM, c.POINTER(_WindowClass))
_unregister = _bind("UnregisterClassW", w.BOOL, w.LPCWSTR, w.HINSTANCE)
_create = _bind(
    "CreateWindowExW",
    w.HWND,
    w.DWORD,
    w.LPCWSTR,
    w.LPCWSTR,
    w.DWORD,
    c.c_int,
    c.c_int,
    c.c_int,
    c.c_int,
    w.HWND,
    w.HMENU,
    w.HINSTANCE,
    w.LPVOID,
)
_destroy = _bind("DestroyWindow", w.BOOL, w.HWND)
_default = _bind("DefWindowProcW", w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_read = _bind("GetMessageW", c.c_int, c.POINTER(w.MSG), w.HWND, w.UINT, w.UINT)
_dispatch = _bind("DispatchMessageW", w.LPARAM, c.POINTER(w.MSG))
_post = _bind("PostMessageW", w.BOOL, w.HWND, w.UINT, w.WPARAM, w.LPARAM)
_taskbar = _bind("RegisterWindowMessageW", w.UINT, w.LPCWSTR)("TaskbarCreated")
_hotkey = _bind("RegisterHotKey", w.BOOL, w.HWND, c.c_int, w.UINT, w.UINT)
_release_key = _bind("UnregisterHotKey", w.BOOL, w.HWND, c.c_int)
_load_icon = _bind("LoadImageW", w.HICON, w.HINSTANCE, w.LPVOID, w.UINT, c.c_int, c.c_int, w.UINT)
_free_icon = _bind("DestroyIcon", w.BOOL, w.HICON)
_notify = _bind("Shell_NotifyIconW", w.BOOL, w.DWORD, c.POINTER(_TrayIcon), lib=c.WinDLL("shell32"))
_new_menu = _bind("CreatePopupMenu", w.HMENU)
_append = _bind("AppendMenuW", w.BOOL, w.HMENU, w.UINT, w.WPARAM, w.LPCWSTR)
_track = _bind("TrackPopupMenu", w.UINT, w.HMENU, w.UINT, c.c_int, c.c_int, c.c_int, w.HWND, w.LPVOID)
_position = _bind("GetCursorPos", w.BOOL, c.POINTER(w.POINT))
_foreground = _bind("SetForegroundWindow", w.BOOL, w.HWND)
_free_menu = _bind("DestroyMenu", w.BOOL, w.HMENU)

_TRAY, _HOTKEY, _CLOSE, _CANCEL_MENU = 0x8001, 0x0312, 0x0010, 0x001F
_NIM_ADD, _NIM_DELETE, _NIM_SETVERSION = 0, 2, 4


def _icon():
    if getattr(sys, "frozen", False):
        # The first PyInstaller group icon is resource 1.
        return _load_icon(_instance(None), 1, 1, 32, 32, 0)
    from desktop_icon import write_icon

    with tempfile.TemporaryDirectory(prefix="tokenflow-icon-") as directory:
        path = Path(directory) / "TokenFlow.ico"
        write_icon(path)
        return _load_icon(None, c.c_wchar_p(str(path)), 1, 32, 32, 0x10)  # LR_LOADFROMFILE


def _menu(hwnd):
    menu, confirm = _new_menu(), _new_menu()
    try:
        if not menu or not confirm:
            return 0
        _append(menu, 0, 1, "快速提问")
        _append(menu, 0, 2, "打开工作区")
        _append(menu, 0x800, 0, None)  # MF_SEPARATOR
        _append(confirm, 0, 3, "确认退出并中断运行中的任务")
        if _append(menu, 0x10, confirm, "退出 TokenFlow"):  # MF_POPUP
            confirm = None  # The parent menu now owns the submenu.
        point = w.POINT()
        _position(c.byref(point))
        _foreground(hwnd)
        choice = _track(menu, 0x102, point.x, point.y, 0, hwnd, None)  # return command ID
        _post(hwnd, 0, 0, 0)
        return choice
    finally:
        if menu:
            _free_menu(menu)
        if confirm:
            _free_menu(confirm)


def message_loop(worker):
    tray = _TrayIcon(
        size=c.sizeof(_TrayIcon), id=1, flags=0x87, callback=_TRAY, tip="TokenFlow · 快速提问", version=4
    )
    modern = False
    last_select = 0.0

    def add_tray():
        nonlocal modern
        worker.tray_active = bool(_notify(_NIM_ADD, c.byref(tray)))
        modern = worker.tray_active and _notify(_NIM_SETVERSION, c.byref(tray))

    @_proc
    def handler(hwnd, message, wp, lp):
        nonlocal last_select
        if message == _CLOSE:
            worker.closing.set()
        elif message == _taskbar and _taskbar and tray.icon:
            add_tray()  # Explorer restarted.
        elif message == _HOTKEY and wp == 1 and worker.hotkey_active:
            worker.open()
        elif message == _TRAY and worker.tray_active:
            event = lp & 0xFFFF
            # Version 4 delivers keyboard activation and context menu events.
            if event in (0x400, 0x401, 0x202):
                now = time.monotonic()
                if now - last_select > 0.35:  # Deduplicate mouse-up and NIN_SELECT.
                    last_select = now
                    worker.open()
            elif event == (0x7B if modern else 0x205):
                choice = _menu(hwnd)
                if choice in (1, 2):
                    worker.open(quick=choice == 1)
                elif choice == 3 and not worker.closing.is_set():
                    threading.Thread(target=worker.shutdown, daemon=True).start()
        else:
            return _default(hwnd, message, wp, lp)
        return 0

    name = f"TokenFlow-{id(worker)}"
    wc = _WindowClass(proc=handler, instance=_instance(None), name=name)
    if not _register(c.byref(wc)):
        raise OSError("RegisterClassW")
    hwnd = None
    try:
        hwnd = _create(0, name, "TokenFlow", 0, 0, 0, 0, 0, None, None, wc.instance, None)
        if not hwnd:
            raise OSError("CreateWindowExW")

        def wake():
            _post(hwnd, _CANCEL_MENU, 0, 0)
            _post(hwnd, _CLOSE, 0, 0)

        worker.wake = wake
        if worker.key:
            # MOD_NOREPEAT | MOD_CONTROL | MOD_ALT
            worker.hotkey_active = bool(_hotkey(hwnd, 1, 0x4003, worker.key))
        if worker.tray:
            tray.window = hwnd
            try:
                tray.icon = _icon()
            except (ImportError, OSError, ValueError):
                pass
            if tray.icon:
                add_tray()
        worker.ready.set()
        msg = w.MSG()
        while not worker.closing.is_set() and (worker.hotkey_active or tray.icon):
            if _read(c.byref(msg), None, 0, 0) <= 0:
                break
            _dispatch(c.byref(msg))
    finally:
        worker.wake = None
        if worker.hotkey_active:
            _release_key(hwnd, 1)
        if worker.tray_active:
            _notify(_NIM_DELETE, c.byref(tray))
        if tray.icon:
            _free_icon(tray.icon)
        if hwnd:
            _destroy(hwnd)
        _unregister(name, wc.instance)
