"""Bounded, read-only source snapshots and the subset the writer can reproduce."""
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import json
import re
import sqlite3

from PIL import Image

from fields import PhotoError, CUSTOM_PREFIX, decimal_text, validate
from inspector import all_metadata
from nearby import nearest
import heic_photo
from photos import open_copy, render_photo, source_note
from privacy_review import _DESCRIPTIVE, _DEVICE, _SOFTWARE, _LOCATION, is_structure


GROUPS = {
    "Camera and device": {
        "Make": "Manufacturer", "Model": "Model", "LensMake": "Lens manufacturer",
        "LensModel": "Lens model", "Software": "Recorded software",
        "FirmwareVersion": "Firmware version", "CameraFirmware": "Camera firmware",
        "Firmware": "Firmware", "SerialNumber": "Serial number", "BodySerialNumber": "Body serial number",
        "LensSerialNumber": "Lens serial number", "CameraOwnerName": "Owner"},
    "Date and time": {
        "DateTimeOriginal": "Capture date and time", "OffsetTimeOriginal": "Capture UTC offset",
        "TimeZoneOffset": "Time zone offset", "SubSecTimeOriginal": "Capture subseconds",
        "CreateDate": "Creation / digitization", "OffsetTimeDigitized": "Digitization UTC offset",
        "ModifyDate": "Embedded modification", "OffsetTime": "Modification UTC offset",
        "MetadataDate": "Metadata date", "DateCreated": "Date created", "TimeCreated": "Time created"},
    "Location": {
        "GPSLatitude": "Latitude", "GPSLongitude": "Longitude", "GPSAltitude": "Altitude",
        "GPSImgDirection": "Image direction", "GPSHPositioningError": "Position error (m)",
        "City": "Recorded city", "State": "Recorded region", "Country": "Recorded country",
        "Location": "Recorded location", "Sub-location": "Sub-location"},
    "Photographic settings": {
        "ISO": "ISO", "FNumber": "Aperture", "ExposureTime": "Exposure time",
        "FocalLength": "Focal length", "ExposureCompensation": "Exposure compensation",
        "Flash": "Flash", "WhiteBalance": "White balance", "MeteringMode": "Metering mode"},
    "Author and ownership": {
        "Artist": "Artist", "Author": "Author", "Creator": "Creator", "By-line": "Byline",
        "Copyright": "Copyright", "CopyrightNotice": "Copyright notice", "Rights": "Rights",
        "Credit": "Credit", "Contact": "Contact", "CreatorWorkEmail": "Email",
        "CreatorWorkTelephone": "Phone", "CreatorWorkURL": "Website", "AttributionName": "Attribution",
        "AttributionURL": "Attribution URL", "CreatorAddress": "Address", "CreatorCity": "City",
        "CreatorRegion": "Region", "CreatorCountry": "Country", "XPAuthor": "Author"},
    "Description": {
        "Title": "Title", "ObjectName": "Object name", "Description": "Description",
        "Caption-Abstract": "Caption", "Caption": "Caption", "ImageDescription": "Image description",
        "Keywords": "Keywords", "Subject": "Subject", "Comment": "Comment", "UserComment": "User comment",
        "XPComment": "Comment", "Rating": "Rating", "Headline": "Headline"},
    "Software and history": {
        "Software": "Recorded software", "CreatorTool": "Creator tool", "ProcessingSoftware": "Processing software",
        "XMPToolkit": "XMP toolkit", "OriginatingProgram": "Originating program",
        "HistoryAction": "History actions", "HistoryWhen": "History dates",
        "HistorySoftwareAgent": "History software", "HistoryParameters": "History parameters",
        "ImageProcessingFlags": "Processing flags", "ProcessingInformation": "Processing information"},
    "Additional information": {
        "ThumbnailImage": "Embedded thumbnail", "PreviewImage": "Embedded preview",
        "JpgFromRaw": "Embedded JPEG", "OtherImage": "Additional image",
        "ImageUniqueID": "Image ID", "DocumentID": "Document ID", "InstanceID": "Instance ID"}
}
LABELS = {name: title for section in GROUPS.values() for name, title in section.items()}
KEYS = {"Make": "Make", "Model": "Model", "LensModel": "Lens model", "Software": "Software",
        "Title": "Title", "Description": "Description", "Creator": "Author", "Rights": "Copyright",
        "Subject": "Keywords", "DateTimeOriginal": "Capture date/time", "GPSLatitude": "GPS latitude",
        "GPSLongitude": "GPS longitude", "Artist": "Author", "Author": "Author", "Copyright": "Copyright",
        "Keywords": "Keywords", "ImageDescription": "Description", "By-line": "Author",
        "Caption-Abstract": "Description", "CopyrightNotice": "Copyright", "ObjectName": "Title"}
