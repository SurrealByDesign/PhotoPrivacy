# SPDX-License-Identifier: MPL-2.0
"""HEIC and HEIF input. Decodes only the main picture, upright, for a standard-range copy."""

from functools import lru_cache
import struct

from PIL import Image
import pillow_heif

from fields import PhotoError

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

pillow_heif.register_heif_opener()


def is_heic(magic):
    """Recognize the HEIF still brands from the first 12 bytes of a file."""
    return magic[4:8] == b"ftyp" and magic[8:12] in {
        b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"}


def transfer(source):
    return (source.info.get("nclx_profile") or {}).get("transfer_characteristics", 2)


def format_name(source):
    name = "HEIC" if "heic" in source.custom_mimetype else "HEIF"
    return name + (" (HDR)" if transfer(source) in (PQ, HLG) else "")


def omissions(source, brands=b""):
    """Name the parts of this file that a copy of its main picture leaves behind."""
    info = source.info
    kinds = " ".join(map(str, info.get("aux") or {})).lower()
    parts = []
    hdr = transfer(source) in (PQ, HLG)
    if "gainmap" in kinds or b"tmap" in brands:
        parts.append("HDR gain map")
    if info.get("depth_images") or "depth" in kinds or "disparity" in kinds:
        parts.append("depth map")
    if any(not any(known in str(kind).lower() for known in ("gainmap", "depth", "disparity", "alpha"))
           for kind in info.get("aux") or {}):
        parts.append("auxiliary images")
    others = source.n_frames - 1
    if others:
        parts.append(f"{others} other picture" + ("s" if others > 1 else ""))
    notes = ["HDR is converted to standard range."] if hdr else []
    if parts:
        notes.append("Only the main picture is copied. Not kept: " + ", ".join(parts) + ".")
    return " ".join(notes)


def read_brands(stream):
    stream.seek(0)
    size = int.from_bytes(stream.read(4), "big")
    return stream.read(max(0, min(size, 1024) - 4))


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
def _table(curve, bits):
    """Map each 16-bit container value to 8 bits. The decoder left-aligns the samples."""
    top, shift = (1 << bits)-1, 16-bits
    values = [i/top for i in range(top+1)]
    if curve in (PQ, HLG):
        values = [_srgb(_compress(_display_light(v, curve))) for v in values]
    return [v for value in values for v in [round(255*value)]*(1 << shift)]


def _deep_pixels(stream, curve):
    """Apply the tone curve before reducing 10- or 12-bit samples to 8 bits."""
    stream.seek(0)
    picture = pillow_heif.open_heif(stream, convert_hdr_to_8bit=False)
    data = memoryview(picture.data).cast("H")
    width, height = picture.size
    bits = picture.info["bit_depth"]
    mode = {1: "L", 3: "RGB", 4: "RGBA"}[len(data)//(width*height)]
    result = Image.new(mode, picture.size)
    rows = max(1, BAND//width)
    for top in range(0, height, rows):
        size = width, min(rows, height-top)
        band = data[top*width*len(mode):(top+size[1])*width*len(mode)]
        planes = [Image.frombytes("I;16", size, band[i::len(mode)].tobytes()).convert("I").point(
            _table(0 if name == "A" else curve, bits), "L") for i, name in enumerate(mode)]
        result.paste(Image.merge(mode, planes) if len(planes) > 1 else planes[0], (0, top))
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


def decode(source, stream):
    """Return the main picture with the profile that converts it to sRGB, if one is needed.

    libheif has already applied the stored crop, rotation and mirroring, so EXIF
    orientation must not be applied again.
    """
    curve = transfer(source)
    profile = source.info.get("icc_profile")
    primaries = (source.info.get("nclx_profile") or {}).get("color_primaries", 2)
    if not profile:
        if curve not in (0, 1, 2, 6, 13, 14, 15, PQ, HLG) or primaries not in (0, 1, 2, 5, 6, 7, *WIDE):
            raise PhotoError("Unsupported HEIC color space.")
        profile = _wide_profile(primaries) if primaries in WIDE else None
    if curve in (PQ, HLG) or source.mode == "I;16":
        image = _deep_pixels(stream, curve)
    else:
        source.load()
        image = source.convert({"RGBa": "RGBA", "La": "LA"}.get(source.mode, source.mode))
    image.info.clear()
    if profile:
        image.info["icc_profile"] = profile
    return image
