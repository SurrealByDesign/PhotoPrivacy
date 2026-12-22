"""Pixel-only import, strict output inspection and collision-safe publication."""

import io
import hashlib
import os
import secrets
import shutil
import struct
import tempfile
import warnings
import zlib
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from xml.etree import ElementTree

from PIL import Image, ImageChops, ImageCms, ImageFilter, JpegImagePlugin, PngImagePlugin

import heic_photo
import jpeg_codec
from camera_tags import exif_bytes, in_exif, read_exif
from fields import MAX_XMP, PhotoError, decode, encode

SIGNATURE = b"\x89PNG\r\n\x1a\n"
XMP_PREFIX = b"XML:com.adobe.xmp\0\0\0\0\0"
PIXEL_LIMIT = 60_000_000
BLOCK = 65536

SOURCE_CHANGED = ("Source changed. Restore the original file and reselect it to keep editing. "
                  "To review the replacement, remove this photo from the session and open it again.")
SOURCE_UNAVAILABLE = ("Source unavailable. Restore the original file at the same location "
                      "and reselect it to continue.")


def _read_handle(name, flags):
    """Allow concurrent readers, exclude writes and replacement during a Windows read."""
    if os.name != "nt":
        return os.open(name, flags)
    import _winapi
    import msvcrt
    handle = _winapi.CreateFile(name, _winapi.GENERIC_READ, 1, 0, _winapi.OPEN_EXISTING, 0, 0)
    try:
        return msvcrt.open_osfhandle(handle, flags)
    except BaseException:
        _winapi.CloseHandle(handle)
        raise


class SourceBinding:
    """One write-once file fingerprint per session item, shared by its worker reads."""
    def __init__(self):
        self.digest = self.identity = None
        self._lock = Lock()

    @contextmanager
    def read(self, path):
        try:
            stream = path.open("rb") if getattr(path, "memory", False) else open(path, "rb", opener=_read_handle)
        except OSError as exc:
            raise PhotoError(SOURCE_UNAVAILABLE) from exc
        with stream:
            digest = hashlib.file_digest(stream, "sha256").digest()
            if getattr(path, "memory", False):
                identity = ("clipboard", digest)
            else:
                st = os.fstat(stream.fileno())
                identity = (st.st_dev, st.st_ino) if st.st_ino else None
            with self._lock:
                if self.identity is None:
                    self.identity = identity
                if self.digest is None:
                    self.digest = digest
                elif digest != self.digest:
                    raise PhotoError(SOURCE_CHANGED)
            stream.seek(0)
            yield stream

    def pin(self, path):
        if self.digest is None:
            with self.read(path):
                pass


def check_size(size):
    if min(size) < 1 or size[0] * size[1] > PIXEL_LIMIT:
        raise PhotoError("Unsupported size. Choose a photo of up to 60 megapixels.")


def read_n(stream, size):
    data = stream.read(size)
    if len(data) != size:
        raise PhotoError("Incomplete PNG.")
    return data


def png_color_info(stream):
    """Check color declarations Pillow may skip, without reading private payloads."""
    stream.seek(8)
    header = {}
    while True:
        size, tag = struct.unpack(">I4s", read_n(stream, 8))
        if tag == b"IDAT":
            break
        if tag in {b"IHDR", b"cICP", b"iCCP", b"acTL"}:
            header[tag] = read_n(stream, min(13, size))
            size -= len(header[tag])
        if tag == b"IEND":
            raise PhotoError("PNG has no image data.")
        stream.seek(size + 4, 1)
    stream.seek(0)
    return header


def display_rgb(image, header):
    profile = image.info.get("icc_profile")
    if b"cICP" in header:
        if header[b"cICP"] != bytes((1, 13, 0, 1)):
            raise PhotoError("Unsupported PNG color space (cICP).")
        return image.convert("RGB")
    if (b"iCCP" in header or "icc_profile" in image.info) and not profile:
        raise PhotoError("The embedded color profile is unreadable.")
    if profile:
        mode = {"1": "L", "L": "L", "LA": "L", "CMYK": "CMYK"}.get(image.mode, "RGB")
        return ImageCms.profileToProfile(image.convert(mode), ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                                         ImageCms.createProfile("sRGB"), outputMode="RGB")
    rgb = image.convert("RGB")
    if not header or "srgb" in image.info:
        return rgb
    chroma = image.info.get("chromaticity")
    srgb = (.3127, .3290, .64, .33, .30, .60, .15, .06)
    if chroma and any(abs(a-b) > .002 for a, b in zip(chroma, srgb)):
        raise PhotoError("Unsupported PNG primaries without an ICC profile.")
    gamma = image.info.get("gamma")
    if gamma is None:
        return rgb
    if gamma <= 0:
        raise PhotoError("Invalid PNG gamma.")
    def srgb_sample(sample):
        linear = (sample / 255) ** (1 / gamma)
        encoded = 12.92 * linear if linear <= .0031308 else 1.055 * linear ** (1/2.4) - .055
        return round(255 * encoded)
    return rgb.point([srgb_sample(v) for v in range(256)] * 3)


