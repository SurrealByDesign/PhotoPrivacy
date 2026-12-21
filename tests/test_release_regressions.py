"""Regressions isolated by independent testing of the 1.0.0-rc1 ZIP."""

from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image, ImageOps

from app import App
from batch_engine import BatchRun, discover
from fields import PhotoError
from photos import render_photo
from privacy_review import source_report
from synthetic_profiles import ExportOptions
from tests.gui_session import until


GAIN_MAP = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">
<rdf:Description xmlns:apdi="http://ns.apple.com/pixeldatainfo/1.0/">
<apdi:AuxiliaryImageType>urn:com:apple:photo:2020:aux:hdrgainmap</apdi:AuxiliaryImageType>
</rdf:Description></rdf:RDF>"""


class ReleaseRegressions(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def still_with_second_frame(self, xmp, mode="L", *, size=(131, 74), primary_xmp=b"", extra=False):
        path = self.folder / "two frames.jpg"
        main = Image.new("RGB", (262, 148), "#375c81")
        main.paste("#7bef82", (22, 44, 141, 72))
        exif = Image.Exif()
        exif[274] = 6
        exif[315] = "Original author"
        second = Image.new(mode, size, 40)
        second.encoderinfo = {"xmp": xmp}
        others = [second]
        if extra:
            others.append(Image.new("RGB", main.size, "#ff5500"))
        main.save(path, "MPO", exif=exif, xmp=primary_xmp, save_all=True, append_images=others)
        return path

    def test_hdr_import_keeps_primary_pixels_and_orientation_only(self):
        source = self.still_with_second_frame(GAIN_MAP)
        before = source.read_bytes()
        with Image.open(source) as original:
            self.assertEqual(original.n_frames, 2)
            expected = ImageOps.exif_transpose(original)
        with render_photo(source) as rendered:
            self.assertEqual(rendered.size, (148, 262))
            self.assertEqual(rendered.tobytes(), expected.tobytes())
            self.assertEqual(rendered.info, {})
        self.assertEqual(before, source.read_bytes())

    def test_unmarked_or_wrong_secondary_image_stays_unsupported(self):
        for xml, mode in (
            (b"", "L"),
            (b"<caption>hdrgainmap</caption>", "L"),
            (GAIN_MAP.replace(b"ns.apple.com", b"example.org"), "L"),
            (GAIN_MAP, "RGB"),
            (GAIN_MAP[:-15], "L"),
        ):
            with self.subTest(xmp=xml, mode=mode):
                source = self.still_with_second_frame(xml, mode)
                with self.assertRaises(PhotoError):
                    render_photo(source)
        # A marker on the primary alone, a full-size second picture or an additional
        # frame must never satisfy the narrower iPhone still exception.
        for options in ({"primary_xmp": GAIN_MAP}, {"size": (262, 148)}, {"extra": True}):
            with self.subTest(options=options):
                marker = b"" if "primary_xmp" in options else GAIN_MAP
                source = self.still_with_second_frame(marker, **options)
                before = source.read_bytes()
                with Image.open(source) as images:
                    self.assertEqual(images.n_frames, 3 if options.get("extra") else 2)
                with self.assertRaises(PhotoError):
                    render_photo(source)
                self.assertEqual(source.read_bytes(), before)

    def test_gps_direction_alone_does_not_claim_a_recorded_location(self):
        path = self.folder / "phone.jpg"
        Image.new("RGB", (120, 65)).save(path)
        rows = [("EXIF:GPS", "GPSVersionID", "2.3.0.0"), ("EXIF:GPS", "GPSImgDirection", "57")]
        with patch("privacy_review.all_metadata", return_value=(rows, [])):
            self.assertEqual(set(source_report(path).categories), {"EXIF", "Other GPS tags"})
            rows.extend([("EXIF:GPS", "GPSLatitude", "12.5"), ("EXIF:GPS", "GPSLongitude", "-4.3")])
            self.assertEqual(set(source_report(path).categories), {"EXIF", "GPS"})

    def test_retry_refreshes_repaired_input_size_and_preserves_other_items(self):
        source = self.folder / "album"
        destination = self.folder / "verified"
        source.mkdir()
        destination.mkdir()
        broken = source / "broken.png"
        good = source / "ok.png"
        broken.write_bytes(b"broken")
        Image.new("RGB", (31, 31), "#139452").save(good)
        collection = discover([source])
        first = BatchRun(collection, destination, ExportOptions()).run()
        self.assertEqual((first.verified, first.failed), (1, 1))
        original_size = broken.stat().st_size + good.stat().st_size
        Image.new("RGB", (492, 206), "#248713").save(broken)
        final = BatchRun(collection, destination, ExportOptions(), only_failed=True).run()
        self.assertEqual((final.verified, final.failed, final.skipped), (1, 0, 1))
        self.assertEqual(first.input_bytes, original_size)
        self.assertEqual(final.input_bytes, broken.stat().st_size + good.stat().st_size)
        for item in collection.items:
            self.assertEqual(item.size, item.path.stat().st_size)

    def test_small_window_controls_fit_across_themes(self):
        root = tk.Tk()
        app = App(root, settings_path=self.folder / "preferences.json")
        app.tabs.select(app.clean)
        app.edit.show_view("Edit metadata")
        self.addCleanup(app.close)
        source = self.folder / "test.png"
        Image.new("RGB", (256, 140), "#246183").save(source)
        app.clean.open_paths([source])
        until(root, lambda: app.clean.preview.image is not None)
        for mode in ("Light", "Dark"):
            app.set_theme(mode)
            for size in ("660x435", "700x500", "820x570", "880x590", "1175x710", "1280x720"):
                with self.subTest(size=size, mode=mode):
                    root.geometry(size)
                    app.tabs.select(app.clean)
                    root.update()
                    feedback = app.clean.footer_text.get()
                    self.assertTrue(feedback.endswith(("256 × 140 px", "256×140")), feedback)
                    for control in [app.clean.review, app.appearance_button, *app.nav_buttons]:
                        self.assertTrue(control.winfo_ismapped())
                        self.assertGreaterEqual(control.winfo_width(), control.winfo_reqwidth() - 2)
                    if app.appearance_symbol.winfo_ismapped():
                        self.assertGreaterEqual(
                            app.appearance_symbol.winfo_width(), app.appearance_symbol.winfo_reqwidth() - 2
                        )
                    app.tabs.select(app.edit)
                    root.update()
                    self.assertTrue(app.edit.output.winfo_ismapped())
                    self.assertGreaterEqual(
                        app.edit.output.winfo_width(), app.edit.output.winfo_reqwidth() - 2
                    )
                    if app.edit.single_pane:
                        for _ in range(2):
                            app.edit.switch_pane.invoke()
                            root.update()
                            self.assertGreaterEqual(
                                app.edit.output.winfo_width(), app.edit.output.winfo_reqwidth() - 2
                            )
# SPDX-License-Identifier: MPL-2.0
