"""Session photo management, layout and readable verification receipts."""

import hashlib
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageTk, PngImagePlugin

from app import App
from fields import PhotoError
from tests.gui_session import until


class CleanWorkspaceTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.root = tk.Tk()
        original_scale = self.root.tk.call("tk", "scaling")
        self.root.tk.call("tk", "scaling", 96 / 72)
        self.app = App(self.root, settings_path=self.folder / "preferences.json")
        self.app.tabs.select(self.app.clean)
        self.app.edit.show_view("Edit metadata")
        self.addCleanup(self.app.close)
        self.addCleanup(self.root.tk.call, "tk", "scaling", original_scale)
        self.tab = self.app.clean
        self.root.geometry("1200x740+5+5")
        self.root.update()

    def photo(self, name, color):
        path = self.folder / name
        meta = PngImagePlugin.PngInfo()
        meta.add_itxt("Description", "Synthetic description")
        Image.new("RGB", (87, 43), color).save(path, pnginfo=meta)
        return path

    def test_collection_thumbnails_edit_status_remove_and_return_to_empty(self):
        first, second = self.photo("one.png", "red"), self.photo("two.png", "blue")
        originals = {p: hashlib.sha256(p.read_bytes()).digest() for p in (first, second)}
        tab = self.tab
        self.assertTrue(tab.empty.winfo_ismapped())
        tab.open_paths([first])
        until(self.root, lambda: tab.preview.image is not None)
        self.assertFalse(tab.collection.winfo_ismapped())
        self.assertGreaterEqual(tab.preview.canvas.winfo_height(), self.root.winfo_height()*.65)
        tab.rotate_right.invoke()
        self.assertIn("1 edit", tab.list.set("0", "Result"))
        tab.open_paths([second], append=True)
        until(self.root, lambda: tab.preview.path == second and all(
            tab.collection.images.get(p, (None, None))[1] for p in (first, second)))
        self.assertTrue(tab.collection.winfo_ismapped())
        self.assertFalse(tab.preview.can_undo)
        def content_size(path):
            image = ImageTk.getimage(tab.collection.images[path][1])
            left, top, right, bottom = image.getchannel("A").getbbox()
            self.assertLess(right, image.width)
            return right-left, bottom-top
        width, height = content_size(first)
        self.assertLess(width, height)
        width, height = content_size(second)
        self.assertGreater(width, height)
        tab.collection.remove.invoke()
        until(self.root, lambda: tab.preview.path == first and tab.preview.image is not None)
        self.assertFalse(tab.collection.winfo_ismapped())
        self.assertNotIn(second, tab.collection.images)
        self.assertEqual(tab.preview.image.size, (43, 87))
        self.assertTrue(tab.preview.can_undo)
        tab.photo_toggle.invoke()
        with patch("clean_workspace.unsaved_choice", return_value="cancel"):
            tab.collection.remove.invoke()
        self.assertEqual(tab.paths, [first])
        with patch("clean_workspace.unsaved_choice", return_value="discard"):
            tab.collection.remove.invoke()
        self.root.update()
        self.assertTrue(tab.empty.winfo_ismapped())
        self.assertFalse(tab.collection.images)
        self.assertEqual(originals, {p: hashlib.sha256(p.read_bytes()).digest() for p in originals})
        self.assertEqual(set(p.name for p in self.folder.iterdir()), {"one.png", "two.png", "preferences.json"})

    def test_review_reports_source_then_removed_categories_and_opens_verified_folder(self):
        tab = self.tab
        path = self.photo("described.png", "green")
        tab.open_paths([path])
        until(self.root, lambda: tab.preview.image is not None)
        with patch("clean_workspace.filedialog.askdirectory", return_value=str(self.folder)):
            tab.destination.invoke()
        self.assertEqual(tab.folder_text.get(), self.folder.name)
        tab.review.invoke()
        until(self.root, lambda: tab.report is not None)
        text = lambda: tab.summary.get("1.0", "end")
        self.assertIn("Pending export", text())
        self.assertIn("Descriptive text\tDetected", text())
        self.assertIn("GPS location\tNo match", text())
        self.assertIn("only to readable source tags", text())
        self.assertNotIn("IHDR", text())
        tab.review_panel.expand.invoke()
        self.assertIn("IHDR", text())
        tab.save.invoke()
        self.assertIn("Verifying copy", text())
        until(self.root, lambda: not tab.busy)
        self.assertIn("Verified clean copy", text())
        self.assertIn("Descriptive text\tRemoved", text())
        self.assertIn("photo-001.png", text())
        self.assertTrue(tab.review_panel.reveal.winfo_ismapped())
        with patch("clean_workspace.subprocess.Popen") as reveal:
            tab.review_panel.reveal.invoke()
            until(self.root, lambda: reveal.called)
        reveal.assert_called_once_with(["explorer.exe", "/select,", str(self.folder / "photo-001.png")])

    def test_source_inspection_failure_keeps_verification_and_unknown_categories_distinct(self):
        tab = self.tab
        tab.folder = self.folder
        tab.open_paths([self.photo("sample.png", "green")])
        until(self.root, lambda: tab.preview.image is not None)
        with patch("clean_workspace.source_report", side_effect=PhotoError("Unavailable")):
            tab.review.invoke()
            until(self.root, lambda: tab.review_error)
        tab.save.invoke()
        until(self.root, lambda: not tab.busy)
        text = tab.summary.get("1.0", "end")
        self.assertIn("Verified clean copy", text)
        self.assertIn("Source inspection unavailable", text)
        self.assertNotIn("Descriptive text\tRemoved", text)

# SPDX-License-Identifier: MPL-2.0
