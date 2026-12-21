"""Source fingerprints, in-flight substitution, locked publication and metadata-only edits."""
import hashlib
import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

import photos
from app import App
from editing import EditHistory, Rectangle
from fields import PhotoError
from synthetic_profiles import ExportOptions
from tests.gui_session import add_field, until
from tests.preset_session import open_editor


class SourceIdentityTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.dest = self.folder / "dest"
        self.dest.mkdir()
        self.path = self.folder / "contact.png"
        self.frame = Image.new("RGB", (109, 73), "white")
        self.frame.paste("red", (21, 11, 79, 25))
        self.frame.save(self.path, compress_level=0)
        self.original = self.path.read_bytes()
        self.moved = self.folder / "later.png"
        revised = Image.new("RGB", self.frame.size, "white")
        revised.paste("red", (21, 46, 79, 60))
        revised.save(self.moved, compress_level=0)
        self.assertEqual(len(self.original), self.moved.stat().st_size)

    def start(self):
        self.root = tk.Tk()
        self.app = App(self.root, settings_path=self.folder / "prefs.json")
        self.app.tabs.select(self.app.clean)
        self.app.edit.show_view("Edit metadata")
        self.addCleanup(self.app.close)
        self.tab = self.app.clean
        self.tab.folder = self.dest

    def replace(self):
        st = self.path.stat()
        self.path.write_bytes(self.moved.read_bytes())
        os.utime(self.path, ns=(st.st_atime_ns, st.st_mtime_ns))

    def test_empty_undo_stack_and_plain_plan_both_retain_original_pixels(self):
        h = EditHistory()
        h.prepare_source(self.frame)
        reopened = h.copy_for_reopen()
        self.assertFalse(reopened.can_undo or reopened.can_redo)
        with Image.open(self.moved) as other:
            for action in (reopened.prepare_source, h.snapshot().compose):
                with self.assertRaisesRegex(PhotoError, "Source changed"):
                    action(other)
        self.assertEqual(h.snapshot(), reopened.snapshot())
        self.assertEqual(reopened.prepare_source(self.frame.copy()).tobytes(), self.frame.tobytes())

    def test_no_extra_source_digest_per_stroke_or_undo(self):
        h = EditHistory()
        h.prepare_source(self.frame)
        current = self.frame
        with patch("editing.pixel_digest", side_effect=AssertionError("rehashed immutable frame")):
            for i in range(15):
                current = h.commit(self.frame, current, Rectangle((i, i, i+9, i+10), "black"))
            h.redo(self.frame, h.undo(self.frame))
        self.assertEqual(photos.render_photo(self.path).tobytes(), self.frame.tobytes())

    @unittest.skipUnless(os.name == "nt", "Windows file sharing")
    def test_windows_blocks_write_and_rename_during_background_decode_and_publication(self):
        self.start()
        stages = []
        decode, publish = photos.decode_pixels, photos._publish

        def attempt(stage):
            for write in (lambda: self.path.write_bytes(b"replaced"), lambda: self.moved.replace(self.path)):
                with self.assertRaises(PermissionError):
                    write()
            stages.append(stage)

        def decoding(stream, header):
            attempt("decode")
            return decode(stream, header)

        def publishing(*args):
            attempt("publish")
            return publish(*args)

        with patch("photos.decode_pixels", decoding):
            self.tab.open_paths([self.path])
            until(self.root, lambda: self.tab.preview.image is not None)
        self.assertEqual(self.tab.sources[self.path].digest, hashlib.sha256(self.original).digest())
        with patch("photos._publish", publishing):
            self.tab.save.invoke()
            until(self.root, lambda: not self.tab.busy)
        self.assertEqual(stages, ["decode", "publish"])
        with Image.open(self.tab.receipts[self.path].destination) as im:
            self.assertEqual(im.tobytes(), self.frame.tobytes())
        self.assertEqual(self.original, self.path.read_bytes())
        self.replace()  # No lifetime lock while editing.

    def test_source_substituted_after_output_verification_does_not_publish_png_or_jpeg(self):
        self.start()
        self.tab.open_paths([self.path])
        until(self.root, lambda: self.tab.preview.image is not None)
        self.tab.preview.commit(Rectangle((20, 10, 80, 26), "black"))
        verify = photos.verify
        for fmt in ("PNG", "JPEG"):
            self.path.write_bytes(self.original)
            self.tab.output.set_options(ExportOptions(output_format=fmt))
            reached = []
            def swap(*args, **kwargs):
                result = verify(*args, **kwargs)
                self.replace()
                reached.append(True)
                return result
            with self.subTest(format=fmt), patch("photos.verify", swap):
                self.tab.save.invoke()
                until(self.root, lambda: not self.tab.busy)
                self.assertEqual(reached, [True])
                self.assertIn("Source changed", self.tab.failed[self.path])
                self.assertFalse(self.tab.receipts)
                self.assertFalse(list(self.dest.iterdir()))
                self.assertTrue(self.tab.dirty(self.path))

    def test_collection_substitution_during_first_save_is_per_item_even_if_never_selected(self):
        self.start()
        other = self.folder / "ok.png"
        self.frame.save(other)
        self.tab.open_paths([other, self.path])
        until(self.root, lambda: self.tab.preview.image is not None)
        save = photos.save_copy
        def during(*args, **kwargs):
            self.replace()
            return save(*args, **kwargs)
        with patch("clean_workspace.save_copy", during):
            self.tab.save.invoke()
            until(self.root, lambda: not self.tab.busy)
        self.assertEqual(set(self.tab.receipts), {other})
        self.assertIn("Source changed", self.tab.failed[self.path])
        self.assertIn("1 of 2", self.tab.save_summary)
        self.assertEqual(len(list(self.dest.iterdir())), 1)
        with Image.open(self.tab.receipts[other].destination) as im:
            self.assertEqual(im.tobytes(), self.frame.tobytes())

    def test_same_pixels_different_tags_cannot_be_inspected_or_reviewed_as_original(self):
        self.start()
        self.tab.open_paths([self.path])
        until(self.root, lambda: self.tab.preview.image is not None)
        exif = Image.Exif()
        exif[270] = "Changed private caption"
        self.frame.save(self.path, exif=exif)
        self.tab.preview.toggle.invoke()
        until(self.root, lambda: "Source changed" in self.tab.preview.note.get())
        self.assertFalse(self.tab.preview.rows)
        self.tab.preview.toggle.invoke()
        self.tab.review.invoke()
        until(self.root, lambda: bool(self.tab.review_error))
        self.assertIn("Source changed", self.tab.review_text.get())
        self.assertTrue(self.tab.save.instate(["disabled"]))
        self.assertIsNone(self.tab.report)
        self.assertIsNone(self.tab.review_digest)

    def test_metadata_fields_and_guarded_navigation_survive_swaps_png_and_jpeg(self):
        self.start()
        for fmt in ("PNG", "JPEG"):
            with self.subTest(format=fmt):
                src = photos.save_copy(self.frame, {"Title": "First"}, self.folder,
                                       edited=True, output_format=fmt)
                substitute = photos.save_copy(self.frame, {"Title": "Other"}, self.folder,
                                              edited=True, output_format=fmt)
                tab = open_editor(self.root, self.app, src)
                add_field(tab, "Description", "Fictional · 東京")
                tab.output.set_options(ExportOptions(output_format=fmt))
                original = src.read_bytes()
                stamp = src.stat()
                src.write_bytes(substitute.read_bytes())
                os.utime(src, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
                self.assertEqual(len(original), src.stat().st_size)
                files = set(self.folder.iterdir())
                left = []
                tab.save_edit(lambda: left.append(True))
                until(self.root, lambda: not tab.busy)
                self.assertFalse(left)
                self.assertIn("Source changed", tab.status.get())
                self.assertEqual(files, set(self.folder.iterdir()))
                self.assertFalse(tab.receipt)
                self.assertTrue(tab.has_unsaved())
                self.assertEqual(tab.fields["Title"], "First")
                src.write_bytes(original)
                tab.save.invoke()
                until(self.root, lambda: not tab.busy)
                self.assertTrue(tab.receipt)
                _, fields = photos.open_copy(tab.receipt.destination)
                self.assertEqual(fields, {"Description": "Fictional · 東京", "Title": "First"})
                self.assertEqual(original, src.read_bytes())

# SPDX-License-Identifier: MPL-2.0
