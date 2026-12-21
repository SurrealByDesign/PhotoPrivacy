"""Exercise real Tk controls in a fresh process; supply only the native picker results."""

import sys
import time
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

from app import App

CAPTION = "Café sous la pluie · 東京 🌧"
REVISED = "Après la pluie · 雪と光"
DATE = "2024-05-06 07:08:09"


def until(root, condition):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        root.update()
        if condition():
            return
        time.sleep(.015)
    raise AssertionError("Timed out waiting for the GUI.")


def add_field(edit, key, value, *, advanced=False):
    edit.add.invoke()
    if advanced:
        edit.more_check.invoke()
    assert key in edit.combo.cget("values")
    edit.combo.set(key)
    edit.combo.event_generate("<<ComboboxSelected>>")
    edit.value.insert("1.0", value)
    edit.apply.invoke()
    assert edit.fields[key] == value


def session(stage, folder):
    root = tk.Tk()
    app = App(root)
    app.tabs.select(app.clean)
    app.edit.show_view("Edit metadata")
    try:
        root.update()
        if stage == "clean":
            tab = app.clean
            assert not tab.preview.expanded.get()
            paths = [str(folder / "synthetic-phone.jpg"), str(folder / "other.png")]
            with patch("app.filedialog.askopenfilenames", return_value=paths):
                tab.choose.invoke()
            until(root, lambda: tab.preview.image is not None)
            assert tab.preview.image.size == (41, 73)
            tab.preview.toggle.invoke()
            until(root, lambda: bool(tab.preview.rows))
            for name in ("Make", "Model", "Software", "MakerNoteVersion", "GPSLatitude", "CameraFirmware"):
                assert any(r[1] == name for r in tab.preview.rows)
            assert all(tab.preview.tags.set(i, "Access") == "Read-only" for i in tab.preview.tags.get_children())
            tab.preview.toggle.invoke()
            with patch("app.filedialog.askdirectory", return_value=str(folder)):
                tab.destination.invoke()
            tab.save.invoke()
            until(root, lambda: not tab.busy)
            assert tab.list.set("0", "Result") == "Verified · photo-002.png", tab.status.get()
            assert tab.list.set("1", "Result") == "Verified · photo-003.png", tab.status.get()
            from PIL import Image
            with Image.open(folder / "photo-002.png") as saved:
                assert saved.tobytes() == tab.preview.image.tobytes()
            return

        tab = app.edit
        app.tabs.select(tab)
        root.update()
        path = folder / ("renamed.png" if stage == "add" else "photo-edited-001.png")
        with patch("app.filedialog.askopenfilename", return_value=str(path)):
            tab.open_button.invoke()
        until(root, lambda: not tab.busy)
        assert tab.path == path, tab.status.get()
        if stage == "add":
            assert tab.list.get_children() == ()
            add_field(tab, "Description", CAPTION)
            tab.add.invoke()
            assert not tab.more.get() and "Capture date/time" not in tab.combo.cget("values")
            tab.more_check.invoke()
            tab.combo.set("Capture date/time")
            tab.combo.event_generate("<<ComboboxSelected>>")
            tab.value.insert("1.0", "2024-02-31 12:00:00")
            tab.apply.invoke()
            assert "valid calendar date" in tab.status.get()
            assert tab.save.instate(["disabled"])
            tab.value.delete("1.0", "end")
            tab.value.insert("1.0", DATE)
            tab.apply.invoke()
        else:
            assert tab.fields == {"Description": CAPTION, "Capture date/time": DATE}
            tab.preview.toggle.invoke()
            until(root, lambda: bool(tab.preview.rows))
            assert any(tab.preview.tags.set(i, "Tag") == "DateTimeOriginal"
                       and tab.preview.tags.set(i, "Access") == "Editable"
                       for i in tab.preview.tags.get_children())
            tab.preview.toggle.invoke()
            tab.list.selection_set("Description")
            root.update()
            tab.change.invoke()
            assert tab.value.get("1.0", "end-1c") == CAPTION
            tab.value.delete("1.0", "end")
            tab.value.insert("1.0", REVISED)
            tab.apply.invoke()
            tab.list.selection_set("Capture date/time")
            root.update()
            tab.remove.invoke()
            assert tab.fields == {"Description": REVISED}
        tab.save.invoke()
        until(root, lambda: not tab.busy)
        assert tab.status.get().startswith("Verified · photo-edited-"), tab.status.get()
        if stage == "revise":
            with patch("app.filedialog.askopenfilename", return_value=str(folder / "photo-edited-002.png")):
                tab.open_button.invoke()
            until(root, lambda: not tab.busy)
            assert tab.fields == {"Description": REVISED}
            tab.clear.invoke()
            assert not tab.fields and not tab.list.get_children()
    finally:
        app.close()


if __name__ == "__main__":
    session(sys.argv[1], Path(sys.argv[2]))
# SPDX-License-Identifier: MPL-2.0
