"""External Windows desktop driver for a packaged PhotoPrivacy, never bundled."""
import ctypes
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess
import time

from PIL import ImageGrab

from tests.test_launcher_workflow import LauncherDesktop, Process, Startup


class FrozenDesktop(LauncherDesktop):
    def __enter__(self):
        super().__enter__()
        self.user.GetThreadDesktop.argtypes = (w.DWORD,)
        self.user.GetThreadDesktop.restype = w.HANDLE
        self.user.SetThreadDesktop.argtypes = (w.HANDLE,)
        self.old_desktop = self.user.GetThreadDesktop(self.kernel.GetCurrentThreadId())
        if not self.user.SetThreadDesktop(self.handle):
            raise ctypes.WinError(ctypes.get_last_error())
        self.enum_callback = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
        self.user.EnumDesktopWindows.argtypes = (w.HANDLE, self.enum_callback, w.LPARAM)
        self.user.GetWindowThreadProcessId.argtypes = (w.HWND, ctypes.POINTER(w.DWORD))
        self.user.GetWindowTextW.argtypes = (w.HWND, w.LPWSTR, ctypes.c_int)
        self.user.GetClassNameW.argtypes = (w.HWND, w.LPWSTR, ctypes.c_int)
        self.user.IsWindowVisible.argtypes = (w.HWND,)
        self.user.PostMessageW.argtypes = (w.HWND, w.UINT, w.WPARAM, w.LPARAM)
        self.user.ScreenToClient.argtypes = (w.HWND, ctypes.POINTER(w.POINT))
        self.user.ClientToScreen.argtypes = (w.HWND, ctypes.POINTER(w.POINT))
        self.user.ChildWindowFromPointEx.argtypes = (w.HWND, w.POINT, w.UINT)
        self.user.ChildWindowFromPointEx.restype = w.HWND
        self.user.EnumChildWindows.argtypes = (w.HWND, self.enum_callback, w.LPARAM)
        self.user.GetDlgCtrlID.argtypes = (w.HWND,)
        self.user.GetParent.argtypes = (w.HWND,)
        self.user.GetParent.restype = w.HWND
        self.user.SendMessageW.argtypes = (w.HWND, w.UINT, w.WPARAM, ctypes.c_void_p)
        self.user.SendMessageW.restype = ctypes.c_ssize_t
        self.user.SetActiveWindow.argtypes = (w.HWND,)
        self.user.AttachThreadInput.argtypes = (w.DWORD, w.DWORD, w.BOOL)
        return self

    def __exit__(self, *exc):
        self.user.SetThreadDesktop(self.old_desktop)
        super().__exit__(*exc)

    def start(self, exe, cwd, *, arguments=(), **options):
        env = {k: v for k, v in os.environ.items()
               if not k.upper().startswith(("PYTHON", "_PYI", "TCL", "TK_", "PP_TEST"))}
        system = Path(os.environ["SystemRoot"])
        env.update(PATH=os.pathsep.join(map(str, (system / "System32", system))), **options)
        values = "\0".join(k + "=" + v for k, v in sorted(env.items(), key=lambda kv: kv[0].upper()))
        block = ctypes.create_unicode_buffer(values + "\0\0")
        startup = Startup(cb=ctypes.sizeof(Startup), desktop="winsta0\\" + self.name)
        proc = Process()
        command = ctypes.create_unicode_buffer(subprocess.list2cmdline([str(exe), *map(str, arguments)]))
        if not self.kernel.CreateProcessW(str(exe), command, None, None, False, 0x400,
                block, str(cwd), ctypes.byref(startup), ctypes.byref(proc)):
            raise ctypes.WinError(ctypes.get_last_error())
        self.kernel.CloseHandle(proc.thread)
        self.kernel.CloseHandle(proc.process)
        return proc.pid

    def label(self, hwnd, *, cls=False):
        buf = ctypes.create_unicode_buffer(256)
        (self.user.GetClassNameW if cls else self.user.GetWindowTextW)(hwnd, buf, len(buf))
        return buf.value

    def windows(self, pid):
        result = []
        @self.enum_callback
        def visit(hwnd, _):
            owner = w.DWORD()
            self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == pid and self.user.IsWindowVisible(hwnd):
                result.append((hwnd, self.label(hwnd, cls=True), self.label(hwnd)))
            return True
        self.user.EnumDesktopWindows(self.handle, visit, 0)
        return result

    def main_window(self, pid):
        return next((hwnd for hwnd, cls, title in self.windows(pid)
                     if cls == "TkTopLevel" and title == "PhotoPrivacy"), None)

    def capture(self, hwnd, filename):
        image = ImageGrab.grab(window=hwnd).convert("RGB")
        if min(image.size) < 100 or len(image.resize((32, 32)).getcolors(1024)) < 8:
            raise AssertionError("Windows returned an empty window capture")
        filename.parent.mkdir(parents=True, exist_ok=True)
        image.save(filename)

    def drop(self, window, path):
        # The native shell-drop message carries a Unicode DROPFILES block.
        import struct
        names = (str(path) + "\0\0").encode("utf-16-le")
        packet = struct.pack("<IiiII", 20, 0, 0, 0, 1) + names
        self.kernel.GlobalAlloc.argtypes = (w.UINT, ctypes.c_size_t)
        self.kernel.GlobalAlloc.restype = w.HGLOBAL
        self.kernel.GlobalLock.argtypes = (w.HGLOBAL,)
        self.kernel.GlobalLock.restype = ctypes.c_void_p
        self.kernel.GlobalUnlock.argtypes = (w.HGLOBAL,)
        self.kernel.GlobalFree.argtypes = (w.HGLOBAL,)
        handle = self.kernel.GlobalAlloc(0x42, len(packet))
        data = self.kernel.GlobalLock(handle)
        if not data:
            raise ctypes.WinError(ctypes.get_last_error())
        ctypes.memmove(data, packet, len(packet))
        self.kernel.GlobalUnlock(handle)
        # Posting follows Explorer's protocol and transfers ownership to the receiver.
        if not self.user.PostMessageW(window, 0x233, handle, 0):
            self.kernel.GlobalFree(handle)
            raise ctypes.WinError(ctypes.get_last_error())

    def click(self, window, x, y):
        # Route a native mouse click to the mapped child under a client point.
        screen = w.POINT(x, y)
        self.user.ClientToScreen(window, ctypes.byref(screen))
        target = window
        while True:
            local = w.POINT(screen.x, screen.y)
            self.user.ScreenToClient(target, ctypes.byref(local))
            child = self.user.ChildWindowFromPointEx(target, local, 0x1 | 0x2)
            if not child or child == target:
                break
            target = child
        xy = (local.y << 16) | (local.x & 0xffff)
        # Tk translates changes in GetKeyState(VK_LBUTTON) into its button
        # events. Keep that state on the joined, private test input queue.
        own = self.kernel.GetCurrentThreadId()
        other = self.user.GetWindowThreadProcessId(target, None)
        if not self.user.AttachThreadInput(own, other, True):
            raise ctypes.WinError(ctypes.get_last_error())
        state = (ctypes.c_ubyte * 256)()
        self.user.GetKeyboardState(state)
        initial = state[1]
        try:
            self.user.SetActiveWindow(window)
            self.user.SendMessageW(target, 0x200, 0, xy)
            for msg, buttons, key in ((0x201, 1, 128), (0x202, 0, 0)):
                state[1] = key
                self.user.SetKeyboardState(state)
                self.user.SendMessageW(target, msg, buttons, xy)
                time.sleep(.04)
        finally:
            state[1] = initial
            self.user.SetKeyboardState(state)
            self.user.AttachThreadInput(own, other, False)

    def choose(self, pid, path):
        dialog = wait(lambda: next((hwnd for hwnd, cls, _ in self.windows(pid)
                                    if cls == "#32770"), None), "native file/folder picker")
        fields = []
        accept = []
        @self.enum_callback
        def visit(child, _):
            if not self.user.IsWindowVisible(child):
                return True
            cls = self.label(child, cls=True)
            if cls == "Edit":
                chain = []
                parent = child
                while parent and parent != dialog:
                    chain.append((self.label(parent, cls=True), self.user.GetDlgCtrlID(parent)))
                    parent = self.user.GetParent(parent)
                fields.append((child, chain))
            if cls == "Button" and self.user.GetDlgCtrlID(child) == 1:
                accept.append(child)
            return True
        self.user.EnumChildWindows(dialog, visit, 0)
        if not fields:
            raise AssertionError("The native chooser has no editable name field")
        value = ctypes.create_unicode_buffer(str(path))
        # File name / Folder is the Edit underneath the standard filename combo
        # (cmb13, 0x047c). The top-right Search box can also have an Edit HWND.
        field = next((child for child, chain in fields if any(
            cls == "ComboBox" or ident == 0x47c for cls, ident in chain)), fields[0][0])
        self.user.SendMessageW(field, 0x000C, 0, ctypes.cast(value, ctypes.c_void_p))
        if not accept:
            raise AssertionError("Could not find the native chooser's Select/Open button")
        self.user.PostMessageW(accept[0], 0x00f5, 0, 0)  # BM_CLICK
        wait(lambda: all(handle != dialog for handle, cls, _ in self.windows(pid)),
             f"native chooser to accept path (edit controls {fields}, buttons {accept})")


def wait(check, label, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        found = check()
        if found:
            return found
        time.sleep(.04)
    raise TimeoutError(label)
# SPDX-License-Identifier: MPL-2.0
