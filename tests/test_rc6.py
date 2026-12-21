"""Exercise the new paths through mapped Tk widgets, with disposable image inputs."""
import hashlib
import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, PngImagePlugin
from app import App
from inspector import all_metadata
from nearby import nearest
from photo_info import binary_summary, changes, gps, import_fields, inspect_photo, privacy
from photos import SourceBinding, open_copy
from tests.gui_session import until
from tests.test_windows_drop import send_drop

from tests.fixtures import exiftool


class Fields(unittest.TestCase):
    def test_coordinate_pair_is_bound_to_one_record(self):
        rows = [("EXIF:GPS:Main","GPSLatitudeRef","S"), ("EXIF:GPS:Main","GPSLongitudeRef","W"),
                ("EXIF:GPS:Main:Copy1","GPSLatitude","35.2"), ("EXIF:GPS:Main:Copy1","GPSLongitude","8.0005")]
        self.assertEqual(gps(rows), {"GPSLatitude":"-35.2","GPSLongitude":"-8.0005"})
        for invalid in (rows[1:], rows[:-1], rows+[("EXIF:GPS:Main","GPSLatitude","5")],
                        rows[:-1]+[("XMP:XMP-exif:Main","GPSLongitude","8")]):
            self.assertFalse(gps(invalid))

    def test_settlements_and_zero_values(self):
        self.assertEqual(nearest(40.713,-74)[0].name, "New York City")
        self.assertIsNone(nearest(0,0))
        self.assertIsNone(nearest(-55,-125))
        self.assertIsNone(nearest(91,0))
        self.assertIsNone(nearest(0,"NaN"))
        self.assertIsNotNone(nearest(51.48,0))

    def test_private_and_binary_fields(self):
        for tag in ("GPSLatitude", "BodySerialNumber", "CreatorWorkEmail", "Artist",
                    "DateTimeOriginal", "ImageUniqueID", "Comment", "ThumbnailImage"):
            self.assertTrue(privacy(tag))
        self.assertEqual(binary_summary("(Binary data 1200 bytes, use -b option to extract)"),"Binary · 1,200 bytes")

    def test_conflicting_values_are_not_silently_merged(self):
        values, links = import_fields([("EXIF:IFD0:Main","Artist","one"),
                                       ("XMP:XMP-dc:Main","Creator","two")],{})
        self.assertEqual((values,links), ({},{}))
        self.assertEqual([row[3] for row in changes(dict(a="1",b="2",c="3"),dict(a="1",b="x",d="4"))],
                         ["Preserved","Modified","Removed","Added"])


