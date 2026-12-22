"""Source inspection and export receipts for the current in-memory review."""

from dataclasses import dataclass
from pathlib import Path

from PIL import Image

from editing import BlurBrush, BlurRect, Brush, Crop, Rectangle, Rotate, Stamp
from fields import PhotoError
from inspector import all_metadata


@dataclass(frozen=True)
class SourceReport:
    size: tuple
    categories: tuple
    partial: bool
    signature: tuple


@dataclass(frozen=True)
class Receipt:
    destination: Path
    size: tuple
    digest: bytes
    operations: tuple
    source_signature: tuple
    settings: object = None
    metrics: dict | None = None


def file_signature(path):
    stat = path.stat()
    return stat.st_size, stat.st_mtime_ns


_STRUCTURE = {
    "PNG": {"ImageWidth", "ImageHeight", "BitDepth", "ColorType", "Compression",
            "Filter", "Interlace", "Palette", "Transparency"},
    "File": {"ImageWidth", "ImageHeight", "EncodingProcess", "BitsPerSample",
             "ColorComponents", "YCbCrSubSampling", "ExifByteOrder"},
    "JFIF": {"JFIFVersion", "ResolutionUnit", "XResolution", "YResolution"},
    # HEIC boxes that only describe the encoded picture.
    "QuickTime": {
        "MajorBrand", "MinorVersion", "CompatibleBrands", "HandlerType", "PrimaryItemReference",
        "MetaImageSize", "ImageSpatialExtent", "ImagePixelDepth", "Rotation", "Mirroring", "CleanAperture",
        "PixelAspectRatio", "MediaData", "MediaDataSize", "MediaDataOffset", "Free", "HEVCConfigurationVersion",
        "GeneralProfileSpace", "GeneralTierFlag", "GeneralProfileIDC", "GenProfileCompatibilityFlags",
        "ConstraintIndicatorFlags", "GeneralLevelIDC", "MinSpatialSegmentationIDC", "ParallelismType",
        "ChromaFormat", "BitDepthLuma", "BitDepthChroma", "AverageFrameRate", "ConstantFrameRate",
        "NumTemporalLayers", "TemporalIDNested", "ColorProfiles", "ColorPrimaries", "TransferCharacteristics",
        "MatrixCoefficients", "VideoFullRangeFlag", "MaxContentLightLevel", "MaxPicAverageLightLevel"},
}
_DESCRIPTIVE = {
    "artist", "author", "byline", "bylinetitle", "caption", "captionabstract", "captionwriter",
    "comment", "comments", "contact", "contributor", "copyright", "copyrightnotice", "creator",
    "creatorcontactinfo", "description", "descriptionwriter", "documentname", "headline",
    "hierarchicalsubject", "imagedescription", "instructions", "keywords", "lastkeywordxmp",
    "label", "objectname", "ownername", "personinimage", "rights", "rightsusageterms",
    "publisher", "source", "specialinstructions", "subject", "title", "usercomment", "writereditor",
    "xpauthor", "xpcomment", "xpkeywords", "xpsubject", "xptitle", "credit",
    "authorsposition", "webstatement",
    # ExifTool flattens IPTC Core's CreatorContactInfo structure into these XMP tags.
    "creatorworkemail", "creatorworktelephone", "creatorworkurl", "creatoraddress",
    "creatorcity", "creatorcountry", "creatorpostalcode", "creatorregion",
}
_DEVICE = {"make", "model", "lensmodel", "lens", "lensmake", "serialnumber", "bodyserialnumber",
           "lensserialnumber", "cameraserialnumber", "cameraownername", "cameramodelname",
           "camerafirmware", "firmwareversion", "uniquecameramodel"}
_SOFTWARE = {"software", "softwareversion", "processingsoftware", "creatortool", "programversion",
             "originatingprogram", "firmware", "firmwareversion", "camerafirmware", "osversion",
             "operatingsystem", "xmptoolkit"}
_LOCATION = {"location", "locationcreated", "locationshown", "city", "country", "countrycode",
             "countryprimarylocationcode", "countryprimarylocationname", "sublocation", "state",
             "provincestate", "address", "geotag", "latitude", "longitude",
             "creatoraddress", "creatorcity", "creatorcountry", "creatorpostalcode", "creatorregion"}


def is_structure(family, name):
    return name in _STRUCTURE.get(family, ()) or family == "QuickTime" and name.startswith("QuickTime_HEVCConfig_")


def _png_text(path):
    # PNG lets writers invent text keywords. Check chunk types without inflating
    # compressed text or mistaking XMP and profile containers for user captions.
    with path.open("rb") as stream:
        stream.seek(8)
        while header := stream.read(8):
            size = int.from_bytes(header[:4], "big")
            kind = header[4:]
            if kind == b"IEND" or len(header) != 8:
                break
            if kind in {b"tEXt", b"zTXt", b"iTXt"}:
                prefix = stream.read(min(size, 80))
                key = prefix.partition(b"\0")[0].lower()
                if key != b"xml:com.adobe.xmp" and not key.startswith(b"raw profile type"):
                    return True
                size -= len(prefix)
            stream.seek(size + 4, 1)
    return False


