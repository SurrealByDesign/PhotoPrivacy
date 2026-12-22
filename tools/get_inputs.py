"""Fetch and verify the original Windows dependencies, or check a local cache."""
# SPDX-License-Identifier: MPL-2.0
import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import urlopen

from build_heif import INPUT_FILES, INPUTS

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor"
EXIF = "exiftool-13.68_64.zip"
EXIF_SHA = "5a8826d52ecbf52147ad97326b00b35e00168b83fa068931f11be3984295b7bf"


def read(url):
    with urlopen(url, timeout=120) as response:
        if not response.url.startswith("https://"):
            raise ValueError("Unexpected redirect")
        return response.read(120_000_000)


def ensure(path, expected, url, offline):
    if path.is_file():
        data = path.read_bytes()
    elif offline:
        raise FileNotFoundError(path)
    else:
        data = read(url)
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Digest mismatch for {path.name}")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as out:
            out.write(data)
    print(expected, path.name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--offline", action="store_true")
    offline = parser.parse_args().offline
    lock = ROOT / "packaging/requirements-win-x64.txt"
    for line in lock.read_text("ascii").splitlines():
        if not line or line.startswith("#"):
            continue
        pin, sha = line.split(" --hash=sha256:")
        name, version = pin.split("==")
        if name == "pillow-heif":
            continue  # tools/build_heif.py builds this wheel from the sources below and checks its hash.
        folder = VENDOR if name == "pillow" else ROOT / "packaging/wheels"
        if offline:
            path, = folder.glob(f"{name.replace('-', '_')}-{version}-*.whl")
            ensure(path, sha, None, True)
            continue
        result = json.loads(read(f"https://pypi.org/pypi/{name}/{version}/json"))
        entry, = [a for a in result["urls"] if a["digests"]["sha256"] == sha]
        filename = entry["filename"]
        if Path(filename).name != filename or not filename.endswith(".whl"):
            raise ValueError(filename)
        ensure(folder / filename, sha, entry["url"], False)
    ensure(VENDOR / EXIF, EXIF_SHA,
           f"https://sourceforge.net/projects/exiftool/files/{EXIF}/download", offline)
    for filename, (sha, base) in INPUT_FILES.items():
        ensure(INPUTS / filename, sha, base + filename, offline)


if __name__ == "__main__":
    main()
