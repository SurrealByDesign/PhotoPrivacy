import json
import unittest
from urllib.parse import urlsplit

from devices import CATALOG, find_device, search_devices


class DeviceCatalogTests(unittest.TestCase):
    def test_every_pair_and_suggestion_has_grouped_source_evidence(self):
        raw = json.loads(CATALOG.read_text(encoding="utf-8"))
        rows = search_devices(limit=None)
        self.assertEqual(len(rows), len(raw["devices"]))
        self.assertEqual(len(rows), 198)
        self.assertEqual(len({(d.brand, d.retail) for d in rows}), 182)
        self.assertGreaterEqual(len({s for d in rows for s in d.software}), 145)
        self.assertGreaterEqual(len({lens for d in rows for lens in d.lenses}), 62)
        self.assertEqual(len({d.label for d in rows}), len(rows))
        self.assertEqual(len({(d.make, d.model) for d in rows}), len(rows))
        self.assertEqual(len(set(raw["values"])), len(raw["values"]))
        self.assertEqual(len(set(raw["urls"])), len(raw["urls"]))
        allowed = {"IFD0:Make", "IFD0:Model", "IFD0:Software", "ExifIFD:LensModel"}
        for device in rows:
            with self.subTest(label=device.label):
                self.assertIs(find_device(device.make, device.model), device)
                self.assertTrue(device.observations)
                software, lenses = set(), set()
                for obs in device.observations:
                    self.assertTrue(obs.tags.keys() <= allowed)
                    self.assertEqual((obs.tags["IFD0:Make"], obs.tags["IFD0:Model"]),
                                     (device.make, device.model))
                    self.assertTrue(all(isinstance(v, str) for v in obs.tags.values()))
                    self.assertEqual(urlsplit(obs.url).scheme, "https")
                    self.assertRegex(obs.sha256, r"^[a-f0-9]{64}$")
                    if obs.url.endswith(".tar.gz"):
                        self.assertTrue(obs.member.lower().endswith((".jpeg", ".jpg")))
                    if obs.software_kind == "recorded":
                        software.add(obs.tags["IFD0:Software"])
                    if obs.tags.get("ExifIFD:LensModel", "").strip():
                        lenses.add(obs.tags["ExifIFD:LensModel"])
                self.assertEqual(set(device.software), software)
                self.assertEqual(set(device.lenses), lenses)
        for row in raw["devices"]:
            if "google_play" in row:
                match = row["google_play"]
                tags = row["sources"][0]["tags"]
                self.assertEqual(match["code"].casefold(), raw["values"][tags["IFD0:Model"]].casefold())
                self.assertEqual(row["retail"], match["name"].replace("™", "").replace("®", "").strip())

    def test_searches_raw_codes_retail_and_android_series(self):
        a20 = find_device("samsung", "SM-A202F")
        self.assertIsNotNone(a20)
        self.assertIs(search_devices("sm a202f")[0], a20)
        self.assertIn(a20, search_devices("samsung galaxy a20e"))
        self.assertIn(find_device("OnePlus", "HD1913"), search_devices("7t pro"))
        for query in ("Pixel 6a", "Pixel 7 Pro", "iPhone 13", "iPhone 15 Pro", "Galaxy S26",
                      "Moto", "Redmi", "Xperia"):
            with self.subTest(query=query):
                self.assertTrue(search_devices(query))

    def test_named_editors_excluded_and_camera_builds_preserved(self):
        rows = search_devices(limit=None)
        editors = {o.tags["IFD0:Software"] for d in rows for o in d.observations
                   if o.software_kind == "editing software"}
        self.assertIn("Snapseed 2.0", editors)
        self.assertIn("Pixlr", editors)
        self.assertTrue(editors.isdisjoint(s for d in rows for s in d.software))
        pixel = find_device("Google", "Pixel 7 Pro")
        self.assertGreaterEqual(len(pixel.software), 2)
        self.assertIn("HDR+ 1.0.641377693zd", pixel.software)
        self.assertIn("HDR+ 1.0.459370461zd", pixel.software)
        self.assertTrue(find_device("samsung", "Galaxy S23 Ultra").software)
        self.assertIsNone(find_device("Google", "SM-A202F"))
# SPDX-License-Identifier: MPL-2.0
