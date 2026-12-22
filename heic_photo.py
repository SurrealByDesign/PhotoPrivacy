# SPDX-License-Identifier: MPL-2.0
"""HEIC and HEIF input through the codecs installed in Windows.

PhotoPrivacy reads the file structure, picks the main picture and converts its colors. Windows
only turns the coded picture into pixels, in memory. No HEVC decoder is included in the app.
"""

from functools import lru_cache
import struct
from threading import Lock

from PIL import Image, ImageFile

from fields import PhotoError
import heic_samples
from heif_file import HeifFile
from hevc_color import Coding, coded_format
import wic_decoder

EXTENSIONS = (".heic", ".heif")
BAND = 2_000_000
PQ, HLG = 16, 18
# Reference white for HDR stills and the peak that maps to full white (ITU-R BT.2408).
WHITE_NITS, PEAK_NITS = 203, 1000
# D50-adapted primaries for the two wide color spaces that phones and cameras declare.
WIDE = {
    9: ((.67348, .27904, -.00194), (.16566, .67534, .02998), (.12505, .04561, .79685)),
    12: ((.51512, .24120, -.00105), (.29198, .69225, .04189), (.15710, .06657, .78407)),
}

BRANDS = {b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"}
FILE_LIMIT = 1 << 29
ALPHA, GAIN, DEPTH = ("alpha", "hevc:2015:auxid:1"), ("gainmap",), ("depth", "disparity", "hevc:2015:auxid:2")
MISSING = ("Windows cannot open HEIC photos on this PC yet. Install Microsoft's {}, then reopen PhotoPrivacy. "
           "Help has the links. JPEG and PNG photos still work.")
UNSUPPORTED = "Windows cannot convert this kind of HEIC reliably. Export the photo as JPEG or PNG first."


def is_heic(magic):
    """Recognize the HEIF still brands from the first 12 bytes of a file."""
    return magic[4:8] == b"ftyp" and magic[8:12] in BRANDS


class HeicImage(ImageFile.ImageFile):
    """The parsed file. Opening it needs no codec, so photo details stay readable without one."""
    format, format_description = "HEIF", "HEIC or HEIF still"

    def _open(self):
        self.fp.seek(0)
        data = self.fp.read(FILE_LIMIT+1)
        if len(data) > FILE_LIMIT:
            raise SyntaxError("HEIF file is too large")
        try:
            self.heif = HeifFile(data)
            main = self.heif.primary
            tiles = self.heif.tiles(main)
            if not tiles or any(self.heif.items.get(tile) != b"hvc1" for tile in tiles):
                raise SyntaxError("Unsupported HEIF picture type")
            self.color, self.coding = _color(self.heif, main, tiles)
            self._size = oriented_size(self.heif, main)
        except (ValueError, KeyError, IndexError, struct.error, ZeroDivisionError) as error:
            raise SyntaxError("Damaged HEIF structure") from error
        self._mode = "RGB"
        self.tile = []

    def load(self):
        raise PhotoError(UNSUPPORTED)


Image.register_open(HeicImage.format, HeicImage, is_heic)


def _color(heif, item, tiles):
    """Combine the file's color label with the one inside the coded picture."""
    configs = {heif.values(tile, b"hvcC")[0] for tile in tiles}
    coding, *others = {coded_format(config) for config in configs}
    if others:
        raise ValueError("Tiles use different formats")
    own = heif.values(item, b"colr") or heif.values(tiles[0], b"colr")
    icc = next((v[4:] for v in own if v[:4] in (b"prof", b"rICC") and len(v) > 132), None)
    label = next((v[4:] for v in own if v[:4] == b"nclx"), None)
    primaries, curve, matrix, full = coding.color or (2, 2, 2, 0)
    if label:
        named = struct.unpack(">HHHB", label[:7])
        primaries, curve = named[:2]
        matrix = named[2] if named[2] != 2 else matrix
        # Some cameras label full-range pictures as limited, so the coded picture's own range wins.
        full = full if coding.color else named[3] >> 7
    return (primaries, curve, 6 if matrix == 2 else matrix, full, icc), coding


def transfer(source):
    return source.color[1]


def format_name(source):
    name = "HEIC" if any(brand in source.heif.brands for brand in (b"heic", b"heix")) else "HEIF"
    return name + (" (HDR)" if transfer(source) in (PQ, HLG) else "")


def _auxiliary(heif, item):
    return [(aux, b"".join(heif.values(aux, b"auxC"))[4:].split(b"\0")[0].decode("latin-1").lower())
            for aux in heif.linked(b"auxl", target=item)]


def omissions(source):
    """Name the parts of this file that a copy of its main picture leaves behind."""
    heif, parts = source.heif, []
    named = [name for item in heif.items for _, name in _auxiliary(heif, item)]
    hdr = transfer(source) in (PQ, HLG)
    if b"tmap" in heif.brands or b"tmap" in heif.items.values() or any(k in n for n in named for k in GAIN):
        parts.append("HDR gain map")
    if any(k in n for n in named for k in DEPTH):
        parts.append("depth map")
    if any(not any(k in n for k in (*ALPHA, *GAIN, *DEPTH)) for n in named):
        parts.append("auxiliary images")
    linked = {s for k, s, _ in heif.refs if k in (b"auxl", b"thmb")} | {
        t for k, s, targets in heif.refs if k == b"dimg" for t in targets}
    pictures = {b"hvc1", b"grid", b"iovl", b"iden", b"av01", b"jpeg", b"unci"}
    others = sum(kind in pictures and item != heif.primary and item not in linked for item, kind in heif.items.items())
    if others:
        parts.append(f"{others} other picture" + ("s" if others > 1 else ""))
    notes = ["HDR is converted to standard range."] if hdr else []
    if parts:
        notes.append("Only the main picture is copied. Not kept: " + ", ".join(parts) + ".")
    return " ".join(notes)


def _srgb(linear):
    linear = min(1, max(0, linear))
    return 12.92*linear if linear <= .0031308 else 1.055*linear**(1/2.4) - .055


def _display_light(code, curve):
    """Return light relative to HDR reference white for a normalized code value."""
    if curve == PQ:
        power = code**(32/2523)
        nits = 10000 * (max(0, power-.8359375) / (18.8515625-18.6875*power))**(8192/1305)
    else:
        scene = code*code/3 if code <= .5 else (2.718281828459045**((code-.55991073)/.17883277)+.28466892)/12
        nits = 1000 * scene**1.2
    return nits / WHITE_NITS


def _compress(light):
    """Keep shadows and midtones. Roll highlights smoothly into standard range."""
    knee, peak = .5, PEAK_NITS / WHITE_NITS
    if light <= knee:
        return light
    x, limit = (min(light, peak)-knee)/(1-knee), (peak-knee)/(1-knee)
    return knee + (1-knee)*x*(1+x/limit**2)/(1+x)


@lru_cache(maxsize=4)
def _tone(curve, bits):
    """Map each code value to 8 bits."""
    top = (1 << bits)-1
    return [round(255*_srgb(_compress(_display_light(i/top, curve)))) for i in range(top+1)]


@lru_cache(maxsize=6)
def _packed(curve, shift):
    tone = _tone(curve, 10)
    return [tone[word >> shift & 1023] for word in range(65536)]


def _deep_pixels(pixels, size, curve):
    """Apply the tone curve to packed 10-bit samples before reducing them to 8 bits."""
    result, (width, height) = Image.new("RGB", size), size
    rows = max(1, BAND//width)
    for top in range(0, height, rows):
        area = width, min(rows, height-top)
        band = memoryview(bytes(pixels[top*width*4:(top+area[1])*width*4]) + bytes(4))
        # Read the 16-bit word that contains each 10-bit sample.
        planes = [Image.frombytes("I;16", area, band[at:at+4*width*area[1]].cast("H")[::2].tobytes()).convert("I").point(
            _packed(curve, shift), "L") for at, shift in ((0, 0), (1, 2), (2, 4))]
        result.paste(Image.merge("RGB", planes), (0, top))
    return result


@lru_cache(maxsize=2)
def _wide_profile(primaries):
    """A minimal ICC profile: declared primaries with the sRGB tone curve."""
    def fixed(*values):
        return struct.pack(f">{len(values)}i", *(round(v*65536) for v in values))

    def linear(v):
        return v/12.92 if v <= .04045 else ((v+.055)/1.055)**2.4

    text = b"Wide color input\0"
    curve = b"curv" + bytes(4) + struct.pack(">I1024H", 1024, *(round(65535*linear(i/1023)) for i in range(1024)))
    tags = [(b"desc", b"desc" + bytes(4) + struct.pack(">I", len(text)) + text + bytes(78)),
            (b"wtpt", b"XYZ " + bytes(4) + fixed(.9642, 1, .8249))]
    tags += [(name, b"XYZ " + bytes(4) + fixed(*xyz)) for name, xyz in
             zip((b"rXYZ", b"gXYZ", b"bXYZ"), WIDE[primaries])]
    tags += [(name, curve) for name in (b"rTRC", b"gTRC", b"bTRC")]
    offset, table, body = 132 + 12*len(tags), b"", b""
    for name, data in tags:
        data += bytes(-len(data) % 4)
        table += name + struct.pack(">II", offset+len(body), len(data))
        body += data
    header = (struct.pack(">I", offset+len(body)) + bytes(4) + b"\x02\x40\0\0mntrRGB XYZ " + bytes(12) + b"acsp"
              + bytes(28) + fixed(.9642, 1, .8249) + bytes(48))
    return header + struct.pack(">I", len(tags)) + table + body


def _crop(heif, value, size):
    """Return the whole-pixel box of a stored crop, whose offsets are measured between centers."""
    n = struct.unpack(">8i", value[:32])
    width, height = n[0]//n[1], n[2]//n[3]
    left, top = ((full-own)/2 + n[at]/n[at+1] for full, own, at in ((size[0], width, 4), (size[1], height, 6)))
    box = round(left), round(top), round(left)+width, round(top)+height
    if min(box) < 0 or width < 1 or height < 1 or box[2] > size[0] or box[3] > size[1]:
        raise ValueError("Damaged HEIF crop")
    return box


def oriented_size(heif, item):
    size = heif.size(item)
    for kind, value in heif.described(item):
        if kind == b"clap":
            box = _crop(heif, value, size)
            size = box[2]-box[0], box[3]-box[1]
        elif kind == b"irot" and value[0] & 1:
            size = size[::-1]
    return size


def orient(image, heif, item):
    """Apply the stored crop, rotation and mirroring once, in the order the file lists them.

    Windows never sees these properties, and EXIF orientation is ignored as the format requires.
    """
    turns = Image.Transpose.ROTATE_90, Image.Transpose.ROTATE_180, Image.Transpose.ROTATE_270
    for kind, value in heif.described(item):
        if kind == b"clap":
            image = image.crop(_crop(heif, value, image.size))
        elif kind == b"irot" and value[0] & 3:
            image = image.transpose(turns[(value[0] & 3)-1])
        elif kind == b"imir":
            image = image.transpose(Image.Transpose.FLIP_LEFT_RIGHT if value[0] & 1 else Image.Transpose.FLIP_TOP_BOTTOM)
    return image


def _native(heif, item, color, coding):
    """Decode one item to its stored RGB code values, in 8 bits or tone mapped from HDR."""
    _, curve, matrix, full, _ = color
    size, tiles, hdr = heif.size(item), heif.tiles(item), curve in (PQ, HLG)
    if (coding.bits not in (8, 10) or matrix not in (0, 1, 5, 6, 9) or coding.chroma == 3 and coding.bits > 8
            or not matrix and not (coding.chroma == 3 and full)
            or hdr and coding.bits > 8 and coding.chroma != 1
            # Windows applies the wrong matrix to these.
            or coding.bits > 8 and coding.chroma == 2 and not full and matrix != 1
            or any(k in (b"irot", b"imir", b"clap") for t in tiles if t != item for k, _ in heif.described(t))):
        raise PhotoError(UNSUPPORTED)
    if hdr and coding.bits > 8:
        # A PQ label makes Windows return the stored code values unchanged, also for HLG.
        view = heif.view(item, (9, 16, matrix, full))
        return _deep_pixels(wic_decoder.decode(view, wic_decoder.HDR10, 4, size), size, curve)
    area, tiled = size, coding.bits == 8 and len(tiles) == 1 and matrix > 1
    if tiled:
        item = tiles[0]
        area = heif.size(item)
    view = heif.view(item, (1, 13, matrix, full), tiled=tiled)
    stored = area[0], area[1]+2*tiled
    image = Image.frombuffer("RGB", stored, wic_decoder.decode(view, wic_decoder.BGRX, 4, stored), "raw", "BGRX", 0, 1)
    image = image.crop((0, 0, *size)) if stored != size else image
    return image.point(_tone(curve, 8)*3) if hdr else image


_checked, _check_lock = set(), Lock()


def check_codec(bits=8, hdr=False):
    """Decode a tiny built-in sample and compare its colors, so a codec is judged by what it does."""
    with _check_lock:
        if (bits, hdr) in _checked:
            return
        data, expected = heic_samples.DEEP if bits > 8 else heic_samples.PLAIN
        heif = HeifFile(data)
        color, coding = _color(heif, heif.primary, heif.tiles(heif.primary))
        if bits > 8:
            color = (color[0], PQ if hdr else 13, *color[2:])
        try:
            image = _native(heif, heif.primary, color, coding)
        except wic_decoder.NoContainerCodec as error:
            raise PhotoError(MISSING.format("HEIF Image Extension and HEVC Video Extensions")) from error
        except OSError as error:
            raise PhotoError(UNSUPPORTED if bits > 8 else MISSING.format("HEVC Video Extensions")) from error
        for i, wanted in enumerate(expected[hdr]):
            if any(abs(a-b) > 4 for a, b in zip(image.getpixel((32*i+16, 32)), wanted)):
                raise PhotoError("Windows returned wrong colors for a HEIC test picture, so PhotoPrivacy will not "
                                 "use it. Export the photo as JPEG or PNG first.")
        _checked.add((bits, hdr))


def decode(source):
    """Return the main picture, upright, with the profile that converts it to sRGB if one is needed."""
    heif, item, (primaries, curve, _, _, profile) = source.heif, source.heif.primary, source.color
    if not profile:
        if curve not in (0, 1, 2, 6, 13, 14, 15, PQ, HLG) or primaries not in (0, 1, 2, 5, 6, 7, *WIDE):
            raise PhotoError("Unsupported HEIC color space.")
        profile = _wide_profile(primaries) if primaries in WIDE else None
    check_codec()
    if source.coding.bits > 8:
        check_codec(source.coding.bits, curve in (PQ, HLG))
    image = _native(heif, item, source.color, source.coding)
    alpha = next((aux for aux, name in _auxiliary(heif, item) if any(k in name for k in ALPHA)), None)
    if alpha is not None:
        plane = heif.tiles(alpha)[0]
        coding = coded_format(heif.values(plane, b"hvcC")[0])
        if coding.bits != 8 or heif.size(alpha) != image.size:
            raise PhotoError(UNSUPPORTED)
        # Windows drops transparency, so read that plane as a picture of its own.
        mask = _native(heif, alpha, (1, 13, 1, coding.color[3] if coding.color else 0, None), coding).getchannel("G")
        image.putalpha(mask.point([min(255, v + (v > 253)) for v in range(256)]))
        if alpha in heif.linked(b"prem", source=item) or item in heif.linked(b"prem", source=alpha):
            image = Image.merge("RGBa", image.split()).convert("RGBA")
    image = orient(image, heif, item)
    if image.size != source.size:
        raise PhotoError("Damaged HEIC picture size.")
    image.info.clear()
    if profile:
        image.info["icc_profile"] = profile
    return image