CLIP_NOTE = "Clipboard pixels only. Original file metadata is unavailable."
NO_TAGS = "No descriptive metadata detected in readable tags."


def privacy(name, group=""):
    n = name.casefold().replace("-", "").replace("_", "")
    if n.startswith("gps") or n in _LOCATION:
        return "May reveal a location."
    if "thumbnail" in n or "preview" in n or n in ("jpgfromraw", "otherimage"):
        return "May show content outside the visible edit."
    if "serial" in n or n.endswith(("id", "identifier", "uuid")) and n != "gpsversionid":
        return "May link photos to a device or document."
    if "date" in n or "timeoriginal" in n or n == "timecreated":
        return "May reveal when an event occurred."
    if (n in _DESCRIPTIVE or "XMP-pp" in group or
            any(x in n for x in ("name", "owner", "email", "contact", "phone", "copyright", "creator", "comment"))):
        return "May contain names, contact details or personal text."
    return ""


def structural(row):
    return is_structure(row[0].split(":")[0], row[1])


def category(row):
    group, name, value = row
    n = name.casefold().replace("-", "")
    if structural(row):
        return ""
    if n in ("gpslatitude", "gpslongitude", "gpsposition", "gpscoordinates", "gpsaltitude") or n in _LOCATION:
        return "Location information"
    if "thumbnail" in n or "preview" in n or n in ("jpgfromraw", "otherimage"):
        return "Embedded previews and thumbnails"
    if n in _SOFTWARE:
        return "Recorded software"
    if n in _DEVICE or group.startswith("MakerNotes"):
        return "Phone or camera details"
    if name in ("DateTimeOriginal", "OffsetTimeOriginal", "TimeCreated", "DateCreated", "SubSecTimeOriginal"):
        return "Capture date and time"
    if name in GROUPS["Author and ownership"] or n in ("ownername", "personinimage"):
        return "Author and ownership information"
    return "Other metadata"


def binary_summary(value):
    match = re.match(r"\(Binary data (\d+) bytes", value)
    if match:
        return f"Binary · {int(match[1]):,} bytes"
    if any(ord(c) < 32 and c not in "\t\n\r" for c in value[:1024]):
        return f"Binary / control data · {len(value.encode()):,} decoded bytes"
    return value


def description(name):
    return LABELS.get(name) or re.sub("(?<=[a-z])(?=[A-Z])", " ", name)


def main_tag(group):
    return "Main" in group.split(":") and ":IFD1:" not in group


def gps(rows):
    # EXIF magnitudes have separate hemisphere tags. Never combine axes from
    # different records or use the destination coordinates as a camera fix.
    for family in ("EXIF:GPS:", "XMP:XMP-exif:"):
        block = {}
        for group, name, value in rows:
            if group.startswith(family) and main_tag(group):
                block.setdefault(name, set()).add(value)
        result = {}
        for axis, refs, limit in (("GPSLatitude", "NS", 90), ("GPSLongitude", "EW", 180)):
            values = block.get(axis, set())
            directions = block.get(axis+"Ref", set())
            if len(values) != 1 or len(directions) > 1:
                continue
            ref = next(iter(directions), "")
            if (family.startswith("EXIF") or ref) and ref not in tuple(refs):
                continue
            try:
                value = Decimal(next(iter(values)))
                if not value.is_finite() or abs(value) > limit or value.as_tuple().exponent < -40 or (ref and value < 0):
                    continue
                result[axis] = decimal_text(-value if ref == refs[1] else value)
            except InvalidOperation:
                pass
        if len(result) == 2:
            return result
    return {}


