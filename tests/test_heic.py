# SPDX-License-Identifier: MPL-2.0
"""HEIC input: decoding, notices, clean exports and use across the four workspaces."""
import hashlib
from io import BytesIO
from pathlib import Path
import shutil
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image
import pillow_heif

import batch_engine
from fields import PhotoError
import photos
from photo_info import inspect_photo
from privacy_review import source_report
from synthetic_profiles import ExportOptions
from tests.fixtures import tags
from tests.gui_session import until

HERE = Path(__file__).parent / "heic"
MATCH = "Match original format"
RED, GREEN, BLUE, YELLOW = (220, 40, 40), (40, 170, 70), (50, 80, 210), (240, 210, 60)
# Tags ExifTool derives from the file system and from the encoded picture itself.
GROUPS = {"SourceFile", "ExifTool", "System", "File", "Composite", "PNG", "JFIF"}
PRIVATE = b"Fixture", b"SERIAL", b"Exif\0", b"ns.adobe.com", b"ftyp", b"hvcC", b"2024:05:06"


def gray(nits):
    """Reference tone curve, written from the published formulas instead of the app's table."""
    light = nits/203
    if light > .5:
        peak = (1000/203-.5)/.5
        x = (min(light, 1000/203)-.5)/.5
        light = .5+.5*x*(1+x/peak**2)/(1+x)
    return round(255*(12.92*light if light <= .0031308 else 1.055*light**(1/2.4)-.055))


def pq_nits(code):
    e = (code/1023)**(1/78.84375)
    return 10000*(max(e-.8359375, 0)/(18.8515625-18.6875*e))**(1/.1593017578125)


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.src, self.out = self.dir/"in", self.dir/"out"
        self.src.mkdir()
        self.out.mkdir()

    def copy(self, name, target=None):
        path = self.src/(target or name)
        shutil.copyfile(HERE/name, path)
        return path

    def assert_clean(self, path):
        extra = {k: v for k, v in tags(path).items() if k.split(":")[0] not in GROUPS}
        self.assertEqual(extra, {})
        data = path.read_bytes()
        for value in PRIVATE:
            self.assertNotIn(value, data)
        with Image.open(path) as im:
            self.assertEqual(getattr(im, "n_frames", 1), 1)

    def near(self, image, points, tolerance=0):
        for xy, expected in points.items():
            actual = image.getpixel(xy)
            self.assertTrue(all(abs(a-b) <= tolerance for a, b in zip(actual, expected)), (xy, actual, expected))


