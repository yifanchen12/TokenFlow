"""Exercise desktop lifecycle without claiming a real hotkey or displaying UI."""

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import desktop_shell as shell
from runtime_config import RuntimeConfig
from studio_api import dispatch


class DesktopTest(unittest.TestCase):
    def setUp(self):
        root = tempfile.TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.store = RuntimeConfig(Path(root.name) / "settings.db")
        self.server = SimpleNamespace(server_address=("127.0.0.1", 4321), server_port=4321, shutdown=Mock())

    def test_windows_command_discovery_never_launches_a_shell(self):
        import tokenflow

        root = self.store.path.parent
        first = root / "CLI tools"
        first.mkdir()
        (first / "codex.ps1").touch()
        (first / "codex.cmd").touch()
        (root / "codex.exe").touch()
        native = first / "node_modules/@openai/codex/node_modules/@openai/codex-win32-x64/vendor/x64/bin/codex.exe"
        native.parent.mkdir(parents=True)
        with (
            patch("os.get_exec_path", return_value=["", ".", f'"{first}"', str(root)]),
            patch("shutil.which", return_value="pwsh"),
            patch("subprocess.run", side_effect=AssertionError("unexpected shell lookup")),
        ):
            self.assertIsNone(tokenflow._windows_harness("claude"))
            self.assertEqual(tokenflow._windows_harness("codex")[-2:], ["-File", str(first / "codex.ps1")])
            native.touch()
            self.assertEqual(tokenflow._windows_harness("codex"), [str(native)])
            (first / "codex.exe").touch()
            self.assertEqual(tokenflow._windows_harness("codex"), [str(first / "codex.exe")])
            self.assertIsNone(tokenflow._resolve_harness_command("unknown"))

    def test_not_available_to_non_loopback_service(self):
        self.server.server_address = ("0.0.0.0", 4321)
        with shell.desktop_service(self.server, self.store):
            self.assertFalse(dispatch("desktop_settings", {})["available"])
            with self.assertRaises(ValueError):
                dispatch("desktop_save", {"tray": True, "hotkey": ""})
        self.assertFalse(self.store.path.exists())

    def test_settings_conflict_reload_and_release(self):
        workers = []

        def fake_loop(worker):
            workers.append(worker)
            worker.tray_active = worker.tray
            worker.hotkey_active = worker.key == ord("Q")
            worker.ready.set()
            worker.closing.wait(5)

        with (
            patch.object(shell, "os", SimpleNamespace(name="nt")),
            patch.object(shell._Worker, "run", fake_loop),
        ):
            with shell.desktop_service(self.server, self.store):
                state = dispatch("desktop_settings", {})
                self.assertTrue(state["available"])
                self.assertFalse(state["tray_active"] or state["hotkey_active"] or workers)
                self.assertFalse(self.store.path.exists())
                for args in ({"tray": 1, "hotkey": ""}, {"tray": False, "hotkey": "Ctrl+V"}, {}):
                    with self.assertRaises(ValueError):
                        dispatch("desktop_save", args)
                conflict = dispatch("desktop_save", {"tray": True, "hotkey": "Ctrl+Alt+T"})
                self.assertTrue(conflict["tray_active"])
                self.assertFalse(conflict["hotkey_active"])
                self.assertIn("占用", conflict["notice"])
                live = dispatch("desktop_save", {"tray": False, "hotkey": "Ctrl+Alt+Q"})
                self.assertFalse(workers[0].thread.is_alive())
                self.assertTrue(live["hotkey_active"])
                self.assertFalse(live["notice"])
            self.assertFalse(workers[-1].thread.is_alive())
            with shell.desktop_service(self.server, self.store):
                self.assertEqual(dispatch("desktop_settings", {}), live)
                dispatch("desktop_save", {"tray": False, "hotkey": ""})
                self.assertFalse(workers[-1].thread.is_alive())
            self.assertEqual(len(workers), 3)
        self.server.shutdown.assert_not_called()

    def test_malformed_settings_do_not_start_native_worker(self):
        with self.store.connect() as db:
            db.execute("INSERT INTO settings VALUES('desktop:v1', ?)", (json.dumps(["bad"]),))
        with (
            patch.object(shell, "os", SimpleNamespace(name="nt")),
            patch.object(shell, "_Worker") as worker,
            shell.desktop_service(self.server, self.store),
        ):
            self.assertTrue(dispatch("desktop_settings", {})["notice"])
            worker.assert_not_called()

    def test_quick_entry_only_opens_local_url(self):
        worker = shell._Worker(self.server, {"tray": False, "hotkey": ""})
        with patch.object(shell.webbrowser, "open_new_tab") as opened:
            worker.open()
            opened.assert_called_once_with("http://127.0.0.1:4321/#quick")
            worker.open(quick=False)
            opened.assert_called_with("http://127.0.0.1:4321/")
            worker.closing.set()
            worker.open()
            self.assertEqual(opened.call_count, 2)

    def test_no_native_module_keeps_service_available(self):
        with (
            patch.object(shell, "os", SimpleNamespace(name="nt")),
            patch.dict("sys.modules", desktop_win32=None),
            shell.desktop_service(self.server, self.store),
        ):
            state = dispatch("desktop_save", {"tray": True, "hotkey": "Ctrl+Alt+Space"})
            self.assertTrue(state["notice"])
            self.assertFalse(state["tray_active"] or state["hotkey_active"])
            self.assertEqual(dispatch("desktop_settings", {}), state)
            off = dispatch("desktop_save", {"tray": False, "hotkey": ""})
            self.assertFalse(off["notice"])
        self.server.shutdown.assert_not_called()

    @unittest.skipUnless(os.name == "nt", "Windows message loop")
    def test_hidden_window_and_icon_cleanup(self):
        import desktop_win32 as win

        worker = shell._Worker(self.server, {"tray": True, "hotkey": "Ctrl+Alt+T"})
        opened = threading.Event()
        with (
            patch.object(win, "_hotkey", return_value=True) as register,
            patch.object(win, "_release_key") as release,
            patch.object(win, "_notify", return_value=True) as notify,
            patch.object(win, "_free_icon", wraps=win._free_icon) as destroy,
            patch.object(
                shell.webbrowser, "open_new_tab", side_effect=lambda url: opened.set() or True
            ) as browser,
        ):
            worker.thread.start()
            try:
                self.assertTrue(worker.ready.wait(5))
                self.assertTrue(worker.tray_active and worker.hotkey_active, worker.notice)
                # Signal our private hidden window only. No actual shell notifications or keystrokes.
                win._post(register.call_args.args[0], win._TRAY, 0, 0x400)
                self.assertTrue(opened.wait(3))
                browser.assert_called_once_with("http://127.0.0.1:4321/#quick")
            finally:
                self.assertTrue(worker.close())
            self.assertEqual(register.call_args.args[1:], (1, 0x4003, ord("T")))
            release.assert_called_once_with(register.call_args.args[0], 1)
            self.assertEqual(
                [call.args[0] for call in notify.call_args_list],
                [win._NIM_ADD, win._NIM_SETVERSION, win._NIM_DELETE],
            )
            destroy.assert_called_once()
        self.assertFalse(worker.hotkey_active or worker.tray_active or worker.wake)


if __name__ == "__main__":
    unittest.main()
