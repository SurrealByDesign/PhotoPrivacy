import hashlib
import csv
import io
import json
import sqlite3
import unittest
import zipfile
from contextlib import closing
from decimal import Decimal

from fields import validate
from places import DB_PATH, get_place, search_places


class PlacesTests(unittest.TestCase):
    def test_every_published_id_and_coordinate_matches_the_pinned_input(self):
        inputs = DB_PATH.parent / "places-source"
        manifest = json.loads((inputs / "manifest.json").read_text("utf-8"))
        for source in manifest["sources"]:
            self.assertEqual(hashlib.sha256((inputs / source["name"]).read_bytes()).hexdigest(), source["sha256"])
        with closing(sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)) as db:
            bundled = {gid: (name, lat, lon) for gid, name, lat, lon in db.execute(
                "SELECT id, name, latitude, longitude FROM places"
            )}
            self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        count = len(bundled)
        self.assertEqual(count, manifest["place_count"])
        # Every original row is still present, independently of the larger extract.
        with zipfile.ZipFile(inputs / "cities15000.zip") as archive, archive.open("cities15000.txt") as stream:
            for line in stream:
                gid, name, _, _, lat, lon, *_ = line.decode("utf-8").split("\t")
                self.assertEqual(bundled[int(gid)], (name, lat, lon))
        with zipfile.ZipFile(inputs / "cities500.zip") as archive, archive.open("cities500.txt") as stream:
            for line in stream:
                gid, name, _, _, lat, lon, *_ = line.decode("utf-8").split("\t")
                self.assertGreater(int(gid), 0)
                self.assertEqual(bundled.pop(int(gid)), (name, lat, lon))
                # Every result is writable through the existing editor's validation.
                self.assertEqual(Decimal(validate("GPS latitude", lat)), Decimal(lat))
                self.assertEqual(Decimal(validate("GPS longitude", lon)), Decimal(lon))
        # Administrative display names use GeoNames' short public lookup names.
        def lookup_rows(name):
            with (inputs / name).open(encoding="utf-8") as file:
                for line in file:
                    if line.strip() and not line.startswith("#"):
                        yield line.rstrip("\r\n").split("\t")
        countries = {int(row[16]): row[4] for row in lookup_rows("countryInfo.txt")}
        regions = {int(row[3]): row[1] for row in lookup_rows("admin1CodesASCII.txt")}
        with zipfile.ZipFile(inputs / "areas.zip") as archive, archive.open("areas.txt") as stream:
            for line in stream:
                gid, _, _, _, lat, lon, _, feature, *_ = line.decode("utf-8").split("\t")
                gid = int(gid)
                if gid in countries and feature == "PCLH":
                    self.assertNotIn(gid, bundled)
                    continue
                self.assertEqual(bundled.pop(gid), (countries.get(gid) or regions[gid], lat, lon))
                self.assertEqual(Decimal(validate("GPS latitude", lat)), Decimal(lat))
                self.assertEqual(Decimal(validate("GPS longitude", lon)), Decimal(lon))
        self.assertFalse(bundled)

    def test_search_name_region_country_and_duplicates(self):
        paris = search_places("Paris", 2)
        self.assertEqual([p.id for p in paris], [2988507, 4717560])
        self.assertEqual(paris[0].label, "Paris, Île-de-France, France")
        self.assertEqual(paris[1].label, "Paris, Texas, United States")
        self.assertEqual(search_places("paris tx us")[0], paris[1])
        self.assertEqual(search_places("paris, texas, united states")[0], paris[1])
        self.assertEqual(search_places("London Ontario Canada")[0].id, 6058560)
        self.assertTrue(all(p.country == "France" for p in search_places("france")))
        texas = search_places("texas", 8)
        self.assertEqual((texas[0].kind, texas[0].region, texas[0].country), ("State", "Texas", "United States"))
        # The expanded population extract also contains two places named Texas in Mexico.
        self.assertTrue(all(p.region == "Texas" or p.name == "Texas" for p in texas))
        self.assertTrue(any(p.name != "Texas" and p.region == "Texas" for p in texas))
        self.assertEqual(search_places('"+ -()'), [])

    def test_alt_names_accents_zeroes_and_all_hemispheres(self):
        for spelling in ("Munich", "München", "Muenchen"):
            self.assertEqual(search_places(spelling)[0].id, 2867714)
        self.assertEqual(search_places("são paulo")[0], search_places("sao paulo")[0])
        bombay = search_places("Bombay")
        self.assertEqual(bombay[0].id, 2193111)  # Exact current name in New Zealand.
        self.assertIn(1275339, [p.id for p in bombay])  # Mumbai's recorded alternate.
        self.assertEqual(search_places("Bombay India")[0].id, 1275339)
        self.assertEqual(get_place(2316770).latitude, "0")
        self.assertEqual(get_place(2636714).longitude, "0")
        self.assertIsNone(get_place(-1))
        examples = [get_place(gid) for gid in (2988507, 4717560, 3448439, 2147714)]
        self.assertEqual({(Decimal(p.latitude) > 0, Decimal(p.longitude) > 0) for p in examples},
                         {(True, True), (True, False), (False, True), (False, False)})

    def test_census_city_town_and_village_types_have_matching_source_labels(self):
        source = DB_PATH.parent / "places-source" / "2026_Gaz_place_national.zip"
        with zipfile.ZipFile(source) as archive, archive.open("2026_Gaz_place_national.txt") as raw:
            gazetteer = {r["GEOID"]: r for r in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8"), delimiter="|")}
        with closing(sqlite3.connect(DB_PATH.as_uri() + "?mode=ro", uri=True)) as db:
            rows = db.execute("SELECT census_id, kind, admin_code FROM places WHERE census_id IS NOT NULL")
            kinds = set()
            descriptors = {"25": "City", "43": "Town", "47": "Village", "57": "Community"}
            for census_id, kind, state in rows:
                source_row = gazetteer[census_id]
                self.assertEqual(descriptors[source_row["LSAD"]], kind)
                self.assertEqual(source_row["USPS"], state)
                kinds.add(kind)
            self.assertEqual(kinds, set(descriptors.values()))
        for gid in (4394794, 5197517, 4636045):  # Lebanon in Missouri, Pennsylvania and Tennessee.
            self.assertEqual(get_place(gid).kind, "City")
# SPDX-License-Identifier: MPL-2.0
