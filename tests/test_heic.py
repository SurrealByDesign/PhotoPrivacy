# SPDX-License-Identifier: MPL-2.0
"""HEIC input: decoding, notices, clean exports and use across the four workspaces.

Tests marked needs_codec decode with Microsoft's extensions and are skipped where Windows has none.
The others replace the Windows decoder, so missing and failing codecs are covered on every computer.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from io import BytesIO
from pathlib import Path
import shutil
import sys
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image

import batch_engine
from fields import PhotoError
import heic_photo
import photos
from photo_info import inspect_photo
from privacy_review import source_report
from synthetic_profiles import ExportOptions
from tests.fixtures import tags
from tests.gui_session import until
import wic_decoder

HERE = Path(__file__).parent / "heic"
MATCH = "Match original format"
RED, GREEN, BLUE, YELLOW = (220, 40, 40), (40, 170, 70), (50, 80, 210), (240, 210, 60)
# Tags ExifTool derives from the file system and from the encoded picture itself.
GROUPS = {"SourceFile", "ExifTool", "System", "File", "Composite", "PNG", "JFIF"}
PRIVATE = b"Fixture", b"SERIAL", b"Exif\0", b"ns.adobe.com", b"ftyp", b"hvcC", b"2024:05:06"


def codec_problem():
    try:
        heic_photo.check_codec()
        heic_photo.check_codec(10, True)
        heic_photo.check_codec(10)
    except PhotoError as error:
        return str(error)
    return ""


needs_codec = unittest.skipIf(codec_problem(), "Windows HEIF and HEVC extensions are not available")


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


class NativeBoundaryTests(Folder):
    """What happens around the Windows decoder. No codec is needed."""

    def setUp(self):
        super().setUp()
        self.enterContext(patch.object(heic_photo, "_checked", set()))

    def fake(self, view, layout, bytes_each, size):
        """Stand in for Windows: the stored quadrants of the fixture, in its unrotated layout."""
        image = Image.new("RGB", size)
        for i, color in enumerate((RED, GREEN, BLUE, YELLOW)):
            image.paste(color, (48*(i % 2), 32*(i//2), 48*(i % 2)+48, 32*(i//2)+32))
        return bytearray(image.convert("RGB").tobytes("raw", "BGRX"))

    def refuse(self, error):
        return patch.object(wic_decoder, "decode", side_effect=error)

    def test_missing_codecs_are_explained_and_details_stay_readable(self):
        for error, named, absent in (
                (wic_decoder.NoContainerCodec("0x88982F07"), "HEIF Image Extension and HEVC Video Extensions", None),
                (wic_decoder.DecodeError("0xC00D5212"), "HEVC Video Extensions", "HEIF Image Extension")):
            with self.subTest(named), self.refuse(error):
                for read in (photos.render_photo, lambda p: inspect_photo(p, photos.SourceBinding())):
                    with self.assertRaises(PhotoError) as caught:
                        read(HERE/"private.heic")
                    self.assertIn(named, str(caught.exception))
                    self.assertIn("JPEG and PNG photos still work", str(caught.exception))
                    self.assertNotIn(str(absent), str(caught.exception))
                self.assertEqual(photos.source_note(HERE/"several.heif"),
                                 "Only the main picture is copied. Not kept: 2 other pictures.")
                self.assertIn("GPS", source_report(HERE/"private.heic").categories)

    def test_a_codec_installed_later_is_noticed(self):
        with self.refuse(wic_decoder.DecodeError("missing")), self.assertRaises(PhotoError):
            heic_photo.check_codec()
        self.assertEqual(heic_photo._checked, set())

    def test_a_codec_that_returns_wrong_colors_is_not_used(self):
        def swapped(view, layout, bytes_each, size):
            return bytearray(Image.new("RGB", size, (40, 170, 70)).tobytes("raw", "BGRX"))
        with patch.object(wic_decoder, "decode", side_effect=swapped) as decode:
            with self.assertRaisesRegex(PhotoError, "wrong colors"):
                photos.render_photo(HERE/"private.heic")
        self.assertEqual(decode.call_count, 1)  # The photo itself was never handed over.

    def test_decoder_failures_are_contained(self):
        with patch.object(heic_photo, "check_codec"):
            for error in (wic_decoder.DecodeError("0xC00D36B4"), OSError("lost"), ValueError("short"), RuntimeError("x")):
                with self.subTest(repr(error)), self.refuse(error), self.assertRaises(PhotoError) as caught:
                    photos.render_photo(HERE/"private.heic")
                self.assertNotIn("private", str(caught.exception))

    def test_jpeg_and_png_never_reach_the_windows_decoder(self):
        plain = Image.new("RGB", (30, 20), "navy")
        for name in ("a.png", "b.jpg", "c.heic"):  # The last one is a PNG with a misleading name.
            plain.save(self.src/name, "JPEG" if name == "b.jpg" else "PNG")
        with self.refuse(AssertionError("decoder used")) as decode:
            for path in self.src.iterdir():
                self.assertEqual(photos.render_photo(path).size, (30, 20))
                self.assertEqual(inspect_photo(path, photos.SourceBinding())[1].warning, "")
        decode.assert_not_called()

    def test_batch_continues_without_codecs(self):
        self.copy("private.heic")
        self.copy("pq.heic")
        for name in ("a.png", "b.jpg", "z.png"):
            Image.new("RGB", (30, 20), "navy").save(self.src/name)
        with self.refuse(wic_decoder.NoContainerCodec("missing")):
            found = batch_engine.discover([self.src], False, (self.out,))
            report = batch_engine.BatchRun(found, self.out, ExportOptions(output_format=MATCH)).run()
        self.assertEqual((report.verified, report.failed), (3, 2))
        self.assertEqual({i.path.name for i in found.items if i.failed}, {"private.heic", "pq.heic"})
        self.assertEqual(len(list(self.out.glob("*.png")) + list(self.out.glob("*.jpg"))), 3)

    def test_every_stored_orientation_is_applied_once(self):
        data = (HERE/"camera.heic").read_bytes()
        stored = Image.new("RGB", (96, 64))
        stored.paste(Image.frombytes("RGB", (96, 64), bytes(self.fake(None, None, 4, (96, 64))), "raw", "BGRX"))
        for turn in range(4):
            for axis in range(2):
                path = self.src/f"{turn}{axis}.heic"
                changed = data.replace(b"irot\x03", b"irot"+bytes([turn])).replace(b"imir\x01", b"imir"+bytes([axis]))
                self.assertIn(b"irot"+bytes([turn]), changed)
                path.write_bytes(changed)
                want = stored.rotate(90*turn, expand=True)
                want = want.transpose(Image.Transpose.FLIP_LEFT_RIGHT if axis else Image.Transpose.FLIP_TOP_BOTTOM)
                with self.subTest(turn=turn, axis=axis), patch.object(heic_photo, "check_codec"), \
                        patch.object(wic_decoder, "decode", side_effect=self.fake) as decode:
                    self.assertEqual(photos.render_photo(path).tobytes(), want.tobytes())
                    # The view Windows gets has no orientation left to apply a second time.
                    view = heic_photo.HeifFile(decode.call_args.args[0])
                    self.assertFalse({b"irot", b"imir", b"clap"} & {
                        k for item in (view.primary, *view.tiles(view.primary)) for k, _ in view.described(item)})

    def test_stored_crop(self):
        heif = heic_photo.HeifFile((HERE/"private.heic").read_bytes())
        crop = b"".join(n.to_bytes(4, "big", signed=True) for n in (40, 1, 20, 1, -8, 1, 12, 2))
        self.assertEqual(heic_photo._crop(heif, crop, (96, 64)), (20, 28, 60, 48))
        for bad in ((200, 1, 20, 1, 0, 1, 0, 1), (40, 1, 20, 1, 90, 1, 0, 1), (40, 0, 20, 1, 0, 1, 0, 1)):
            with self.assertRaises((ValueError, ZeroDivisionError)):
                heic_photo._crop(heif, b"".join(n.to_bytes(4, "big", signed=True) for n in bad), (96, 64))

    def test_source_identity_covers_the_decoded_bytes(self):
        source, binding = self.copy("private.heic"), photos.SourceBinding()
        binding.pin(source)
        digest = hashlib.sha256(source.read_bytes()).digest()
        self.assertEqual(binding.digest, digest)
        seen = []

        def spy(stream):
            seen.append(stream)
            return heif_file(stream)
        heif_file = heic_photo.HeifFile
        with patch.object(heic_photo, "HeifFile", side_effect=spy), patch.object(heic_photo, "check_codec"), \
                patch.object(wic_decoder, "decode", side_effect=self.fake):
            photos.render_photo(source, binding=binding)
            self.assertEqual([hashlib.sha256(data).digest() for data in seen], [digest])
            source.write_bytes((HERE/"rotated.heic").read_bytes())
            with patch.object(wic_decoder, "decode") as decode, self.assertRaises(PhotoError):
                photos.render_photo(source, binding=binding)
            decode.assert_not_called()

    def test_nothing_is_written_while_decoding(self):
        writes = []

        def audit(event, args):
            if writes is not None and event == "open" and active and isinstance(args[1], str) and set(args[1]) & set("wax+"):
                writes.append(args[0])
        active = [1]
        sys.addaudithook(audit)
        try:
            with patch.object(heic_photo, "check_codec"), patch.object(wic_decoder, "decode", side_effect=self.fake):
                photos.render_photo(HERE/"private.heic")
        finally:
            active.clear()
        self.assertEqual(writes, [])

    def test_unreliable_formats_are_refused_before_decoding(self):
        heif = heic_photo.HeifFile((HERE/"private.heic").read_bytes())
        for coding, color in (((1, 12), (1, 13, 6, 1)), ((3, 10), (1, 13, 6, 1)), ((2, 10), (9, 16, 9, 1)),
                              ((2, 10), (1, 13, 6, 0)), ((3, 8), (1, 13, 0, 0)), ((1, 8), (1, 13, 14, 1))):
            with self.subTest(coding=coding, color=color), patch.object(wic_decoder, "decode") as decode, \
                    self.assertRaisesRegex(PhotoError, "reliably"):
                heic_photo._native(heif, heif.primary, (*color, None), heic_photo.Coding(*coding, color))
            decode.assert_not_called()

    def test_heic_is_never_written(self):
        with self.assertRaises(Exception):
            Image.new("RGB", (64, 64)).save(BytesIO(), format="HEIF")


@needs_codec
class DecodeTests(Folder):
    def inspect(self, name):
        return inspect_photo(HERE/name, photos.SourceBinding())

    def test_phone_color_and_mirrored_rotation(self):
        """4:2:0 with the phone color matrix, turned and mirrored. EXIF repeats the orientation."""
        image, snap = self.inspect("camera.heic")
        self.assertEqual((image.size, snap.size), ((64, 96), (64, 96)))
        self.near(image, {(16, 20): RED, (48, 20): BLUE, (16, 76): GREEN, (48, 76): YELLOW}, 2)

    def test_parallel_decoding(self):
        with ThreadPoolExecutor(4) as pool:
            images = list(pool.map(photos.render_photo, [HERE/"camera.heic", HERE/"pq.heic", HERE/"private.heic"]*6))
        for i, image in enumerate(images):
            self.assertEqual(image.tobytes(), images[i % 3].tobytes())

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
        # Damage inside the coded picture passes the structure checks and has to be caught by Windows.
        start = good.index(b"mdat")
        cases["picture"] = good[:start+4]+b"\xff"*(len(good)-start-4)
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
    @needs_codec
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

    @needs_codec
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

    def test_missing_codecs_are_explained_in_the_window(self):
        heic, png = self.copy("private.heic"), self.src/"plain.png"
        Image.new("RGB", (30, 20), "navy").save(png)
        with patch.object(heic_photo, "_checked", set()), \
                patch.object(wic_decoder, "decode", side_effect=wic_decoder.NoContainerCodec("missing")):
            self.quick.open_paths([heic])
            self.wait(lambda: not self.quick.busy)
            self.assertIn("HEIF Image Extension and HEVC Video Extensions", self.quick.status.get())
            self.quick.open_paths([png])
            self.wait(lambda: not self.quick.busy)
            self.quick.save.invoke()
            self.wait(lambda: not self.quick.busy)
            self.assertTrue(self.quick.receipts[png][0].is_file())
        self.app.show_help()
        self.root.update()
        frame = self.app.help_window.winfo_children()[0]
        buttons = {w.cget("text"): w for part in (frame, *frame.winfo_children()) for w in part.winfo_children()
                   if w.winfo_class() == "TButton"}
        with patch("app.os.startfile") as opened:
            for text in ("HEIF Image Extension…", "HEVC Video Extensions…"):
                buttons[text].invoke()
        self.assertEqual([call.args[0] for call in opened.call_args_list],
                         ["https://apps.microsoft.com/detail/9pmmsr1cgpwg", "https://apps.microsoft.com/detail/9nmzlz57r3t7"])

    @needs_codec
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

    @needs_codec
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