def source_report(path):
    if getattr(path, "memory", False):
        with path.open("rb") as stream, Image.open(stream) as image:
            return SourceReport(image.size, ("Clipboard pixels only. File metadata unavailable.",), True, file_signature(path))
    path = Path(path)
    signature = file_signature(path)
    with Image.open(path) as source:
        size = source.size
        png = source.format == "PNG"
    rows, notices = all_metadata(path, include_binary=False)
    categories = set()
    gps_tags = set()
    if png and _png_text(path):
        categories.add("Descriptive text")
    for group, name, _ in rows:
        family = group.split(":")[0]
        if is_structure(family, name) or family in {"System", "Composite", "ExifTool"}:
            continue
        lower = name.casefold().replace("-", "").replace("_", "").replace(" ", "")
        if "gps" in group.casefold() or lower.startswith("gps"):
            gps_tags.add(lower)
        if family == "MakerNotes" or lower in _DEVICE:
            categories.add("Camera / device")
        if lower in _SOFTWARE:
            categories.add("Software")
        if lower in _LOCATION or lower.startswith(("locationcreated", "locationshown")):
            categories.add("Location details")
        if "thumbnail" in lower or "previewimage" in lower or lower in {"jpgfromraw", "preview", "otherimage"}:
            categories.add("Embedded previews / thumbnails")
        # XMP language alternatives can have no default, e.g. Description-fr.
        if lower in _DESCRIPTIVE or "XMP-pp" in group or (family == "XMP" and
                (name.partition("-")[0].casefold() in _DESCRIPTIVE or lower.startswith("creatorcontactinfo"))):
            categories.add("Descriptive text")
        if family in {"EXIF", "IPTC", "XMP"}:
            categories.add(family)
        elif family.startswith("ICC"):
            categories.add("Color profile")
        elif family == "MakerNotes":
            categories.add("Maker notes")
        elif family == "PNG":
            categories.add("PNG ancillary data")
        elif lower not in _DESCRIPTIVE:
            categories.add("Additional metadata")
    # A compass bearing and GPS version are common even when no location was recorded.
    if gps_tags:
        coordinates = ({"gpslatitude", "gpslongitude"} <= gps_tags or
                       {"gpsdestlatitude", "gpsdestlongitude"} <= gps_tags or
                       bool({"gpsposition", "gpscoordinates"} & gps_tags))
        categories.add("GPS" if coordinates else "Other GPS tags")
    partial = False
    for notice in notices:
        if "trailer data after png iend" in notice.casefold():
            categories.add("Trailing data")
        else:
            partial = True
    if file_signature(path) != signature:
        raise PhotoError("Source changed during inspection.")
    return SourceReport(size, tuple(sorted(categories)), partial, signature)


def review_sections(report, size, operations, receipt, error="", failure="", *, jpeg=False, synthetic=False):
    solids = sum(isinstance(op, (Rectangle, Brush, Stamp)) for op in operations)
    blurs = sum(isinstance(op, (BlurRect, BlurBrush)) for op in operations)
    turns = sum(1 if op.clockwise else -1 for op in operations if isinstance(op, Rotate)) % 4
    def dims(s):
        return f"{s[0]:,} × {s[1]:,} px"
    original = dims(report.size) if report else ("Unavailable" if error else "Inspecting…")
    geometry = [f"Original   {original}", f"Output   {dims(size)}",
                "Format   JPEG · lossy" if jpeg else "Format   PNG · RGB"]
    if synthetic:
        geometry.append("Metadata   Synthetic test profile")
    rotation = ("0°", "90° right", "180°", "90° left")[turns]
    crop = "Applied" if any(isinstance(op, Crop) for op in operations) else "Full frame"
    edits = [f"Crop   {crop}", f"Rotation   {rotation}", f"Solid redactions   {solids}", f"Blur operations   {blurs}"]
    if error:
        detected = "Source inspection unavailable."
    elif report is None:
        detected = "Reading source tags…"
    else:
        detected = "\n".join(report.categories)
        if report.partial:
            detected = (detected + "\n" if detected else "") + "Inspection incomplete. Other tags may be present."
        elif not detected:
            detected = "No additional metadata detected in the checked tags."
    if failure:
        result = f"Copy not saved\n{failure}"
        source_heading = "Detected source categories"
    elif receipt:
        detail = "JPEG structure and decoded image verified." if jpeg else "Pixels matched."
        detail += " Synthetic fields verified." if synthetic else " Source metadata removed."
        result = f"Verified at save\n{receipt.destination.name}\n{detail}"
        source_heading = "Removed source categories"
    else:
        result = "Pending export\nPixel and file-structure checks run before the copy is published."
        source_heading = "Source categories to remove"
    return [("Verification", result), ("Image", "\n".join(geometry)),
            ("Applied edits", "\n".join(edits)), (source_heading, detected)]
# SPDX-License-Identifier: MPL-2.0
