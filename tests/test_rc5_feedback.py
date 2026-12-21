"""RC4 reassessment 01 and 03. Test what users actually see and what the file contains."""

from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image, PngImagePlugin

from app import App
from inspector import all_metadata
from privacy_review import source_report
from tests.fixtures import exiftool, tags
from tests.gui_session import until


def make_xmp(path, body):
    packet = f"""<x:xmpmeta xmlns:x="adobe:ns:meta/">
      <rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
        <rdf:Description rdf:about="" xmlns:p="http://iptc.org/std/Iptc4xmpCore/1.0/xmlns/"
          xmlns:ps="http://ns.adobe.com/photoshop/1.0/" xmlns:r="http://ns.adobe.com/xap/1.0/rights/">
          {body}
        </rdf:Description>
      </rdf:RDF>
    </x:xmpmeta>"""
    Image.new("RGB", (90, 65), "navy").save(path, xmp=packet.encode())


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        self.root = tk.Tk()
        self.app = App(self.root, settings_path=self.folder / "prefs.json")
        self.app.tabs.select(self.app.clean)
        self.app.edit.show_view("Edit metadata")
        self.addCleanup(self.app.close)
        self.root.geometry("1200x780")
        self.tab = self.app.clean
        self.tab.folder = self.folder

    def settled(self, path):
        tab = self.tab
        until(self.root, lambda: tab.preview.path == path and tab.preview.image is not None
              and not (tab.loading or tab.busy or tab.pending_checks))

    def test_inactive_tooltip_and_keyboard_details_then_changed_on_reselect(self):
        first, second = self.folder / "office.png", self.folder / "caption.jpg"
        for path in first, second:
            Image.new("RGB", (91, 62), "navy").save(path)
        tab = self.tab
        tab.open_paths([first, second])
        self.settled(first)
        tab.review.invoke()
        until(self.root, lambda: tab.report is not None)
        tab.save.invoke()
        self.settled(first)
        tab.review.invoke()
        tab.save.invoke()
        self.settled(first)
        output = self.folder / "photo-003.png"
        self.assertEqual(output, tab.receipts[second].destination)
        row = tab.collection
        tab.list.selection_set("1")
        self.settled(second)
        with patch("workspace_panels.show_information") as details:
            row.inspect(None)
        self.assertIn(("Session status", "Verified at save · photo-003.png"), details.call_args.args[2])
        tab.list.selection_set("0")
        self.settled(first)
        marker = PngImagePlugin.PngInfo()
        marker.add_text("ImageDescription", "Private test label")
        Image.new("RGB", (91, 62), "red").save(output, pnginfo=marker)
        row.fit_labels()
        for index, suffix in (("0", "002.png"), ("1", "003.png")):
            status = tab.list.item(index, "text").splitlines()[-1]
            self.assertTrue(status.startswith(("Verified at save · ", "Saved · ")), status)
            self.assertIn(suffix, status)
        self.assertEqual(row.hint("1", "#0"), f"{second}\nVerified at save · photo-003.png")
        tab.list.selection_set("1")
        self.settled(second)
        self.assertIn("Saved file changed", row.hint("1", "#0"))
        self.assertFalse(tab.saved_folder.winfo_manager())
        output.unlink()
        tab.refresh_receipt()
        self.settled(second)
        self.assertIn("missing or moved", row.hint("1", "#0"))
        self.assertFalse(tab.saved_folder.winfo_manager())

    def test_tooltip_cannot_reuse_receipt_for_draft_or_different_folder(self):
        path = self.folder / "office.png"
        Image.new("RGB", (91, 62), "navy").save(path)
        tab = self.tab
        tab.open_paths([path])
        self.settled(path)
        tab.save.invoke()
        self.settled(path)
        self.assertIn("Verified at save", tab.collection.hint("0", "#0"))
        tab.preview.start_crop()
        self.assertIn("Pending edit", tab.collection.hint("0", "#0"))
        self.assertFalse(tab.saved_folder.winfo_manager())
        tab.preview.cancel.invoke()
        self.settled(path)
        with patch.object(tab.collection, "close_tip") as clear:
            tab.folder = self.folder / "other"
            tab.export_changed()
            clear.assert_called()
        self.assertIn("destination changed", tab.collection.hint("0", "#0"))
        self.assertFalse(tab.saved_folder.winfo_manager())

    def test_each_flattened_xmp_field_detected_in_isolation(self):
        for raw, alias in (
            ("CiEmailWork", "CreatorWorkEmail"), ("CiTelWork", "CreatorWorkTelephone"),
            ("CiUrlWork", "CreatorWorkURL"), ("CiAdrCity", "CreatorCity"),
            ("CiAdrRegion", "CreatorRegion"), ("CiAdrExtadr", "CreatorAddress"),
            ("CiAdrCtry", "CreatorCountry"), ("CiAdrPcode", "CreatorPostalCode"),
            ("ps:AuthorsPosition", "AuthorsPosition"), ("r:WebStatement", "WebStatement"),
        ):
            with self.subTest(field=alias):
                path = self.folder / (alias + ".jpg")
                name = "p:" + raw if raw.startswith("Ci") else raw
                body = f"<{name}>FixtureContact</{name}>"
                if raw.startswith("Ci"):
                    body = f'<p:CreatorContactInfo rdf:parseType="Resource">{body}</p:CreatorContactInfo>'
                make_xmp(path, body)
                rows, notices = all_metadata(path)
                self.assertFalse(notices)
                self.assertEqual([k for _, k, v in rows if v == "FixtureContact"], [alias])
                report = source_report(path)
                self.assertFalse(report.partial)
                self.assertIn("XMP", report.categories)
                self.assertIn("Descriptive text", report.categories)
                self.assertEqual("Location details" in report.categories, raw.startswith("CiAdr"))
                self.assertNotIn("GPS", report.categories)

    def test_review_contact_and_uncertainty_before_and_after_cleaning(self):
        path = self.folder / "contact.jpg"
        Image.new("RGB", (107, 64), "olive").save(path)
        exiftool(self.folder, "-overwrite_original", "-XMP-iptcCore:CreatorWorkEmail=fixture@example.invalid",
                 "-XMP-iptcCore:CreatorWorkTelephone=+1 202-555-0127",
                 "-XMP-iptcCore:CreatorAddress=4 Fixture Way", "-XMP-iptcCore:CreatorCity=Example", path.name)
        original = path.read_bytes()
        tab = self.tab
        tab.open_paths([path])
        self.settled(path)
        tab.review.invoke()
        until(self.root, lambda: tab.report is not None)
        text = tab.summary.get("1.0", "end")
        self.assertIn("Descriptive text\tDetected", text)
        self.assertIn("Location details\tDetected", text)
        self.assertIn("GPS location\tNo match", text)
        self.assertIn("only to readable source tags", text)
        self.assertNotIn("Removed", text)
        tab.save.invoke()
        self.settled(path)
        text = tab.summary.get("1.0", "end")
        self.assertIn("Descriptive text\tRemoved", text)
        self.assertNotIn("None found", text)
        exported = tags(tab.receipts[path].destination)
        self.assertFalse(any(k.startswith("XMP") for k in exported))
        self.assertEqual(path.read_bytes(), original)
        tab.leave_review()
        with patch("privacy_review.all_metadata", return_value=(
                [("Unrecognized:Main", "Unknown", "opaque")], ["Incomplete record"])):
            tab.review.invoke()
            until(self.root, lambda: tab.report is not None)
        text = tab.summary.get("1.0", "end")
        self.assertIn("Inspection incomplete", text)
        self.assertIn("Additional metadata", text)
        self.assertIn("Descriptive text\tUnconfirmed", text)
        self.assertNotIn("No match", text)
# SPDX-License-Identifier: MPL-2.0
