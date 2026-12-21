import json
import os
import struct
import subprocess
from pathlib import Path

from PIL import Image

from inspector import TOOL


def exiftool(folder, *args, binary=False):
    # Independent file reader. No app reader, XMP codec, or viewer code is used.
    result = subprocess.run([str(TOOL), "-config", "", *args], cwd=folder,
                            capture_output=True, check=True, env={**os.environ, "LC_ALL": "C"},
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if binary:
        return result.stdout
    return result.stdout.decode("utf-8")


def tags(path):
    path = Path(path)
    return json.loads(exiftool(path.parent, "-j", "-G1", "-a", "-u", "-n", path.name))[0]


def phone(folder):
    """Generate every image and IFD, including a miniature Apple-format maker note."""
    path = folder / "synthetic-phone.jpg"
    img = Image.new("RGB", (73, 41))
    img.putdata([((x * 7) % 256, (y * 11) % 256, (x + y) % 256)
                 for y in range(img.height) for x in range(img.width)])
    exif = Image.Exif()
    exif[271], exif[272], exif[305], exif[274] = "Apple", "Synthetic Phone", "FixtureOS 9.4", 6
    note = b"Apple iOS\0\0\x01MM" + struct.pack(">HHHIII", 1, 1, 9, 1, 37, 0)
    exif[34665] = {37500: note, 42036: "Fixture wide lens"}
    img.save(path, exif=exif)
    Image.new("RGB", (13, 9), "magenta").save(folder / "thumb.jpg")
    exiftool(folder, "-overwrite_original", "-GPSLatitude=31.25", "-GPSLatitudeRef=N",
             "-GPSLongitude=98.5", "-GPSLongitudeRef=W", "-ThumbnailImage<=thumb.jpg",
             "-EXIF:DateTimeOriginal=2024:05:06 07:08:09", "-EXIF:SerialNumber=SERIAL-FIXTURE",
             "-EXIF:CameraFirmware=Build 04.70",
             "-IPTC:By-line=Fixture Author", "-XMP-dc:Title=Fixture Title",
             "-Comment=Fixture comment", path.name)
    # A private APP15 segment, plus bytes after the JPEG EOI.
    raw = path.read_bytes()
    private = b"unregistered private block\0\xff"
    path.write_bytes(raw[:2] + b"\xff\xef" + struct.pack(">H", len(private)+2) + private
                     + raw[2:] + b"private trailer")
    return path


def chunk(tag, data):
    import zlib
    return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
# SPDX-License-Identifier: MPL-2.0