def apple_gain_map(source):
    """Distinguish an iPhone still's monochrome HDR gain map from another photo."""
    if source.n_frames != 2:
        return False
    width, height = source.size
    try:
        source.seek(1)
    except EOFError:
        return False
    if source.mode != "L" or source.width >= width or source.height >= height:
        return False
    prefix = b"http://ns.adobe.com/xap/1.0/\0"
    tag = "{http://ns.apple.com/pixeldatainfo/1.0/}AuxiliaryImageType"
    gain_map = "urn:com:apple:photo:2020:aux:hdrgainmap"
    # Read only the auxiliary frame's own JPEG header. A caption or a primary
    # frame's XMP is not evidence that a second picture is a gain map.
    for marker, payload in source.applist:
        if marker != "APP1" or not payload.startswith(prefix) or b"<!DOCTYPE" in payload:
            continue
        try:
            tree = ElementTree.fromstring(payload[len(prefix):].rstrip(b"\0"))
        except (ElementTree.ParseError, LookupError, ValueError):
            continue
        if any((node.tag == tag and (node.text or "").strip() == gain_map) or
               node.get(tag) == gain_map for node in tree.iter()):
            return True
    return False


@contextmanager
def still_image(stream):
    with Image.open(stream) as source:
        if source.format == "MPO" and apple_gain_map(source):
            # Reopen just the primary JPEG with its own orientation and ICC profile.
            # The auxiliary image is never composited or transferred to the output.
            stream.seek(0)
            with JpegImagePlugin.JpegImageFile(stream) as primary:
                yield primary
        else:
            yield source


def flatten(image, header):
    alpha = image.convert("RGBA").getchannel("A") if (
        "A" in image.getbands() or "transparency" in image.info
    ) else None
    result = Image.new("RGB", image.size, "white")
    result.paste(display_rgb(image, header), mask=alpha)
    return result


def decode_pixels(stream, header):
    with still_image(stream) as source:
        if source.format not in {"PNG", "JPEG", "HEIF"}:
            raise PhotoError("Unsupported format. Choose a still JPEG, PNG or HEIC.")
        check_size(source.size)
        if source.format == "HEIF":
            check_size(source.heif.size(source.heif.primary))  # before any stored crop
            with heic_photo.decode(source) as image:
                check_size(image.size)
                return flatten(image, header)
        if b"acTL" in header or getattr(source, "n_frames", 1) != 1:
            raise PhotoError("Animated photos are unsupported.")
        if header and header[b"IHDR"][8] > 8:
            raise PhotoError("16-bit PNG is unsupported. Use an 8-bit input.")
        source.load()
        # Reading just orientation avoids serializing potentially broken private EXIF IFDs.
        try:
            orientation = source.getexif().get(274, 1)
        except (OSError, ValueError, SyntaxError, TypeError, IndexError, struct.error):
            orientation = 1
        transforms = (None, None, Image.Transpose.FLIP_LEFT_RIGHT, Image.Transpose.ROTATE_180,
                      Image.Transpose.FLIP_TOP_BOTTOM, Image.Transpose.TRANSPOSE,
                      Image.Transpose.ROTATE_270, Image.Transpose.TRANSVERSE, Image.Transpose.ROTATE_90)
        image = source.transpose(transforms[orientation]) if isinstance(orientation, int) and 2 <= orientation <= 8 else source
        return flatten(image, header)


def source_note(path, *, binding=None):
    """Describe what a copy of this source cannot keep. Reads only the file header."""
    if getattr(path, "memory", False):
        return ""
    try:
        with (binding.read(path) if binding else Path(path).open("rb")) as stream:
            if not heic_photo.is_heic(stream.read(12)):
                return ""
            stream.seek(0)
            with Image.open(stream, formats=["HEIF"]) as source:
                return heic_photo.omissions(source)
    except (OSError, EOFError, RuntimeError, ValueError, SyntaxError):
        return ""