def import_fields(rows, coords):
    """Map only unambiguous representable values. Other tags remain reviewable."""
    candidates = {}
    for row in rows:
        group, name, value = row
        if (not main_tag(group) or group.split(":")[0] not in ("EXIF", "IPTC", "XMP", "PNG")
                or name not in KEYS or binary_summary(value) != value):
            continue
        key = KEYS[name]
        if name.startswith("GPS"):
            if name not in coords:
                continue
            value = f"{Decimal(coords[name]):.10f}"
        if key == "Capture date/time":
            value = value[:10].replace(":", "-") + value[10:]
        if value.startswith("["):
            try:
                parts = json.loads(value)
            except ValueError:
                continue
            if not isinstance(parts, list) or not all(isinstance(x, str) for x in parts):
                continue
            if key != "Keywords" and len(parts) != 1:
                continue
            value = "\n".join(parts)
        try:
            value = validate(key, value)
        except PhotoError:
            continue
        candidates.setdefault(key, {}).setdefault(value, []).append(row)
    fields, links = {}, {}
    for key, choices in candidates.items():
        if len(choices) == 1:
            value, sources = next(iter(choices.items()))
            fields[key] = value
            links[sources[0]] = key
    return fields, links


@dataclass
class Snapshot:
    path: object
    size: tuple
    mode: str
    format: str
    length: int
    rows: list
    notices: list
    fields: dict
    links: dict
    coordinates: dict
    estimate: str
    strict: bool
    blocked: str = ""
    omitted: str = ""

    @property
    def categories(self):
        return sorted(set(filter(None, map(category, self.rows))))

    @property
    def is_heic(self):
        return self.format.startswith("HEI")

    @property
    def match_format(self):
        """Match original keeps PNG. JPEG and HEIC sources both save as JPEG."""
        return "PNG" if self.format == "PNG" else "JPEG"

    @property
    def warning(self):
        if getattr(self.path, "memory", False):
            return CLIP_NOTE
        if self.notices:
            return "Inspection incomplete · " + self.notices[0]
        return ""

    @property
    def excluded(self):
        return [r for r in self.rows if category(r) and r not in self.links and
                not (r[1] in {"GPSLatitudeRef","GPSLongitudeRef","GPSVersionID"} and self.coordinates)]

    @property
    def dimensions(self):
        return f"{self.size[0]:,} × {self.size[1]:,} px"

    def overview(self):
        values = {}
        for group, name, value in self.rows:
            if main_tag(group) and value.strip() and value != "undef":
                values.setdefault(name, value)
        info = [("Filename", self.path.name, ""), ("File size", f"{self.length:,} bytes on disk", ""),
                ("Format", self.format, ""), ("Dimensions", self.dimensions, ""),
                ("Megapixels", f"{self.size[0]*self.size[1]/1e6:.2f} MP · calculated", ""),
                ("Color mode", self.mode, "")]
        if getattr(self.path, "memory", False):
            info = info[3:]
        for key, label in (("ProfileDescription", "Color profile"), ("Orientation", "Orientation code")):
            if key in values:
                info.append((label, values[key], key))
        yield "File information", info
        for title, names in GROUPS.items():
            items = []
            for name, label in names.items():
                if name not in values:
                    continue
                val = binary_summary(values[name])
                if name in ("GPSLatitude", "GPSLongitude"):
                    val = self.coordinates.get(name, val + " · unconfirmed axis")
                if name == "GPSAltitude":
                    val += " m " + {"0": "above sea level", "1": "below sea level"}.get(values.get(name+"Ref"), "")
                if name == "GPSImgDirection":
                    val += "° " + {"T": "true", "M": "magnetic"}.get(values.get(name+"Ref"), "")
                if name == "Flash" and val.isdecimal():
                    val = ("Fired" if int(val) & 1 else "Did not fire") + f" ({val})"
                if name == "WhiteBalance":
                    val = {"0": "Auto", "1": "Manual"}.get(val, val)
                if name == "MeteringMode":
                    val = {"1": "Average", "2": "Center weighted", "3": "Spot", "5": "Pattern"}.get(val, val)
                if name == "FNumber":
                    val = "ƒ/" + val
                val += {"ExposureTime": " s", "FocalLength": " mm", "ExposureCompensation": " EV"}.get(name, "")
                items.append((label, val, name))
            if title == "Location" and self.estimate:
                items.append(("Estimated nearby place", self.estimate, ""))
            if title == "Additional information":
                groups = sorted({r[0].split(":")[0] for r in self.rows if category(r)})
                if groups:
                    items.append(("Metadata groups", ", ".join(groups), ""))
                listed = set(LABELS)
                for group, name, value in self.rows:
                    if name not in listed and privacy(name, group) and value and len(items) < 30:
                        items.append((description(name), binary_summary(value), name))
                        listed.add(name)
            yield title, items