class DecodeTests(Folder):
    def inspect(self, name):
        return inspect_photo(HERE/name, photos.SourceBinding())

    def test_decoder_is_hevc_input_only(self):
        info = pillow_heif.libheif_info()
        self.assertEqual(list(info["decoders"]), ["libde265"])
        self.assertEqual(set(info["encoders"]), {"mask"})
        self.assertFalse(info["HEIF"] or info["AVIF"])
        with self.assertRaises(Exception):
            Image.new("RGB", (64, 64)).save(BytesIO(), format="HEIF")

    def test_metadata_is_inspected(self):
        image, snap = self.inspect("private.heic")
        self.assertEqual((image.size, snap.size, snap.format, snap.match_format), ((96, 64), (96, 64), "HEIC", "JPEG"))
        self.assertEqual((snap.warning, snap.blocked, snap.omitted), ("", "", ""))
        found = {row[1]: row[2] for row in snap.rows}
        self.assertEqual((found["Make"], found["Model"], found["SerialNumber"], found["Creator"]),
                         ("Fixture Maker", "Fixture Phone", "SERIAL-FIXTURE", "Fixture Author"))
        self.assertEqual([round(float(snap.coordinates[k].split()[0]), 4) for k in ("GPSLatitude", "GPSLongitude")],
                         [31.25, -98.5])
        self.assertLessEqual({"Camera / device", "GPS", "Software"}, set(source_report(HERE/"private.heic").categories))
        self.assertEqual(source_report(HERE/"several.heif").categories, ())

    def test_rotation_is_applied_once(self):
        image = photos.render_photo(HERE/"rotated.heic")
        self.assertEqual(image.size, (64, 96))
        self.near(image, {(16, 20): BLUE, (48, 20): RED, (16, 76): YELLOW, (48, 76): GREEN})

    def test_only_the_main_picture_is_used(self):
        image, snap = self.inspect("several.heif")
        self.near(image, {(20, 16): RED, (70, 16): GREEN, (20, 48): BLUE, (70, 48): YELLOW})
        self.assertEqual(snap.omitted, "Only the main picture is copied. Not kept: 2 other pictures.")
        image, snap = self.inspect("gainmap.heic")
        self.near(image, {(20, 16): RED, (70, 48): YELLOW})
        self.assertIn("HDR gain map", snap.omitted)
        self.assertNotIn("incomplete", snap.warning)

    def test_transparency_is_flattened_on_white(self):
        self.near(photos.render_photo(HERE/"transparent.heic"), {(20, 16): RED, (70, 16): (255,)*3})

    def test_hdr_becomes_standard_range(self):
        image, snap = self.inspect("pq.heic")
        self.assertEqual((snap.format, snap.omitted), ("HEIC (HDR)", "HDR is converted to standard range."))
        self.near(image, {(16, 16): (0,)*3, (48, 16): (gray(pq_nits(387)),)*3, (80, 16): (gray(pq_nits(594)),)*3,
                          (112, 16): (255,)*3}, 1)
        red = image.getpixel((144, 16))
        self.assertTrue(red[0] > 200 and max(red[1:]) < 5, red)
        # Broadcast gray and reference white should land close to the PQ patches with the same light level.
        image, snap = self.inspect("hlg.heic")
        self.assertEqual(snap.format, "HEIC (HDR)")
        self.near(image, {(16, 16): (0,)*3, (48, 16): (gray(26),)*3, (80, 16): (gray(203),)*3, (112, 16): (255,)*3}, 2)

    def test_wide_color_is_converted_and_unknown_color_is_refused(self):
        image, snap = self.inspect("p3.heic")
        self.assertEqual((snap.format, snap.omitted), ("HEIC", ""))
        self.near(image, {(16, 16): (255, 0, 0), (48, 16): (128,)*3}, 1)
        self.assertGreater(image.getpixel((80, 16))[1], 128)
        with self.assertRaisesRegex(PhotoError, "color"):
            photos.render_photo(HERE/"unsupported-color.heic")

    def test_damaged_files_are_refused(self):
        good = (HERE/"private.heic").read_bytes()
        cases = {"cut": good[:900], "header": good[:40], "brand": good[:8]+b"avif"+good[12:],
                 "boxes": good[:60]+b"\xff"*80+good[140:], "empty": b"", "text": b"not a picture"*40}
        for name, data in cases.items():
            path = self.src/f"{name}.heic"
            path.write_bytes(data)
            with self.subTest(name), self.assertRaises(PhotoError):
                photos.render_photo(path)
        self.assertEqual(photos.source_note(path), "")

    def test_oversize_is_refused_before_decoding(self):
        data = (HERE/"several.heif").read_bytes()
        size = (96).to_bytes(4, "big")+(64).to_bytes(4, "big")
        path = self.src/"huge.heic"
        path.write_bytes(data.replace(b"ispe\0\0\0\0"+size, b"ispe\0\0\0\0"+(20000).to_bytes(4, "big")*2))
        with self.assertRaises(PhotoError):
            photos.render_photo(path)


