"""A pending choice belongs to the source that the user actually saw (RC4 finding 04)."""

import os
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw

from app import App
from editing import BlurBrush, BlurRect, Brush, Stamp
from tests.gui_session import until


MASK = (6, 8, 132, 34)
KEEP = (0, 40, 192, 96)


def directory_entry(y):
    image = Image.new("RGB", (192, 96), "white")
    draw = ImageDraw.Draw(image)
    draw.text((12, y), "Kai · kai@example.org", fill="red")
    draw.rectangle((151, 70, 163, 80), fill="navy")
    return image


class SourceSessionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.out = self.folder / "copies"
        self.out.mkdir()
        self.a, self.b = self.folder / "contact.png", self.folder / "other.png"
        self.first, self.second = directory_entry(14), Image.new("RGB", (93, 74), "#237950")
        self.first.save(self.a, compress_level=0)
        self.second.save(self.b)
        self.original = self.a.read_bytes()
        self.root = tk.Tk()
        self.app = App(self.root, settings_path=self.folder / "settings.json")
        self.app.tabs.select(self.app.clean)
        self.app.edit.show_view("Edit metadata")
        self.addCleanup(self.app.close)
        self.tab = self.app.clean
        self.p = self.tab.preview
        self.tab.folder = self.out
        self.tab.open_paths([self.a, self.b])
        self.wait(self.a)

    def wait(self, path=None):
        until(self.root, lambda: not self.tab.loading and not self.tab.busy
              and not self.tab.pending_checks and (path is None or self.p.path == path))

    def pick(self, path):
        row = str(self.tab.paths.index(path))
        self.tab.list.focus(row)
        self.tab.list.selection_set(row)
        self.wait(path)

    def draw(self, box=MASK, tool="rectangle"):
        self.tab.tool_buttons[tool].invoke()
        if tool == "blur":
            self.p.blur_mode.set("Rectangle")
            self.p.option_changed()
        self.root.update()
        for event, point in (("<ButtonPress-1>", box[:2]), ("<B1-Motion>", box[2:]),
                             ("<ButtonRelease-1>", box[2:])):
            x, y = map(round, self.p.to_screen(*point))
            self.p.canvas.event_generate(event, x=x, y=y)
        self.root.update()
        self.assertEqual(self.p.drafts[self.a], box)

    def replace_contact(self):
        # Wait for thumbnail readers to release their short Windows read leases.
        # The concurrent writer case has a separate test in test_rc5_identity.
        replacement = directory_entry(56)
        until(self.root, lambda: self.tab.collection.pending is None)
        before = self.a.stat()
        replacement.save(self.a, compress_level=0)
        os.utime(self.a, ns=(before.st_atime_ns, before.st_mtime_ns))
        self.assertNotEqual(self.original, self.a.read_bytes())
        self.assertEqual(before.st_size, self.a.stat().st_size)
        self.assertEqual(before.st_mtime_ns, self.a.stat().st_mtime_ns)

    def guarded_close(self):
        self.app.tabs.select(self.app.batch)
        self.root.update()
        with patch("clean_workspace.unsaved_choice", return_value="save") as prompt, patch.object(
                self.app, "close") as close:
            self.app.request_close()
            self.wait()
            prompt.assert_called_once()
        return close.called

    def output(self, expected):
        path, = self.out.iterdir()
        with Image.open(path) as saved:
            self.assertEqual(saved.size, expected.size)
            self.assertTrue(saved.convert("RGB").tobytes() == expected.tobytes())
        return path

    def blocked(self, box):
        self.assertEqual(list(self.out.iterdir()), [])
        self.assertNotIn(self.a, self.tab.receipts)
        self.assertFalse(self.tab.saved_folder.winfo_manager())
        self.assertNotIn("Verified", self.tab.list.set("0", "Result"))
        self.assertEqual(self.p.drafts[self.a], box)
        self.assertTrue(self.tab.dirty(self.a))
        self.assertEqual(self.tab.paths, [self.a, self.b])

    def test_batch_close_save_cannot_publish_relocated_contact(self):
        self.draw()
        self.pick(self.b)
        self.replace_contact()
        self.pick(self.a)
        continued = self.guarded_close()
        self.blocked(MASK)
        self.assertFalse(continued)
        self.assertIsNone(self.p.image)
        self.assertRegex(self.p.message.lower(), "changed|different|replaced")

    def test_unchanged_close_saves_exact_original_mask(self):
        self.draw()
        self.pick(self.b)
        self.pick(self.a)
        self.assertTrue(self.guarded_close())
        expected = self.first.copy()
        expected.paste("black", MASK)
        self.assertEqual(self.output(expected), self.tab.receipts[self.a].destination)
        self.assertEqual(self.original, self.a.read_bytes())

    def test_open_save_with_pending_crop_keeps_session_and_allows_recovery(self):
        self.draw(KEEP, "crop")
        self.pick(self.b)
        self.replace_contact()
        self.pick(self.a)
        with patch("clean_workspace.unsaved_choice", return_value="save"):
            self.tab.open_paths([self.b])
            self.wait()
        self.blocked(KEEP)
        self.pick(self.b)
        self.a.write_bytes(self.original)
        self.pick(self.a)
        self.assertEqual(self.p.drafts[self.a], KEEP)
        self.assertTrue(self.guarded_close())
        self.output(self.first.crop(KEEP))

    def test_high_zoom_apply_and_direct_save_cannot_use_replacement(self):
        self.p.zoom_to(4)
        self.draw()
        self.pick(self.b)
        self.replace_contact()
        self.pick(self.a)
        self.p.apply.invoke()
        self.p.apply_current()  # Enter on the canvas also calls this method directly.
        self.tab.save.invoke()
        self.wait()
        self.blocked(MASK)
        self.assertTrue(self.tab.review.instate(["disabled"]))
        self.assertTrue(self.p.apply.instate(["disabled"]))

    def test_save_all_rechecks_inactive_unedited_photo(self):
        self.pick(self.b)
        self.replace_contact()
        self.tab.save.invoke()
        self.wait()
        self.assertEqual(set(self.tab.receipts), {self.b})
        self.assertIn(self.a, self.tab.failed)
        self.assertEqual(self.output(self.second), self.tab.receipts[self.b].destination)

    def test_rename_recreate_and_restore_with_pending_blur(self):
        self.draw(MASK, "blur")
        self.pick(self.b)
        moved = self.a.rename(self.folder / "moved.png")
        self.pick(self.a)
        self.assertIsNone(self.p.image)
        self.assertFalse(self.guarded_close())
        self.blocked(MASK)
        self.app.tabs.select(self.tab)
        self.pick(self.b)
        directory_entry(56).save(self.a)
        self.pick(self.a)
        self.assertIsNone(self.p.image)
        self.blocked(MASK)
        self.pick(self.b)
        moved.replace(self.a)
        self.pick(self.a)
        self.p.apply.invoke()
        self.assertIsInstance(self.tab.operations(self.a)[0], BlurRect)
        self.assertEqual(self.original, self.a.read_bytes())

    def test_committed_masks_crop_and_rotation_survive_partial_collection(self):
        # Create one undo branch with several kinds of marks. Leave rotation redoable.
        self.draw()
        self.p.apply.invoke()
        self.p.commit(Brush(((40, 50), (60, 50)), 5, "black"))
        self.p.commit(Stamp((30, 70), 8, 12, "rectangle", "black"))
        self.p.commit(BlurBrush(((159, 72),), 18, 5))
        self.draw((2, 3, 182, 85), "crop")
        self.p.apply.invoke()
        self.tab.rotate_right.invoke()
        self.tab.undo.invoke()
        operations = self.tab.operations(self.a)
        self.assertEqual(len(operations), 5)
        self.pick(self.b)
        self.tab.rotate_left.invoke()
        self.replace_contact()
        self.pick(self.a)
        self.assertIsNone(self.p.image)
        self.tab.undo.invoke()
        self.tab.redo.invoke()
        self.assertEqual(self.tab.operations(self.a), operations)
        self.assertTrue(self.p.can_redo)
        self.pick(self.b)
        self.tab.save.invoke()
        self.wait()
        self.assertIn(self.a, self.tab.failed)
        self.assertNotIn("Verified", self.tab.list.set("0", "Result"))
        self.assertEqual(set(self.tab.receipts), {self.b})
        self.output(self.second.transpose(Image.Transpose.ROTATE_90))
        self.a.write_bytes(self.original)
        self.pick(self.a)
        self.tab.redo.invoke()
        self.assertEqual(self.p.image.size, (82, 180))
        # A's restored mask occupies the original coordinates after undoing both transforms.
        self.tab.undo.invoke()
        self.tab.undo.invoke()
        self.assertEqual(self.p.image.size, self.first.size)
        self.assertEqual(self.p.image.crop(MASK).getcolors(), [(126 * 26, (0, 0, 0))])

    def test_redo_only_cannot_apply_old_rectangle_to_new_content(self):
        self.draw()
        self.p.apply.invoke()
        self.tab.undo.invoke()
        self.assertFalse(self.tab.operations(self.a))
        self.pick(self.b)
        self.replace_contact()
        self.pick(self.a)
        self.tab.redo.invoke()
        self.assertIsNone(self.p.image)
        self.assertFalse(self.tab.operations(self.a))
        self.assertTrue(self.p.can_redo)
        self.tab.save.invoke()
        self.wait()
        self.assertIn(self.a, self.tab.failed)
        self.assertNotIn("Verified", self.tab.list.set("0", "Result"))
        self.assertEqual(set(self.tab.receipts), {self.b})
        self.assertEqual(self.output(self.second), self.tab.receipts[self.b].destination)
        self.assertTrue(self.p.can_redo)
        self.pick(self.b)
        self.a.write_bytes(self.original)
        self.pick(self.a)
        self.tab.redo.invoke()
        expected = self.first.copy()
        expected.paste("black", MASK)
        self.assertTrue(self.p.image.tobytes() == expected.tobytes())

    def test_receipt_for_earlier_export_cannot_authorize_substituted_source(self):
        self.draw()
        self.p.apply.invoke()
        self.tab.review.invoke()
        until(self.root, lambda: self.tab.review_digest is not None)
        self.tab.save.invoke()
        self.wait()
        expected = self.first.copy()
        expected.paste("black", MASK)
        output = self.output(expected)
        saved = output.read_bytes()
        self.replace_contact()
        self.tab.save.invoke()
        self.wait()
        self.assertEqual(list(self.out.iterdir()), [output])
        self.assertEqual(output.read_bytes(), saved)
        self.assertNotIn("Verified", self.tab.full_feedback)
        self.assertFalse(self.tab.review_panel.reveal.winfo_manager())
        self.assertIn(self.a, self.tab.failed)

    def test_rotation_tag_alone_invalidates_pending_mask(self):
        tagged = self.folder / "tagged.png"
        tags = Image.Exif()
        tags[274] = 1
        self.first.save(tagged, exif=tags)
        self.tab.open_paths([tagged, self.b])
        self.wait(tagged)
        self.a = tagged
        self.draw()
        self.pick(self.b)
        tags[274] = 3
        self.first.save(tagged, exif=tags)
        with Image.open(tagged) as raw:
            self.assertEqual(raw.getexif()[274], 3)
            self.assertTrue(raw.tobytes() == self.first.tobytes())
        self.pick(self.a)
        self.assertFalse(self.guarded_close())
        self.blocked(MASK)

    def test_stale_completion_cannot_unlock_changed_photo_after_rapid_switch(self):
        self.draw()
        self.pick(self.b)
        # Hold an older, successful A completion at the worker-to-Tk boundary.
        # Deliver it after A -> B -> changed A. It must have no visible effect.
        delayed = []
        submit = self.tab.jobs.run

        def defer_result(task, success, failure):
            def completed(photo):
                if getattr(photo, "history", None) is not None:
                    delayed.append(lambda: success(photo))
                else:
                    success(photo)
            return submit(task, completed, failure)

        with patch.object(self.tab.jobs, "run", side_effect=defer_result):
            self.tab.list.selection_set("0")
            until(self.root, lambda: bool(delayed))
        self.pick(self.b)
        self.assertTrue(self.p.image.tobytes() == self.second.tobytes())
        self.replace_contact()
        self.pick(self.a)
        self.assertIsNone(self.p.image)
        warning = self.p.message
        for callback in delayed:
            callback()
        self.root.update()
        self.assertIsNone(self.p.image)
        self.assertEqual(self.p.message, warning)
        self.assertFalse(self.guarded_close())
        self.blocked(MASK)
# SPDX-License-Identifier: MPL-2.0
