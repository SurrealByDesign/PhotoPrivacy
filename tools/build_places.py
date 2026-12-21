"""Build the read-only place index or reproduce its compact GeoNames area extract."""

import argparse
import csv
import hashlib
import io
import json
import math
import os
import sqlite3
import sys
import tempfile
import zipfile
from collections import defaultdict
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from places import DB_PATH, search_key


INPUTS = ROOT / "catalog" / "places-source"
AREA_MEMBER = "areas.txt"
CITY_MEMBER = "cities500.txt"


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_table(path):
    with path.open(encoding="utf-8") as stream:
        return [line.rstrip("\r\n").split("\t") for line in stream
                if line.strip() and not line.startswith("#")]


def zip_rows(path, member):
    with zipfile.ZipFile(path) as archive, archive.open(member) as raw:
        with io.TextIOWrapper(raw, encoding="utf-8") as stream:
            for line in stream:
                row = line.rstrip("\r\n").split("\t")
                if len(row) != 19:
                    raise ValueError(f"Malformed GeoNames row in {member}")
                yield row


def staging_file(target):
    with tempfile.NamedTemporaryFile(dir=target.parent, suffix=".tmp", delete=False) as handle:
        return Path(handle.name)


def extract_areas(source, full_dump, target, expected_digest):
    """Copy the published records referenced by the two lookups, keeping the original bytes."""
    if digest(full_dump) != expected_digest:
        raise ValueError("Full GeoNames archive does not match the pinned snapshot")
    ids = {r[16].encode("ascii") for r in read_table(source / "countryInfo.txt")}
    ids.update(r[3].encode("ascii") for r in read_table(source / "admin1CodesASCII.txt"))
    rows = {}
    with zipfile.ZipFile(full_dump) as archive, archive.open("allCountries.txt") as stream:
        for line in stream:
            gid = line.partition(b"\t")[0]
            if gid in ids:
                rows[int(gid)] = line
    staged = staging_file(target)
    try:
        with zipfile.ZipFile(staged, "w") as archive:
            info = zipfile.ZipInfo(AREA_MEMBER, (1980, 1, 1, 0, 0, 0))
            info.create_system = 0
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, b"".join(rows[gid] for gid in sorted(rows)), compresslevel=9)
        os.replace(staged, target)
    finally:
        staged.unlink(missing_ok=True)
    return len(rows)


def settlement_kind(feature, population):
    if feature in {"PPLH", "PPLCH", "PPLQ", "PPLW"}:
        return "Historic place"
    if feature == "PPLX":
        return "District"
    if feature in {"PPLC", "PPLA"} or population >= 50000:
        return "City"
    if population >= 2000:
        return "City / town"
    return "Community"


def apply_us_place_types(db, source):
    """Use Census legal labels only for a unique same-state/name match within 8 km."""
    candidates = defaultdict(list)
    for gid, state, name, lat, lon in db.execute(
        """SELECT id, admin_code, name_key, latitude, longitude FROM places
           WHERE country_code='US' AND kind IN ('City','City / town','Community')"""
    ):
        candidates[state, name].append((gid, float(lat), float(lon)))
    matches = defaultdict(list)
    types = {"25": ("city", "City"), "43": ("town", "Town"), "47": ("village", "Village"),
             "57": ("CDP", "Community")}
    with zipfile.ZipFile(source / "2026_Gaz_place_national.zip") as archive:
        with io.TextIOWrapper(archive.open("2026_Gaz_place_national.txt"), encoding="utf-8") as stream:
            for row in csv.DictReader(stream, delimiter="|"):
                if row["LSAD"] not in types:
                    continue
                suffix, kind = types[row["LSAD"]]
                base, space, ending = row["NAME"].rpartition(" ")
                if not space or ending != suffix:
                    continue
                lat, lon = float(row["INTPTLAT"]), float(row["INTPTLONG"])
                nearby = []
                for gid, y, x in candidates.get((row["USPS"], search_key(base)), ()):
                    # Local equirectangular distance in km between representative points.
                    km = 111.2 * math.hypot(y - lat, (x - lon) * math.cos(math.radians((lat+y)/2)))
                    if km <= 8:
                        nearby.append(gid)
                if len(nearby) == 1:
                    matches[nearby[0]].append((kind, row["GEOID"]))
    for gid, pairings in matches.items():
        if len(pairings) == 1:
            kind, census_id = pairings[0]
            db.execute("UPDATE places SET kind=?, census_id=? WHERE id=?", (kind, census_id, gid))


def region_kind(cc, admin):
    if cc == "US":
        return "Region" if admin == "DC" else "State"
    if cc == "CA":
        return "Territory" if admin in {"12", "13", "14"} else "Province"
    if cc == "AU":
        return "Territory" if admin in {"01", "03"} else "State"
    if cc == "BR" and admin != "07":
        return "State"
    return "Region"


