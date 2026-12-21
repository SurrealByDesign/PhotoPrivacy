"""Regression cases from independent findings 01, 02, 05 and 11."""

import errno
import hashlib
import json
import os
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from PIL import Image, PngImagePlugin

from app import App
import batch_engine as engine
from fields import PhotoError
from synthetic_profiles import ExportOptions
from tests.gui_session import until


class BatchCorrectionTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.src = self.root / "Originals"
        self.dst = self.root / "Copies"
        self.src.mkdir()
        self.dst.mkdir()
        self.good = self.src / "good.png"
        with Image.new("RGB", (32, 18), "red") as image:
            image.save(self.good)
        self.bad = self.src / "broken.jpg"
        self.bad.write_bytes(b"damaged")
        self.options = ExportOptions()

    def start_ui(self, files):
        window = tk.Tk()
        self.app = App(window, settings_path=self.root / "prefs.json")
        self.addCleanup(self.app.close)
        self.tab = self.app.batch
        self.app.tabs.select(self.tab)
        window.geometry("1200x740")
        self.tab.add_paths(files)
        until(window, lambda: not self.tab.scanning)
        self.tab.set_destination(self.dst)
        until(window, lambda: not self.tab.scanning)

    def save(self, *, retry=False):
        self.tab.start(only_failed=retry)
        until(self.app.root, lambda: self.tab.last_report and not self.tab.running)
        return self.tab.last_report

    def assert_counts(self, report, good, failed, skipped, cancelled=0):
        data = report.summary()
        self.assertEqual(data["Eligible photographs"], good + failed + skipped + cancelled)
        self.assertEqual(data["Processed photographs"], good + failed)
        self.assertEqual(data["Verified exports"], good)
        self.assertEqual(data["Clean copies verified"], 0 if report.synthetic else good)
        self.assertEqual(data["Synthetic copies verified"], good if report.synthetic else 0)
        self.assertEqual(data["Failed files"], failed)
        self.assertEqual(data["Skipped photographs"], skipped)
        self.assertEqual(data["Cancelled photographs"], cancelled)
        self.assertNotIn(str(self.root), json.dumps(data))

    def test_actual_failed_and_skipped_panels_never_claim_a_metadata_change(self):
        self.start_ui([self.bad])
        for synthetic in (False, True):
            with self.subTest(synthetic=synthetic):
                self.tab.leave_report()
                self.tab.output.set_options(ExportOptions(synthetic=synthetic))
                result = self.save()
                self.assertIn("No new copies saved", self.tab.summary_title.get())
                self.assertIn("1 failed", self.tab.status.get())
                self.assertNotIn("removed", self.tab.summary_mode.get().lower())
                self.assertNotIn("added", self.tab.summary_mode.get().lower())
                self.assert_counts(result, 0, 1, 0)
        self.bad.write_bytes(self.good.read_bytes())
        self.assert_counts(self.save(retry=True), 1, 0, 0)
        self.assertIn("Retry", self.tab.summary_title.get())
        self.assertIn("synthetic", self.tab.summary_mode.get().lower())
        self.assert_counts(self.save(), 0, 0, 1)
        self.assertIn("No new copies saved", self.tab.summary_title.get())
        self.assertIn("1 skipped", self.tab.status.get())
        self.assertNotIn("added", self.tab.summary_mode.get().lower())

    def test_mixed_results_show_exact_counts_and_historical_scope(self):
        ignored = self.src / "notes.txt"
        ignored.write_text("unsupported")
        self.start_ui([self.src])
        report = self.save()
        self.assert_counts(report, 1, 1, 0)
        self.assertEqual(report.summary()["Total files discovered"], 3)
        self.assertIn("1 saved", self.tab.summary_title.get())
        self.assertIn("1 failed", self.tab.summary_title.get())
        self.assertIn("1", self.tab.summary_mode.get())
        self.assertTrue(self.tab.first_error.winfo_ismapped())
        self.tab.leave_report()
        new = self.root / "Other"
        new.mkdir()
        self.tab.set_destination(new)
        until(self.app.root, lambda: not self.tab.scanning)
        self.assertNotIn("Verified", self.tab.queue.set("1", "Status"))
        self.assertNotIn("saved", self.tab.status.get().lower())
        self.assertFalse(list(new.iterdir()))
        self.tab.clear_queue()
        self.tab.add_paths([ignored])
        until(self.app.root, lambda: not self.tab.scanning)
        self.assertIn("No supported", self.tab.status.get())
        self.assertTrue(self.tab.begin.instate(["disabled"]))

    def test_cancel_before_and_after_publication_keeps_remaining_separate(self):
        self.start_ui([self.good, self.bad])
        for early in (True, False):
            found = engine.discover([self.good, self.bad])
            task = engine.BatchRun(found, self.dst, self.options)
            process = task.process

            def cancel_after_one(index, item):
                result = process(index, item)
                task.cancel()
                return result

            if early:
                task.cancel()
            with patch("batch_engine.os.cpu_count", return_value=1), patch.object(
                    task, "process", side_effect=cancel_after_one):
                report = task.run()
            self.tab.finished(report)
            self.assertTrue(report.cancelled)
            count = 0 if early else 1
            self.assert_counts(report, count, 0, 0, 2 - count)
            self.assertIn("cancelled", self.tab.status.get().lower())
            self.assertEqual(self.tab.metric_values["Cancelled"].get(), str(2 - count))
            if early:
                self.assertNotIn("removed", self.tab.summary_mode.get().lower())
            self.tab.leave_report()

    def test_retry_rehashes_source_and_output_with_preserved_length_and_mtime(self):
        found = engine.discover([self.good])
        item = found.items[0]
        for changed in ("output", "source"):
            report = engine.BatchRun(found, self.dst, self.options, skip_done=False).run()
            self.assertEqual(report.verified, 1)
            output = item.output
            self.assertEqual(item.receipt.sha256, hashlib.sha256(output.read_bytes()).hexdigest())
            victim = output if changed == "output" else self.good
            info = victim.stat()
            old = victim.read_bytes()
            victim.write_bytes(old[:-1] + bytes([old[-1] ^ 1]))
            os.utime(victim, ns=(info.st_atime_ns, info.st_mtime_ns))
            self.assertFalse(engine.BatchRun(found, self.dst, self.options).up_to_date(item))
            victim.write_bytes(old)
            os.utime(victim, ns=(info.st_atime_ns, info.st_mtime_ns))

    def test_changed_and_missing_artifacts_cannot_be_reused(self):
        self.start_ui([self.good])
        self.assert_counts(self.save(), 1, 0, 0)
        previous = self.tab.items[0].output
        tagged = PngImagePlugin.PngInfo()
        tagged.add_text("Contact", "Demonstration")
        with Image.new("RGB", (32, 18), "green") as image:
            image.save(previous, pnginfo=tagged)
        replacement = previous.read_bytes()
        self.tab.refresh_receipt()
        until(self.app.root, lambda: "changed" in self.tab.queue.set("0", "Status").lower())
        self.assert_counts(self.save(), 1, 0, 0)
        self.assertNotEqual(self.tab.items[0].output, previous)
        self.assertEqual(previous.read_bytes(), replacement)
        self.tab.items[0].output.unlink()
        self.tab.refresh_receipt()
        until(self.app.root, lambda: "missing" in self.tab.queue.set("0", "Status").lower())
        self.assert_counts(self.save(), 1, 0, 0)

    def test_destination_disk_and_verification_errors_cannot_report_success(self):
        self.start_ui([self.good])
        for failure, reason in ((OSError(errno.ENOSPC, "full"), "drive is full"),
                                (PhotoError("Verification failed"), "Verification failed"),
                                (FileNotFoundError(), "no longer available")):
            with self.subTest(reason=reason), patch("photos.verify", side_effect=failure):
                self.assert_counts(self.save(), 0, 1, 0)
                self.assertIn(reason, self.tab.queue.set("0", "Status"))
                self.assertIn("No new copies", self.tab.summary_title.get())
                self.assertFalse(list(self.dst.glob("*.png")))
        self.dst.rename(self.root / "Offline")
        self.tab.start()
        self.assertFalse(self.tab.running)
        self.assertIn("no longer exists", self.tab.status.get())
        self.assertIsNone(self.tab.last_report)

    def test_guard_only_intervenes_for_active_work(self):
        self.start_ui([self.good])
        resume = Mock()
        with patch("batch_workspace.unsaved_choice", return_value="cancel") as choose:
            self.tab.guard_changes(resume)
            choose.assert_not_called()
            resume.assert_called_once()
            resume.reset_mock()
            self.tab.running = True
            self.tab.run = engine.BatchRun(self.tab.discovery, self.dst, self.options)
            self.tab.run.pause()
            self.tab.guard_changes(resume)
            choose.assert_called_once()
            self.assertTrue(self.tab.run.paused)
            self.assertFalse(self.tab.run.cancelled)
            resume.assert_not_called()
            choose.return_value = "discard"
            self.tab.guard_changes(resume)
            resume.assert_called_once()
            self.assertTrue(self.tab.run.cancelled)

    def test_finish_before_close_waits_for_verified_export_and_keeps_failures_visible(self):
        self.start_ui([self.bad])
        resume = Mock()
        with patch("batch_workspace.unsaved_choice", return_value="save"):
            for broken in (True, False):
                if not broken:
                    self.bad.write_bytes(self.good.read_bytes())
                self.tab.start()
                self.tab.pause_resume()
                self.tab.guard_changes(resume)
                resume.assert_not_called()
                self.assertFalse(self.tab.run.paused)
                until(self.app.root, lambda: not self.tab.running)
                if broken:
                    self.assert_counts(self.tab.last_report, 0, 1, 0)
                    resume.assert_not_called()
                else:
                    self.assert_counts(self.tab.last_report, 1, 0, 0)
                    resume.assert_called_once()

    def test_destination_receipt_context_and_delayed_checks_follow_the_original_item(self):
        self.start_ui([self.good])
        self.save()
        output = self.tab.items[0].output
        self.assertEqual(output.parent, self.dst)
        with patch("batch_workspace.os.startfile", create=True) as start:
            self.tab.reveal()
            start.assert_called_once_with(self.dst)
        self.tab.leave_report()
        self.tab.output.set_options(ExportOptions(output_format="JPG"))
        self.assertIn("different settings", self.tab.queue.set("0", "Status"))
        with patch.object(self.tab.jobs, "run") as deferred:
            self.tab.refresh_receipt()
            callback = deferred.call_args.args[1]
        self.tab.clear_queue()
        self.tab.add_paths([self.bad])
        until(self.app.root, lambda: not self.tab.scanning)
        callback([(0, "verified")])
        self.assertEqual(self.tab.queue.set("0", "Status"), "Ready")
        self.assertIsNone(self.tab.items[0].receipt)
# SPDX-License-Identifier: MPL-2.0
