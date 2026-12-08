"""Own the entire lifetime of a private inference process and its children."""

import os
import signal
import subprocess
import threading
from contextlib import contextmanager


@contextmanager
def worker(argv, env, cancel_event=None):
    if os.name == "nt":
        with _windows_job(argv, env, cancel_event) as alive:
            yield alive
        return
    proc = subprocess.Popen(
        argv,
        env=env,
        start_new_session=True,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        with _watch(cancel_event, lambda: os.killpg(proc.pid, signal.SIGKILL)):
            yield lambda: proc.poll() is None
    finally:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        proc.wait()


@contextmanager
def _watch(event, stop):
    if event is None:
        yield
        return
    done = threading.Event()

    def monitor():
        while not done.wait(0.1):
            if event.is_set():
                try:
                    stop()
                except ProcessLookupError:
                    pass
                return

    thread = threading.Thread(target=monitor, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join()


@contextmanager
def _windows_job(argv, env, cancel_event):
    # Start suspended so even a fast launcher cannot spawn children outside the job.
    import _winapi as win
    import ctypes as c
    from ctypes.wintypes import DWORD, HANDLE

    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = HANDLE
    kernel.SetInformationJobObject.argtypes = [HANDLE, DWORD, c.c_void_p, DWORD]
    kernel.AssignProcessToJobObject.argtypes = [HANDLE, HANDLE]
    kernel.TerminateJobObject.argtypes = [HANDLE, DWORD]
    kernel.ResumeThread.argtypes = [HANDLE]
    kernel.ResumeThread.restype = DWORD
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise c.WinError(c.get_last_error())
    process = thread = None
    assigned = False
    try:
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION (WinNT.h), LimitFlags at offset 16.
        limits = c.create_string_buffer(144 if c.sizeof(HANDLE) == 8 else 112)
        DWORD.from_buffer(limits, 16).value = 0x2000  # KILL_ON_JOB_CLOSE
        if not kernel.SetInformationJobObject(job, 9, limits, len(limits)):
            raise c.WinError(c.get_last_error())
        flags = subprocess.CREATE_NO_WINDOW | subprocess.BELOW_NORMAL_PRIORITY_CLASS | 4
        process, thread, _, _ = win.CreateProcess(
            argv[0],
            subprocess.list2cmdline(argv),
            None,
            None,
            False,
            flags,
            env,
            None,
            subprocess.STARTUPINFO(),
        )
        assigned = bool(kernel.AssignProcessToJobObject(job, process))
        if not assigned or kernel.ResumeThread(thread) == 0xFFFFFFFF:
            raise c.WinError(c.get_last_error())
        with _watch(cancel_event, lambda: kernel.TerminateJobObject(job, 1)):
            yield lambda: win.WaitForSingleObject(process, 0) == win.WAIT_TIMEOUT
    finally:
        if thread:
            win.CloseHandle(thread)
        win.CloseHandle(job)
        if process:
            try:
                if not assigned:
                    win.TerminateProcess(process, 1)
                win.WaitForSingleObject(process, 5000)
            finally:
                win.CloseHandle(process)
