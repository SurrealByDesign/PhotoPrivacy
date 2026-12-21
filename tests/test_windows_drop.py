"""Send the same HDROP structure and WM_DROPFILES message as Explorer to a real Tk window."""

import ctypes
import struct
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from win_drop import install_file_drop


def send_drop(root, paths):
    from ctypes import wintypes as w
    user = ctypes.WinDLL("user32", use_last_error=True)
    memory = ctypes.WinDLL("kernel32", use_last_error=True)
    user.GetAncestor.argtypes = [w.HWND, w.UINT]
    user.GetAncestor.restype = w.HWND
    user.SendMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    user.SendMessageW.restype = ctypes.c_ssize_t
    memory.GlobalAlloc.argtypes = [w.UINT, ctypes.c_size_t]
    memory.GlobalAlloc.restype = w.HGLOBAL
    memory.GlobalLock.argtypes = [w.HGLOBAL]
    memory.GlobalLock.restype = ctypes.c_void_p
    memory.GlobalUnlock.argtypes = [w.HGLOBAL]
    memory.GlobalUnlock.restype = w.BOOL
    names = ("\0".join(str(path) for path in paths) + "\0\0").encode("utf-16-le")
    packet = struct.pack("<IiiII", 20, 0, 0, 0, 1) + names
    handle = memory.GlobalAlloc(0x0042, len(packet))  # GMEM_MOVEABLE | GMEM_ZEROINIT
    address = memory.GlobalLock(handle)
    if not address:
        raise ctypes.WinError(ctypes.get_last_error())
    ctypes.memmove(address, packet, len(packet))
    memory.GlobalUnlock(handle)
    hwnd = user.GetAncestor(root.winfo_id(), 2)
    user.SendMessageW(hwnd, 0x0233, handle, 0)
    return handle


def handle_released(handle):
    from ctypes import wintypes as w
    flags = ctypes.WinDLL("kernel32").GlobalFlags
    flags.argtypes = [w.HGLOBAL]
    flags.restype = w.UINT
    return flags(handle) == 0x8000  # GMEM_INVALID_HANDLE


@unittest.skipUnless(sys.platform == "win32", "Uses the Windows shell drop protocol.")
class WindowsDropTests(unittest.TestCase):
    def test_drop_opens_real_clean_batch(self):
        from PIL import Image
        from app import App
        from tests.gui_session import until

        root = tk.Tk()
        app = App(root)
        app.tabs.select(app.clean)
        app.edit.show_view("Edit metadata")
        self.addCleanup(app.close)
        root.update()
        with tempfile.TemporaryDirectory() as tmp:
            paths = (Path(tmp) / "red photo.png", Path(tmp) / "青.jpg")
            for path, color in zip(paths, ("red", "blue")):
                Image.new("RGB", (30, 20), color).save(path)
            send_drop(root, paths)
            until(root, lambda: app.clean.preview.source is not None)
            self.assertEqual(tuple(app.clean.paths), paths)
            self.assertEqual(app.clean.preview.image.getpixel((10, 10)), (255, 0, 0))

    def test_multiple_unicode_paths_arrive_on_the_tk_event_loop(self):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.withdraw()
        received = []
        detach = install_file_drop(root, received.append)
        self.addCleanup(detach)
        with tempfile.TemporaryDirectory() as tmp:
            paths = (Path(tmp) / "blue sky.png", Path(tmp) / "街の空.jpg")
            send_drop(root, paths)
            self.assertEqual(received, [])
            root.update()
            self.assertEqual(received, [paths])
        detach()
        detach()

    def test_detach_or_destroy_releases_undelivered_drops(self):
        for destroy in (False, True):
            with self.subTest(destroy=destroy):
                root = tk.Tk()
                root.withdraw()
                received = []
                detach = install_file_drop(root, received.append)
                handles = [send_drop(root, (Path(name),)) for name in ("first.png", "second.png")]
                if destroy:
                    root.destroy()
                else:
                    detach()
                    root.update()
                    root.destroy()
                self.assertTrue(all(handle_released(h) for h in handles))
                self.assertEqual(received, [])
                detach()

    def test_recipient_exception_releases_drop_and_keeps_polling(self):
        from tests.gui_session import until
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        errors = []
        batches = []
        root.report_callback_exception = lambda ty, exc, tb: errors.append(str(exc))

        def receive(paths):
            batches.append(paths)
            if len(batches) == 1:
                raise RuntimeError("synthetic receiver failure")

        self.addCleanup(install_file_drop(root, receive))
        first, second = (Path("one.jpg"),), (Path("two.jpg"),)
        handles = send_drop(root, first), send_drop(root, second)
        until(root, lambda: len(batches) == 2)
        self.assertEqual(batches, [first, second])
        self.assertEqual(errors, ["synthetic receiver failure"])
        self.assertTrue(all(handle_released(h) for h in handles))
# SPDX-License-Identifier: MPL-2.0
