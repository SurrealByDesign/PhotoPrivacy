import json
import struct
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from camera_tags import summary_rows
from fields import PhotoError, encode
from photos import XMP_PREFIX, open_copy, save_copy
from tests.fixtures import chunk, exiftool


def read_record(path):
    # JSONQ preserves strings such as "17.0" and leading zeroes exactly.
    return json.loads(exiftool(path.parent, "-j", "-G1", "-a", "-u", "-n", "-api",
                               "StructFormat=JSONQ", path.name))[0]


class NativeMetadataTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.image = Image.new("RGB", (7, 3), (12, 27, 113))

    def save(self, fields):
        return save_copy(self.image, fields, self.folder, edited=True, native_exif=True)

    def test_all_hemispheres_zero_coordinates_and_physical_dms(self):
        for lat_ref, lat_sign in (("N", ""), ("S", "-")):
            for lon_ref, lon_sign in (("E", ""), ("W", "-")):
                with self.subTest(latitude=lat_ref, longitude=lon_ref):
                    fields = {"GPS latitude": lat_sign + "12.125", "GPS longitude": lon_sign + "47.0625"}
                    path = self.save(fields)
                    record = read_record(path)
                    actual = {tag: val for tag, val in record.items() if tag.startswith("GPS:")}
                    self.assertEqual(actual, {
                        "GPS:GPSLatitude": "12.125", "GPS:GPSLongitude": "47.0625",
                        "GPS:GPSLatitudeRef": lat_ref, "GPS:GPSLongitudeRef": lon_ref,
                        "GPS:GPSVersionID": "2 3 0 0",
                    })
                    self.assertEqual(open_copy(path)[1], fields)
                    self.assertEqual(record["Composite:GPSLatitude"], fields["GPS latitude"])
                    self.assertEqual(record["Composite:GPSLongitude"], fields["GPS longitude"])
                    summary = {tag: value for _, tag, value in summary_rows(fields)}
                    self.assertEqual(summary, actual | {"GPS:GPSLatitude": "12 7 30",
                                                        "GPS:GPSLongitude": "47 3 45"})
        path = self.save({"GPS latitude": "0", "GPS longitude": "0"})
        record = read_record(path)
        self.assertEqual((record["GPS:GPSLatitude"], record["GPS:GPSLongitude"]), ("0", "0"))
        self.assertEqual((record["GPS:GPSLatitudeRef"], record["GPS:GPSLongitudeRef"]), ("N", "E"))

    def test_removing_each_axis_and_clearing_removes_its_references(self):
        previous = self.save({"GPS latitude": "89.9999999999", "GPS longitude": "-180", "Title": "Test"})
        image, fields = open_copy(previous)
        for keep, discard in (("GPS latitude", "Longitude"), ("GPS longitude", "Latitude")):
            subset = {keep: fields[keep], "Title": "Test"}
            path = save_copy(image, subset, self.folder, edited=True, native_exif=True)
            record = read_record(path)
            self.assertNotIn(f"GPS:GPS{discard}", record)
            self.assertNotIn(f"GPS:GPS{discard}Ref", record)
            self.assertEqual(open_copy(path)[1], subset)
        remaining = self.save({"Title": "Test"})
        self.assertFalse(any("GPS" in tag for tag in read_record(remaining)))
        self.assertNotIn(b"eXIf", remaining.read_bytes())

    def test_legacy_xmp_reopen_unicode_fallback_and_exact_camera_strings(self):
        old = {"Make": "工房", "Model": "Camera A", "Software": "008.01", "Lens model": "光 24 mm",
               "GPS latitude": "0.0000000001", "Description": "再会"}
        legacy = save_copy(self.image, old, self.folder, edited=True)
        image, fields = open_copy(legacy)
        self.assertEqual(fields, old)
        current = save_copy(image, fields, self.folder, edited=True, native_exif=True)
        record = read_record(current)
        expected = {"XMP-tiff:Make": "工房", "IFD0:Model": "Camera A", "IFD0:Software": "008.01",
                    "XMP-exifEX:LensModel": "光 24 mm", "XMP-dc:Description": "再会",
                    "GPS:GPSLatitude": "1e-10", "GPS:GPSLatitudeRef": "N", "GPS:GPSVersionID": "2 3 0 0"}
        family = ("XMP-", "IFD0:", "GPS:", "ExifIFD:")
        extracted = {tag: value for tag, value in record.items() if tag.startswith(family)}
        self.assertEqual(extracted, expected)
        preview = {tag: value for _, tag, value in summary_rows(old)}
        self.assertEqual(preview, expected | {"GPS:GPSLatitude": "0 0 9/25000000"})
        self.assertEqual(open_copy(current)[1], old)

    def test_corrupt_unknown_or_duplicate_native_and_xmp_packets_are_rejected(self):
        source = self.save({})
        clean = source.read_bytes()
        idat = clean.index(b"IDAT") - 4
        packet = Image.Exif()
        packet[271] = "A"
        exif = packet.tobytes()[6:]
        xmp = encode({"Make": "A"})
        packet[315] = "unexpected artist"
        unknown_exif = packet.tobytes()[6:]
        # Two IFD entries with the same TIFF tag and value, with a valid outer CRC.
        entry = struct.pack(">HHI4s", 271, 2, 2, b"A\0\0\0")
        duplicate_ifd = b"MM\0*\0\0\0\x08\0\x02" + entry * 2 + bytes(4)
        duplicate_xml = xmp.replace(b"</tiff:Make>", b"</tiff:Make><tiff:Make>A</tiff:Make>")
        unknown_xml = xmp.replace(b"<rdf:Description ", b'<rdf:Description unexpected="X" ')
        cases = {
            "truncated IFD": chunk(b"eXIf", exif[:-1]),
            "extra bytes in EXIF": chunk(b"eXIf", exif + b"extra"),
            "unrequested EXIF field": chunk(b"eXIf", unknown_exif),
            "repeated EXIF field": chunk(b"eXIf", duplicate_ifd),
            "repeated EXIF chunk": chunk(b"eXIf", exif) * 2,
            "overlapping EXIF and XMP field": chunk(b"eXIf", exif) + chunk(b"iTXt", XMP_PREFIX + xmp),
            "repeated XMP tag": chunk(b"iTXt", XMP_PREFIX + duplicate_xml),
            "unknown XMP attribute": chunk(b"iTXt", XMP_PREFIX + unknown_xml),
            "truncated XML": chunk(b"iTXt", XMP_PREFIX + xmp[:-1]),
            "duplicate XMP chunk": chunk(b"iTXt", XMP_PREFIX + xmp) * 2,
        }
        malformed = self.folder / "bad.png"
        for label, additional in cases.items():
            with self.subTest(case=label):
                malformed.write_bytes(clean[:idat] + additional + clean[idat:])
                with self.assertRaises(PhotoError):
                    open_copy(malformed)
# SPDX-License-Identifier: MPL-2.0