def inspect_photo(path, binding, *, locate=True):
    """Hold the RC5 read lock through header, tags and decode, including fallback."""
    with binding.read(path) as stream:
        with Image.open(stream) as src:
            size, mode, fmt = src.size, src.mode, src.format
            if fmt == "HEIF":
                fmt = heic_photo.format_name(src)
        strict = True
        blocked = ""
        try:
            image, fields = open_copy(path, binding=binding)
        except PhotoError as error:
            strict = False
            if "trailing" in str(error).lower():
                blocked = str(error)
            image = render_photo(path, binding=binding)
            if fmt == "MPO":
                fmt = "JPEG (HDR)"
        try:
            rows, notices = all_metadata(path, include_binary=False)
        except PhotoError as error:
            rows, notices = [], [str(error)]
        if any("trailer data" in n.casefold() for n in notices):
            blocked = "Unexpected trailing data. Use Quick Clean first."
        length = path.stat().st_size
    coords = gps(rows)
    imported, links = import_fields(rows, coords)
    if not strict:
        fields = imported
    else:
        links = {row: key for row, key in links.items() if key in fields}
        for row in rows:
            if "XMP-pp" in row[0] and row[1].startswith("Field_"):
                try:
                    key = CUSTOM_PREFIX + bytes.fromhex(row[1][6:]).decode()
                    if key in fields:
                        links[row] = key
                except ValueError:
                    pass
    estimate = ""
    if coords and locate:
        try:
            result = nearest(coords["GPSLatitude"], coords["GPSLongitude"])
            if result:
                place, distance = result
                label = ", ".join(filter(None, (place.name, place.region, place.country)))
                estimate = f"{label} · about {distance:.1f} km away. Place boundaries may differ."
            else:
                estimate = ("Zero coordinates · no estimate" if set(coords.values()) == {"0"} else
                            "No populated place within 100 km in this catalog.")
        except (sqlite3.Error, OSError):
            estimate = "Offline catalog unavailable."
    return image, Snapshot(path, size, mode, fmt, length, rows, notices, fields, links, coords,
                           estimate, strict, blocked, source_note(path, binding=binding))


def changes(before, after):
    for key in dict.fromkeys((*before, *after)):
        status = ("Added" if key not in before else "Removed" if key not in after else
                  "Modified" if before[key] != after[key] else "Preserved")
        yield key, before.get(key, "—"), after.get(key, "—"), status
# SPDX-License-Identifier: MPL-2.0
