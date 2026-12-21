import hashlib
import io
import re
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from cropping import pixel_digest
from editing import BlurBrush, BlurRect, Brush, Crop, EditPlan, Rectangle, Rotate, Stamp
from fields import PhotoError
import jpeg_codec
from photos import inspect_jpeg, open_copy, output_extension, render_photo, save_copy, verify
from tests.fixtures import exiftool, phone, tags


def embedded_jpeg(path):
    # ExifTool reports File geometry / coding process and neutral JFIF defaults.
    source = tags(path)
    structural = {"File:FileType", "File:FileTypeExtension", "File:MIMEType", "File:ImageWidth",
                  "File:ImageHeight", "File:EncodingProcess", "File:BitsPerSample",
                  "File:ColorComponents", "File:YCbCrSubSampling", "File:ExifByteOrder",
                  "JFIF:JFIFVersion", "JFIF:ResolutionUnit", "JFIF:XResolution", "JFIF:YResolution"}
    return {k: v for k, v in source.items() if k not in structural and k != "SourceFile"
            and k.split(":")[0] not in {"System", "ExifTool", "Composite"}}


class JpegExportTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.rgb = Image.new("RGB", (97, 71))
        self.rgb.putdata([((x*23+y*11)%256, (x^y)*2%256, 255-(x*y)%256)
                          for y in range(71) for x in range(97)])

    def test_jpeg_marker_validation_eoi_and_exact_entropy_consumption(self):
        for optimized in (False, True):
            raw = save_copy(self.rgb, {}, self.folder, output_format="JPG", optimize=optimized).read_bytes()
            self.assertEqual(inspect_jpeg(io.BytesIO(raw)), {})
            mutations = {
                "trailer": raw + b"private", "short scan": raw[:-9] + jpeg_codec.EOI,
                "extra scan": raw[:-2] + b"hidden" + jpeg_codec.EOI,
                "COM": raw[:20] + b"\xff\xfe\x00\x04xx" + raw[20:],
                "APP15": raw[:20] + b"\xff\xef\x00\x04xx" + raw[20:],
                "fake jfif thumbnail": raw[:18] + b"\x01\x01" + raw[20:],
                "APP1": raw[:20]+b"\xff\xe1\x00\x06test"+raw[20:],
                "truncated": raw[:-1], "repeated EOI": raw+jpeg_codec.EOI,
                "new scan": raw[:-2] + b"\xff\xda\x00\x03\x00" + jpeg_codec.EOI,
                "empty SOS segment": raw.replace(b"\xff\xda\x00\x0c", b"\xff\xda\x00\x02", 1),
            }
            for issue, candidate in mutations.items():
                with self.subTest(optimized=optimized, issue=issue), self.assertRaises(PhotoError):
                    inspect_jpeg(io.BytesIO(candidate))

    def test_tagged_phone_clean_jpeg_metadata_rewrite_and_clear_exiftool(self):
        source = phone(self.folder)
        source_hash = hashlib.sha256(source.read_bytes()).digest()
        clean = save_copy(render_photo(source), {}, self.folder, source_path=source, output_format="JPG")
        decoded, fields = open_copy(clean)
        self.assertEqual((decoded.size, fields), ((41, 73), {}))
        clean_hash = hashlib.sha256(clean.read_bytes()).digest()
        self.assertEqual(embedded_jpeg(clean), {})
        self.assertEqual(exiftool(self.folder, "-b", "-ThumbnailImage", clean.name, binary=True), b"")
        edited_fields = {"Description": "Données synthétiques · 東京", "Make": "Test",
                         "GPS latitude": "-12.5", "GPS longitude": "98.5"}
        edited = save_copy(decoded, edited_fields, self.folder, edited=True, source_path=clean,
                           native_exif=True, output_format="JPEG", preserve_jpeg=True)
        self.assertEqual(edited.suffix, ".jpeg")
        self.assertEqual(embedded_jpeg(edited), {
            "XMP-dc:Description": edited_fields["Description"], "IFD0:Make": "Test",
            "GPS:GPSLatitude": 12.5, "GPS:GPSLongitude": 98.5, "GPS:GPSLatitudeRef": "S",
            "GPS:GPSLongitudeRef": "E", "GPS:GPSVersionID": "2 3 0 0"})
        edited_img, saved_fields = open_copy(edited)
        self.assertEqual((edited_img.tobytes(), saved_fields), (decoded.tobytes(), edited_fields))
        cleared = save_copy(edited_img, {}, self.folder, edited=True, source_path=edited,
                            output_format="Match original format", preserve_jpeg=True)
        self.assertEqual(cleared.read_bytes(), clean.read_bytes())
        self.assertEqual(embedded_jpeg(cleared), {})
        self.assertEqual(hashlib.sha256(clean.read_bytes()).digest(), clean_hash)
        self.assertEqual(hashlib.sha256(source.read_bytes()).digest(), source_hash)

    def test_hidden_pixel_pair_redaction_coverage_and_compression_boundaries(self):
        # The only difference between source pictures is underneath the same opaque rectangle.
        changed = self.rgb.copy()
        changed.paste("magenta", (19, 16, 55, 42))
        operations = (Rectangle((19, 16, 55, 42), "black"), Brush(((3, 19), (60, 50)), 6, "blue"),
                      Stamp((72, 22), 15, 21, "circle", "white"), BlurBrush(((74,27),), 5, 3),
                      BlurRect((6,20,11,29),3), Crop((2, 1, 94, 69)), Rotate(True))
        plans = [EditPlan(im.size, pixel_digest(im), operations) for im in (self.rgb, changed)]
        composed = [plan.compose(im) for plan, im in zip(plans, (self.rgb, changed))]
        self.assertEqual(composed[0].tobytes(), composed[1].tobytes())
        mask = plans[0].redaction_mask()
        self.assertEqual((mask.size, mask.mode), ((68, 92), "L"))
        reports = []
        for quality in (1, 95, 100):
            paths = [save_copy(im, {}, self.folder, output_format="JPEG", quality=quality,
                               redaction_mask=mask, verify_report=reports.append) for im in composed]
            self.assertEqual(paths[0].read_bytes(), paths[1].read_bytes())
            self.assertEqual(open_copy(paths[0])[0].tobytes(), open_copy(paths[1])[0].tobytes())
            self.assertEqual(reports[-1]["mode"], "JPEG lossy")
            self.assertGreater(reports[-1]["edge_pixels"], 50)
            self.assertGreater(reports[-1]["edge_max_error"], 0)
            self.assertGreater(reports[-1]["mean_error"], 0)
            self.assertEqual(verify(paths[0], composed[0], {}, quality=quality)["mode"], "JPEG lossy")
        self.assertTrue(reports[0]["edge_warning"])
        self.assertLess(reports[-1]["edge_mean_error"], reports[0]["edge_mean_error"])

    def test_reject_unverified_and_changed_source_before_publication(self):
        clean = save_copy(self.rgb, {}, self.folder, output_format="JPG")
        decoded, _ = open_copy(clean)
        clean.write_bytes(save_copy(Image.new("RGB", decoded.size, "red"), {}, self.folder, output_format="JPEG").read_bytes())
        before = {p.name for p in self.folder.iterdir()}
        with self.assertRaises(PhotoError):
            save_copy(decoded, {}, self.folder, edited=True, output_format="JPG", preserve_jpeg=True, source_path=clean)
        for invalid_quality in (0, 101, 95.4):
            with self.assertRaises(PhotoError):
                save_copy(decoded, {}, self.folder, output_format="JPEG", quality=invalid_quality)
        with self.assertRaisesRegex(PhotoError, "JPEG segment"):
            save_copy(decoded, {"Make": "A"*32760, "Model": "B"*32760}, self.folder, edited=True,
                      native_exif=True, output_format="JPEG")
        self.assertEqual({p.name for p in self.folder.iterdir()}, before)
        with self.assertRaises(PhotoError):
            verify(clean, self.rgb, {})

    def test_extended_unicode_fields_verified_and_independently_readable(self):
        values = {"Description": "界🙂"*14500, "Title": "Long synthetic caption"}
        large = save_copy(self.rgb, values, self.folder, output_format="JPG", edited=True)
        self.assertEqual(open_copy(large)[1], values)
        self.assertEqual(tags(large)["XMP-dc:Description"], values["Description"])
        raw = large.read_bytes()
        extension = raw.index(jpeg_codec.EXTENDED)
        broken = bytearray(raw)
        broken[extension+len(jpeg_codec.EXTENDED)] ^= 1
        with self.assertRaises(PhotoError):
            inspect_jpeg(io.BytesIO(broken))

    def test_matching_content_extension_and_collision_safe_names(self):
        for name, fmt, ext in (("image.JpEg","JPEG",".JpEg"), ("image.JpG","JPEG",".JpG"),
                               ("image.PNG","PNG",".PNG"), ("renamed.jpg","PNG",".png"),
                               ("renamed.png","JPEG",".jpg")):
            source = self.folder / name
            self.rgb.save(source, fmt)
            self.assertEqual(output_extension("Match original format", source), ext)
            saved = save_copy(render_photo(source), {}, self.folder, source_path=source,
                              output_format="Match original format", random_names=True)
            self.assertRegex(saved.name, r"^[0-9a-f]{24}"+re.escape(ext)+"$")
        (self.folder/"photo-000001.jpg").write_bytes(b"occupied")
        with ThreadPoolExecutor(max_workers=3) as pool:
            jobs = [pool.submit(save_copy, self.rgb, {}, self.folder, output_format="JPG", sequence=1)
                    for _ in range(7)]
            names = {job.result().name for job in jobs}
        self.assertEqual(names, {f"photo-{i:06d}.jpg" for i in range(2,9)})
        self.assertEqual((self.folder/"photo-000001.jpg").read_bytes(), b"occupied")
        with patch("photos.secrets.token_hex", side_effect=["a"*24, "a"*24, "b"*24]):
            first = save_copy(self.rgb, {}, self.folder, random_names=True)
            second = save_copy(self.rgb, {}, self.folder, random_names=True)
            self.assertNotEqual(first, second)


if __name__ == "__main__":
    unittest.main()
# SPDX-License-Identifier: MPL-2.0
