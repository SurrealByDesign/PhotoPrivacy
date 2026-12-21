"""Deliver Unicode Explorer drops through the Tk event loop on Windows."""

import ctypes
import sys
from pathlib import Path


def install_file_drop(root, on_paths):
    """Attach to Tk's outer window. The returned function may be called repeatedly."""
    if sys.platform != "win32":
        return lambda: None
    from ctypes import wintypes as w

    native = ctypes.WinDLL(str(Path(__file__).resolve().parent / "native" / "win_drop.dll"),
                           use_last_error=True)
    native.DropOpen.argtypes = [w.HWND]
    native.DropOpen.restype = ctypes.c_void_p
    native.DropTake.argtypes = [ctypes.c_void_p]
    native.DropTake.restype = w.HANDLE
    native.DropClose.argtypes = [ctypes.c_void_p]
    native.DropClose.restype = None
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.GetAncestor.argtypes = [w.HWND, w.UINT]
    user.GetAncestor.restype = w.HWND
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    shell.DragQueryFileW.argtypes = [w.HANDLE, w.UINT, w.LPWSTR, w.UINT]
    shell.DragQueryFileW.restype = w.UINT
    shell.DragFinish.argtypes = [w.HANDLE]
    shell.DragFinish.restype = None

    root.update_idletasks()
    window = user.GetAncestor(root.winfo_id(), 2)  # GA_ROOT includes the decorated frame.
    queue = native.DropOpen(window)
    if not queue:
        raise ctypes.WinError(ctypes.get_last_error())
    timer = destroy_binding = None

    def poll():
        nonlocal timer
        timer = None
        try:
            while queue and (files := native.DropTake(queue)):
                paths = []
                try:
                    count = shell.DragQueryFileW(files, 0xffffffff, None, 0)
                    for index in range(count):
                        length = shell.DragQueryFileW(files, index, None, 0)
                        buffer = ctypes.create_unicode_buffer(length + 1)
                        if shell.DragQueryFileW(files, index, buffer, length + 1):
                            paths.append(Path(buffer.value))
                finally:
                    shell.DragFinish(files)
                if paths:
                    on_paths(tuple(paths))
        finally:
            if queue:
                timer = root.after(60, poll)

    def detach():
        nonlocal queue, timer
        if queue:
            handle, queue = queue, None
            # Free native resources before touching Tcl. A window can be destroyed
            # between polling ticks, including from inside the recipient callback.
            native.DropClose(handle)
            if timer is not None:
                root.after_cancel(timer)
                timer = None
            if destroy_binding is not None:
                root.unbind("<Destroy>", destroy_binding)

    try:
        destroy_binding = root.bind("<Destroy>", lambda e: detach() if e.widget is root else None, add="+")
        timer = root.after_idle(poll)
    except Exception:
        detach()
        raise
    return detach
# SPDX-License-Identifier: MPL-2.0
