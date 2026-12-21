"""Desktop appearance, privacy of preferences and the supported layout matrix."""
import json
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image

from app import App
from appearance import DARK, LIGHT, palette, read_preferences, write_preferences
from tests.gui_session import until
from tests.preset_session import open_editor
from ui_common import confirm_discard


class PreferenceTests(unittest.TestCase):
    def test_only_valid_interface_choices_survive_on_disk(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "prefs" / "appearance.json"
            write_preferences(path, {"theme": "Dark", "photos_expanded": True,
                                     "recent_files": ["private-photo.png"], "caption": "private"})
            expected = {"theme": "Dark", "photos_expanded": True}
            self.assertEqual(json.loads(path.read_text()), expected)
            self.assertEqual(read_preferences(path), expected)
            write_preferences(path, {"theme": "Other", "photos_expanded": 1})
            self.assertEqual(read_preferences(path), {})
            path.write_text("broken")
            self.assertEqual(read_preferences(path), {})


class DesktopAppearanceTests(unittest.TestCase):
    def make_app(self, path, factor=None):
        root = tk.Tk()
        root.original_test_scaling = root.tk.call("tk", "scaling")
        if factor is not None:
            root.tk.call("tk", "scaling", factor * 96 / 72)
        app = App(root, settings_path=path)
        app.tabs.select(app.clean)
        app.edit.show_view("Edit metadata")
        root.update()
        return root, app

    def close_app(self, app):
        # Tk's Windows scaling is display-wide and outlives a root interpreter.
        app.root.tk.call("tk", "scaling", app.root.original_test_scaling)
        app.close()

    def test_system_mode_and_keyboard_navigation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "appearance.json"
            with patch("appearance.system_dark", return_value=False):
                root, app = self.make_app(path)
                try:
                    self.assertIs(palette(root), LIGHT)
                    root.focus_force()
                    root.event_generate("<Alt-Key-2>")
                    root.update()
                    self.assertEqual(app.tabs.select(), str(app.edit))
                    root.event_generate("<Alt-Key-3>")
                    root.event_generate("<F1>")
                    root.update()
                    self.assertEqual(app.tabs.select(), str(app.clean))
                    self.assertTrue(app.help_window.winfo_ismapped())
                    app.help_window.destroy()
                    with patch("appearance.system_dark", return_value=True):
                        root.after_cancel(app.system_timer)
                        app.check_system()
                        self.assertIs(palette(root), DARK)
                    combo = app.appearance_button
                    combo.tk.call("ttk::combobox::Post", combo)
                    root.update()
                    popup_list = str(combo) + ".popdown.f.l"
                    self.assertEqual(root.tk.call(popup_list, "cget", "-background"), DARK.panel)
                    combo.tk.call("ttk::combobox::Unpost", combo)
                    combo.set("Light")
                    combo.event_generate("<<ComboboxSelected>>")
                    root.update()
                    self.assertIs(palette(root), LIGHT)
                    self.assertEqual(read_preferences(path), {"theme": "Light"})
                finally:
                    self.close_app(app)

            with patch("appearance.system_dark", return_value=True):
                root, app = self.make_app(path)
                try:
                    self.assertIs(palette(root), LIGHT)
                finally:
                    self.close_app(app)

    def test_destructive_dialog_closes_safely_with_escape(self):
        with tempfile.TemporaryDirectory() as directory:
            root, app = self.make_app(Path(directory) / "appearance.json")
            try:
                app.set_theme("Dark")
                def cancel():
                    dialog = next(w for w in root.winfo_children() if isinstance(w,tk.Toplevel))
                    dialog.focus_force()
                    dialog.event_generate("<Escape>")
                root.after(100, cancel)
                self.assertFalse(confirm_discard(app.clean, "Reset image?", "Discard the edits?", "Reset image"))
            finally:
                self.close_app(app)
    def assert_in_window(self, root, widget):
        if not widget.winfo_ismapped():
            ancestor = widget
            chain = []
            while ancestor is not None:
                chain.append((ancestor.winfo_name(), ancestor.winfo_geometry(), ancestor.winfo_manager()))
                ancestor = ancestor.master
            self.fail(f"Control is hidden: {chain}")
        x = widget.winfo_rootx() - root.winfo_rootx()
        y = widget.winfo_rooty() - root.winfo_rooty()
        self.assertGreaterEqual(min(x, y), 0, str(widget))
        self.assertLessEqual(x + widget.winfo_width(), root.winfo_width(), str(widget))
        self.assertLessEqual(y + widget.winfo_height(), root.winfo_height(), str(widget))
        self.assertGreaterEqual(widget.winfo_width() + 1, widget.winfo_reqwidth(), str(widget))

    def test_toolbar_and_primary_actions_at_sixteen_size_scale_pairs(self):
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory)
            path = folder / "sample.png"
            Image.new("RGB", (320, 180), "#347b69").save(path)
            for factor in (1, 1.25, 1.5, 2):
                root, app = self.make_app(folder / "appearance.json", factor)
                try:
                    root.maxsize(3200, 2000)
                    open_editor(root, app, path)
                    clean = app.clean
                    app.tabs.select(clean)
                    clean.open_paths([path])
                    until(root, lambda: clean.preview.image is not None)
                    for width, height in ((1280, 720), (1366, 768), (1920, 1080), (2560, 1440)):
                        with self.subTest(scale=factor, width=width, height=height):
                            root.geometry(f"{width}x{height}+0+0")
                            app.tabs.select(clean)
                            root.update()
                            self.assertEqual((root.winfo_width(), root.winfo_height()), (width, height))
                            for w in (*app.nav_buttons, app.appearance_button, clean.choose, clean.add,
                                      clean.rotate_left, clean.rotate_right, clean.undo, clean.redo,
                                      clean.reset_image, clean.review, clean.save,
                                      *clean.tool_buttons.values(), clean.photo_toggle,
                                      clean.destination, *clean.zoom_buttons):
                                self.assert_in_window(root, w)
                            self.assertGreater(clean.preview.canvas.winfo_height(), height * .35)
                            app.tabs.select(app.edit)
                            root.update()
                            for w in (app.edit.open_button, app.edit.save, app.edit.add):
                                self.assert_in_window(root, w)
                finally:
                    self.close_app(app)


if __name__ == "__main__":
    unittest.main()
# SPDX-License-Identifier: MPL-2.0
