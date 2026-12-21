"""One actual app session per process. Only the native file and folder choices are supplied."""

import sys
import tkinter as tk
from pathlib import Path
from unittest.mock import patch

from app import App
from devices import find_device
from places import get_place
from tests.crop_fixture import KEEP, apply_fixture_crop
from tests.gui_session import add_field, until

CAPTION = "La fenêtre ouverte · 東京"
CUSTOM_SOFTWARE = "Photo lab · édition 雪"


def select_result(box, query, label):
    box.set(query)
    box.results()  # ttk's native dropdown calls this same postcommand.
    assert label in box.cget("values"), (label, box.cget("values"))
    box.set(label)
    box.event_generate("<<ComboboxSelected>>")


def select_place(panel, query, place):
    panel.set_section("Location")
    field = panel.place_box
    root = field.winfo_toplevel()
    until(root, field.winfo_viewable)
    field.focus_force()
    root.update()
    field.delete(0, "end")
    field.insert(0, query)
    until(root, lambda: field.tree.winfo_viewable() and any(row.id == place.id for row in field.rows))
    row = next(i for i, candidate in enumerate(field.rows) if candidate.id == place.id)
    for _ in range(row + 1):
        field.event_generate("<Down>")
    field.event_generate("<Return>")
    root.update()
    assert panel.place.id == place.id


def open_editor(root, app, path):
    tab = app.edit
    app.tabs.select(tab)
    root.update()
    with patch("app.filedialog.askopenfilename", return_value=str(path)):
        tab.open_button.invoke()
    until(root, lambda: not tab.busy)
    assert tab.path == path, tab.status.get()
    return tab


def run(stage, folder):
    root = tk.Tk()
    app = App(root)
    app.tabs.select(app.clean)
    app.edit.show_view("Edit metadata")
    try:
        root.update()
        if stage == "crop":
            clean = app.clean
            with patch("app.filedialog.askopenfilenames", return_value=[str(folder / "screenshot.png")]):
                clean.choose.invoke()
            until(root, lambda: clean.preview.source is not None)
            apply_fixture_crop(root, clean)
            assert clean.preview.image.size == (KEEP[2]-KEEP[0], KEEP[3]-KEEP[1])
            with patch("app.filedialog.askdirectory", return_value=str(folder)):
                clean.destination.invoke()
            clean.save.invoke()
            until(root, lambda: not clean.busy)
            assert clean.list.set("0", "Result") == "Verified · photo-001.png"
            return

        starting = "later.png" if stage == "add" else "photo-edited-001.png"
        tab = open_editor(root, app, folder / starting)
        pixel = find_device("Google", "Pixel 7 Pro")
        city = get_place(4717560)
        if stage == "add":
            assert tab.fields == {}
            tab.preset_button.invoke()
            panel = tab.presets
            panel.device_box.set("Google Pixel")
            panel.device_box.results()
            assert panel.inputs["Make"].get() == "" and tab.fields == {}
            select_result(panel.device_box, pixel.model, pixel.label)
            assert panel.inputs["Software"].get() == "" and panel.inputs["Lens model"].get() == ""
            select_result(panel.software_box, "", pixel.software[0])
            select_place(panel, "Paris Texas", city)
            assert panel.inputs["GPS latitude"].get() == city.latitude
            assert panel.inputs["GPS longitude"].get() == city.longitude
            assert tab.fields == {} and tab.save.instate(["disabled"])
            panel.apply.invoke()
            add_field(tab, "Description", CAPTION)
            summary = {tab.list.set(i, "Tag"): tab.list.set(i, "Raw value") for i in tab.list.get_children()}
            assert summary["IFD0:Model"] == pixel.model
            assert summary["IFD0:Software"] == pixel.software[0]
            assert summary["GPS:GPSLongitudeRef"] == "W"
            assert "ExifIFD:LensModel" not in summary
        else:
            assert tab.fields == {"Description": CAPTION, "Make": pixel.make, "Model": pixel.model,
                                  "Software": pixel.software[0], "GPS latitude": city.latitude,
                                  "GPS longitude": city.longitude}
            tab.preset_button.invoke()
            panel = tab.presets
            assert panel.place_box.get() == ""  # No city ID/name is stored in the file.
            assert panel.inputs["GPS latitude"].get() == city.latitude
            panel.software_box.set(CUSTOM_SOFTWARE)
            panel.clear_buttons["Location"].invoke()
            panel.apply.invoke()
            assert not any(key.startswith("GPS ") for key in tab.fields)
            assert tab.list.set("Software", "Tag") == "XMP-tiff:Software"
        tab.save.invoke()
        until(root, lambda: not tab.busy)
        assert tab.status.get().startswith("Verified ·"), tab.status.get()
    finally:
        app.close()


if __name__ == "__main__":
    def require_offline(event, _args):
        if event in {"socket.getaddrinfo", "socket.connect"}:
            raise AssertionError("The desktop workflow attempted a network lookup or connection.")
    sys.addaudithook(require_offline)
    run(sys.argv[1], Path(sys.argv[2]))
# SPDX-License-Identifier: MPL-2.0
