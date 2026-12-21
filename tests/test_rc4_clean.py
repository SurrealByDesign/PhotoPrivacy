"""Cross-workspace receipt identity, publication and loss protection (RC3 01, 04, 05)."""

import hashlib
import os
from pathlib import Path
import tempfile
from threading import Event
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image, PngImagePlugin

from app import App
from editing import Rectangle
from fields import PhotoError
from photos import save_copy
from synthetic_profiles import ExportOptions
from tests.gui_session import until


class CleanCorrectionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.a, self.b = self.dir / "A", self.dir / "B"
        self.a.mkdir()
        self.b.mkdir()
        self.source, self.other = self.dir / "first.png", self.dir / "second.png"
        Image.new("RGB", (40, 32), "red").save(self.source)
        Image.new("RGB", (53, 36), "blue").save(self.other)
        self.original = self.source.read_bytes()
        self.root = tk.Tk()
        self.app = App(self.root, settings_path=self.dir / "prefs.json")
        self.app.tabs.select(self.app.clean)
        self.app.edit.show_view("Edit metadata")
        self.addCleanup(self.app.close)
        self.tab = self.app.clean
        self.p = self.tab.preview
        self.tab.open_paths([self.source])
        self.wait(self.source)
        self.choose(self.a)

    def wait(self, path):
        until(self.root, lambda: self.p.path == path and self.p.image is not None and
              not self.tab.busy and not self.tab.loading and not self.tab.pending_checks)

    def choose(self, folder):
        with patch("clean_workspace.filedialog.askdirectory", return_value=str(folder)):
            self.tab.destination.invoke()

    def review(self):
        self.tab.review.invoke()
        until(self.root, lambda: self.tab.report is not None and not self.tab.pending_checks)

    def save(self):
        self.tab.save.invoke()
        self.wait(self.p.path)
        return self.tab.receipts[self.p.path].destination

    def text(self):
        return self.tab.summary.get("1.0", "end")

    def assert_pending(self, why):
        self.assertIn("Pending export", self.text())
        self.assertIn(why, self.text())
        self.assertNotIn("Verified", self.tab.full_feedback)
        self.assertNotIn("Verified", self.tab.list.set("0", "Result"))
        self.assertFalse(self.tab.review_panel.reveal.winfo_manager())

    def test_same_name_decoy_b_then_return_to_a_and_new_collision(self):
        self.review()
        first = self.save()
        meta = PngImagePlugin.PngInfo()
        meta.add_text("ImageDescription", "SECRET-written-name")
        decoy = self.b / first.name
        Image.new("RGB", (900, 480), "green").save(decoy, pnginfo=meta)
        receipt = self.tab.receipts[self.source]
        self.assertEqual(receipt.metrics["sha256"], hashlib.sha256(first.read_bytes()).hexdigest())
        self.assertEqual(receipt.metrics["operation"], "clean")
        self.choose(self.b)
        self.assert_pending("destination changed")
        self.choose(self.a)
        self.wait(self.source)
        self.assertIn("Verified clean copy", self.text())
        second = self.save()
        self.assertEqual(second, self.a / "photo-002.png")
        self.assertEqual(first.read_bytes(), second.read_bytes())
        with Image.open(decoy) as image:
            self.assertEqual(image.info["ImageDescription"], "SECRET-written-name")
        self.assertEqual(self.original, self.source.read_bytes())

    def test_same_size_mtime_tamper_and_reveal_never_opens_changed_file(self):
        self.review()
        saved = self.save()
        before = saved.stat()
        payload = saved.read_bytes()
        saved.write_bytes(payload[:-1] + bytes([payload[-1] ^ 1]))
        os.utime(saved, ns=(before.st_atime_ns, before.st_mtime_ns))
        with patch("clean_workspace.subprocess.Popen") as show:
            self.tab.review_panel.reveal.invoke()
            self.wait(self.source)
            show.assert_not_called()
        self.assert_pending("file changed")

    def test_tagged_replacement_move_delete_and_access_loss_across_workspaces(self):
        self.review()
        output = self.save()
        self.app.tabs.select(self.app.edit)
        self.root.update()
        meta = PngImagePlugin.PngInfo()
        meta.add_text("Author", "Fictitious")
        Image.new("RGB", (40, 32), "red").save(output, pnginfo=meta)
        self.app.tabs.select(self.tab)
        self.wait(self.source)
        self.assert_pending("file changed")
        moved = output.rename(self.b / "moved.png")
        self.tab.refresh_receipt()
        self.wait(self.source)
        self.assert_pending("missing")
        moved.unlink()
        self.tab.refresh_receipt()
        self.wait(self.source)
        self.assert_pending("missing")
        with patch("clean_workspace.artifact_status", return_value="inaccessible"):
            self.tab.refresh_receipt()
            self.wait(self.source)
            self.assert_pending("Cannot access")

    def test_save_scope_destination_and_changed_format(self):
        self.tab.folder = None
        self.tab.open_paths([self.other], append=True)
        self.wait(self.other)
        self.assertEqual(self.tab.save.cget("text"), "Choose destination…")
        with patch("clean_workspace.filedialog.askdirectory", return_value=str(self.a)):
            self.tab.save.invoke()
        self.assertEqual(list(self.a.iterdir()), [])
        self.assertEqual(self.tab.save.cget("text"), "Save 2 clean copies")
        self.assertEqual(self.tab.review.cget("text"), "Review selected")
        self.assertIn(str(self.a), self.tab.save_hint())
        self.review()
        self.assertEqual(self.tab.save.cget("text"), "Save reviewed copy")
        only = self.save()
        self.assertEqual(list(self.a.iterdir()), [only])
        with Image.open(only) as result:
            self.assertEqual(result.size, (53, 36))
        self.tab.output.set_options(ExportOptions(output_format="JPEG"))
        self.assertIn("settings changed", self.text())
        self.assertNotIn("Verified", self.tab.full_feedback)
        self.tab.leave_review()
        self.save()
        self.assertEqual(len(list(self.a.iterdir())), 3)

    def test_redaction_undo_redo_and_cancelled_reset(self):
        self.save()
        self.p.commit(Rectangle((1, 2, 14, 23), "#000000"))
        self.assertNotIn("Verified", self.tab.full_feedback)
        self.p.undo()
        self.wait(self.source)
        self.assertIn("Verified", self.tab.full_feedback)
        self.p.redo()
        state = self.tab.state_key()
        with patch("clean_workspace.unsaved_choice", return_value="cancel"):
            self.tab.reset_image.invoke()
        self.assertEqual(self.tab.state_key(), state)
        self.assertTrue(self.p.can_undo)
        self.assertNotIn("Verified", self.tab.full_feedback)

    def test_late_save_callback_cannot_claim_another_selection(self):
        self.tab.open_paths([self.other], append=True)
        self.wait(self.other)
        self.review()
        entered, resume = Event(), Event()
        def blocked(*args, **kwargs):
            entered.set()
            resume.wait(8)
            return save_copy(*args, **kwargs)
        with patch("clean_workspace.save_copy", side_effect=blocked):
            self.tab.save.invoke()
            until(self.root, entered.is_set)
            self.tab.list.selection_set("0")
            until(self.root, lambda: self.p.path == self.source and not self.tab.loading)
            resume.set()
            self.wait(self.source)
        self.assertIn(self.other, self.tab.receipts)
        self.assertNotIn(self.source, self.tab.receipts)
        self.assertNotIn("Verified", self.tab.full_feedback)
        self.assertNotIn("Verified", self.tab.status.get())
        self.assertFalse(self.tab.saved_folder.winfo_manager())

    def test_draft_survives_cancel_failed_write_and_saves_before_open(self):
        self.p.start_crop()
        self.p.areas[self.source].box = (2, 1, 38, 20)
        state = self.tab.state_key()
        with patch("clean_workspace.unsaved_choice", return_value="cancel"):
            self.tab.open_paths([self.other])
            self.app.request_close()
            self.assertEqual(self.tab.state_key(), state)
        with patch("clean_workspace.unsaved_choice", return_value="save"):
            with patch("clean_workspace.save_copy", side_effect=PhotoError("Verification failed")):
                self.tab.open_paths([self.other])
                self.wait(self.source)
            self.assertEqual(self.tab.state_key(), state)
            self.assertEqual(list(self.a.iterdir()), [])
            self.tab.open_paths([self.other])
            self.wait(self.other)
        with Image.open(self.a / "photo-001.png") as result:
            self.assertEqual(result.size, (36, 19))
        self.assertEqual(self.original, self.source.read_bytes())

    def test_append_drop_navigation_and_invalid_replacement_keep_edits(self):
        self.p.rotate(True)
        with patch("clean_workspace.unsaved_choice", side_effect=AssertionError("Spurious prompt")):
            self.app.dropped([self.other])
            self.wait(self.other)
            self.p.rotate(False)
            self.tab.list.selection_set("0")
            self.wait(self.source)
        state = self.tab.state_key()
        with patch("clean_workspace.unsaved_choice", return_value="discard"):
            self.tab.open_paths([self.dir / "missing.jpg"])
            self.wait(self.source)
        self.assertEqual(self.tab.state_key(), state)
        with patch("clean_workspace.unsaved_choice", return_value="save"), patch(
                "clean_workspace.filedialog.askdirectory", return_value=""):
            self.tab.folder = None
            self.tab.remove_photos()
        self.assertEqual(self.tab.state_key(), state)

    def test_deleted_only_copy_protects_session_before_close(self):
        self.p.rotate(True)
        self.save().unlink()
        with patch("clean_workspace.unsaved_choice", return_value="cancel") as prompt, patch.object(
                self.app, "close") as close:
            self.app.request_close()
            self.wait(self.source)
            prompt.assert_called_once()
            close.assert_not_called()
        self.assertTrue(self.p.can_undo)

    def test_verified_temp_change_rejected_before_publication(self):
        def interfere(stage):
            if stage == "Publishing":
                next(self.a.glob("*.tmp")).write_bytes(b"replaced")
        with self.assertRaises(PhotoError):
            save_copy(self.p.image, {}, self.a, progress=interfere)
        self.assertEqual(list(self.a.iterdir()), [])

    def test_control_drag_keeps_same_zoom_and_only_key_one_sets_native(self):
        large = self.dir / "workplace.png"
        Image.new("RGB", (1536, 1024), "white").save(large)
        self.tab.open_paths([large])
        self.wait(large)
        c = self.p.canvas
        c.focus_force()
        self.root.update()
        fitted = self.p.view_bounds()
        self.assertLess(self.p.view_scale()[0], 1)
        x, y = map(round, self.p.to_screen(115, 511))
        right, bottom = map(round, self.p.to_screen(561, 599))
        c.event_generate("<Control-ButtonPress-1>", x=x, y=y)
        c.event_generate("<Control-B1-Motion>", x=right, y=bottom)
        c.event_generate("<Control-ButtonRelease-1>", x=right, y=bottom)
        self.root.update()
        # The Apply row can change the fitted canvas height. A Ctrl-click
        # must keep automatic fit and the originally selected pixel edges.
        self.assertIsNone(self.p._scale)
        self.assertLess(self.p.view_scale()[0], 1)
        mask = self.p.drafts[large]
        self.assertTrue(all(abs(a-b) <= 2 for a,b in zip(mask, (115,511,561,599))), mask)
        self.p.apply_current()
        c.event_generate("<Control-KeyPress-1>")
        self.root.update()
        self.assertEqual(self.p.view_scale(), (1, 1))
        c.event_generate("<Control-KeyPress-0>")
        self.root.update()
        self.assertEqual(fitted, self.p.view_bounds())
# SPDX-License-Identifier: MPL-2.0
