"""Independent review regressions using real tag readers and disposable copies."""

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image, PngImagePlugin

from app import App
from fields import PhotoError
from inspector import _read_bounded, all_metadata
from photos import open_copy, render_photo, save_copy
from privacy_review import review_sections, source_report
from synthetic_profiles import ExportOptions
from tests.fixtures import exiftool, phone
from tests.gui_session import add_field, until
from tests.preset_session import open_editor


class ClassificationTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.image = Image.new("RGB", (41, 32), "#155955")

    def examples(self):
        marker = "Fixture-River-92"
        for tag, name, value in (
            (270, "ImageDescription", marker),
            (34665, "UserComment", {37510: b"ASCII\0\0\0" + marker.encode()}),
            (40093, "XPAuthor", (marker + "\0").encode("utf-16-le")),
            (40092, "XPComment", (marker + "\0").encode("utf-16-le")),
        ):
            path = self.folder / (name + ".jpg")
            exif = Image.Exif()
            exif[tag] = value
            self.image.save(path, exif=exif)
            yield path, name
        for name in ("Contact", "PrivateNote"):
            path = self.folder / (name + ".png")
            info = PngImagePlugin.PngInfo()
            info.add_itxt(name, marker)
            self.image.save(path, pnginfo=info)
            yield path, name
        for key in ("IPTC:Caption-Abstract", "IPTC:By-line", "XMP-dc:Subject", "XMP-dc:Rights",
                    "XMP-dc:Description-fr", "Comment"):
            name = key.split(":")[-1]
            path = self.folder / (name + ".jpg")
            self.image.save(path)
            exiftool(self.folder, "-overwrite_original", f"-{key}={marker}", path.name)
            yield path, name

    def test_individual_text_aliases_inspected_removed_and_independently_read_back(self):
        for path, name in self.examples():
            with self.subTest(field=name):
                original = path.read_bytes()
                rows, _ = all_metadata(path)
                self.assertTrue(any(n == name and "Fixture-River-92" in v for _, n, v in rows), rows)
                report = source_report(path)
                self.assertIn("Descriptive text", report.categories)
                self.assertFalse(report.partial)
                for fmt in ("PNG", "JPEG"):
                    clean = save_copy(render_photo(path), {}, self.folder, output_format=fmt)
                    self.assertEqual(open_copy(clean)[1], {})
                    self.assertEqual(source_report(clean).categories, ())
                    self.assertNotIn("Fixture-River-92", exiftool(self.folder, "-json", "-G1", clean.name))
                self.assertEqual(path.read_bytes(), original)

    def test_descriptive_authoring_and_sensitive_categories_are_independent(self):
        rich = phone(self.folder)
        self.assertTrue({"Descriptive text", "Camera / device", "Software", "GPS", "EXIF",
                         "Embedded previews / thumbnails"}.issubset(source_report(rich).categories))
        image = render_photo(rich)
        selected = {"Author": "Élodie", "Keywords": "Rivière\n東京", "Copyright": "© 2026"}
        edited = save_copy(image, selected, self.folder, edited=True)
        self.assertEqual(open_copy(edited)[1], selected)
        self.assertIn("Descriptive text", source_report(edited).categories)
        independent = exiftool(self.folder, "-G1", "-json", edited.name)
        self.assertIn("Élodie", independent)
        self.assertNotIn("GPSLatitude", independent)
        self.assertNotIn("ThumbnailImage", independent)
        self.assertNotIn("FixtureOS", independent)

    def test_incomplete_and_unclassified_tags_cannot_claim_an_absence(self):
        path = self.folder / "test.png"
        self.image.save(path)
        with patch("privacy_review.all_metadata", return_value=([], ["Truncated block"])):
            report = source_report(path)
            self.assertTrue(report.partial)
            note = review_sections(report, (41, 32), (), None)[-1][1]
            self.assertNotIn("No descriptive", note)
            self.assertIn("incomplete", note.lower())
        with patch("privacy_review.all_metadata", return_value=(
                [("Unknown:Main", "VendorField", "text"), ("IPTC:Main", "City", "Paris")], [])):
            report = source_report(path)
            self.assertIn("Additional metadata", report.categories)
            self.assertIn("Location details", report.categories)
        with patch("privacy_review.all_metadata", return_value=(
                [("System:Main", "FileName", "Paris"), ("PNG:Main", "ImageWidth", "41"),
                 ("Composite:Main", "GPSPosition", "0 0")], [])):
            self.assertEqual(source_report(path).categories, ())

    def test_unresponsive_and_oversized_inspection_stop_without_temporary_files(self):
        with patch("inspector.READ_TIMEOUT", 0.35):
            with self.assertRaisesRegex(PhotoError, "timed out"):
                _read_bounded([sys.executable, "-c", "import time; time.sleep(10)"], b"photo", os.environ)
        with patch("inspector.MAX_RESPONSE", 32):
            with self.assertRaisesRegex(PhotoError, "reader limit"):
                _read_bounded([sys.executable, "-c", "print('x'*4096)"], b"photo", os.environ)
        self.assertEqual(list(self.folder.iterdir()), [])


class MetadataReceiptTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.source, self.other = self.folder / "first.png", self.folder / "second.png"
        for p in (self.source, self.other):
            Image.new("RGB", (52, 46), "navy").save(p)
        self.root = tk.Tk()
        self.app = App(self.root, settings_path=self.folder / "preferences.json")
        self.app.tabs.select(self.app.clean)
        self.app.edit.show_view("Edit metadata")
        self.addCleanup(self.app.close)
        self.tab = open_editor(self.root, self.app, self.source)

    def save(self):
        self.tab.save.invoke()
        until(self.root, lambda: not self.tab.busy)

    def test_edit_after_export_and_format_change_retire_success(self):
        tab = self.tab
        add_field(tab, "Description", "first")
        self.save()
        self.assertTrue(tab.status.get().startswith("Verified"))
        tab.clear.invoke()
        self.assertNotIn("Verified", tab.status.get())
        self.assertTrue(tab.has_unsaved())
        self.save()
        tab.output.set_options(ExportOptions(output_format="JPEG"))
        self.assertNotIn("Verified", tab.status.get())
        self.assertFalse(tab.has_unsaved())

    def test_valid_open_requires_consent_and_failed_open_preserves_unsaved_fields(self):
        tab = self.tab
        add_field(tab, "Title", "pending")
        damaged = self.folder / "broken.png"
        damaged.write_bytes(b"broken")
        for path in (damaged, self.other):
            with patch("app.filedialog.askopenfilename", return_value=str(path)), \
                    patch("ui_common.unsaved_choice", return_value="cancel", create=True) as prompt:
                tab.open_button.invoke()
                until(self.root, lambda: not tab.busy)
            self.assertEqual(tab.path, self.source)
            self.assertEqual(tab.fields, {"Title": "pending"})
            self.assertEqual(prompt.called, path == self.other)

    def test_collision_replacement_move_delete_and_access_error(self):
        tab = self.tab
        add_field(tab, "Description", "first")
        self.save()
        first = tab.receipt
        self.save()
        current = tab.receipt
        self.assertNotEqual(current.destination, first.destination)
        self.assertIn(str(current.destination), tab.status_hint())
        for receipt in (current, first):
            self.assertEqual(receipt.destination.resolve(), receipt.destination)
            self.assertEqual(receipt.sha256, hashlib.sha256(receipt.destination.read_bytes()).hexdigest())
            self.assertEqual(receipt.source, self.source)
            self.assertEqual(receipt.size, (52, 46))
            self.assertEqual(receipt.mode, "PNG lossless")
            self.assertEqual(dict(receipt.fields), {"Description": "first"})
        path = current.destination

        def check(expected):
            tab.refresh_receipt()
            until(self.root, lambda: tab.checking is None)
            self.assertEqual(tab.receipt_state, expected)
            self.assertNotIn("Verified", tab.status.get())
            self.assertIn(expected, tab.status.get())
            self.assertTrue(tab.has_unsaved())

        original = path.read_bytes()
        alternate = save_copy(tab.image, {"Description": "other"}, self.folder, edited=True)
        self.assertEqual(len(original), alternate.stat().st_size)
        stamp = path.stat()
        path.write_bytes(alternate.read_bytes())
        os.utime(path, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        check("changed")
        path.rename(self.folder / "elsewhere.png")
        check("missing")
        path.write_bytes(original)
        with patch("metadata_workspace.artifact_status", return_value="inaccessible"):
            check("inaccessible")
        path.unlink()
        check("missing")
        self.assertEqual(first.destination.read_bytes(), original)

    def test_recheck_precedes_discard_and_saved_work_needs_no_repeat_prompt(self):
        tab = self.tab
        add_field(tab, "Description", "a caption")
        self.save()
        called = []
        with patch("ui_common.unsaved_choice", return_value="cancel") as choice:
            tab.guard_changes(lambda: called.append("kept"))
            until(self.root, lambda: not tab.busy)
            self.assertFalse(choice.called)
            tab.receipt.destination.unlink()
            tab.guard_changes(lambda: called.append("lost"))
            until(self.root, lambda: not tab.busy)
            self.assertTrue(choice.called)
        self.assertEqual(called, ["kept"])
        self.assertTrue(tab.has_unsaved())
        self.assertIn("missing", tab.status.get())

    def test_unapplied_draft_survives_cancel_and_failed_save_then_saves_before_open(self):
        tab = self.tab
        tab.edit_key("Description")
        tab.value.insert("1.0", "Draft 東京")
        before = tab.state_key()
        self.assertTrue(tab.has_unsaved())
        with patch("app.filedialog.askopenfilename", return_value=str(self.other)):
            with patch("ui_common.unsaved_choice", return_value="cancel"):
                tab.open_button.invoke()
                until(self.root, lambda: not tab.busy)
            self.assertEqual(tab.state_key(), before)
            with patch("ui_common.unsaved_choice", return_value="save"):
                with patch("metadata_workspace.save_copy", side_effect=PhotoError("disk full")):
                    tab.open_button.invoke()
                    until(self.root, lambda: not tab.busy)
                self.assertIn("disk full", tab.status.get())
                self.assertEqual(tab.state_key(), before)
                self.assertTrue(tab.form_open)
                tab.open_button.invoke()
                until(self.root, lambda: not tab.busy)
        self.assertEqual(tab.path, self.other)
        self.assertFalse(tab.has_unsaved())
        self.assertIsNone(tab.receipt)
        saved = self.folder / "photo-edited-001.png"
        self.assertEqual(open_copy(saved)[1], {"Description": "Draft 東京"})
        self.assertEqual(open_copy(self.source)[1], {})

    def test_preset_draft_validation_and_discard(self):
        tab = self.tab
        tab.show_presets("Location")
        values = tab.presets.inputs
        values["GPS latitude"].set("91")
        values["GPS longitude"].set("-87")
        before = tab.state_key()
        with patch("ui_common.unsaved_choice", return_value="save"):
            tab.guard_changes(lambda: self.fail("Invalid draft cannot be saved."))
            self.assertEqual(before, tab.state_key())
            values["GPS latitude"].set("45")
            self.assertNotEqual(before, tab.state_key())
            called = []
            tab.guard_changes(lambda: called.append(True))
            until(self.root, lambda: not tab.busy)
        self.assertEqual(called, [True])
        self.assertFalse(tab.preset_open)
        self.assertEqual(open_copy(tab.receipt.destination)[1], {"GPS latitude": "45", "GPS longitude": "-87"})
        tab.clear_fields()
        with patch("ui_common.unsaved_choice", return_value="discard") as choice:
            open_editor(self.root, self.app, self.other)
            self.assertTrue(choice.called)
        self.assertFalse(tab.has_unsaved())

    def test_changed_fields_during_pending_save_do_not_inherit_receipt(self):
        tab = self.tab
        add_field(tab, "Description", "saved")
        callback = []
        with patch.object(tab.jobs, "run") as schedule:
            tab.save_edit(lambda: callback.append(True))
            job, saved, _ = schedule.call_args.args
        self.assertIn("verifying", tab.status.get())
        tab.fields["Description"] = "late change"
        saved(job())
        self.assertEqual(callback, [])
        self.assertTrue(tab.has_unsaved())
        self.assertNotIn("Verified", tab.status.get())
        self.assertEqual(open_copy(tab.receipt.destination)[1], {"Description": "saved"})

    def test_switching_workspaces_and_periodic_receipt_revalidation(self):
        tab = self.tab
        add_field(tab, "Title", "last saved")
        self.save()
        self.app.tabs.select(self.app.clean)
        self.root.update()
        tab.receipt.destination.write_bytes(self.other.read_bytes())
        self.app.tabs.select(tab)
        until(self.root, lambda: tab.receipt_state == "changed")
        self.assertNotIn("Verified", tab.status.get())
        self.assertEqual(tab.fields, {"Title": "last saved"})
        self.save()
        tab.receipt.destination.unlink()
        until(self.root, lambda: tab.receipt_state == "missing")
        self.assertNotIn("Verified", tab.status.get())
# SPDX-License-Identifier: MPL-2.0
