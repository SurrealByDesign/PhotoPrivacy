"""The small, explicit XMP vocabulary written by PhotoPrivacy."""

import re
import xml.etree.ElementTree as ET
from datetime import datetime
from decimal import Decimal


class PhotoError(ValueError):
    pass


NS = {
    "x": "adobe:ns:meta/",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "dc": "http://purl.org/dc/elements/1.1/",
    "exif": "http://ns.adobe.com/exif/1.0/",
    "exifEX": "http://cipa.jp/exif/1.0/",
    "tiff": "http://ns.adobe.com/tiff/1.0/",
    "pp": "urn:photoprivacy:fields:1.0/",
}
for prefix, uri in NS.items():
    ET.register_namespace(prefix, uri)

# Label, XMP property and RDF container (if any).
SCHEMA = {
    "Title": ("dc:title", "Alt"),
    "Description": ("dc:description", "Alt"),
    "Author": ("dc:creator", "Seq"),
    "Copyright": ("dc:rights", "Alt"),
    "Keywords": ("dc:subject", "Bag"),
    "Capture date/time": ("exif:DateTimeOriginal", ""),
    "GPS latitude": ("exif:GPSLatitude", ""),
    "GPS longitude": ("exif:GPSLongitude", ""),
    "Make": ("tiff:Make", ""),
    "Model": ("tiff:Model", ""),
    "Lens model": ("exifEX:LensModel", ""),
    "Software": ("tiff:Software", ""),
}
COMMON = tuple(SCHEMA)[:5]
CUSTOM = "Custom text"
CUSTOM_PREFIX = "Custom · "
MAX_XMP = 1024 * 1024


def q(name):
    prefix, local = name.split(":")
    return f"{{{NS[prefix]}}}{local}"


def valid_text(value):
    if not isinstance(value, str) or not value.strip():
        raise PhotoError("Enter a value, or remove the field.")
    if len(value) > 32768:
        raise PhotoError("Use at most 32,768 characters per field.")
    if re.search(r"[^\x09\x0a\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]", value):
        raise PhotoError("This text contains an unsupported control character.")
    return value


def decimal_text(value):
    text = format(value, "f")
    return (text.rstrip("0").rstrip(".") if "." in text else text) if value else "0"


def validate(key, value):
    value = valid_text(value)
    if key.startswith(CUSTOM_PREFIX):
        name = valid_text(key[len(CUSTOM_PREFIX):])
        if len(name) > 80 or "\n" in name or "\t" in name:
            raise PhotoError("Use a single-line custom name of up to 80 characters.")
    elif key not in SCHEMA:
        raise PhotoError("Unknown field.")
    if key == "Capture date/time":
        if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}[ T][0-9]{2}:[0-9]{2}:[0-9]{2}", value):
            raise PhotoError("Use YYYY-MM-DD HH:MM:SS for the capture date and time.")
        try:
            dt = datetime.fromisoformat(value)
        except ValueError as exc:
            raise PhotoError("Enter a valid calendar date and time.") from exc
        return dt.isoformat(sep=" ")
    if key.startswith("GPS "):
        bound = 90 if key == "GPS latitude" else 180
        if not re.fullmatch(r"[+-]?(?:[0-9]{1,3}(?:\.[0-9]{1,10})?|\.[0-9]{1,10})", value):
            raise PhotoError("Enter signed decimal degrees with up to 10 decimal places.")
        number = Decimal(value)
        if abs(number) > bound:
            raise PhotoError(f"Enter a coordinate between −{bound} and {bound}.")
        return decimal_text(number)
    if key == "Keywords":
        if any(not part.strip() for part in value.split("\n")):
            raise PhotoError("Enter one keyword per line, with no empty lines.")
    return value


def gps_xmp(key, value):
    number = Decimal(value)
    degrees = int(abs(number))
    minutes = decimal_text((abs(number) - degrees) * 60)
    hemispheres = "SN" if key == "GPS latitude" else "WE"
    return f"{degrees},{minutes}{hemispheres[number >= 0]}"


def encode(fields):
    if not fields:
        return b""
    root = ET.Element(q("x:xmpmeta"))
    desc = ET.SubElement(ET.SubElement(root, q("rdf:RDF")), q("rdf:Description"),
                         {q("rdf:about"): ""})
    for key in sorted(fields):
        value = validate(key, fields[key])
        if key.startswith(CUSTOM_PREFIX):
            # A reversible XML name keeps arbitrary Unicode labels, including spaces.
            tag = "pp:Field_" + key[len(CUSTOM_PREFIX):].encode("utf-8").hex()
            ET.SubElement(desc, q(tag)).text = value
            continue
        tag, container = SCHEMA[key]
        node = ET.SubElement(desc, q(tag))
        if container:
            items = ET.SubElement(node, q("rdf:" + container))
            for part in value.split("\n") if key == "Keywords" else [value]:
                item = ET.SubElement(items, q("rdf:li"))
                if container == "Alt":
                    item.set("{http://www.w3.org/XML/1998/namespace}lang", "x-default")
                item.text = part
        elif key.startswith("GPS "):
            node.text = gps_xmp(key, value)
        elif key == "Capture date/time":
            node.text = value.replace(" ", "T")
        else:
            node.text = value
    data = ET.tostring(root, encoding="utf-8")
    if len(data) > MAX_XMP:
        raise PhotoError("The combined metadata exceeds 1 MiB.")
    return data


def decode(data):
    if not data:
        return {}
    if len(data) > MAX_XMP or b"<!" in data or b"<?" in data or b"\0" in data:
        raise PhotoError("Unsupported XMP packet. Use Clean photos first.")
    by_tag = {q(tag): (key, container) for key, (tag, container) in SCHEMA.items()}
    fields = {}
    try:
        root = ET.fromstring(data.decode("utf-8"))
        desc = root.find("rdf:RDF/rdf:Description", NS)
        if desc is None:
            raise ValueError()
        for node in desc:
            if node.tag.startswith(q("pp:Field_")):
                name = bytes.fromhex(node.tag[len(q("pp:Field_")):]).decode("utf-8")
                key, value = CUSTOM_PREFIX + name, node.text or ""
            else:
                key, container = by_tag[node.tag]
                value = node.text or ""
                if container:
                    values = [li.text or "" for li in node.findall(f"rdf:{container}/rdf:li", NS)]
                    value = "\n".join(values)
                elif key.startswith("GPS "):
                    if not re.fullmatch(r"[0-9]{1,3},[0-9]{1,2}(?:\.[0-9]{1,10})?[NSEW]", value):
                        raise ValueError()
                    degrees, minutes = value[:-1].split(",")
                    number = Decimal(degrees) + Decimal(minutes) / 60
                    value = decimal_text(-number if value[-1] in "SW" else number)
            fields[key] = validate(key, value)
        # Also rejects duplicate, hidden or unrecognized attributes/elements and padding.
        if encode(fields) != data:
            raise ValueError()
    except (ValueError, KeyError, IndexError, ArithmeticError, ET.ParseError) as exc:
        raise PhotoError("Unrecognized metadata. Use Clean photos before editing this file.") from exc
    return fields
# SPDX-License-Identifier: MPL-2.0