def png_without_private_chunks(stream):
    """Recover decodable pixels when a malformed ancillary chunk blocks Pillow."""
    stream.seek(8)
    filtered = io.BytesIO()
    filtered.write(SIGNATURE)
    keep = {b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"iCCP", b"cICP",
            b"sRGB", b"gAMA", b"cHRM", b"eXIf", b"acTL"}
    while True:
        prefix = read_n(stream, 8)
        length, tag = struct.unpack(">I4s", prefix)
        # Keep any additional critical chunk for the image decoder to handle.
        if tag in keep or not tag[0] & 32:
            filtered.write(prefix)
            left = length + 4
            while left:
                part = read_n(stream, min(BLOCK, left))
                filtered.write(part)
                left -= len(part)
        elif tag in {b"tEXt", b"zTXt", b"iTXt"} and length <= MAX_XMP:
            data = read_n(stream, length)
            crc = read_n(stream, 4)
            # A readable XMP or legacy EXIF text chunk may be the only orientation hint.
            if data.startswith((b"XML:com.adobe.xmp\0", b"Raw profile type exif\0")):
                parser = PngImagePlugin.PngStream(io.BytesIO(data + crc))
                try:
                    parser.call(tag, 0, length)
                    parser.crc(tag, data)
                except (OSError, SyntaxError, ValueError, zlib.error):
                    continue
                filtered.write(prefix + data + crc)
        else:
            stream.seek(length + 4, 1)
        if tag == b"IEND":
            filtered.seek(0)
            return filtered


def render_photo(path, *, binding=None):
    decode_errors = (OSError, EOFError, RuntimeError, ValueError, SyntaxError, IndexError, KeyError, TypeError,
                     struct.error, zlib.error)
    try:
        reader = binding.read(path) if binding else Path(path).open("rb")
        with reader as stream, warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            header = png_color_info(stream) if stream.read(8) == SIGNATURE else {}
            stream.seek(0)
            try:
                return decode_pixels(stream, header)
            except PhotoError:
                raise
            except decode_errors:
                if not header:
                    raise
                with png_without_private_chunks(stream) as recovered:
                    return decode_pixels(recovered, header)
    except PhotoError:
        raise
    except (*decode_errors, ImageCms.PyCMSError, Image.DecompressionBombError, Image.DecompressionBombWarning) as exc:
        raise PhotoError("Could not decode this photo or its color profile.") from exc


def inspect_png(stream, expected_packets=None):
    """Allow only our RGB format, an optional XMP packet, and one exact zlib stream."""
    if read_n(stream, 8) != SIGNATURE:
        raise PhotoError("Choose a cleaned PNG.")
    size = None
    xmp = None
    exif = None
    decoder = None
    remaining = 0
    while True:
        length, tag = struct.unpack(">I4s", read_n(stream, 8))
        crc = zlib.crc32(tag)
        if tag == b"IHDR" and size is None and length == 13:
            data = read_n(stream, length)
            width, height, *layout = struct.unpack(">IIBBBBB", data)
            if layout != [8, 2, 0, 0, 0]:
                raise PhotoError("Open an 8-bit RGB PNG produced by Clean photos.")
            size = (width, height)
            check_size(size)
            remaining = (1 + width * 3) * height
            crc = zlib.crc32(data, crc)
        elif size and tag == b"iTXt" and xmp is None and decoder is None and length <= MAX_XMP + len(XMP_PREFIX):
            data = read_n(stream, length)
            if not data.startswith(XMP_PREFIX) or len(data) == len(XMP_PREFIX):
                raise PhotoError("Unexpected PNG text. Use Clean photos first.")
            xmp = data[len(XMP_PREFIX):]
            crc = zlib.crc32(data, crc)
        elif size and tag == b"eXIf" and exif is None and decoder is None and 8 <= length <= MAX_XMP:
            exif = read_n(stream, length)
            crc = zlib.crc32(exif, crc)
        elif size and tag == b"IDAT":
            if decoder is None:
                decoder = zlib.decompressobj()
            while length:
                data = read_n(stream, min(BLOCK, length))
                length -= len(data)
                crc = zlib.crc32(data, crc)
                while data:
                    out = decoder.decompress(data, min(remaining + 1, BLOCK))
                    remaining -= len(out)
                    if remaining < 0 or decoder.unused_data:
                        raise PhotoError("Unexpected data inside the PNG image stream.")
                    data = decoder.unconsumed_tail
        elif tag == b"IEND" and length == 0 and decoder and decoder.eof and remaining == 0:
            pass
        else:
            raise PhotoError("Unexpected PNG structure or metadata. Use Clean photos first.")
        if struct.unpack(">I", read_n(stream, 4))[0] != crc:
            raise PhotoError("The PNG failed its integrity check.")
        if tag == b"IEND":
            if stream.read(1):
                raise PhotoError("Unexpected trailing data after the PNG.")
            packets = (exif or b"", xmp or b"")
            if expected_packets is not None and packets != expected_packets:
                raise PhotoError("The embedded tags differ from the requested export.")
            fields = decode(xmp or b"")
            camera = read_exif(exif)
            if fields.keys() & camera.keys():
                raise PhotoError("Duplicate metadata fields. Use Clean photos first.")
            return fields | camera


