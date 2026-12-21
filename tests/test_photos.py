import struct
import tempfile
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageCms, PngImagePlugin

from fields import CUSTOM_PREFIX, PhotoError, validate
from inspector import all_metadata
from photos import open_copy, render_photo, save_copy, verify
from tests.fixtures import chunk, exiftool, phone, tags


STRUCTURE = {"PNG:ImageWidth", "PNG:ImageHeight", "PNG:BitDepth", "PNG:ColorType",
             "PNG:Compression", "PNG:Filter", "PNG:Interlace"}


def embedded(path):
    return {k: v for k, v in tags(path).items()
            if k not in {"SourceFile", "File:FileType", "File:FileTypeExtension", "File:MIMEType"}
            and k.split(":")[0] not in {"System", "ExifTool", "Composite"}
            and k not in STRUCTURE}


class PhotoTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.rgb = Image.new("RGB", (8, 7), (2, 37, 90))

    def test_phone_metadata_orientation_thumbnail_and_original(self):
        source = phone(self.folder)
        original = source.read_bytes()
        raw = tags(source)
        self.assertEqual(raw["IFD0:Software"], "FixtureOS 9.4")
        self.assertEqual(raw["Apple:MakerNoteVersion"], 37)
        self.assertEqual(raw["IFD0:Orientation"], 6)
        self.assertIn("GPS:GPSLatitude", raw)
        self.assertIn("GPS:GPSLongitude", raw)
        self.assertEqual(exiftool(self.folder, "-b", "-ThumbnailImage", source.name, binary=True),
                         (self.folder / "thumb.jpg").read_bytes())
        rows, _ = all_metadata(source)
        for tag in ["Make", "Model", "Software", "MakerNoteVersion", "ThumbnailImage",
                    "LensModel", "GPSLatitude", "GPSLongitude", "SerialNumber", "CameraFirmware"]:
            self.assertTrue(any(name == tag for _, name, _ in rows), tag)
        self.assertTrue(any("Apple" in group and name == "MakerNoteVersion" and value == "37"
                            for group, name, value in rows))
        image = render_photo(source)
        with Image.open(source) as decoded:
            expected = decoded.transpose(Image.Transpose.ROTATE_270)
            self.assertEqual(image.tobytes(), expected.tobytes())
            self.assertEqual(image.size, (41, 73))
        clean = save_copy(image, {}, self.folder)
        self.assertEqual(embedded(clean), {})
        fields = {"Make": "Test Instruments", "Model": "Phone B", "Software": "Recorded 2.0",
                  "Lens model": "Tele 52", "GPS latitude": "-12.5", "GPS longitude": "30.25"}
        edited = save_copy(open_copy(clean)[0], fields, self.folder, edited=True)
        self.assertEqual(embedded(edited), {
            "XMP-tiff:Make": "Test Instruments", "XMP-tiff:Model": "Phone B",
            "XMP-tiff:Software": "Recorded 2.0", "XMP-exifEX:LensModel": "Tele 52",
            "XMP-exif:GPSLatitude": -12.5, "XMP-exif:GPSLongitude": 30.25})
        self.assertEqual(open_copy(edited)[1], fields)
        self.assertEqual(source.read_bytes(), original)
        self.assertEqual(embedded(clean), {})

    def test_fields_round_trip_clear_and_validation(self):
        fields = {"Title": "雪 & <rain>", "Description": "Cafe\u0301\n© 🌱",
                  "Keywords": "雪\n🌿\nwith, comma", "Author": "李", "Copyright": "© 2040",
                  CUSTOM_PREFIX + "Notes 雪": "Version ①", "Capture date/time": "2024-02-29 09:18:07",
                  "GPS latitude": "-0.0000000001", "GPS longitude": "180"}
        saved = save_copy(self.rgb, fields, self.folder, edited=True)
        image, reopened = open_copy(saved)
        self.assertEqual(reopened, fields)
        seen = embedded(saved)
        self.assertEqual(seen["XMP-dc:Title"], fields["Title"])
        self.assertEqual(seen["XMP-dc:Subject"], fields["Keywords"].splitlines())
        self.assertEqual(seen["XMP-dc:Creator"], "李")
        self.assertEqual(seen["XMP-dc:Rights"], "© 2040")
        self.assertEqual(embedded(save_copy(image, {}, self.folder, edited=True)), {})
        for key, bad in [("GPS latitude", "91"), ("GPS longitude", "NaN"),
                         ("Capture date/time", "2025-02-29 00:00:00"), ("Title", "abc\0x"),
                         (CUSTOM_PREFIX, "val"), ("Keywords", "one\n\ntwo")]:
            with self.subTest(key=key), self.assertRaises(PhotoError):
                validate(key, bad)

    def test_inspector_preserves_duplicate_tags_and_does_not_infer_versions(self):
        path = self.folder / "二つ.png"
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", "first")
        info.add_itxt("Comment", "第二")
        self.rgb.save(path, pnginfo=info)
        rows, _ = all_metadata(path)
        comments = [(group, value) for group, tag, value in rows if tag == "Comment"]
        self.assertEqual({value for _, value in comments}, {"first", "第二"})
        self.assertEqual(len({group for group, _ in comments}), 2)
        self.assertFalse(any(tag in {"Software", "FirmwareVersion", "CameraFirmware", "OSVersion"}
                             for _, tag, _ in rows))

    def test_alpha_profile_unknown_chunks_text_and_trailing_data(self):
        info = PngImagePlugin.PngInfo()
        info.add_text("Comment", "private text")
        info.add_itxt("Note", "非公開")
        info.add(b"prIv", b"opaque private payload")
        pixels = Image.new("RGBA", (3, 1))
        pixels.putdata([(255, 0, 0, 0), (100, 200, 22, 255), (255, 0, 0, 128)])
        path = self.folder / "hidden.png"
        profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        pixels.save(path, pnginfo=info, icc_profile=profile)
        with path.open("ab") as stream:
            stream.write(b"private trailing data")
        original = path.read_bytes()
        rgb = render_photo(path)
        self.assertEqual(list(rgb.get_flattened_data()), [(255,255,255), (100,200,22), (255,127,127)])
        output = save_copy(rgb, {}, self.folder)
        self.assertEqual(embedded(output), {})
        self.assertEqual(open_copy(output)[0].tobytes(), rgb.tobytes())
        self.assertEqual(path.read_bytes(), original)

    def test_unsupported_and_animation(self):
        path = self.folder / "animated.png"
        self.rgb.save(path, save_all=True, append_images=[Image.new("RGB", self.rgb.size, "white")])
        with self.assertRaisesRegex(PhotoError, "Animated"):
            render_photo(path)
        self.rgb.save(path, "BMP")
        with self.assertRaisesRegex(PhotoError, "Unsupported"):
            render_photo(path)
        Image.new("I;16", (5, 4)).save(path)
        with self.assertRaisesRegex(PhotoError, "16-bit"):
            render_photo(path)

    def test_linear_icc_and_gamma_are_converted_to_srgb(self):
        # Make a synthetic matrix RGB profile with linear channel transfer curves.
        profile = bytearray(ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes())
        count = struct.unpack_from(">I", profile, 128)[0]
        for i in range(count):
            tag, offset, length = struct.unpack_from(">4sII", profile, 132 + i*12)
            if tag in (b"rTRC", b"gTRC", b"bTRC"):
                curve = struct.pack(">4sIIH", b"curv", 0, 1, 256)
                profile[offset:offset+length] = curve.ljust(length, b"\0")
        source = Image.new("RGB", (2, 1), (128, 64, 32))
        path = self.folder / "linear.png"
        source.save(path, icc_profile=bytes(profile))
        from_icc = render_photo(path)
        self.assertEqual(from_icc.getpixel((0, 0)), (188, 137, 99))
        info = PngImagePlugin.PngInfo()
        info.add(b"gAMA", struct.pack(">I", 100000))
        source.save(path, pnginfo=info)
        self.assertEqual(render_photo(path).tobytes(), from_icc.tobytes())
        clean = save_copy(from_icc, {}, self.folder)
        self.assertEqual(embedded(clean), {})

    def test_unreadable_metadata_with_intact_pixels(self):
        path = self.folder / "bad-text.png"
        exif = Image.Exif()
        exif[274] = 8
        self.rgb.save(path, exif=exif)
        raw = path.read_bytes()
        pos = raw.index(b"IDAT") - 4
        bad_text = chunk(b"zTXt", b"private\0\x07unreadable compression")
        path.write_bytes(raw[:pos] + bad_text + raw[pos:])
        clean = save_copy(render_photo(path), {}, self.folder)
        with Image.open(clean) as im:
            expected = self.rgb.transpose(Image.Transpose.ROTATE_90)
            self.assertEqual((im.size, im.tobytes()), (expected.size, expected.tobytes()))
        self.assertEqual(embedded(clean), {})

        xmp = PngImagePlugin.PngInfo()
        xmp.add_itxt("XML:com.adobe.xmp", '<rdf:Description tiff:Orientation="8"/>')
        self.rgb.save(path, pnginfo=xmp)
        raw = path.read_bytes()
        pos = raw.index(b"IDAT") - 4
        path.write_bytes(raw[:pos] + bad_text + raw[pos:])
        rendered = render_photo(path)
        self.assertEqual((rendered.size, rendered.tobytes()), (expected.size, expected.tobytes()))

    def test_collisions_under_concurrent_saves(self):
        existing = self.folder / "photo-001.png"
        existing.write_bytes(b"leave alone")
        with ThreadPoolExecutor(4) as pool:
            outputs = list(pool.map(lambda _: save_copy(self.rgb, {}, self.folder), range(6)))
        self.assertEqual(len(set(outputs)), 6)
        self.assertEqual(existing.read_bytes(), b"leave alone")
        self.assertEqual({p.name for p in outputs}, {f"photo-{i:03}.png" for i in range(2, 8)})

    def test_verification_rejects_extra_tags_streams_bad_crc_and_changed_pixels(self):
        path = save_copy(self.rgb, {}, self.folder)
        raw = path.read_bytes()
        modified = self.folder / "modified.png"
        offset = raw.index(b"IDAT") - 4
        length = struct.unpack(">I", raw[offset:offset+4])[0]
        payload = raw[offset+8:offset+8+length]
        for extra in (b"after IEND", b""):
            modified.write_bytes(raw + extra if extra else raw[:-2] + b"xx")
            with self.assertRaises(PhotoError):
                verify(modified, self.rgb, {})
        for insertion in (chunk(b"prIv", b"opaque"), chunk(b"tEXt", b"Author\0X")):
            modified.write_bytes(raw[:offset] + insertion + raw[offset:])
            with self.assertRaises(PhotoError):
                verify(modified, self.rgb, {})
        for replacement in (payload + zlib.compress(b"extra"), zlib.compress(zlib.decompress(payload) + b"row")):
            modified.write_bytes(raw[:offset] + chunk(b"IDAT", replacement) + raw[offset+12+length:])
            with self.assertRaises(PhotoError):
                verify(modified, self.rgb, {})
        with self.assertRaises(PhotoError):
            verify(path, Image.new("RGB", self.rgb.size), {})
        with self.assertRaises(PhotoError):
            verify(path, self.rgb, {"Description": "missing"})

    def test_failure_leaves_no_partial_output(self):
        with patch("photos.verify", side_effect=PhotoError("Verification failed")):
            with self.assertRaises(PhotoError):
                save_copy(self.rgb, {}, self.folder)
        self.assertEqual(list(self.folder.iterdir()), [])
# SPDX-License-Identifier: MPL-2.0
