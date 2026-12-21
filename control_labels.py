"""Give Windows a name for otherwise anonymous Tk child windows."""

import sys
from tkinter import ttk

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    _set_text = ctypes.windll.user32.SetWindowTextW
    _set_text.argtypes = (wintypes.HWND, wintypes.LPCWSTR)
    _set_text.restype = wintypes.BOOL


def caption(widget):
    """Use fixed UI labels only. Never read an entry, document, row or path variable."""
    name = getattr(widget, "control_label", None)
    if name:
        return name
    if isinstance(widget, (ttk.Button, ttk.Checkbutton, ttk.Radiobutton)):
        if not widget.cget("textvariable"):
            return widget.cget("text")
    return None


def update_label(widget):
    # Tk draws these controls itself. Windows otherwise reports only an empty pane.
    # No custom accessibility provider or role is installed.
    if sys.platform != "win32":
        return
    if not isinstance(widget, ttk.Widget) and not hasattr(widget, "control_label"):
        return
    name = caption(widget)
    if name and name != getattr(widget, "_reported_label", None) and widget.winfo_ismapped():
        if _set_text(widget.winfo_id(), name):
            widget._reported_label = name


def map_labels(root):
    if sys.platform == "win32":
        for event in ("<Map>", "<FocusIn>"):
            root.bind_all(event, lambda e: update_label(e.widget), add="+")
# SPDX-License-Identifier: MPL-2.0
