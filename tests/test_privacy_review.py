import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, PngImagePlugin

from app import App
from tests.gui_session import until


class PrivacyReviewTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.path = self.folder / "source.png"
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = App(self.root)
        self.app.tabs.select(self.app.clean)
        self.app.edit.show_view("Edit metadata")
        self.addCleanup(self.app.close)
        self.tab = self.app.clean
        self.tab.folder = self.folder
        self.write_source("Example", "red")
        self.tab.open_paths([self.path])
        until(self.root, lambda: self.tab.preview.image is not None)
        self.tab.review.invoke()
        until(self.root, lambda: self.tab.report is not None)

    def write_source(self, text, color):
        metadata = PngImagePlugin.PngInfo()
        metadata.add_itxt("Description", text)
        Image.new("RGB", (75, 34), color).save(self.path, pnginfo=metadata)

    def save_review(self):
        self.tab.save.invoke()
        until(self.root, lambda: not self.tab.busy)

    def test_verification_receipt_matches_only_the_saved_review(self):
        self.assertIn("Pending export", self.tab.review_text.get())
        self.assertIn("Descriptive text", self.tab.review_text.get())
        self.save_review()
        self.assertIn("Verified at save", self.tab.review_text.get())
        self.assertIn("Removed source categories", self.tab.review_text.get())
        output = self.folder / "photo-001.png"
        with Image.open(output) as image:
            self.assertEqual(image.size, (75, 34))
            self.assertEqual(image.info, {})
        self.tab.review.invoke()
        self.tab.rotate_right.invoke()
        self.tab.review.invoke()
        until(self.root, lambda: self.tab.report is not None)
        self.assertIn("Pending export", self.tab.review_text.get())
        self.assertIn("34 × 75 px", self.tab.review_text.get())

    def test_metadata_change_to_reviewed_source_aborts_publication(self):
        self.write_source("Updated synthetic description", "red")
        self.save_review()
        self.assertIn("Source changed", self.tab.status.get())
        self.assertIn("Copy not saved", self.tab.review_text.get())
        self.assertEqual(list(self.folder.iterdir()), [self.path])

    def test_same_rgb_bytes_in_different_dimensions_abort_export(self):
        self.tab.leave_review()
        Image.new("RGB", (34, 75), "red").save(self.path)
        self.save_review()
        self.assertIn("Source changed", self.tab.status.get())
        self.assertEqual(list(self.folder.iterdir()), [self.path])

    def test_failed_publication_clears_previous_success(self):
        from fields import PhotoError
        self.save_review()
        with patch("clean_workspace.save_copy", side_effect=PhotoError("Synthetic verification failure")):
            self.save_review()
        self.assertIn("Copy not saved", self.tab.review_text.get())
        self.assertNotIn("Verified at save", self.tab.review_text.get())
        self.assertEqual(len(list(self.folder.glob("photo-*.png"))), 1)

    def test_review_saves_only_selected_photo_with_another_draft_in_batch(self):
        other = self.folder / "second.png"
        Image.new("RGB", (22, 14), "blue").save(other)
        self.tab.leave_review()
        self.tab.preview.start_crop()
        self.tab.open_paths([other], append=True)
        until(self.root, lambda: self.tab.preview.path == other and self.tab.preview.image is not None)
        self.assertTrue(self.tab.save.instate(["disabled"]))
        self.tab.review.invoke()
        until(self.root, lambda: self.tab.report is not None)
        self.save_review()
        with Image.open(self.folder / "photo-001.png") as saved:
            self.assertEqual(saved.getpixel((0, 0)), (0, 0, 255))
        self.assertFalse((self.folder / "photo-002.png").exists())
        self.assertIn(self.path, self.tab.preview.drafts)
# SPDX-License-Identifier: MPL-2.0