def inspect_jpeg(stream, expected_packets=None):
    """Validate a PhotoPrivacy JPEG through its last coded block and EOF."""
    header = jpeg_codec.read_header(stream, expected_packets)
    check_size(header.size)
    jpeg_codec.check_entropy(stream, header)
    return header.fields


@contextmanager
def _decoded_copy(path, expected_packets, jpeg_digest=None, binding=None):
    try:
        with (binding.read(path) if binding else Path(path).open("rb")) as stream:
            jpeg = stream.read(2) == jpeg_codec.SOI
            stream.seek(0)
            if jpeg:
                header = jpeg_codec.read_header(stream, expected_packets)
                check_size(header.size)
                if jpeg_digest is None:
                    fingerprint = jpeg_codec.check_entropy(stream, header)
                else:
                    fingerprint = jpeg_codec.codestream_hash(stream, header)
                    if fingerprint != jpeg_digest:
                        raise PhotoError("The saved JPEG image stream differs from the verified encoding.")
                fields = header.fields
            else:
                if jpeg_digest is not None:
                    raise PhotoError("Expected a JPEG output.")
                fields = inspect_png(stream, expected_packets)
            stream.seek(0)
            with Image.open(stream, formats=["JPEG" if jpeg else "PNG"]) as image:
                image.load()
                if jpeg:
                    if image.mode != "RGB" or image.size != header.size:
                        raise PhotoError("The decoded JPEG has unexpected dimensions or color channels.")
                    image._verified_jpeg_digest = fingerprint
                yield image, fields
    except (OSError, SyntaxError, zlib.error) as exc:
        raise PhotoError("Could not read the image data.") from exc


def open_copy(path, *, expected_packets=None, binding=None):
    with _decoded_copy(path, expected_packets, binding=binding) as (image, fields):
        result = image.copy()
        result.info.clear()
        if hasattr(image, "_verified_jpeg_digest"):
            result._verified_jpeg_digest = image._verified_jpeg_digest
        return result, fields


