"""Drive the same export dialogs used by Clean photos, Edit metadata and Batch Clean."""

from pathlib import Path
import tempfile
import tkinter as tk
from tkinter import ttk
import unittest

from PIL import Image

from app import Jobs
from appearance import use_theme
from export_settings import ExportSettings
from synthetic_profiles import DATE, GROUPS, LOCATION, PLACE, SYNTHETIC_DESCRIPTION
from tests.gui_session import until


class ExportSettingsTests(unittest.TestCase):
    def start(self, mode, theme="Light"):
        root = tk.Tk()
        self.addCleanup(root.destroy)
        root.geometry("1000x650+4+4")
        use_theme(root, theme)
        self.jobs = jobs = Jobs(root)
        self.addCleanup(jobs.close)
        frame = ttk.Frame(root)
        frame.pack(fill="both", expand=True)
        self.settings = ExportSettings(frame, jobs, mode=mode)
        self.settings.pack()
        self.root = root
        root.update()
        return self.settings

    def test_naming_and_synthetic_choices_are_independent_and_cancel_discards_draft(self):
        settings = self.start("batch")
        self.assertEqual(settings.options.output_format, "PNG")
        dialog = settings.open_dialog()
        self.root.update()
        self.assertFalse(dialog.jpeg.winfo_ismapped())
        self.assertFalse(dialog.right.winfo_ismapped())
        self.assertIn("photo-000001.png", dialog.example.get())
        dialog.random_names.set(True)
        self.assertRegex(dialog.example.get(), r"[0-9a-f]{24}\.png")
        self.assertFalse(dialog.synthetic.get())
        dialog.close()
        self.assertFalse(settings.options.random_names)
        dialog = settings.open_dialog()
        dialog.synthetic.set(True)
        for group in GROUPS:
            dialog.groups[group].set(False)
        until(self.root, lambda: dialog.preview is not None)
        self.assertEqual(dict(dialog.preview.fields), {"Description": SYNTHETIC_DESCRIPTION})
        self.assertFalse(dialog.random_names.get())
        dialog.shared.set(True)
        dialog.apply.invoke()
        self.assertTrue(settings.options.shared)
        self.assertEqual(settings.options.fields_for(10), {"Description": SYNTHETIC_DESCRIPTION})

    def test_selected_town_live_preview_matches_the_applied_profile(self):
        settings = self.start("batch", "Dark")
        dialog = settings.open_dialog()
        dialog.synthetic.set(True)
        dialog.groups[LOCATION].set(True)
        dialog.scope.set(PLACE)
        box = dialog.place_box
        self.root.update()
        box.focus_force()
        self.root.update()
        box.insert(0, "Lebanon MO")
        until(self.root, lambda: box.rows and box.rows[0].id == 4394794)
        self.assertTrue(dialog.apply.instate(["disabled"]))
        box.event_generate("<Down>")
        box.event_generate("<Return>")
        until(self.root, lambda: dialog.preview is not None)
        dialog.groups[DATE].set(True)
        dialog.date_from.set("2022-02-29")
        self.assertTrue(dialog.apply.instate(["disabled"]))
        dialog.date_from.set("2024-02-29")
        dialog.date_to.set("2024-02-29")
        until(self.root, lambda: dialog.preview is not None)
        self.assertTrue(dict(dialog.preview.fields)["Capture date/time"].startswith("2024-02-29 "))
        dialog.another.invoke()
        until(self.root, lambda: dialog.preview is not None)
        shown = dict(dialog.preview.fields)
        self.assertEqual((shown["GPS latitude"], shown["GPS longitude"]), ("37.6806", "-92.66379"))
        dialog.apply.invoke()
        self.assertEqual(settings.options.fields_for(0), shown)

    def test_jpeg_encoding_controls_numeric_validation_and_preserve_switch(self):
        settings = self.start("edit")
        with tempfile.TemporaryDirectory() as temp:
            source = Path(temp) / "input.JPEG"
            Image.new("RGB", (3, 4)).save(source)
            settings.set_source(source)
            dialog = settings.open_dialog()
            dialog.format.set("Match original format")
            self.root.update()
            self.assertTrue(dialog.keep.winfo_viewable())
            self.assertFalse(dialog.jpeg.winfo_viewable())
            dialog.preserve_jpeg.set(False)
            self.root.update()
            self.assertTrue(dialog.jpeg.winfo_viewable())
            self.assertEqual(dialog.quality.get(), "95")
            dialog.quality.set("101")
            dialog.apply.invoke()
            self.assertIsNotNone(settings.dialog)
            self.assertIn("100", dialog.message.get())
            dialog.quality.set("12")
            self.assertEqual(dialog.slider_value.get(), 12)
            dialog.optimize.set(True)
            dialog.apply.invoke()
            self.assertIsNone(settings.dialog)
            self.assertEqual(settings.options.quality, 12)
            self.assertTrue(settings.options.optimize)
            self.assertFalse(settings.options.preserve_jpeg)
# SPDX-License-Identifier: MPL-2.0