class Workspace(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.root = tk.Tk()
        self.errors = []
        self.root.report_callback_exception = lambda a,b,c: self.errors.append(str(b))
        self.app = App(self.root, settings_path=self.dir/"prefs.json")
        self.addCleanup(self.app.close)
        self.q = self.app.quick
        self.e = self.app.edit
        self.r = self.app.clean
        self.path = self.dir/"photo.png"
        Image.new("RGB",(640,420),"teal").save(self.path,compress_level=0)
        self.root.update()

    def tearDown(self):
        self.assertFalse(self.errors)

    def wait(self, test):
        until(self.root,test)

    def load(self):
        send_drop(self.root, [self.path])
        self.wait(lambda: self.q.snapshot is not None)

    def test_default_and_shortcuts(self):
        self.assertEqual(self.app.tabs.select(),str(self.q))
        for index,tab in enumerate((self.q,self.e,self.r,self.app.batch),1):
            self.root.focus_force()
            self.root.event_generate(f"<Alt-Key-{index}>")
            self.root.update()
            self.assertEqual(self.app.tabs.select(),str(tab))

    def test_synthetic_tags_search_remove_reinspect(self):
        p = self.dir/"phone.jpg"
        Image.new("RGB", (640, 420), "teal").save(p)
        exiftool(self.dir, "-overwrite_original", "-Make=Apple", "-Model=iPhone 13",
                 "-Software=26.3.1", "-GPSLongitude=84.5129472222222", "-GPSLongitudeRef=W",
                 "-GPSLatitude=39.102", "-GPSLatitudeRef=N", p.name)
        original = p.read_bytes()
        before = set(self.dir.iterdir())
        self.app.nav_buttons[1].invoke()
        self.e.open_source(p)
        self.wait(lambda: not self.e.busy)
        snap = self.e.snapshot
        self.assertEqual(before,set(self.dir.iterdir()))
        self.assertEqual(snap.fields["Model"],"iPhone 13")
        self.assertEqual(snap.fields["Software"],"26.3.1")
        self.assertEqual(snap.coordinates["GPSLongitude"],"-84.5129472222222")
        self.assertIn("Newport",snap.estimate)
        self.e.views["All metadata"].invoke()
        tree = self.e.technical
        tree.search.insert(0,"software")
        self.wait(lambda: tree.pending is None)
        iid = next(k for k,row in tree.rows.items() if row[1]=="Software")
        tree.view.selection_set(iid)
        self.root.update()
        self.assertTrue(tree.remove.instate(["!disabled"]))
        with patch.object(self.e,"review_changes",return_value=True):
            tree.remove.invoke()
            self.assertNotIn("Software",self.e.fields)
            self.e.save.invoke()
            self.wait(lambda:not self.e.busy)
        result = self.e.receipt.destination
        self.assertEqual(open_copy(result)[1],self.e.fields)
        self.assertEqual(p.read_bytes(),original)
        self.assertFalse(any(r[1]=="Software" for r in all_metadata(result)[0]))

    def test_verified_clean_reopen_and_artifact_replacement(self):
        self.load()
        self.assertFalse(self.q.snapshot.categories)
        existing = self.dir/"photo-001.png"
        existing.write_bytes(b"keep")
        self.q.save.invoke()
        self.wait(lambda:not self.q.busy)
        dest, digest = self.q.receipts[self.path]
        self.assertEqual(dest.name,"photo-002.png")
        self.assertEqual(existing.read_bytes(),b"keep")
        self.assertEqual(hashlib.sha256(dest.read_bytes()).hexdigest(),digest)
        self.q.refresh_receipt("open")
        self.wait(lambda:self.e.path == dest)
        self.assertFalse(self.e.snapshot.categories)
        self.app.tabs.select(self.q)
        self.wait(lambda:not self.q.checking)
        dest.write_bytes(b"changed")
        self.q.refresh_receipt("compare")
        self.wait(lambda:not self.q.receipts)
        self.assertIn("changed", self.q.status.get())

    def test_same_name_same_mtime_transfer_cannot_rebind(self):
        self.load()
        stat = self.path.stat()
        original = self.path.read_bytes()
        Image.new("RGB",(640,420),"white").save(self.path,compress_level=0)
        os.utime(self.path, ns=(stat.st_atime_ns,stat.st_mtime_ns))
        self.assertEqual(stat.st_size,self.path.stat().st_size)
        self.q.view.invoke()
        self.wait(lambda:not self.e.busy)
        self.assertIsNone(self.e.path)
        self.assertIn("Source changed",self.e.status.get())
        self.app.tabs.select(self.q)
        self.q.save.invoke()
        self.wait(lambda:not self.q.busy)
        self.assertFalse(self.q.receipts)
        self.assertFalse(list(self.dir.glob("photo-*")))
        self.path.write_bytes(original)
        self.q.redact.invoke()
        self.wait(lambda:self.r.preview.image is not None)
        self.assertIs(self.r.sources[self.path], self.q.bindings[self.path])

    def test_draft_preserved_across_tabs_and_cancelled_transfer(self):
        self.load()
        self.q.view.invoke()
        self.wait(lambda:not self.e.busy)
        self.e.views["Edit metadata"].invoke()
        self.e.add.invoke()
        self.e.value.insert("1.0","Unapplied")
        self.e.views["Overview"].invoke()
        self.e.to_redact.invoke()
        self.wait(lambda:self.r.preview.image is not None)
        other = self.dir/"other.png"
        Image.new("RGB",(33,30),"red").save(other)
        with patch("ui_common.unsaved_choice",return_value="cancel") as choice:
            self.app.transfer_photo("view",other,SourceBinding())
            self.wait(lambda:not self.e.busy)
            self.assertTrue(choice.called)
        self.assertEqual(self.e.path,self.path)
        self.assertEqual(self.e.value.get("1.0","end-1c"),"Unapplied")

    def test_incomplete_is_visible_and_cleaning_available(self):
        with patch("photo_info.all_metadata", return_value=([],["Malformed packet"])):
            self.load()
            self.assertIn("Inspection incomplete", self.q.snapshot.warning)
            self.q.view.invoke()
            self.wait(lambda:not self.e.busy)
            self.assertIn("Malformed packet", self.e.note.get())
            self.e.clear_copy.invoke()
            self.wait(lambda:not self.q.busy)
            self.assertEqual(self.app.tabs.select(),str(self.q))

    def test_folder_drop_and_large_collection(self):
        send_drop(self.root,[self.dir])
        self.wait(lambda:len(self.app.batch.items)==1)
        self.assertEqual(self.app.tabs.select(),str(self.app.batch))
        items = [self.dir/f"test{i}.png" for i in range(11)]
        for item in items:
            item.write_bytes(self.path.read_bytes())
        self.app.tabs.select(self.q)
        self.q.open_paths(items)
        self.wait(lambda:len(self.app.batch.items)==12)
        self.assertEqual(self.app.tabs.select(),str(self.app.batch))

    def test_clipboard_pixel_session_export_and_redaction(self):
        for tab in (self.q,self.e,self.r):
            self.app.tabs.select(tab)
            self.root.update()
            self.root.focus_force()
            with patch("PIL.ImageGrab.grabclipboard",return_value=Image.new("RGBA",(76,56),"green")):
                self.root.event_generate("<Control-v>")
                if tab is self.r:
                    self.wait(lambda:tab.preview.image is not None)
                else:
                    self.wait(lambda:tab.snapshot is not None)
                    self.assertIn("Clipboard pixels",tab.snapshot.warning)
        self.assertEqual(list(self.dir.iterdir()),[self.path])
        self.r.folder = self.dir
        self.r.rotate_right.invoke()
        self.r.save.invoke()
        self.wait(lambda:not self.r.busy)
        self.assertEqual(open_copy(self.dir/"photo-001.png")[0].size,(56,76))
# SPDX-License-Identifier: MPL-2.0