class ExportTests(Folder):
    def test_png_and_jpeg_are_clean_and_match_the_picture(self):
        for name in ("private.heic", "rotated.heic", "several.heif", "gainmap.heic", "pq.heic"):
            source = self.copy(name)
            before = hashlib.sha256(source.read_bytes()).digest()
            image = photos.render_photo(source)
            for fmt, ext in (("PNG", ".png"), ("JPEG", ".jpeg"), ("JPG", ".jpg"), (MATCH, ".jpg")):
                with self.subTest(name=name, fmt=fmt):
                    result = photos.save_copy(image, {}, self.out, output_format=fmt, source_path=source,
                                              quality=95, preserve_jpeg=True, edited=True)
                    saved = Path(result[0] if isinstance(result, tuple) else result)
                    self.assertEqual(saved.suffix, ext)
                    self.assert_clean(saved)
                    with Image.open(saved) as copy:
                        self.assertEqual((copy.format, copy.size), ("PNG" if fmt == "PNG" else "JPEG", image.size))
                        if fmt == "PNG":
                            self.assertEqual(copy.convert("RGB").tobytes(), image.tobytes())
                        else:
                            self.near(copy.convert("RGB"), {(16, 16): image.getpixel((16, 16))}, 6)
            self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), before)

    def test_match_original_reads_content_not_the_name(self):
        renamed = self.copy("private.heic", "renamed.png")
        self.assertEqual(photos.output_extension(MATCH, renamed), ".jpg")
        self.assertTrue(photos.is_heic_file(renamed))

    def test_batch(self):
        names = ("private.heic", "rotated.heic", "several.heif", "truncated.heic")
        sources = [self.copy(name) for name in names]
        sources.append(self.copy("pq.heic", "UPPER.HEIC"))
        Image.new("RGB", (30, 20), "navy").save(self.src/"plain.png")
        before = {p: p.read_bytes() for p in self.src.iterdir()}
        for number, options in enumerate((ExportOptions(output_format=MATCH), ExportOptions(output_format="PNG"),
                                          ExportOptions(output_format="JPG", synthetic=True, random_names=True))):
            out = self.dir/f"batch{number}"
            out.mkdir()
            found = batch_engine.discover([self.src], False, (out,))
            self.assertEqual(len(found.items), 6)
            report = batch_engine.BatchRun(found, out, options).run()
            self.assertEqual((report.verified, report.failed), (5, 1))
            items = {item.path.name: item for item in found.items}
            self.assertTrue(items["truncated.heic"].failed)
            self.assertIn("2 other pictures", items["several.heif"].note)
            self.assertIn("HDR", items["UPPER.HEIC"].note)
            self.assertEqual(items["private.heic"].note, "")
            if options.output_format == MATCH:
                self.assertEqual({n: i.output.suffix for n, i in items.items() if i.output},
                                 {"private.heic": ".jpg", "rotated.heic": ".jpg", "several.heif": ".jpg",
                                  "UPPER.HEIC": ".jpg", "plain.png": ".png"})
            for item in found.items:
                if item.output and not options.synthetic:
                    self.assert_clean(item.output)
                elif item.output:
                    text = str(tags(item.output))
                    self.assertNotIn("Fixture", text)
                    self.assertNotIn("SERIAL", text)
        self.assertEqual({p: p.read_bytes() for p in self.src.iterdir()}, before)


