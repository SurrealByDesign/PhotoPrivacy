"""Drive the location field through Tk events; treat the file's GPS fields as a separate draft."""
import tempfile
import threading
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

from app import App
from tests.gui_session import until
from tests.preset_session import open_editor


def example(name, region, number):
    return SimpleNamespace(id=number, name=name, context=region + ", United States", kind="Town",
                           label=f"{name}, {region}, United States", latitude="39", longitude="-91")


class LocationPickerTests(unittest.TestCase):
    def create(self, size="1280x720", factor=1):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = Path(temp.name)
        path = folder / "clean.png"
        Image.new("RGB", (128, 80), "seagreen").save(path)
        self.root = root = tk.Tk()
        previous_scale = root.tk.call("tk", "scaling")
        root.tk.call("tk", "scaling", 96 * factor / 72)
        self.app = app = App(root, settings_path=folder / "prefs.json")
        self.app.tabs.select(self.app.clean)
        self.app.edit.show_view("Edit metadata")
        self.addCleanup(app.close)
        self.addCleanup(root.tk.call, "tk", "scaling", previous_scale)
        root.geometry(size)
        self.tab = open_editor(root, app, path)
        self.tab.show_presets("Location")
        self.panel = self.tab.presets
        self.field = self.panel.place_box
        self.root.update()
        self.field.focus_force()
        self.root.update()

    def key(self, sequence):
        self.field.event_generate(sequence)
        self.root.update()

    def test_stale_slow_result_cannot_replace_latest_input_or_reopen_a_dismissed_menu(self):
        self.create()
        started, resume = threading.Event(), threading.Event()
        calls = []
        def lookup(query):
            calls.append(query)
            if query in ("earlier", "dismissed"):
                started.set()
                resume.wait(4)
            return [example(query, "Test", 1)]
        with patch("places.search_places", side_effect=lookup):
            self.field.set("earlier")
            until(self.root, started.is_set)
            self.field.set("later")
            self.field.set("latest")
            until(self.root, lambda: self.field.waiting is not None)
            self.key("<Return>")
            self.assertIsNone(self.panel.place)
            resume.set()
            until(self.root, lambda: self.field.tree.winfo_viewable())
            self.assertEqual(calls, ["earlier", "latest"])
            self.assertEqual([row.name for row in self.field.rows], ["latest"])
            started.clear()
            resume.clear()
            self.field.set("dismissed")
            until(self.root, started.is_set)
            self.key("<Escape>")
            resume.set()
            until(self.root, lambda: self.field.running is None)
            self.assertFalse(self.field.popup.winfo_ismapped())
            self.assertTrue(self.tab.preset_open)
            self.assertEqual(self.field.get(), "dismissed")
            self.assertEqual(self.tab.fields, {})

    def test_mouse_keyboard_replacement_and_manual_coordinates(self):
        self.create()
        first = example("Shared", "East", 10)
        second = example("Shared", "West", 20)
        second.latitude, second.longitude = "-41.25", "173.2"
        with patch("places.search_places", return_value=[first, second]):
            self.field.insert(0, "Shared")
            until(self.root, lambda: bool(self.field.rows))
            self.key("<Down>")
            self.key("<Down>")
            self.key("<Up>")
            self.assertIsNone(self.panel.place)
            self.assertEqual(self.panel.inputs["GPS latitude"].get(), "")
            self.key("<Return>")
            self.assertEqual(self.panel.place.id, 10)
            self.assertFalse(self.field.popup.winfo_ismapped())
            self.field.set("Shared")
            until(self.root, lambda: self.field.tree.winfo_viewable())
            tree = self.field.tree
            x,y,w,h = tree.bbox("1")
            tree.event_generate("<ButtonPress-1>", x=x+5, y=y+h//2)
            tree.event_generate("<ButtonRelease-1>", x=x+5, y=y+h//2)
            self.assertEqual(self.panel.place.id, 20)
            self.assertEqual(self.panel.inputs["GPS longitude"].get(), "173.2")
            self.assertEqual(self.tab.fields, {})
            self.panel.inputs["GPS longitude"].set("0")
            self.assertIsNone(self.panel.place)
            self.assertEqual(self.field.get(), "")
            self.panel.apply.invoke()
            self.assertEqual(self.tab.fields, {"GPS latitude":"-41.25", "GPS longitude":"0"})
            self.tab.show_presets("Location")
            self.panel.clear_buttons["Location"].invoke()
            self.panel.apply.invoke()
            self.assertEqual(self.tab.fields, {})

    def test_small_high_dpi_dropdown_in_dark_mode_and_empty_result(self):
        self.create("1280x720", 2)
        self.app.set_theme("Dark")
        self.root.update()
        self.field.focus_force()
        with patch("places.search_places", return_value=[]):
            self.field.set("nowhere")
            until(self.root, lambda: self.field.notice.winfo_viewable())
            self.assertIn("enter coordinates", self.field.notice.cget("text"))
            self.key("<Escape>")
        rows = [example("Town " + str(index), "Region", index) for index in range(25)]
        with patch("places.search_places", return_value=rows):
            self.field.set("town")
            until(self.root, lambda: self.field.tree.winfo_viewable())
            popup = self.field.popup
            x, y = popup.winfo_rootx()-self.root.winfo_rootx(), popup.winfo_rooty()-self.root.winfo_rooty()
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)
            self.assertLessEqual(x+popup.winfo_width(), self.root.winfo_width())
            self.assertLessEqual(y+popup.winfo_height(), self.root.winfo_height())
            self.assertLess(int(self.field.tree.cget("height")), len(rows))
            for _ in range(12):
                self.key("<Down>")
            self.assertGreater(float(self.field.tree.yview()[0]), 0)
            self.key("<Return>")
            self.assertEqual(self.panel.place.id, 11)
            self.assertEqual(self.tab.fields, {})

    def test_small_light_dropdown_scrolls_and_reopens_without_committing_a_search(self):
        self.create("960x610", 1.25)
        self.app.set_theme("Light")
        self.root.update()
        self.field.focus_force()
        rows = [example("Village " + str(i), "District", i) for i in range(30)]
        with patch("places.search_places", return_value=rows):
            self.field.insert(0, "vil")
            self.key("<Down>")  # Retain navigation even if the debounced query is still running.
            until(self.root, lambda: self.field.tree.winfo_viewable())
            self.assertEqual(self.field.tree.selection(), ("0",))
            self.key("<Up>")
            self.assertEqual(self.field.tree.selection(), ("0",))
            self.field.tree.event_generate("<MouseWheel>", delta=-240)
            self.root.update()
            self.assertGreater(self.field.tree.yview()[0], 0)
            self.key("<Escape>")
            self.assertFalse(self.field.popup.winfo_ismapped())
            self.assertEqual(self.field.get(), "vil")
            self.field.insert("end", "lage")
            until(self.root, lambda: self.field.shown_query == "village")
            self.root.geometry("1024x640")
            self.root.update()
            self.assertEqual(self.field.popup.winfo_rootx(), self.field.winfo_rootx())
            self.assertEqual(self.tab.fields, {})
            self.key("<Return>")
            self.assertEqual(self.panel.place.id, 0)
            self.assertTrue(self.field.selection_present())
            self.field.event_generate("<KeyPress-a>")
            self.field.event_generate("<KeyRelease-a>")
            until(self.root, lambda: self.field.shown_query == "a")
            self.assertEqual(self.tab.fields, {})


if __name__ == "__main__":
    unittest.main()
# SPDX-License-Identifier: MPL-2.0