def build(source, destination):
    from tools import place_search_index

    manifest = json.loads((source / "manifest.json").read_text("utf-8"))
    for item in manifest["sources"]:
        if digest(source / item["name"]) != item["sha256"]:
            raise ValueError(f"GeoNames source checksum mismatch for {item['name']}")
    countries = {r[0]: r for r in read_table(source / "countryInfo.txt")}
    country_ids = {r[16]: r for r in countries.values()}
    regions = {r[0]: r for r in read_table(source / "admin1CodesASCII.txt")}
    region_ids = {r[3]: r for r in regions.values()}

    def insert(db, row, *, area):
        gid, name, ascii_name, more, latitude, longitude = row[:6]
        feature, cc, admin = row[7], row[8], row[10]
        population = int(row[14] or 0)
        extra_names = []
        region = ""
        kind = settlement_kind(feature, population)
        if area and gid in country_ids:
            country_info = country_ids[gid]
            cc, admin = country_info[0], ""
            if feature == "PCLH":
                return
            kind = "Country" if feature in {"PCLI", "PCL", "PCLF", "PCLS"} else "Territory"
            extra_names.extend((name, country_info[1], cc, country_info[9]))
            name = country_info[4]
        elif area:
            lookup = region_ids[gid]
            cc, admin = lookup[0].split(".", 1)
            kind = region_kind(cc, admin)
            extra_names.extend((name, lookup[2]))
            if cc == "US":
                extra_names.append(admin)
            name = region = lookup[1]
        else:
            key = f"{cc}.{admin}"
            if key in regions:
                region = regions[key][1]
            elif admin and admin != "00":
                region = f"Region {admin}"
        country = countries[cc][4]
        db.execute(
            """INSERT INTO places(id,name,name_key,region,country,latitude,longitude,population,
                                  ambiguous,kind,country_code,admin_code,feature_code)
               VALUES (?,?,?,?,?,?,?,?,0,?,?,?,?)""",
            (int(gid), name, search_key(name), region, country, latitude, longitude, population,
             kind, cc, admin, feature))
        place_search_index.add(db, int(gid), name, ascii_name, [*more.split(","), *extra_names])

    staged = staging_file(destination)
    try:
        with closing(sqlite3.connect(staged)) as db:
            db.execute("PRAGMA journal_mode=OFF")
            db.execute("PRAGMA synchronous=OFF")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("""CREATE TABLE places (
                id INTEGER PRIMARY KEY, name TEXT NOT NULL, name_key TEXT NOT NULL,
                region TEXT NOT NULL, country TEXT NOT NULL, latitude TEXT NOT NULL,
                longitude TEXT NOT NULL, population INTEGER NOT NULL, ambiguous INTEGER NOT NULL,
                kind TEXT NOT NULL, country_code TEXT NOT NULL, admin_code TEXT NOT NULL,
                feature_code TEXT NOT NULL, census_id TEXT)""")
            place_search_index.create(db)
            for row in zip_rows(source / "cities500.zip", CITY_MEMBER):
                insert(db, row, area=False)
            for row in zip_rows(source / "areas.zip", AREA_MEMBER):
                insert(db, row, area=True)
            apply_us_place_types(db, source)
            db.executescript("""
                CREATE INDEX places_population ON places(population DESC, id);
                UPDATE places SET ambiguous = 1
                WHERE kind NOT IN ('Country','Territory','Province','State','Region')
                  AND (name, region, country) IN (
                    SELECT name, region, country FROM places
                    WHERE kind NOT IN ('Country','Territory','Province','State','Region')
                    GROUP BY name, region, country HAVING COUNT(*) > 1);
            """)
            place_search_index.finalize(db)
            count = db.execute("SELECT COUNT(*) FROM places").fetchone()[0]
            if count != manifest["place_count"]:
                raise ValueError(f"Expected {manifest['place_count']} places, imported {count}")
            db.commit()
            db.execute("VACUUM")
            if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
                raise ValueError("Place index failed SQLite integrity check")
        os.replace(staged, destination)
        return count
    finally:
        staged.unlink(missing_ok=True)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--extract-areas", type=Path, metavar="ALLCOUNTRIES_ZIP",
                     help="regenerate the area's pinned input from the full source archive")
    args = cli.parse_args()
    if args.extract_areas:
        pinned = json.loads((INPUTS / "manifest.json").read_text("utf-8"))
        source_sha = pinned["area_source"]["sha256"]
        print("Extracted", extract_areas(INPUTS, args.extract_areas, INPUTS / "areas.zip", source_sha), "records")
    else:
        print(f"Built {build(INPUTS, DB_PATH):,} places in {DB_PATH.name}")
# SPDX-License-Identifier: MPL-2.0
