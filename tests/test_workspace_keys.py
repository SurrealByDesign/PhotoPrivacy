import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from app import App
from tests.gui_session import until


class WorkspaceShortcutTests(unittest.TestCase):
    def test_shortcuts_follow_the_active_tab_and_actual_undo_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            source = folder / "fixture.png"
            Image.new("RGB", (1200, 800), "yellow").save(source)
            root = tk.Tk()
            app = App(root)
            app.tabs.select(app.clean)
            app.edit.show_view("Edit metadata")
            try:
                tab, canvas = app.clean, app.clean.preview.canvas
                root.update()
                def key(sequence):
                    target = canvas if canvas.winfo_ismapped() else tab.empty_open
                    target.focus_force()
                    target.event_generate(sequence)
                    root.update()
                with patch("app.filedialog.askopenfilenames", return_value=[str(source)]):
                    key("<Control-o>")
                until(root, lambda: tab.preview.image is not None)
                tab.rotate_right.invoke()
                self.assertEqual(tab.preview.image.size, (800, 1200))
                for redo in ("<Control-y>", "<Control-Shift-Z>"):
                    key("<Control-z>")
                    self.assertEqual(tab.preview.image.size, (1200, 800))
                    key(redo)
                    self.assertEqual(tab.preview.image.size, (800, 1200))
                key("<Control-Key-1>")
                self.assertEqual(tab.preview.zoom_text.get(), "100%")
                key("<Control-Key-0>")
                self.assertLess(tab.preview.view_scale()[0], 1)
                tab.tool_buttons["crop"].invoke()
                key("<Escape>")
                self.assertFalse(tab.preview.pending)
                tab.review.invoke()
                key("<Escape>")
                self.assertFalse(tab.preview.reviewing)
                with patch("app.filedialog.askdirectory", return_value=str(folder)):
                    tab.destination.invoke()
                key("<Control-s>")
                until(root, lambda: not tab.busy)
                clean = folder / "photo-001.png"
                with Image.open(clean) as output:
                    self.assertEqual(output.size, (800, 1200))
                app.tabs.select(app.edit)
                root.update()
                with patch("app.filedialog.askopenfilename", return_value=str(clean)):
                    app.edit.open_button.focus_force()
                    app.edit.open_button.event_generate("<Control-o>")
                    root.update()
                until(root, lambda: app.edit.path == clean)
                app.edit.open_button.event_generate("<Control-s>")
                until(root, lambda: (folder / "photo-edited-001.png").exists() and not app.edit.busy)
            finally:
                app.close()
# SPDX-License-Identifier: MPL-2.0
