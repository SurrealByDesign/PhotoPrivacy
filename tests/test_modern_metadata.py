"""Exercise the visible accordion, anchored place picker and compact metadata workspace."""

import tempfile
import tkinter as tk
import unittest
from pathlib import Path

from PIL import Image

from app import App
from fields import CUSTOM_PREFIX
from tests.gui_session import until
from tests.preset_session import open_editor
from ui_common import display_scale


class MetadataWorkspaceTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        folder = Path(self.folder.name)
        path = folder / "Example.png"
        Image.new("RGB", (200, 120), "#b3ced7").save(path)
        self.root = tk.Tk()
        self.app = App(self.root, settings_path=folder / "appearance.json")
        self.app.tabs.select(self.app.clean)
        self.app.edit.show_view("Edit metadata")
        self.addCleanup(self.app.close)
        self.root.geometry("1280x720")
        self.tab = open_editor(self.root, self.app, path)

    def test_location_suggestions_are_visible_and_only_committed_on_apply(self):
        tab = self.tab
        self.assertTrue(tab.scroller.viewport.winfo_viewable())
        self.assertGreater(tab.add.winfo_rootx(), tab.left.winfo_rootx())
        tab.section_buttons["Location"].invoke()
        tab.section_actions[-1].invoke()
        panel = tab.presets
        picker = panel.place_box
        until(self.root, picker.winfo_viewable)
        picker.focus_force()
        self.root.update()
        picker.insert(0, "Paris")
        until(self.root, lambda: picker.tree.winfo_ismapped() and len(picker.rows) > 1)
        self.assertTrue(tab.preview.canvas.winfo_ismapped())
        self.assertTrue(panel.apply.winfo_ismapped())
        self.assertTrue(tab.save.instate(["disabled"]))
        self.assertEqual(tab.fields, {})
        paris = next((i, p) for i, p in enumerate(picker.rows) if p.id == 2988507)
        picker.tree.selection_set(str(paris[0]))
        picker.tree.focus_force()
        self.root.update()
        picker.tree.event_generate("<Return>")
        self.assertEqual(panel.inputs["GPS latitude"].get(), paris[1].latitude)
        self.assertEqual(tab.fields, {})
        tab.close_presets()
        self.assertEqual(tab.fields, {})
        tab.show_presets("Location")
        self.assertEqual(panel.inputs["GPS latitude"].get(), "")
        self.assertEqual(panel.place_box.get(), "")

    def test_custom_name_routes_to_same_form_and_narrow_view_keeps_both_panes_reachable(self):
        tab = self.tab
        tab.section_buttons["Additional metadata"].invoke()
        tab.section_actions[0].invoke()
        self.assertTrue(tab.form_open)
        self.assertEqual(tab.custom_name.get(), "")
        tab.custom_name.insert(0, "Project")
        tab.value.insert("1.0", "Montréal")
        tab.apply.invoke()
        self.assertEqual(tab.fields, {CUSTOM_PREFIX + "Project": "Montréal"})
        self.root.update()
        self.assertTrue(tab.preview.canvas.winfo_ismapped())
        self.assertTrue(tab.list.winfo_ismapped())
        self.root.minsize(1, 1)
        self.root.geometry(f"{int(600 * display_scale(tab))}x600")
        until(self.root, lambda: tab.single_pane and tab.switch_pane.winfo_ismapped())
        self.assertTrue(tab.left.winfo_ismapped())
        self.assertFalse(tab.right.winfo_ismapped())
        tab.switch_pane.invoke()
        self.root.update()
        self.assertTrue(tab.list.winfo_ismapped())
        self.assertTrue(tab.save.winfo_ismapped())
        tab.switch_pane.invoke()
        self.root.update()
        self.assertTrue(tab.section_buttons["Additional metadata"].winfo_ismapped())


if __name__ == "__main__":
    unittest.main()
# SPDX-License-Identifier: MPL-2.0
