"""Developer audit. Download pinned public samples and reread their four EXIF fields."""

import argparse
import csv
import hashlib
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from devices import CATALOG, search_devices
from inspector import TOOL


def fetch(url, target, offline):
    if target.is_file():
        return
    if offline:
        raise ValueError(f"Missing cached input: {target.name}")
    request = Request(url, headers={"User-Agent": "PhotoPrivacy/2 source verification"})
    with urlopen(request, timeout=180) as response, target.open("xb") as out:
        try:
            shutil.copyfileobj(response, out)
        except Exception:
            out.close()
            target.unlink(missing_ok=True)
            raise
    time.sleep(6)  # Stay within the public hosts' rate limits.


def verify(cache, unpacked, offline):
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    groups = defaultdict(list)
    for device in search_devices(limit=None):
        for observation in device.observations:
            groups[observation.url].append(observation)
    expected = {}

    def stage(observation, payload):
        if hashlib.sha256(payload).hexdigest() != observation.sha256:
            raise ValueError(f"Changed sample: {observation.url} {observation.member}")
        path = unpacked / f"{len(expected):04}.jpg"
        path.write_bytes(payload)
        expected[path] = observation

    for url, observations in groups.items():
        if observations[0].member:
            archive = cache / Path(urlsplit(url).path).name
            fetch(url, archive, offline)
            with tarfile.open(archive, "r:gz") as batch:
                for obs in observations:
                    member = batch.getmember(obs.member)
                    if not member.isfile():
                        raise ValueError(f"Expected a JPEG archive member: {obs.member}")
                    with batch.extractfile(member) as src:
                        stage(obs, src.read())
        else:
            for obs in observations:
                photo = cache / (obs.sha256 + ".jpg")
                fetch(url, photo, offline)
                stage(obs, photo.read_bytes())

    # Supply only hash-checked JPEGs to the same installed ExifTool used for discovery.
    args = [str(TOOL), "-config", "", "-n", "-j", "-G1", "-api", "StructFormat=JSONQ",
            "-charset", "filename=UTF8", *["-" + name for name in catalog["tags"]], "-@", "-"]
    names = "".join(p.as_posix() + "\n" for p in expected)
    proc = subprocess.run(args, input=names.encode(), capture_output=True, check=True)
    for row in json.loads(proc.stdout):
        observation = expected.pop(Path(row.pop("SourceFile")))
        if row != observation.tags:
            raise ValueError(f"Tag mismatch: {observation.url} {observation.member}")
    if expected:
        raise ValueError("ExifTool returned an incomplete sample list.")

    mappings = []
    if "mapping_source" in catalog:
        lookup = catalog["mapping_source"]
        mapping = cache / "supported_devices.csv"
        fetch(lookup["url"], mapping, offline)
        data = mapping.read_bytes()
        rows = {(r["Retail Branding"], r["Marketing Name"].strip(), r["Model"].strip())
                for r in csv.DictReader(io.StringIO(data.decode("utf-16")))}
        mappings = [r["google_play"] for r in catalog["devices"] if "google_play" in r]
        for pair in mappings:
            if (pair["brand"], pair["name"], pair["code"]) not in rows:
                raise ValueError(f"Retail mapping missing from Google Play: {pair['code']}")
        if hashlib.sha256(data).hexdigest() != lookup["sha256"]:
            print("The upstream Google Play list changed. All selected mapping rows still match.")
    print(f"Verified {sum(map(len, groups.values()))} original samples, "
          f"{len(catalog['devices'])} exact device pairs and {len(mappings)} retail-name mappings.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, help="Keep downloaded public originals in this directory")
    parser.add_argument("--offline", action="store_true", help="Use only an existing verification cache")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="photoprivacy-device-audit-") as temp:
        unpacked = Path(temp) / "samples"
        unpacked.mkdir()
        cache = args.cache or Path(temp) / "downloads"
        cache.mkdir(parents=True, exist_ok=True)
        verify(cache.resolve(), unpacked, args.offline)


if __name__ == "__main__":
    main()
# SPDX-License-Identifier: MPL-2.0