class WorkspaceTests(Folder):
    BOX = (0, 0, 48, 32)

    def setUp(self):
        super().setUp()
        from app import App
        self.root = tk.Tk()
        self.app = App(self.root, settings_path=self.dir/"prefs.json")
        self.addCleanup(self.app.close)
        self.quick, self.edit, self.redact, self.batch = self.app.workspaces
        self.errors = []
        self.root.report_callback_exception = lambda *a: self.errors.append(str(a[1]))
        self.root.update()

    def tearDown(self):
        self.assertEqual(self.errors, [])

    def wait(self, condition):
        until(self.root, condition)
        self.root.update()

    def tab(self, tab):
        self.app.tabs.select(tab)
        self.root.update()
        self.wait(lambda: not (self.quick.busy or self.edit.busy or self.redact.busy or self.redact.loading))

    def texts(self, widget):
        own = str(widget.cget("text")) if "text" in widget.keys() else ""
        return " | ".join([own, *map(self.texts, widget.winfo_children())])

    def test_cover_follows_a_heic_photo_through_every_workspace(self):
        source = self.copy("several.heif")
        before = source.read_bytes()
        self.tab(self.quick)
        self.quick.open_paths([source])
        self.wait(lambda: not self.quick.busy)
        self.assertIn("2 other pictures", self.texts(self.quick))
        self.quick.redact.invoke()
        self.wait(lambda: self.redact.preview.image is not None)
        self.assertIn("2 other pictures", self.redact.view_status.get())
        preview = self.redact.preview
        expected = photos.render_photo(source)
        expected.paste("black", self.BOX)
        self.redact.tool_buttons["rectangle"].invoke()
        self.root.update()
        for event, pos in (("<ButtonPress-1>", self.BOX[:2]), ("<B1-Motion>", self.BOX[2:]),
                           ("<ButtonRelease-1>", self.BOX[2:])):
            x, y = map(round, preview.to_screen(*pos))
            preview.canvas.event_generate(event, x=x, y=y)
        self.root.update()
        preview.apply_current()
        self.assertEqual(preview.image.tobytes(), expected.tobytes())

        self.tab(self.quick)
        self.quick.save.invoke()
        self.wait(lambda: not self.quick.busy)
        saved = [self.quick.receipts[source][0]]
        self.quick.view.invoke()
        self.wait(lambda: not self.edit.busy)
        self.edit.show_view("Edit metadata")
        self.edit.fields.clear()
        self.edit.fields["Description"] = "Caption"
        self.edit.refresh()
        with patch.object(self.edit, "review_changes", return_value=True):
            self.edit.save.invoke()
        self.wait(lambda: not self.edit.busy)
        self.assertEqual(photos.open_copy(self.edit.receipt.destination)[1], {"Description": "Caption"})
        self.tab(self.batch)
        self.batch.add_paths([source])
        self.wait(lambda: not self.batch.scanning)
        self.assertIn("only the main picture", self.batch.status.get())
        self.batch.set_destination(self.out)
        self.wait(lambda: not self.batch.scanning)
        self.batch.start()
        self.wait(lambda: not self.batch.running)
        self.assertIn("without HDR or extra images", self.batch.summary_mode.get())
        saved.append(self.batch.items[0].output)
        for path in saved:
            self.assert_clean(path)
        for path in (*saved, self.edit.receipt.destination):
            with Image.open(path) as im:
                self.assertEqual(im.convert("RGB").tobytes(), expected.tobytes(), path.name)
        self.assertEqual(source.read_bytes(), before)

    def test_match_original_names_jpeg_before_saving(self):
        source = self.copy("private.heic")
        self.quick.fmt.set("Match original")
        self.quick.open_paths([source])
        self.wait(lambda: not self.quick.busy)
        self.assertIn("Match original · JPEG (HEIC is not written)", self.texts(self.quick))
        self.quick.save.invoke()
        self.wait(lambda: not self.quick.busy)
        saved = self.quick.receipts[source][0]
        self.assertEqual(saved.suffix, ".jpg")
        self.assert_clean(saved)
        self.tab(self.edit)
        self.edit.open_source(source)
        self.wait(lambda: not self.edit.busy)
        self.edit.output.set_options(ExportOptions(output_format=MATCH))
        self.edit.output.invoke()
        dialog = self.edit.output.dialog
        self.root.update()
        self.assertTrue(dialog.heic_note.winfo_ismapped())
        self.assertFalse(dialog.keep.winfo_ismapped())
        dialog.close()

    def test_damaged_heic_is_reported(self):
        source = self.copy("truncated.heic")
        self.quick.open_paths([source])
        self.wait(lambda: not self.quick.busy)
        self.assertIsNone(self.quick.path)
        self.assertIn("Could not open truncated.heic", self.quick.status.get())
        self.assertNotIn(str(self.dir), self.quick.status.get())


if __name__ == "__main__":
    unittest.main()
