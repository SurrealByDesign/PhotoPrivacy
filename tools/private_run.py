"""Run desktop tests in a process attached only to a new Windows desktop."""
# SPDX-License-Identifier: MPL-2.0
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import os
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def child(name, log, selectors):
    user = c.WinDLL("user32", use_last_error=True)
    user.GetThreadDesktop.restype = w.HANDLE
    handle = user.GetThreadDesktop(c.windll.kernel32.GetCurrentThreadId())
    actual = c.create_unicode_buffer(256)
    needed = w.DWORD()
    if not user.GetUserObjectInformationW(w.HANDLE(handle), 2, actual, c.sizeof(actual), c.byref(needed)):
        raise c.WinError(c.get_last_error())
    if actual.value != name or not name.startswith("PhotoPrivacy-Launcher-"):
        raise RuntimeError("Private desktop verification failed")
    with open(log, "x", encoding="utf-8") as output:
        sys.stdout = sys.stderr = output
        print("Verified dedicated Windows desktop", name, flush=True)
        from PIL import ImageGrab
        import tkinter as tk

        def blocked(*args, **kwargs):
            raise AssertionError("System clipboard unavailable during tests")

        ImageGrab.grabclipboard = blocked
        tk.Misc.clipboard_clear = tk.Misc.clipboard_append = tk.Misc.clipboard_get = blocked
        loader = unittest.TestLoader()
        suite = loader.loadTestsFromNames(selectors) if selectors else loader.discover("tests", top_level_dir=".")
        result = unittest.TextTestRunner(stream=output, verbosity=2).run(suite)
        return int(not result.wasSuccessful())


def main():
    if sys.argv[1:2] == ["--worker"]:
        return child(sys.argv[2], sys.argv[3], sys.argv[4:])
    from tests.test_launcher_workflow import LauncherDesktop, Process, Startup
    import tempfile
    with LauncherDesktop() as desktop, tempfile.TemporaryDirectory(dir=ROOT) as work:
        log = Path(work) / "result.log"
        args = [sys.executable, "-B", __file__, "--worker", desktop.name, str(log), *sys.argv[1:]]
        startup = Startup(cb=c.sizeof(Startup), desktop="winsta0\\" + desktop.name)
        proc = Process()
        kernel = desktop.kernel
        if not kernel.CreateProcessW(sys.executable, c.create_unicode_buffer(subprocess.list2cmdline(args)),
                                     None, None, False, 0x08000000, None, str(ROOT),
                                     c.byref(startup), c.byref(proc)):
            raise c.WinError(c.get_last_error())
        kernel.CloseHandle(proc.thread)
        try:
            status = w.DWORD()
            if kernel.WaitForSingleObject(proc.process, 0xffffffff) != 0:
                raise c.WinError(c.get_last_error())
            if not kernel.GetExitCodeProcess(w.HANDLE(proc.process), c.byref(status)):
                raise c.WinError(c.get_last_error())
            sys.stdout.reconfigure(encoding="utf-8")  # Test output includes non-Latin place names.
            print(log.read_text(encoding="utf-8"))
            return status.value
        finally:
            kernel.CloseHandle(proc.process)


if __name__ == "__main__":
    raise SystemExit(main())