def pixel_tiles(box):
    """Bound scratch space even for very wide or very tall images."""
    left, top, right, bottom = box
    tile_width = min(right - left, 262144)
    tile_height = max(1, 262144 // tile_width)
    for y in range(top, bottom, tile_height):
        for x in range(left, right, tile_width):
            yield x, y, min(right, x + tile_width), min(bottom, y + tile_height)


def pixels_match(source, result, source_box=None):
    """Compare all RGB samples of a source region with a result, in bounded tiles."""
    left, top, right, bottom = source_box or (0, 0, *source.size)
    if source.mode != result.mode or result.size != (right-left, bottom-top):
        return False
    for x0, y0, x1, y1 in pixel_tiles((0, 0, *result.size)):
        original = source.crop((left+x0, top+y0, left+x1, top+y1))
        actual = result.crop((x0, y0, x1, y1))
        if ImageChops.difference(original, actual).getbbox():
            return False
    return True


def _jpeg_deviation(expected, actual, mask):
    """Measure RGB deviations across the frame and the inner 1-pixel edge of solid marks."""
    if mask is not None and (mask.mode != "L" or mask.size != expected.size):
        raise PhotoError("The redaction geometry differs from the intended JPEG dimensions.")
    sums = [0, 0]
    maxima = [0, 0]
    edge_count = 0
    for bounds in pixel_tiles((0, 0, *expected.size)):
        diff = ImageChops.difference(expected.crop(bounds), actual.crop(bounds))
        histograms = [diff.histogram()]
        if mask is not None:
            x0, y0, x1, y1 = bounds
            # Include neighbors outside each tile. Pillow pads outside the image with zero.
            halo = mask.crop((x0-1, y0-1, x1+1, y1+1))
            edge = ImageChops.subtract(halo, halo.filter(ImageFilter.MinFilter(3)))
            edge = edge.crop((1, 1, x1-x0+1, y1-y0+1))
            if edge.getbbox():
                histograms.append(diff.histogram(edge))
                edge_count += edge.histogram()[255]
        for i, histogram in enumerate(histograms):
            sums[i] += sum((index % 256)*count for index, count in enumerate(histogram))
            maxima[i] = max(maxima[i], max((index % 256 for index, count in enumerate(histogram) if count), default=0))
    edge_mean = sums[1] / (3*edge_count) if edge_count else 0.0
    return {"mode": "JPEG lossy", "mean_error": sums[0]/(3*actual.width*actual.height),
            "max_error": maxima[0], "edge_pixels": edge_count, "edge_mean_error": edge_mean,
            "edge_max_error": maxima[1], "edge_warning": edge_mean >= 12 or maxima[1] >= 64}


def verify(path, expected, fields, *, expected_packets=None, jpeg_digest=None, reencoded=False,
           redaction_mask=None, quality=95, optimize=False, expected_format=None):
    with _decoded_copy(path, expected_packets, jpeg_digest) as (actual, saved):
        if expected_format is not None and actual.format != expected_format:
            raise PhotoError("The decoded file format differs from the selected output format.")
        if saved != fields:
            raise PhotoError("Saved fields differ from the editor.")
        if expected.size != actual.size:
            raise PhotoError("Saved dimensions differ from the intended export.")
        if actual.format == "JPEG" and jpeg_digest is None:
            # Standalone verification without a writer receipt. A caller may provide the
            # decoded pixels of a metadata-only copy or the intended pre-encoding RGB.
            if pixels_match(expected, actual):
                return {"mode": "JPEG decoded pixels matched"}
            with expected.copy() as reference, io.BytesIO() as encoded:
                reference.info.clear()
                reference.save(encoded, "JPEG", quality=quality, optimize=optimize, subsampling=0)
                with encoded.getbuffer() as data:
                    if hashlib.sha256(data).digest() != actual._verified_jpeg_digest:
                        raise PhotoError("JPEG pixels differ from the intended encoding.")
            return _jpeg_deviation(expected, actual, redaction_mask)
        if reencoded:
            if jpeg_digest is None:
                raise PhotoError("The JPEG encoder's reference stream is missing.")
            return _jpeg_deviation(expected, actual, redaction_mask)
        if not pixels_match(expected, actual):
            raise PhotoError("Saved pixels differ from the intended export.")
        return {"mode": "JPEG original encoding" if actual.format == "JPEG" else "PNG lossless"}


def is_heic_file(path):
    if getattr(path, "memory", False):
        return False
    try:
        with Path(path).open("rb") as stream:
            return heic_photo.is_heic(stream.read(12))
    except OSError:
        return False


def output_extension(output_format, source_path=None):
    choice = output_format.strip().lower()
    if choice in ("png", "jpg", "jpeg"):
        return "." + choice
    if choice not in ("match original", "match original format") or source_path is None:
        raise PhotoError("Choose a supported output format.")
    path = source_path if getattr(source_path, "memory", False) else Path(source_path)
    with path.open("rb") as stream:
        magic = stream.read(12)
    if magic.startswith(SIGNATURE):
        return path.suffix if path.suffix.lower() == ".png" else ".png"
    if magic.startswith(jpeg_codec.SOI):
        return path.suffix if path.suffix.lower() in (".jpg", ".jpeg") else ".jpg"
    if heic_photo.is_heic(magic):
        return ".jpg"  # PhotoPrivacy reads HEIC but never writes it.
    raise PhotoError("Match original requires a PNG, JPEG or HEIC source.")


def random_filename(extension):
    return secrets.token_hex(12) + extension


def _write_jpeg(stream, pixels, packets, quality, optimize):
    if max(pixels.size) > 65500:
        raise PhotoError("This JPEG encoder supports up to 65,500 pixels per side. Choose PNG to keep the full size.")
    if type(quality) is not int or not 1 <= quality <= 100:
        raise PhotoError("Choose a JPEG quality from 1 through 100.")
    # Encode only the flattened RGB. Keep a reference digest independent of the file
    # being verified, so even a valid replacement scan or unconsumed entropy is rejected.
    with io.BytesIO() as encoded:
        pixels.save(encoded, "JPEG", quality=quality, optimize=optimize, subsampling=0)
        with encoded.getbuffer() as data:
            digest = hashlib.sha256(data).digest()
            jpeg_codec.write_header(stream, data, packets)
    return digest


def _rewrite_jpeg(stream, source_path, pixels, packets):
    with Path(source_path).open("rb") as source:
        header = jpeg_codec.read_header(source, None)
        check_size(header.size)
        scan = source.tell()
        digest = getattr(pixels, "_verified_jpeg_digest", None)
        if digest is None:
            digest = jpeg_codec.check_entropy(source, header)
            source.seek(scan)
        jpeg_codec.write_header(stream, header.core, packets)
        shutil.copyfileobj(source, stream, BLOCK)
    return digest


def _publish(temp, folder, extension, edited, random_names, sequence):
    prefix = "photo-edited" if edited else "photo"
    index = sequence if sequence is not None else 1
    if type(index) is not int or index < 1:
        raise PhotoError("The output sequence must begin at a positive whole number.")
    digits = 6 if sequence is not None else 3
    while True:
        name = random_filename(extension) if random_names else f"{prefix}-{index:0{digits}d}{extension}"
        dest = Path(folder) / name
        try:
            if os.name == "nt":
                os.rename(temp, dest)  # Atomic, and fails if dest exists on Windows.
            else:
                os.link(temp, dest)
            return dest
        except FileExistsError:
            index += 1


def save_copy(image, fields, folder, *, edited=False, native_exif=False, output_format="PNG",
              source_path=None, quality=95, optimize=False, random_names=False, sequence=None,
              preserve_jpeg=False, progress=None, verify_report=None, redaction_mask=None,
              source_binding=None, publication=None):
    if image.mode != "RGB":
        raise PhotoError("Expected an opaque RGB image.")
    if source_binding is not None and source_binding.digest is None:
        raise PhotoError("Review this source before saving a copy.")
    extension = output_extension(output_format, source_path)
    jpeg = extension.lower() != ".png"
    reuse = jpeg and edited and preserve_jpeg and source_path is not None
    if reuse and getattr(source_path, "memory", False):
        reuse = False
    if reuse:
        with Path(source_path).open("rb") as source:
            reuse = source.read(2) == jpeg_codec.SOI
    camera = {k: v for k, v in fields.items() if native_exif and in_exif(k, v)}
    exif = exif_bytes(camera)
    xmp = encode({k: v for k, v in fields.items() if k not in camera})
    packets = (exif, xmp)
    announce = progress or (lambda _stage: None)
    announce("Writing")
    fd, temp = tempfile.mkstemp(prefix=".photoprivacy-", suffix=".tmp", dir=folder)
    try:
        digest = None
        with os.fdopen(fd, "wb") as stream:
            if reuse:
                digest = _rewrite_jpeg(stream, source_path, image, packets)
            else:
                # Pillow attaches transient encoder state to its image object. Keep
                # that state private to this save, including for concurrent callers.
                with image.copy() as pixels:
                    pixels.info.clear()
                    if jpeg:
                        digest = _write_jpeg(stream, pixels, packets, quality, optimize)
                    else:
                        info = PngImagePlugin.PngInfo()
                        if xmp:
                            info.add_itxt("XML:com.adobe.xmp", xmp.decode("utf-8"))
                        pixels.save(stream, "PNG", pnginfo=info, exif=exif)
                del pixels
            stream.flush()
            os.fsync(stream.fileno())
        announce("Verifying")
        with open(temp, "rb") as encoded:
            fingerprint = hashlib.file_digest(encoded, "sha256").digest()
        report = verify(temp, image, fields, expected_packets=packets, jpeg_digest=digest,
                        reencoded=jpeg and not reuse, redaction_mask=redaction_mask,
                        expected_format="JPEG" if jpeg else "PNG")
        report["sha256"] = fingerprint.hex()
        if verify_report is not None:
            verify_report(report)
        announce("Publishing")
        with open(temp, "rb") as verified:
            if hashlib.file_digest(verified, "sha256").digest() != fingerprint:
                raise PhotoError("The output changed during verification. Copy not saved.")
        if source_binding is not None:
            # Retain the read handle through the atomic rename, including collision retries.
            with source_binding.read(source_path):
                if publication is not None:
                    with publication:
                        return _publish(temp, folder, extension, edited, random_names, sequence)
                return _publish(temp, folder, extension, edited, random_names, sequence)
        return _publish(temp, folder, extension, edited, random_names, sequence)
    finally:
        Path(temp).unlink(missing_ok=True)
# SPDX-License-Identifier: MPL-2.0
