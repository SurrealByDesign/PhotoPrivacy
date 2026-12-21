"""The camera and GPS fields permitted in a PhotoPrivacy EXIF packet."""

from decimal import Decimal
from fractions import Fraction
import struct

from PIL import Image, TiffImagePlugin

from fields import CUSTOM_PREFIX, SCHEMA, PhotoError, decimal_text, validate

TEXT_TAGS = {"Make": (271, "IFD0:Make"), "Model": (272, "IFD0:Model"),
             "Software": (305, "IFD0:Software"), "Lens model": (42036, "ExifIFD:LensModel")}
GPS_TAGS = {"GPS latitude": (2, "GPSLatitude", "NS"), "GPS longitude": (4, "GPSLongitude", "EW")}
GPS_VERSION = bytes((2, 3, 0, 0))


def in_exif(key, value):
    return key in GPS_TAGS or (key in TEXT_TAGS and value.isascii() and value.isprintable())


def dms(value):
    magnitude = abs(Fraction(value))
    degrees = int(magnitude)
    minutes = (magnitude - degrees) * 60
    return degrees, int(minutes), (minutes - int(minutes)) * 60


def exif_bytes(fields):
    if not fields:
        return b""
    packet = Image.Exif()
    lens_ifd = {}
    gps = {}
    for key, raw in fields.items():
        value = validate(key, raw)
        if key in GPS_TAGS:
            tag, _, refs = GPS_TAGS[key]
            gps[0] = GPS_VERSION
            gps[tag - 1] = refs[Decimal(value) < 0]
            gps[tag] = tuple(TiffImagePlugin.IFDRational(v) for v in dms(value))
        else:
            tag = TEXT_TAGS[key][0]
            (lens_ifd if key == "Lens model" else packet)[tag] = value
    if lens_ifd:
        packet[34665] = lens_ifd
    if gps:
        packet[34853] = gps
    return packet.tobytes()[6:]  # PNG eXIf holds the TIFF packet without a JPEG APP1 prefix.


def read_exif(data):
    """Rebuild from whitelisted fields to also reject unknown IFDs, padding and trailers."""
    if not data:
        return {}
    fields = {}
    try:
        packet = Image.Exif()
        packet.load(data)
        for key, (tag, _) in TEXT_TAGS.items():
            source = packet.get_ifd(34665) if key == "Lens model" else packet
            if tag in source:
                fields[key] = validate(key, source[tag])
        gps = packet.get_ifd(34853)
        for key, (tag, _, refs) in GPS_TAGS.items():
            if tag in gps:
                deg, minute, second = map(Fraction, gps[tag])
                magnitude = deg + minute/60 + second/3600
                value = Decimal(magnitude.numerator) / Decimal(magnitude.denominator)
                if gps[tag - 1] == refs[1]:
                    value = -value
                fields[key] = validate(key, decimal_text(value))
        if exif_bytes(fields) != data:
            raise ValueError()
    except (ArithmeticError, AttributeError, IndexError, KeyError, OSError, struct.error,
            SyntaxError, TypeError, ValueError) as exc:
        raise PhotoError("Unrecognized EXIF metadata. Use Clean photos first.") from exc
    return fields


def summary_rows(fields):
    """Yield editor key, physical tag and raw value for the next export."""
    if any(key in GPS_TAGS for key in fields):
        yield None, "GPS:GPSVersionID", "2 3 0 0"
    for key, value in fields.items():
        if key in GPS_TAGS:
            _, name, refs = GPS_TAGS[key]
            yield key, "GPS:" + name, " ".join(map(str, dms(value)))
            yield key, "GPS:" + name + "Ref", refs[Decimal(value) < 0]
        elif in_exif(key, value):
            yield key, TEXT_TAGS[key][1], value
        elif key.startswith(CUSTOM_PREFIX):
            name = key.removeprefix(CUSTOM_PREFIX).encode("utf-8").hex()
            yield key, "XMP-pp:Field_" + name, value
        else:
            group, prop = SCHEMA[key][0].split(":")
            prop = prop[0].upper() + prop[1:]
            if key == "Capture date/time":
                value = value.replace(" ", "T")
            elif key == "Keywords":
                import json
                value = json.dumps(value.split("\n"), ensure_ascii=False)
            yield key, f"XMP-{group}:{prop}", value
# SPDX-License-Identifier: MPL-2.0
