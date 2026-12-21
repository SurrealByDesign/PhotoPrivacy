"""Verify catalog provenance, explicit field selection and the saved synthetic marker."""

import hashlib
import json
from dataclasses import replace
from datetime import date
from itertools import combinations, product
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from devices import search_devices
from fields import PhotoError
from photos import open_copy, render_photo, save_copy
from places import get_place
from synthetic_profiles import (COUNTRY, DATE, DEVICE, FORMATS, GROUPS, LENS, LOCATION, PLACE, REGION,
                                SOFTWARE, SYNTHETIC_DESCRIPTION, WORLD, ExportOptions,
                                ProfileSpec, scope_suggestions)
from tests.fixtures import exiftool, phone


class SyntheticProfileTests(unittest.TestCase):
    def test_gps_in_every_observed_device_software_lens_combination(self):
        samples = [obs for device in search_devices(limit=None) for obs in device.observations
                   if obs.software_kind == "recorded" and obs.tags.get("ExifIFD:LensModel", "").strip()]
        self.assertTrue(samples)
        spec = ProfileSpec(frozenset(GROUPS), PLACE, 4394794, date(2012, 6, 8), date(2012, 6, 8))
        with tempfile.TemporaryDirectory() as tmp, Image.new("RGB", (24, 24), "navy") as pixels:
            folder = Path(tmp)
            names = {}
            for index, obs in enumerate(samples, 1):
                with patch("synthetic_profiles.choice", return_value=obs):
                    fields = dict(spec.generate().fields)
                path = save_copy(pixels, fields, folder, native_exif=True, sequence=index, output_format="JPEG")
                names[path.name] = fields
            records = json.loads(exiftool(folder, "-j", "-G1:4", "-a", "-u", "-n",
                                          "-api", "StructFormat=JSONQ", *names))
            self.assertEqual({r["SourceFile"] for r in records}, set(names))
            for record in records:
                fields = names[record["SourceFile"]]
                with self.subTest(model=fields["Model"], software=fields["Software"], lens=fields["Lens model"]):
                    self.assertFalse(any(k.endswith((":Warning", ":Error")) for k in record))
                    # Family 4 distinguishes an EXIF GPSLatitude from a Composite
                    # GPSLatitude with a CopyN suffix. Check family 1 and require
                    # one exact recorded value per tag, independent of copy numbering.
                    def recorded(group, name):
                        values = [v for k, v in record.items()
                                  if k.partition(":")[0] == group and k.rpartition(":")[2] == name]
                        self.assertEqual(len(values), 1, f"{group}:{name}")
                        return values[0]
                    self.assertAlmostEqual(float(recorded("GPS", "GPSLatitude")), float(fields["GPS latitude"]))
                    self.assertAlmostEqual(float(recorded("GPS", "GPSLongitude")), abs(float(fields["GPS longitude"])))
                    self.assertEqual(recorded("GPS", "GPSLatitudeRef"), "N")
                    self.assertEqual(recorded("GPS", "GPSLongitudeRef"), "W")
                    self.assertEqual(recorded("GPS", "GPSVersionID"), "2 3 0 0")
                    for key in ("Make", "Model", "Software"):
                        self.assertEqual(recorded("IFD0", key), fields[key])
                    self.assertEqual(recorded("ExifIFD", "LensModel"), fields["Lens model"])
                    self.assertEqual(recorded("XMP-dc", "Description"), SYNTHETIC_DESCRIPTION)

    def test_every_group_combination_writes_only_selected_fields_and_marker(self):
        samples = [obs for device in search_devices(limit=None) for obs in device.observations]
        field_sets = {DEVICE: {"Make", "Model"}, SOFTWARE: {"Software"}, LENS: {"Lens model"},
                      LOCATION: {"GPS latitude", "GPS longitude"}, DATE: {"Capture date/time"}}
        for size in range(len(GROUPS)+1):
            for groups in combinations(GROUPS, size):
                with self.subTest(groups=groups):
                    spec = ProfileSpec(frozenset(groups), PLACE, 4394794, date(1999, 1, 7), date(1999, 1, 7))
                    values = dict(spec.generate().fields)
                    self.assertEqual(values["Description"], SYNTHETIC_DESCRIPTION)
                    self.assertEqual(set(values), {"Description"}.union(*(field_sets[g] for g in groups)))
                    if DATE in groups:
                        self.assertTrue(values["Capture date/time"].startswith("1999-01-07 "))
                    expected = {"IFD0:Make": values.get("Make"), "IFD0:Model": values.get("Model"),
                                "IFD0:Software": values.get("Software"), "ExifIFD:LensModel": values.get("Lens model")}
                    self.assertTrue(any(all(val is None or obs.tags.get(key) == val for key, val in expected.items())
                                        and (SOFTWARE not in groups or obs.software_kind == "recorded")
                                        for obs in samples))

    def test_exact_selected_area_points_and_dates(self):
        for scope, term, country, region in ((COUNTRY, "Canada", "CA", None),
                                              (REGION, "Texas", "US", "TX"),
                                              (PLACE, "Lebanon MO", "US", "MO"),
                                              (WORLD, "", None, None)):
            with self.subTest(scope=scope):
                target = None if scope == WORLD else scope_suggestions(term, scope)[0]
                spec = ProfileSpec(frozenset((LOCATION,)), scope, target.id if target else None)
                for _ in range(6):
                    sample = spec.generate()
                    if country:
                        self.assertEqual(sample.place.country_code, country)
                    if region:
                        self.assertEqual(sample.place.admin_code, region)
                    if scope == PLACE:
                        self.assertEqual(sample.place.id, 4394794)
                    self.assertEqual(sample.place, get_place(sample.place.id))
        with self.assertRaises(PhotoError):
            ProfileSpec(frozenset((LOCATION,)), REGION, 4394794).generate()
        with self.assertRaises(PhotoError):
            ProfileSpec(frozenset((DATE,)), date_from=date.max, date_to=date.min)

    def test_one_profile_or_separate_profiles_with_stable_first_preview(self):
        spec = ProfileSpec(frozenset((DATE,)), date_from=date(2000, 2, 29), date_to=date(2000, 2, 29))
        with patch("synthetic_profiles.randbelow", side_effect=[0, 1, 86399]):
            options = ExportOptions(synthetic=True, spec=spec)
            first = options.fields_for(0)
            self.assertEqual(first, dict(options.preview.fields))
            self.assertEqual(first["Capture date/time"], "2000-02-29 00:00:00")
            self.assertEqual(options.fields_for(1)["Capture date/time"], "2000-02-29 00:00:01")
            self.assertEqual(options.fields_for(2)["Capture date/time"], "2000-02-29 23:59:59")
            shared = replace(options, shared=True)
            self.assertEqual(shared.fields_for(500), first)
            clean = replace(shared, synthetic=False)
            self.assertEqual(clean.fields_for(501), {})
            self.assertIsNone(clean.preview)
        self.assertFalse(ExportOptions().synthetic)

    def test_four_combinations_all_formats_read_by_exiftool(self):
        with tempfile.TemporaryDirectory() as temp, \
             patch("socket.socket.connect", side_effect=AssertionError("Unexpected external connection")), \
             patch("socket.getaddrinfo", side_effect=AssertionError("Unexpected network lookup")):
            folder = Path(temp)
            source = phone(folder)
            before = hashlib.sha256(source.read_bytes()).digest()
            image = render_photo(source)
            spec = ProfileSpec(frozenset(GROUPS), PLACE, 4394794, date(2012, 6, 8), date(2012, 6, 8))
            pairs = product((False, True), (False, True), FORMATS)
            for index, (random_names, synthetic, fmt) in enumerate(pairs, 1):
                options = ExportOptions(fmt, random_names=random_names, synthetic=synthetic, shared=True, spec=spec)
                expected = options.fields_for()
                with self.subTest(fmt=fmt, random_names=random_names, synthetic=synthetic):
                    output = save_copy(image, expected, folder, source_path=source, native_exif=True,
                                       sequence=index, **options.file_kwargs())
                    if random_names:
                        self.assertRegex(output.stem, r"^[a-f0-9]{24}$")
                    else:
                        self.assertEqual(output.stem, f"photo-{index:06d}")
                    decoded, fields = open_copy(output)
                    self.assertEqual(fields, expected)
                    self.assertEqual(decoded.size, image.size)
                    record = json.loads(exiftool(folder, "-j", "-G1", "-a", "-u", "-n",
                                                 "-api", "StructFormat=JSONQ", output.name))[0]
                    self.assertNotIn("IFD1:ThumbnailImage", record)
                    self.assertNotIn("ExifIFD:SerialNumber", record)
                    if synthetic:
                        self.assertEqual(record["XMP-dc:Description"], SYNTHETIC_DESCRIPTION)
                        self.assertEqual(record["IFD0:Make"], expected["Make"])
                        self.assertEqual(record["IFD0:Model"], expected["Model"])
                        self.assertEqual(record["IFD0:Software"], expected["Software"])
                        self.assertEqual(record["ExifIFD:LensModel"], expected["Lens model"])
                        self.assertAlmostEqual(float(record["GPS:GPSLatitude"]), 37.6806)
                        self.assertAlmostEqual(float(record["GPS:GPSLongitude"]), 92.66379)
                        self.assertEqual(record["GPS:GPSLongitudeRef"], "W")
                    else:
                        self.assertFalse(any(tag.startswith(("GPS:", "IFD0:", "XMP-", "ExifIFD:", "IFD1:"))
                                             for tag in record))
            self.assertEqual(before, hashlib.sha256(source.read_bytes()).digest())
# SPDX-License-Identifier: MPL-2.0
