"""Exercise the shipping .cmd twice on a disposable, non-interactive Windows desktop."""

import ctypes
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import uuid
from ctypes import wintypes as w
from pathlib import Path

from PIL import Image

from photos import inspect_png
from tests.privacy_fixture import make_employee_screenshot
from tests.test_photos import embedded
from tests.test_visual_workflow import CAPTION, PROJECT, png_chunks


class Startup(ctypes.Structure):
    _fields_ = [
        ("cb", w.DWORD), ("reserved", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR),
        *((name, w.DWORD) for name in ("x", "y", "width", "height", "cols", "rows", "fill", "flags")),
        ("show", w.WORD), ("cb2", w.WORD), ("reserved2", ctypes.c_void_p),
        ("stdin", w.HANDLE), ("stdout", w.HANDLE), ("stderr", w.HANDLE),
    ]


class Process(ctypes.Structure):
    _fields_ = [("process", w.HANDLE), ("thread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


class LauncherDesktop:
    def __enter__(self):
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.user.CreateDesktopW.argtypes = [w.LPCWSTR, w.LPCWSTR, ctypes.c_void_p,
                                             w.DWORD, w.DWORD, ctypes.c_void_p]
        self.user.CreateDesktopW.restype = w.HANDLE
        self.user.CloseDesktop.argtypes = [w.HANDLE]
        self.kernel.CreateProcessW.argtypes = [
            w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, w.BOOL, w.DWORD,
            ctypes.c_void_p, w.LPCWSTR, ctypes.POINTER(Startup), ctypes.POINTER(Process),
        ]
        self.kernel.CloseHandle.argtypes = [w.HANDLE]
        self.kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        self.kernel.OpenProcess.restype = w.HANDLE
        self.kernel.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
        self.name = "PhotoPrivacy-Launcher-" + uuid.uuid4().hex
        self.handle = self.user.CreateDesktopW(self.name, None, None, 0, 0x01FF, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        return self

    def __exit__(self, *_):
        # Only windows on this test's private desktop can reach this callback.
        callback = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        self.user.EnumDesktopWindows.argtypes = [w.HANDLE, callback, w.LPARAM]
        self.user.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
        @callback
        def close_test_window(hwnd, _):
            self.user.PostMessageW(hwnd, 0x0010, 0, 0)
            return True
        self.user.EnumDesktopWindows(self.handle, close_test_window, 0)
        self.user.CloseDesktop(self.handle)

    def launch(self, environment):
        shell = os.environ["ComSpec"]
        command = subprocess.list2cmdline([shell, "/d", "/c", str(PROJECT / "Start-PhotoPrivacy.cmd")])
        env = "\0".join(k + "=" + v for k, v in sorted(environment.items(), key=lambda kv: kv[0].upper()))
        block = ctypes.create_unicode_buffer(env + "\0")
        startup = Startup(cb=ctypes.sizeof(Startup), desktop="winsta0\\" + self.name)
        proc = Process()
        if not self.kernel.CreateProcessW(shell, ctypes.create_unicode_buffer(command),
                None, None, False, 0x08000400, block, str(PROJECT), ctypes.byref(startup), ctypes.byref(proc)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.kernel.CloseHandle(proc.thread)
        self.kernel.CloseHandle(proc.process)

    def wait_for_exit(self, pid):
        handle = self.kernel.OpenProcess(0x00100000, False, pid)  # SYNCHRONIZE
        if not handle:
            if ctypes.get_last_error() == 87:  # Already exited.
                return
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if self.kernel.WaitForSingleObject(handle, 5000) != 0:
                raise AssertionError("The application did not exit after closing its window")
        finally:
            self.kernel.CloseHandle(handle)


def prepare_driver(folder, extra=None):
    # Copy Tk's installed support scripts and add an idle driver to this copy.
    # The actual launcher, app, .venv and system environment are never modified.
    library = folder / "private-tk"
    shutil.copytree(Path(sys.base_prefix) / "tcl" / "tk8.6", library)
    shutil.copyfile(Path(__file__).with_name("launcher_workflow.tcl"), library / "test-driver.tcl")
    with (library / "tk.tcl").open("a", encoding="utf-8") as stream:
        stream.write("\nsource -encoding utf-8 [file join $tk_library test-driver.tcl]\n")
        if extra is not None:
            shutil.copyfile(extra, library / "extra-driver.tcl")
            stream.write("source -encoding utf-8 [file join $tk_library extra-driver.tcl]\n")
    return library


def run_stage(desktop, folder, library, stage, **options):
    environment = dict(os.environ, TK_LIBRARY=str(library), PP_TEST_FOLDER=str(folder),
                       PP_TEST_STAGE=stage, **options)
    desktop.launch(environment)
    result = folder / f"{stage}.result"
    deadline = time.monotonic() + 40
    while not result.exists() and time.monotonic() < deadline:
        time.sleep(.05)
    if not result.exists():
        raise AssertionError(f"{stage} launcher did not return an acceptance result")
    pid, message = result.read_text(encoding="utf-8").strip().split("\n", 1)
    desktop.wait_for_exit(int(pid))
    if message != "OK":
        raise AssertionError(message)


def launch_and_verify(folder):
    source = make_employee_screenshot(folder)
    source_hash = hashlib.sha256(source.read_bytes()).digest()
    library = prepare_driver(folder)
    clean = folder / "moved-clean.png"
    with LauncherDesktop() as desktop:
        for stage in ("clean", "fresh"):
            run_stage(desktop, folder, library, stage)
            if stage == "clean":
                (folder / "photo-001.png").rename(clean)
                clean_hash = hashlib.sha256(clean.read_bytes()).digest()
    edited = folder / "photo-edited-001.png"
    assert embedded(clean) == {}
    assert embedded(edited) == {"XMP-dc:Description": CAPTION}
    assert set(png_chunks(clean)[1:-1]) == {b"IDAT"}
    assert set(png_chunks(edited)[1:-1]) == {b"iTXt", b"IDAT"}
    with clean.open("rb") as stream:
        assert inspect_png(stream) == {}
    with edited.open("rb") as stream:
        assert inspect_png(stream) == {"Description": CAPTION}
    with Image.open(clean) as cleaned, Image.open(edited) as captioned, Image.open(source) as original:
        assert cleaned.size == (1120, 2048) and cleaned.mode == "RGB"
        assert cleaned.tobytes() == captioned.tobytes()
        # Undo the clockwise rotation in the assertion only. Verify four crop
        # edges, untouched color markers, and the interiors of all five marks.
        upright = cleaned.transpose(Image.Transpose.ROTATE_90)
        for x, y in ((0, 0), (2047, 0), (0, 1119), (2047, 1119), (1830, 1040)):
            assert upright.getpixel((x, y)) == original.getpixel((x, y + 160))
        for point in ((400, 610), (443, 406), (1200, 421), (1100, 579), (1126, 688)):
            assert upright.getpixel(point) == (0, 0, 0), point
    assert hashlib.sha256(clean.read_bytes()).digest() == clean_hash
    assert hashlib.sha256(source.read_bytes()).digest() == source_hash


@unittest.skipUnless(sys.platform == "win32", "Exercises the installed Windows desktop launcher.")
class LauncherWorkflowTests(unittest.TestCase):
    def test_two_launcher_processes_export_and_add_unicode_caption(self):
        with tempfile.TemporaryDirectory() as temp:
            launch_and_verify(Path(temp))


if __name__ == "__main__":
    unittest.main()
# SPDX-License-Identifier: MPL-2.0
