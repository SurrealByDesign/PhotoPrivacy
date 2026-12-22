# SPDX-License-Identifier: MPL-2.0
"""Redraw the synthetic HEIC fixtures in this folder.

The app cannot write HEIC, so this needs the stock pillow-heif 1.9.0 wheel from PyPI in a
separate environment. That wheel includes the GPL x265 encoder. Do not install it in the
application or packaging environment. Usage: python make_fixtures.py FOLDER
"""
from array import array
from pathlib import Path
import struct
import sys

from PIL import Image, ImageDraw
import pillow_heif

SIZE = 96, 64
COLORS = (220, 40, 40), (40, 170, 70), (50, 80, 210), (240, 210, 60)
XMP = (b'<x:xmpmeta xmlns:x="adobe:ns:meta/"><rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">'
       b'<rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:creator><rdf:Seq>'
       b'<rdf:li>Fixture Author</rdf:li></rdf:Seq></dc:creator></rdf:Description></rdf:RDF></x:xmpmeta>')
ALPHA = b"urn:mpeg:hevc:2015:auxid:1"
GAIN = b"urn:com:apple:photo:2020:aux:hdrgainmap"


def quadrants(colors=COLORS):
    image = Image.new("RGB", SIZE)
    draw = ImageDraw.Draw(image)
    for i, color in enumerate(colors):
        x, y = 48*(i % 2), 32*(i//2)
        draw.rectangle((x, y, x+47, y+31), fill=color)
    return image


def private_exif(orientation=1):
    exif = Image.Exif()
    exif[271], exif[272], exif[305], exif[274] = "Fixture Maker", "Fixture Phone", "FixtureOS 1.2", orientation
    exif[34665] = {36867: "2024:05:06 07:08:09", 42033: "SERIAL-FIXTURE", 42036: "Fixture lens"}
    exif[34853] = {1: "N", 2: (31.0, 15.0, 0.0), 3: "W", 4: (98.0, 30.0, 0.0)}
    return exif.tobytes()


def deep(path, values, **color):
    """Write 10-bit columns of the given RGB code values."""
    width, height = 32*len(values), 32
    pixels = array("H", [code << 6 for _ in range(height) for rgb in values for _ in range(32) for code in rgb])
    pillow_heif.encode("RGB;16", (width, height), pixels.tobytes(), path, quality=-1,
                       full_range_flag=1, chroma=420, **color)


def rename_auxiliary(data, name):
    """Replace the alpha type name, then correct the enclosing box sizes and the item offsets."""
    data = bytearray(data)
    at, grow = data.index(ALPHA), len(name)-len(ALPHA)
    for box in (b"meta", b"iprp", b"ipco", b"auxC"):
        start = data.index(box)-4
        struct.pack_into(">I", data, start, struct.unpack_from(">I", data, start)[0]+grow)
    # libheif writes version 0 of this box, with a 4-byte base offset and one extent per item.
    location = data.index(b"iloc")+4
    assert data[location:location+6] == bytes(4) + b"\x44\x40"
    for item in range(struct.unpack_from(">H", data, location+6)[0]):
        base = location + 8 + 18*item + 4
        struct.pack_into(">I", data, base, struct.unpack_from(">I", data, base)[0]+grow)
    data[at:at+len(ALPHA)] = name
    return bytes(data)


def main(folder):
    folder.mkdir(parents=True, exist_ok=True)
    pillow_heif.register_heif_opener()
    lossless = dict(quality=-1, chroma=444, matrix_coefficients=0, color_primaries=1, transfer_characteristics=13)
    base = quadrants()
    base.save(folder / "private.heic", exif=private_exif(), xmp=XMP, **lossless)
    base.save(folder / "rotated.heic", exif=private_exif(6), **lossless)
    others = [quadrants(((0, 0, 0),)*4), quadrants(((255, 255, 255),)*4)]
    others[0].save(folder / "several.heif", save_all=True, append_images=[base, others[1]], primary_index=1,
                   **lossless)
    clear = base.convert("RGBA")
    clear.putalpha(0)
    clear.paste(base.crop((0, 0, 48, 64)), (0, 0))
    clear.save(folder / "transparent.heic", **lossless)
    # An alpha plane and a gain map are both auxiliary images. Only the type name differs.
    (folder / "gainmap.heic").write_bytes(rename_auxiliary((folder / "transparent.heic").read_bytes(), GAIN))
    # 10-bit code values: black, 18% gray, 203-nit white, 1000-nit peak, and BT.2020 red at 100 nits.
    deep(folder / "pq.heic", [(0,)*3, (387,)*3, (594,)*3, (769,)*3, (520, 0, 0)],
         color_primaries=9, transfer_characteristics=16, matrix_coefficients=9)
    deep(folder / "hlg.heic", [(0,)*3, (388,)*3, (767,)*3, (1023,)*3],
         color_primaries=9, transfer_characteristics=18, matrix_coefficients=9)
    deep(folder / "p3.heic", [(1023, 0, 0), (512,)*3, (0, 512, 0)],
         color_primaries=12, transfer_characteristics=13, matrix_coefficients=6)
    deep(folder / "unsupported-color.heic", [(512,)*3],
         color_primaries=11, transfer_characteristics=17, matrix_coefficients=6)
    # Phone-style color sampling and matrix, stored mirrored and turned. EXIF repeats the orientation.
    base.save(folder / "camera.heic", exif=private_exif(5), quality=-1, chroma=420, matrix_coefficients=6,
              full_range_flag=1, color_primaries=1, transfer_characteristics=13)
    (folder / "truncated.heic").write_bytes((folder / "private.heic").read_bytes()[:900])


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve())
